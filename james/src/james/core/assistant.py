"""Orquestrador: texto -> plano (passos) -> execução, com confirmações e follow-ups."""
from __future__ import annotations

import logging
import re
import time

from ..nlu.intent import Intent
from ..nlu.parser import Parser
from ..nlu.text import detect_lang, fold, strip_wake_word
from ..security.policy import PolicyEngine, llm_block_reason
from ..skills.base import REGISTRY, Result, confirm, printable, run_skill
from .context import Context

log = logging.getLogger("james.assistant")

# cumprimentos e gentilezas: conversa, nunca ação (o modelo tende a inventar uma)
_GREETING = (r"(?:oi+e?|ola|opa|e\s*ai|bom\s+dia|boa\s+tarde|boa\s+noite|tudo\s+(?:bem|bom|certo)|como\s+vai(?:\s+voce)?|"
             r"como\s+voce\s+esta|beleza|obrigad[oa]|valeu|hi|hello|hey|good\s+(?:morning|afternoon|evening)|"
             r"how\s+are\s+you|thanks|thank\s+you)")
_SMALL_TALK = re.compile(rf"{_GREETING}(?:[\s,.!?]+(?:{_GREETING}|james))*[\s.!?]*")

_CHAT_SYSTEM = (
    "Você é o James, um assistente de terminal educado e objetivo. Converse em poucas frases, no idioma do usuário. "
    "Nesta conversa você NÃO executa ações nem consulta a internet: nunca diga que fez, abriu, criou ou pesquisou algo. "
    "Se o pedido for uma ação, sugira digitar 'ajuda'."
)


class Assistant:
    def __init__(self, ctx: Context, parser: Parser, planner=None):
        self.ctx, self.parser, self.planner = ctx, parser, planner
        self.policy = PolicyEngine(ctx.config)
        self._followup = None
        self._counted: set[str] = set()
        self._queue: list[Intent] = []
        self.scheduler = None  # definido pelo bootstrap

    def start_background(self, on_alert=None) -> None:
        """Liga o agendador (lembretes, timers, avisos de agenda). `on_alert(texto)` recebe cada aviso."""
        if on_alert is not None:
            for topic in ("reminder.due", "event.soon"):
                self.ctx.bus.on(topic, lambda _t, d: on_alert(d["message"]))
        if self.scheduler is not None:
            self.scheduler.tick()  # dispara o que venceu enquanto o James estava fechado
            self.scheduler.start()

    def stop_background(self) -> None:
        if self.scheduler is not None:
            self.scheduler.stop()

    @property
    def awaiting_reply(self) -> bool:
        """True quando o James espera sua próxima frase (confirmação, ensino...)."""
        return self._followup is not None

    def cancel_pending(self) -> None:
        """Abandona a pergunta em aberto e o resto do plano (Ctrl+C, resposta vazia)."""
        self._followup, self._queue = None, []

    # ---- planejamento (sem executar nada) ----
    def plan(self, text: str) -> list[Intent] | None:
        text = strip_wake_word(text).strip()
        self._update_lang(text)
        plan = self.parser.parse(text)
        # um procedimento ensinado para "bom dia" continua valendo; só a pergunta genérica cede à conversa
        if _SMALL_TALK.fullmatch(fold(text).strip()) and all(i.skill == "answer" for i in plan or []):
            return None
        if plan is None and self.planner:
            try:
                plan = self.planner.plan(text, self.ctx)
            except Exception:
                log.exception("planejador LLM falhou")
        # Política determinística: ações do LLM precisam ter sido pedidas pelo usuário.
        if plan and any(intent.source == "llm" for intent in plan):
            reason = llm_block_reason(text, plan)
            if reason:
                event = "planner.web_search_blocked" if any(i.skill == "search_web" for i in plan) else "planner.plan_blocked"
                self.ctx.log.warning(event, extra={"data": {"reason": reason}})
                return None
        return plan

    # ---- fluxo completo ----
    def handle(self, text: str) -> list[Result]:
        text = strip_wake_word(text).strip()
        if not text:
            return [Result.success(self.ctx.t("Pois não?", "Yes?"))]
        self.ctx.bus.emit("input.received", text=text)
        if self._followup:
            return self._continue(text)
        plan = self.plan(text)
        if plan is None:
            reply = self._chat(text)
            if reply is not None:
                return [reply]
            # não registrar o texto: pode conter dados pessoais; só o tamanho ajuda a diagnosticar
            self.ctx.log.info("intent.unknown", extra={"data": {"chars": len(text)}})
            return [Result.error(self.ctx.t("Não entendi. Diga 'ajuda' para ver o que sei fazer.",
                                            "I didn't get that. Say 'help' to see what I can do."), unknown=True)]
        self._counted = set()
        self.ctx.bus.emit("plan.created", steps=[(i.skill, i.params) for i in plan])
        return self._run(plan)

    def execute(self, intent: Intent) -> Result:
        sk = REGISTRY.get(intent.skill)
        if sk is None:
            label = intent.params.get("text", intent.skill)
            return Result.error(self.ctx.t(f"Não sei fazer: {label}", f"I don't know how to: {label}"))
        decision = self.policy.evaluate(sk, intent)
        if decision == "block":
            return Result.error(self.ctx.t("Essa ação está bloqueada pela política de segurança.",
                                           "This action is blocked by the security policy."))
        if decision == "confirm":
            return self._ask_approval(sk, intent)
        return self._perform(sk, intent)

    def _ask_approval(self, sk, intent: Intent) -> Result:
        shown = printable(", ".join(f"{k}={v}" for k, v in intent.params.items()))
        what = re.sub(r"\s*\(.*\)", "", sk.description)  # o exemplo entre parênteses confunde a pergunta
        if intent.source == "llm":
            prompt = self.ctx.t(f"O modelo quer executar: {what} ({shown}). Autoriza?",
                                f"The model wants to run: {sk.name} ({shown}). Allow it?")
        else:
            prompt = self.ctx.t(f"Autoriza: {what} ({shown})?", f"Allow: {sk.name} ({shown})?")

        def approved() -> Result:
            self.policy.approve(sk, intent.source)
            return self._perform(sk, intent)

        return confirm(self.ctx, prompt, approved)

    def _perform(self, sk, intent: Intent) -> Result:
        self.ctx.state["intent_source"] = intent.source
        if intent.procedure and intent.procedure not in self._counted:
            self._counted.add(intent.procedure)
            self.ctx.memory.count_procedure_use(intent.procedure)
        t0 = time.perf_counter()
        try:
            res = run_skill(sk, self.ctx, intent.params)
        except Exception as e:
            self.ctx.log.exception("skill.crashed", extra={"data": {"skill": sk.name}})
            res = Result.error(self.ctx.t(f"Algo deu errado: {e}", f"Something went wrong: {e}"))
        ms = round((time.perf_counter() - t0) * 1000, 1)
        # Os valores dos parâmetros (comandos, textos, caminhos) podem ser sensíveis: o log guarda só os nomes e o tamanho.
        self.ctx.log.info("skill.executed", extra={"data": {
            "skill": sk.name, "param_names": sorted(intent.params),
            "param_chars": sum(len(str(v)) for v in intent.params.values()),
            "ok": res.ok, "ms": ms, "source": intent.source}})
        self.ctx.memory.log_history(sk.name, res.ok)
        self.ctx.bus.emit("skill.executed", skill=sk.name, ok=res.ok)
        return res

    # ---- internos ----
    def _chat(self, text: str) -> Result | None:
        """Conversa com o modelo local quando nada foi reconhecido. Só gera texto: nenhuma skill é chamada."""
        if self.ctx.llm is None or not self.ctx.config.get("llm.chat", True):
            return None
        try:
            reply = self.ctx.llm.ask(_CHAT_SYSTEM, text).text.strip()
        except Exception as e:
            self.ctx.log.warning("chat.failed", extra={"data": {"error": type(e).__name__}})
            return None
        if not reply:
            return None
        note = self.ctx.t("(só conversa; nenhuma ação executada)", "(chat only; no action was taken)")
        shown = "\n".join(printable(line) for line in reply.splitlines())
        return Result.success(f"{shown}\n{note}", speak=reply)

    def _update_lang(self, text: str) -> None:
        setting = self.ctx.config.get("language", "auto")
        self.ctx.lang = setting if setting in ("pt", "en") else detect_lang(text, self.ctx.lang)

    def _run(self, plan: list[Intent]) -> list[Result]:
        results: list[Result] = []
        for i, intent in enumerate(plan):
            res = self.execute(intent)
            results.append(res)
            if res.followup:  # skill quer uma resposta antes de continuar
                self._followup, self._queue = res.followup, plan[i + 1:]
                break
            if not res.ok:  # falhou: não executa o resto do plano
                break
        return results

    def _continue(self, text: str) -> list[Result]:
        handler, self._followup = self._followup, None
        res = handler(text)
        out = [res]
        if res.followup:
            self._followup = res.followup
        elif res.ok and self._queue:
            queue, self._queue = self._queue, []
            out += self._run(queue)
        else:
            self._queue = []
        return out

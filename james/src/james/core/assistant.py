"""Orquestrador: texto -> plano (passos) -> execução, com confirmações e follow-ups."""
from __future__ import annotations

import logging
import time

from ..nlu.intent import Intent
from ..nlu.parser import Parser
from ..nlu.text import detect_lang, strip_wake_word
from ..security.policy import PolicyEngine, llm_block_reason, risk_of
from ..skills.base import REGISTRY, Result, confirm, printable, run_skill
from .context import Context

log = logging.getLogger("james.assistant")


class Assistant:
    def __init__(self, ctx: Context, parser: Parser, planner=None):
        self.ctx, self.parser, self.planner = ctx, parser, planner
        self.policy = PolicyEngine(ctx.config)
        self._followup = None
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
            # não registrar o texto: pode conter dados pessoais; só o tamanho ajuda a diagnosticar
            self.ctx.log.info("intent.unknown", extra={"data": {"chars": len(text)}})
            return [Result.error(self.ctx.t("Não entendi. Diga 'ajuda' para ver o que sei fazer.",
                                            "I didn't get that. Say 'help' to see what I can do."), unknown=True)]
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
        prompt = self.ctx.t(f"O modelo quer executar: {sk.description} ({shown}). Autoriza?",
                            f"The model wants to run: {sk.name} ({shown}). Allow it?")

        def approved() -> Result:
            self.policy.audit("approved", sk.name, risk_of(sk), intent.source)
            self.policy.grant(sk)
            return self._perform(sk, intent)

        return confirm(self.ctx, prompt, approved)

    def _perform(self, sk, intent: Intent) -> Result:
        self.ctx.state["intent_source"] = intent.source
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

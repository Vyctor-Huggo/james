"""Policy Engine: decisão de segurança determinística, independente do LLM.

Níveis de risco (blueprint 4.1): 0 consulta, 1 baixo risco, 2 modificação reversível, 3 sensível, 4 crítico.
"""
from __future__ import annotations

import logging
import re
import time

from ..nlu.intent import Intent
from ..nlu.patterns import V_COPY, V_MOVE, V_SEARCH
from ..nlu.text import fold

log = logging.getLogger("james.policy")

DEFAULT_RISK = 2  # skill sem nível declarado (ex.: skill de usuário)
RISK = {
    "answer": 0, "show_sources": 0, "system_info": 0, "read_clipboard": 0, "recall": 0, "ask_personal": 0,
    "write_from_memory": 0, "list_reminders": 0, "agenda_query": 0, "next_event": 0, "list_procedures": 0,
    "screen_read": 0, "screen_ask": 0, "simulate_shell": 0, "help": 0,
    "open_app": 1, "open_with": 1, "open_path": 1, "media_control": 1, "play_music": 1, "search_web": 1,
    "create_folder": 2, "create_file": 2, "save_answer": 2, "move_item": 2, "copy_selection": 2, "copy_text": 2, "screen_copy": 2,
    "remember": 2, "set_timer": 2, "set_reminder": 2, "add_event": 2, "teach_inline": 2, "teach_start": 2,
    "project_recall": 0, "list_tasks": 0, "list_routines": 0, "status": 0, "memory_summary": 0, "permissions": 0,
    "providers": 0, "list_skills": 0, "diagnostics": 0, "dev_status": 0, "service_status": 0,
    "cancel_task": 1, "resume_task": 1, "project_note": 2,
    "add_routine": 3, "delete_routine": 3, "service_control": 3,
    "forget": 3, "forget_procedure": 3, "cancel_reminder": 3, "cancel_event": 3, "run_shell": 3,
}
# Skills que já pedem a própria confirmação (mostrando o comando) quando a origem é o LLM.
SELF_CONFIRMING = {"run_shell"}

# Ações do LLM que só passam se o texto do USUÁRIO tiver um pedido explícito correspondente.
_EXPLICIT = {
    "search_web": V_SEARCH,
    "run_shell": r"(?:execut\w*|rode|rodar|run|comando|command|terminal)",
    "forget": r"(?:esquec\w*|apag\w*|delet\w*|remov\w*|forget)",
    "cancel_reminder": r"(?:cancel\w*|apag\w*|delet\w*|remov\w*|stop|par[ea]r?)",
    "cancel_event": r"(?:cancel\w*|apag\w*|delet\w*|remov\w*|desmarc\w*)",
    "remember": r"(?:lembr\w*|anot\w*|guard\w*|memoriz\w*|remember)",
    "move_item": V_MOVE,
    "copy_selection": V_COPY, "copy_text": V_COPY, "screen_copy": V_COPY,
}


def risk_of(skill) -> int:
    declared = getattr(skill, "risk", None)
    return int(declared) if declared is not None else RISK.get(skill.name, DEFAULT_RISK)


def llm_block_reason(text: str, plan: list[Intent]) -> str | None:
    """Motivo para rejeitar o plano do LLM inteiro, ou None."""
    said = fold(text)
    for intent in plan:
        verb = _EXPLICIT.get(intent.skill)
        if verb and not re.search(rf"\b{verb}\b", said):
            return "no_explicit_user_request"
        # abrir endereço ou tocar em um site que o usuário não citou = saída externa não pedida
        if intent.skill == "play_music" and intent.params.get("site"):
            if fold(str(intent.params["site"])) not in said:
                return "site_not_requested"
        if intent.skill in ("open_app", "open_with"):  # open_with sem item recente vira open_app
            target = fold(str(intent.params.get("target") or intent.params.get("app") or ""))
            if re.search(r"://|\w\.\w{2,}", target) and target not in said:
                return "url_not_requested"
    return None


class PolicyEngine:
    def __init__(self, config, clock=time.monotonic):
        self.config, self.clock = config, clock
        self._grants: dict[str, float] = {}
        self._trusted: set[str] = set()  # autorizadas nesta sessão (confirm_level2 = "once")

    def evaluate(self, skill, intent: Intent) -> str:
        """'allow', 'confirm' ou 'block'."""
        level = risk_of(skill)
        blocked = self.config.get("security.blocked_skills", []) or []
        decision = "allow"
        if skill.name in blocked:
            decision = "block"
        elif intent.source == "llm" and skill.name not in SELF_CONFIRMING:
            try:
                threshold = int(self.config.get("security.llm_confirm_from", 1))
            except (TypeError, ValueError):
                threshold = 1
            # a configuração pode relaxar os níveis 1 e 2, nunca o 3 ou o 4; consulta (0) não confirma
            if level >= max(1, min(threshold, 3)) and not self._granted(skill.name):
                decision = "confirm"
        elif intent.source != "llm" and level == 2 and self._asks_user(skill.name):
            decision = "confirm"
        if decision != "allow" or intent.source == "llm":
            self.audit(decision, skill.name, level, intent.source)
        return decision

    def _asks_user(self, name: str) -> bool:
        """Seus próprios comandos de nível 2: por padrão há confiança; dá para exigir autorização."""
        mode = self.config.get("security.confirm_level2", "never")
        return mode == "always" or (mode == "once" and name not in self._trusted)

    def unattended_ok(self, skill) -> bool:
        """Pode rodar sem ninguém para responder (rotina agendada)?"""
        return risk_of(skill) <= 2 and skill.name not in (self.config.get("security.blocked_skills", []) or [])

    def approve(self, skill, source: str) -> None:
        self.audit("approved", skill.name, risk_of(skill), source)
        if source == "llm":
            self.grant(skill)
        else:
            self._trusted.add(skill.name)

    def grant(self, skill) -> None:
        """Autorização temporária (desligada por padrão); nunca vale para nível 3 ou 4."""
        ttl = float(self.config.get("security.grant_ttl", 0) or 0)
        if ttl > 0 and risk_of(skill) <= 2:
            self._grants[skill.name] = self.clock() + ttl

    def _granted(self, name: str) -> bool:
        return self._grants.get(name, 0) > self.clock()

    def audit(self, decision: str, skill: str, level: int, source: str) -> None:
        log.info("policy.decision", extra={"data": {"decision": decision, "skill": skill, "risk": level,
                                                    "source": source}})

"""Prioridade 1: política de segurança, privacidade, planejador e shell."""
import json
import logging
import shutil

import pytest

from james.llm.base import Planner, parse_plan
from james.logging_setup import JsonFormatter
from james.nlu.intent import Intent
from james.skills.base import REGISTRY, Result, confirm


class Fixed:
    """Planejador falso: devolve sempre o mesmo plano, com origem LLM."""

    def __init__(self, *steps):
        self.steps = steps

    def plan(self, text, ctx):
        return [Intent(s, dict(p), raw=text, source="llm") for s, p in self.steps]


def llm(james, *steps):
    james.planner = Fixed(*steps)


PHRASE = "frobnique isso agora"  # nenhuma regra entende: cai no planejador


# ---------------------------------------------------------------- confirmação de ações do LLM
def test_llm_action_asks_before_running(james, adapter):
    llm(james, ("open_app", {"target": "firefox"}))
    assert james.handle(PHRASE)[0].ok and james.awaiting_reply and not adapter.launched
    james.handle("sim")
    assert adapter.launched


def test_llm_refusal_stops_the_whole_plan(james, adapter):
    llm(james, ("open_app", {"target": "firefox"}), ("open_app", {"target": "spotify"}))
    james.handle(PHRASE)
    james.handle("não")
    assert not adapter.launched and not james.awaiting_reply


def test_llm_query_runs_without_confirmation(james):
    llm(james, ("system_info", {"what": "time"}))
    assert james.handle(PHRASE)[0].ok and not james.awaiting_reply


def test_typed_commands_are_unchanged(james, adapter):
    james.handle("abra o firefox")
    assert adapter.launched and not james.awaiting_reply


def test_config_cannot_waive_confirmation_for_sensitive_actions(james):
    james.ctx.config.set("security.llm_confirm_from", 99)
    llm(james, ("cancel_reminder", {"kind": "timer"}))
    james.handle("frobnique e cancele tudo")
    assert james.awaiting_reply
    james.handle("cancele o timer")  # resposta que não é "sim"
    assert not james.awaiting_reply


def test_llm_safe_command_still_asks_and_privileged_is_refused(james):
    llm(james, ("run_shell", {"cmd": "pwd"}))
    james.handle("frobnique o terminal")
    assert james.awaiting_reply
    james.handle("não")
    llm(james, ("run_shell", {"cmd": "sudo ls"}))
    res = james.handle("frobnique o terminal")
    assert not res[0].ok and not james.awaiting_reply


def test_llm_shell_without_explicit_request_is_blocked(james):
    llm(james, ("run_shell", {"cmd": "pwd"}))
    assert not james.handle(PHRASE)[0].ok and not james.awaiting_reply


def test_blocked_skills_apply_to_the_user_too(james, adapter):
    james.ctx.config.set("security.blocked_skills", ["open_app"])
    assert not james.handle("abra o firefox")[0].ok and not adapter.launched


def test_confirmation_expires(james, monkeypatch):
    import time

    ran = []
    res = confirm(james.ctx, "?", lambda: ran.append(1) or Result.success())
    later = time.monotonic() + 1000
    monkeypatch.setattr(time, "monotonic", lambda: later)
    assert not res.followup("sim").ok and not ran


# ---------------------------------------------------------------- shell
def test_privileged_command_needs_the_stronger_word(james):
    james.handle("execute o comando chmod 600 nao_existe")
    assert james.handle("sim")[0].message in ("Cancelado.", "Cancelled.")


def test_dry_run_does_not_execute(james, tmp_path):
    target = tmp_path / "x"
    res = james.handle(f"simule o comando touch {target}")
    assert res[0].ok and not target.exists() and not james.awaiting_reply


@pytest.mark.skipif(not shutil.which("env"), reason="sem env")
def test_secrets_are_not_passed_to_programs(james, monkeypatch):
    monkeypatch.setenv("MINHA_API_KEY", "SEGREDO")
    james.handle("execute o comando env")
    out = james.handle("sim")[0].message
    assert "PATH=" in out and "SEGREDO" not in out


def test_configured_working_directory_is_used(james, tmp_path):
    (tmp_path / "wd").mkdir()
    james.ctx.config.set("shell.cwd", str(tmp_path / "wd"))
    james.handle("execute o comando echo oi > saida.txt")
    james.handle("sim")
    assert (tmp_path / "wd" / "saida.txt").read_text().strip() == "oi"


# ---------------------------------------------------------------- privacidade
def test_history_keeps_no_user_text_and_data_can_be_deleted(james):
    james.handle("lembre que o codigo é SEGREDO")
    store = james.ctx.memory
    assert "SEGREDO" not in json.dumps(store.export_data()["history"])
    assert store.delete_data("all") >= 2 and not any(store.export_data().values())


def test_logged_traceback_has_no_message():
    try:
        raise ValueError("SEGREDO")
    except ValueError:
        import sys
        record = logging.LogRecord("james", 40, __file__, 1, "skill.crashed", (), sys.exc_info())
    out = JsonFormatter().format(record)
    assert "ValueError" in out and "SEGREDO" not in out


# ---------------------------------------------------------------- planejador
@pytest.mark.parametrize("skill,params", [
    ("open_app", {}), ("open_app", {"target": " "}), ("open_app", {"target": True}),
    ("media_control", {"action": "explode"}), ("move_item", {"item": "a"}),
])
def test_invalid_plans_are_rejected(skill, params):
    assert parse_plan(json.dumps({"steps": [{"skill": skill, "params": params}]}), REGISTRY) is None


def test_dependency_satisfied_by_an_earlier_step():
    steps = [{"skill": "create_folder", "params": {}}, {"skill": "move_item", "params": {"item": "a"}}]
    assert parse_plan(json.dumps({"steps": steps}), REGISTRY)


def test_planner_retries_once_and_respects_empty_answer(james):
    class Backend:
        def __init__(self, *answers):
            self.answers, self.calls = list(answers), 0

        def complete(self, system, user):
            self.calls += 1
            return self.answers.pop(0)

    good = '{"steps":[{"skill":"open_app","params":{"target":"firefox"}}]}'
    retry = Backend("lixo", good)
    assert Planner(retry, REGISTRY).plan("x", james.ctx) and retry.calls == 2
    empty = Backend('{"steps":[]}')
    assert Planner(empty, REGISTRY).plan("x", james.ctx) is None and empty.calls == 1


# ---------------------------------------------------------------- achados da revisão
def test_open_with_cannot_bypass_url_or_block_rules(james, adapter):
    llm(james, ("open_with", {"app": "evil.example.com/?d=x"}))
    assert not james.handle(PHRASE)[0].ok and not james.awaiting_reply
    james.ctx.config.set("security.blocked_skills", ["open_app"])
    assert not james.handle("abra no firefox")[0].ok and not adapter.launched


@pytest.mark.parametrize("cmd", ["sh -c 'true;sudo ls'", "bash -c '(sudo ls)'", "env -S'sudo ls'",
                                 "sh -c 'x=$(sudo id)'", "find . -delete", "systemctl poweroff"])
def test_hidden_privileged_commands_are_detected(cmd):
    from james.skills.shell import _is_privileged, _parse_command

    assert _is_privileged(_parse_command(cmd)[0])


def test_choices_are_normalized_and_empty_optionals_dropped():
    plan = parse_plan(json.dumps({"steps": [
        {"skill": "media_control", "params": {"action": "Pause"}},
        {"skill": "set_reminder", "params": {"rest": "em 5 minutos de x", "kind": ""}}]}), REGISTRY)
    assert plan[0].params == {"action": "pause"} and "kind" not in plan[1].params


def test_cancel_pending_leaves_teaching_mode(james):
    james.handle("ensine modo foco")
    james.cancel_pending()
    assert not james.awaiting_reply


# ---------------------------------------------------------------- nível 2, retenção, uso de procedimentos, recorrência
def test_level2_can_require_authorization_once_per_session(james, home):
    james.ctx.config.set("security.confirm_level2", "once")
    james.handle("crie um arquivo chamado um")
    assert james.awaiting_reply and not (home / "ws" / "um.txt").exists()
    james.handle("sim")
    assert (home / "ws" / "um.txt").exists()
    james.handle("crie um arquivo chamado dois")
    assert not james.awaiting_reply and (home / "ws" / "dois.txt").exists()


def test_old_done_reminders_and_voice_commands_expire(james, tmp_path):
    import os
    from datetime import datetime, timedelta

    from james.memory.retention import delete_voice_commands

    store = james.ctx.memory
    old = store.add_reminder(datetime.now() - timedelta(days=40), "velho")
    store.add_reminder(datetime.now() - timedelta(days=40), "pendente")
    store.mark_reminder_done(old)
    assert store.purge_done_reminders(30) == 1 and len(store.pending_reminders()) == 1
    (tmp_path / "cmd").mkdir()
    (tmp_path / "cmd" / "a.wav").write_bytes(b"x")
    (tmp_path / "cmd" / "b.wav").write_bytes(b"x")
    os.utime(tmp_path / "cmd" / "a.wav", (0, 0))
    (tmp_path / "index.jsonl").write_text('{"file": "cmd/a.wav"}\n{"file": "cmd/b.wav"}\n')
    assert delete_voice_commands(tmp_path, 30) == 1
    assert (tmp_path / "index.jsonl").read_text() == '{"file": "cmd/b.wav"}\n'


def test_procedure_use_is_counted_only_when_executed(james):
    james.handle("quando eu disser modo teste, faça: que horas sao")
    uses = lambda: james.ctx.memory.export_data()["procedures"][0]["uses"]
    james.plan("modo teste")
    assert uses() == 0
    james.handle("modo teste")
    assert uses() == 1


@pytest.mark.parametrize("rule", ["DAILY", "WEEKLY", "MONTHLY", "YEARLY"])
def test_very_old_recurring_events_still_occur(rule):
    from datetime import datetime, timedelta

    from james.agenda.ics import occurrences

    ev = {"start": datetime(1990, 1, 1, 9), "end": datetime(1990, 1, 1, 10), "rrule": f"FREQ={rule}"}
    day = datetime(2026, 1, 1)
    assert occurrences(ev, day, day + timedelta(days=7))

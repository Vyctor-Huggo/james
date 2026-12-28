from datetime import datetime, timedelta

from james.bootstrap import build_assistant
from james.config import Config


def _say(a, text):
    return "\n".join(r.message for r in a.handle(text))


def _new(home, fake_adapter=None, **cfg):
    from conftest import FakeAdapter

    return build_assistant(Config({"paths": {"workspace": str(home)}, **cfg}), db_path=home / "m.db",
                           adapter=FakeAdapter(home), user_skills=False)


def test_fact_metadata_expiry_sensitivity_and_project(home):
    a = _new(home)
    _say(a, "lembre que meu café favorito é coado")
    _say(a, "lembre por 2 dias que a senha do wifi é abc123")
    _say(a, "anote no projeto James que falta o microfone")
    recs = a.ctx.memory.fact_records()
    assert [r["category"] for r in recs] == ["preferencia", "geral", "projeto"]
    assert recs[1]["sensitive"] and recs[1]["expires_at"]
    assert "abc123" not in _say(a, "memory") and "abc123" not in a.ctx.with_context("senha do wifi")
    assert "microfone" in _say(a, "o que você sabe do projeto james")
    assert "James" in _say(a, "quais são meus projetos")
    a.ctx.memory.add_fact("velho", expires=datetime.now() - timedelta(seconds=1))
    assert "velho" not in [t for _, t in a.ctx.memory.facts()]


def test_task_fails_resumes_and_cancels(home):
    a = _new(home, security={"confirm_level2": "always"})
    _say(a, "crie uma pasta chamada A e crie uma pasta chamada B")
    _say(a, "não")
    task = a.ctx.memory.tasks()[-1]
    assert (task["state"], task["done"], task["total"]) == ("falhou", 0, 2)
    _say(a, f"retome a tarefa {task['id']}")
    _say(a, "sim")
    _say(a, "sim")
    assert (home / "A").is_dir() and (home / "B").is_dir()
    done = a.ctx.memory.tasks()[-1]
    assert done["state"] == "concluida" and done["steps"] == []
    _say(a, "crie uma pasta chamada C e crie uma pasta chamada D")
    a.cancel_pending()
    assert a.ctx.memory.tasks()[-1]["state"] == "cancelada" and not (home / "C").exists()


def test_routine_runs_once_and_skips_sensitive_steps(home):
    a = _new(home)
    a.ctx.memory.save_procedure("modo foco", ["crie uma pasta chamada Foco", "execute o comando ls"])
    assert "Autorizar" in _say(a, "agende a rotina modo foco todo dia às 8h")
    _say(a, "sim")
    seen = []
    a.ctx.bus.on("reminder.due", lambda _t, d: seen.append(d["message"]))
    at = datetime.now().replace(hour=8, minute=1)
    a.scheduler.tick(at, events=False)
    a.scheduler.tick(at, events=False)
    assert (home / "Foco").is_dir() and len(seen) == 1 and "pulado: run_shell" in seen[0]


def test_agenda_phrases_follow_up_and_readable_confirmation(home):
    a = _new(home, security={"confirm_level2": "always"})
    assert "ano que vem" in _say(a, "me diga o que tenho para o próximo ano")
    assert "amanhã" in _say(a, "e amanhã?")
    ask = _say(a, "marque uma reunião para daqui a 10 minutos na minha agenda principal")
    assert "marcar 'reunião'" in ask and "rest=" not in ask and "agenda principal" not in ask
    _say(a, "sim")
    assert a.ctx.memory.all_events()[-1]["title"] == "reunião"


def test_operations_commands(home):
    a = _new(home)
    for cmd in ("status", "memory", "tasks", "permissions", "providers", "skills", "diagnostics"):
        assert a.handle(cmd)[0].ok, cmd
    assert not a.handle("status do serviço --help")[0].ok
    assert "Executar 'restart'" in _say(a, "reinicie o serviço docker")
    assert "Cancelado" in _say(a, "não")

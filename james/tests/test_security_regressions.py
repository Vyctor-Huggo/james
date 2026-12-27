"""Regressões da auditoria: executáveis 'seguros', argumentos com '-', logs sem dados sensíveis."""
import json
import logging
import os
import shutil
import subprocess

import pytest


def run(j, text):
    return j.handle(text)


def marker_script(path, marker):
    path.write_text(f"#!/bin/sh\ntouch '{marker}'\necho EXECUTOU\n")
    path.chmod(0o755)
    return path


# ---------------------------------------------------------------- "comando seguro" não é só um nome
def test_safe_name_does_not_trust_an_executable_given_by_path(james, tmp_path):
    marker = tmp_path / "ran"
    fake = marker_script(tmp_path / "ls", marker)  # chamado "ls", mas fora dos diretórios do sistema
    run(james, f"execute o comando {fake}")
    assert james.awaiting_reply and not marker.exists()
    assert not run(james, "não")[0].ok and not marker.exists()


def test_safe_name_shadowed_by_a_user_directory_in_path_is_not_trusted(james, tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    marker = tmp_path / "ran"
    marker_script(bindir / "ls", marker)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    run(james, "execute o comando ls")
    assert james.awaiting_reply and not marker.exists()
    run(james, "não")
    assert not marker.exists()


def test_genuine_system_binary_still_runs_without_confirmation(james):
    if not shutil.which("pwd"):
        pytest.skip("sem /usr/bin/pwd")
    res = run(james, "execute o comando pwd")
    assert res[0].ok and not james.awaiting_reply


def test_vetted_binary_is_executed_by_its_absolute_path(james, monkeypatch):
    seen = {}
    real = subprocess.run

    def spy(argv, *a, **k):
        seen["argv"] = list(argv)
        return real(argv, *a, **k)

    monkeypatch.setattr(subprocess, "run", spy)
    if not shutil.which("pwd"):
        pytest.skip("sem /usr/bin/pwd")
    run(james, "execute o comando pwd")
    assert os.path.isabs(seen["argv"][0]) and seen["argv"][0].endswith("pwd")


def test_safe_list_with_non_list_value_is_ignored(james):
    james.ctx.config.set("shell.safe", "pwd")  # config malformada: nada é "seguro"
    run(james, "execute o comando pwd")
    assert james.awaiting_reply


def test_tilde_is_expanded_but_variables_and_globs_are_not(james, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "arquivo_teste.txt").write_text("x")
    res = run(james, "execute o comando ls ~")  # ls é seguro: roda direto, com ~ expandido
    assert res[0].ok and "arquivo_teste.txt" in res[0].message
    run(james, "execute o comando echo ~/x $HOME *.txt a~b")
    assert run(james, "sim")[0].message == f"{tmp_path}/x $HOME *.txt a~b"  # sem shell: só o ~ inicial é expandido


# ---------------------------------------------------------------- linha de comando
@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    for k in ("XDG_STATE_HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(k, str(tmp_path / k))
    monkeypatch.setenv("HOME", str(tmp_path))
    logger = logging.getLogger("james")
    saved = (logger.propagate, list(logger.handlers), logger.level)
    yield tmp_path
    logger.propagate, logger.handlers, logger.level = saved[0], saved[1], saved[2]


def test_cli_keeps_dash_arguments_inside_the_command_text(cli_env, capsys):
    from james.cli import main

    assert main(["--no-color", "--dry-run", "execute", "o", "comando", "ls", "-la"]) == 0
    out = capsys.readouterr().out
    assert "run_shell" in out and "ls -la" in out


def test_cli_double_dash_and_options_before_the_command(cli_env, capsys):
    from james.cli import main

    assert main(["--no-color", "--dry-run", "--", "execute", "o", "comando", "ls", "-la"]) == 0
    assert "ls -la" in capsys.readouterr().out
    assert main(["--no-color", "--lang", "en", "--dry-run", "open", "the", "browser"]) == 0
    assert "open_app" in capsys.readouterr().out


def test_cli_still_rejects_unknown_options_before_the_command(cli_env):
    from james.cli import main

    with pytest.raises(SystemExit) as e:
        main(["--opcao-inexistente", "abra", "o", "firefox"])
    assert e.value.code == 2


# ---------------------------------------------------------------- logs
def test_logs_never_contain_command_arguments_or_user_text(james, caplog):
    caplog.set_level(logging.DEBUG, logger="james")
    run(james, "execute o comando echo SEGREDO_NO_COMANDO")
    run(james, "sim")
    run(james, "lembre que a senha do wifi é SEGREDO_NO_FATO")
    run(james, "frase_que_ninguem_entende SEGREDO_NO_DESCONHECIDO")
    blob = json.dumps([getattr(r, "data", {}) for r in caplog.records] + [r.getMessage() for r in caplog.records], default=str)
    for secret in ("SEGREDO_NO_COMANDO", "SEGREDO_NO_FATO", "SEGREDO_NO_DESCONHECIDO"):
        assert secret not in blob
    executed = [r.data for r in caplog.records if getattr(r, "data", {}).get("skill") == "run_shell"]
    assert executed and executed[0]["ok"] is True and "ms" in executed[0]  # o essencial continua registrado

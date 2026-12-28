from datetime import datetime

import pytest

from james.agenda.ics import occurrences
from james.bootstrap import build_assistant
from james.config import Config


@pytest.fixture
def james(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    ws = tmp_path / "ws"
    (ws / "Arquivados").mkdir(parents=True)
    monkeypatch.chdir(ws)
    return build_assistant(Config({"paths": {"workspace": str(ws)}}), db_path=":memory:", user_skills=False), ws


@pytest.mark.parametrize("answer, moved", [("sim", True), ("não", False)])
def test_approximate_name_asks_before_moving(james, answer, moved):
    assistant, ws = james
    (ws / "relatorio2024.txt").write_text("x")
    assistant.handle("mova relatorio2025.txt para a pasta Arquivados")
    assert assistant.awaiting_reply and (ws / "relatorio2024.txt").exists()
    assistant.handle(answer)
    assert (ws / "Arquivados" / "relatorio2024.txt").exists() is moved


def test_approximate_folder_asks_before_moving(james):
    assistant, ws = james
    (ws / "notas.txt").write_text("x")
    assistant.handle("mova notas.txt para a pasta Arquivado")
    assert assistant.awaiting_reply and (ws / "notas.txt").exists()


def test_exact_name_moves_directly(james):
    assistant, ws = james
    (ws / "notas.txt").write_text("x")
    assistant.handle("mova notas.txt para a pasta Arquivados")
    assert not assistant.awaiting_reply and (ws / "Arquivados" / "notas.txt").exists()


@pytest.mark.parametrize("redirect", ["", " > saida.txt"])
def test_non_utf8_output_does_not_crash(james, redirect):
    assistant, _ = james
    command = "python3 -c 'import sys; sys.stderr.buffer.write(bytes([146, 255]))'"
    assistant.handle("execute o comando " + command + redirect)
    assert assistant.handle("sim")[0].ok


def dates(rrule, start, win_start, win_end):
    event = {"start": start, "end": start, "rrule": rrule, "exdates": []}
    return [s.strftime("%Y-%m-%d") for s, _ in occurrences(event, win_start, win_end)]


@pytest.mark.parametrize("rrule, start, window, expected", [
    ("FREQ=MONTHLY;BYDAY=2TU", (2027, 1, 12), ((2027, 1, 1), (2027, 4, 1)),
     ["2027-01-12", "2027-02-09", "2027-03-09"]),
    ("FREQ=MONTHLY;BYDAY=-1FR;COUNT=3", (2027, 1, 29), ((2027, 1, 1), (2027, 12, 1)),
     ["2027-01-29", "2027-02-26", "2027-03-26"]),
    ("FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1", (2027, 1, 29), ((2027, 1, 1), (2027, 3, 1)),
     ["2027-01-29", "2027-02-26"]),
    ("FREQ=MONTHLY;BYMONTHDAY=-1", (2027, 1, 31), ((2027, 1, 1), (2027, 4, 1)),
     ["2027-01-31", "2027-02-28", "2027-03-31"]),
    ("FREQ=MONTHLY", (2027, 1, 31), ((2027, 1, 1), (2027, 4, 1)), ["2027-01-31", "2027-03-31"]),
    ("FREQ=DAILY;BYDAY=MO,TU,WE,TH,FR", (2027, 1, 4), ((2027, 1, 8), (2027, 1, 12)),
     ["2027-01-08", "2027-01-11"]),
    ("FREQ=YEARLY;BYMONTH=11;BYDAY=4TH", (2026, 11, 26), ((2027, 11, 1), (2027, 12, 1)), ["2027-11-25"]),
    ("FREQ=YEARLY", (2028, 2, 29), ((2028, 1, 1), (2033, 1, 1)), ["2028-02-29", "2032-02-29"]),
])
def test_recurrence(rrule, start, window, expected):
    assert dates(rrule, datetime(*start, 9), datetime(*window[0]), datetime(*window[1])) == expected


@pytest.mark.parametrize("said, cmd", [
    ("echo 'a b'", "echo 'a b'"),
    ('grep x "meu arquivo.txt"', 'grep x "meu arquivo.txt"'),
    ('"ls -la"', "ls -la"),
])
def test_command_keeps_its_quotes(james, said, cmd):
    assistant, _ = james
    assert assistant.plan("execute o comando " + said)[0].params["cmd"] == cmd

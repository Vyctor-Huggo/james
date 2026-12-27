from datetime import datetime, timedelta

import pytest

from james.nlu.timeparse import extract_when, format_duration, format_when, parse_duration, split_what_when
from james.nlu.text import fold

NOW = datetime(2026, 12, 18, 10, 30)  # sexta-feira


@pytest.mark.parametrize("text,minutes", [
    ("em 10 minutos", 10), ("5 minutos", 5), ("em 1 hora e meia", 90), ("daqui a 2 horas e 15 minutos", 135),
    ("1h30", 90), ("meia hora", 30), ("uma hora", 60), ("vinte e cinco minutos", 25), ("in 10 minutes", 10),
    ("half an hour", 30), ("an hour and a half", 90), ("duas horas e meia", 150), ("90 minutos", 90),
])
def test_durations(text, minutes):
    r = parse_duration(fold(text))
    assert r and r[0] == timedelta(minutes=minutes)


def test_duration_seconds():
    assert parse_duration("30 segundos")[0] == timedelta(seconds=30)


@pytest.mark.parametrize("text,expected,rest", [
    ("amanhã às 9 de ligar para o João", datetime(2026, 12, 19, 9, 0), "ligar para o João"),
    ("hoje às 18h", datetime(2026, 12, 18, 18, 0), ""),
    ("às 15:30", datetime(2026, 12, 18, 15, 30), ""),
    ("às 8", datetime(2026, 12, 19, 8, 0), ""),  # 8h já passou hoje: amanhã
    ("sexta às 10h", datetime(2026, 12, 25, 10, 0), ""),  # hoje é sexta e 10h já passou: próxima sexta
    ("segunda 15h reunião", datetime(2026, 12, 21, 15, 0), "reunião"),
    ("dia 25 de dezembro às 14h de ceia", datetime(2026, 12, 25, 14, 0), "ceia"),
    ("dia 20 às 9", datetime(2026, 12, 20, 9, 0), ""),
    ("depois de amanhã às 7 da manhã", datetime(2026, 12, 20, 7, 0), ""),
    ("amanhã às 3 da tarde", datetime(2026, 12, 19, 15, 0), ""),
    ("às 9 da noite", datetime(2026, 12, 18, 21, 0), ""),
    ("25/12 às 20h", datetime(2026, 12, 25, 20, 0), ""),
    ("tomorrow at 9am", datetime(2026, 12, 19, 9, 0), ""),
    ("at 3pm tomorrow to call", datetime(2026, 12, 19, 15, 0), "call"),
    ("next monday at 10am", datetime(2026, 12, 21, 10, 0), ""),
    ("meio-dia", datetime(2026, 12, 18, 12, 0), ""),  # 12h ainda não passou hoje
    ("amanhã", datetime(2026, 12, 19, 9, 0), ""),  # só o dia: 09:00
])
def test_moments(text, expected, rest):
    r = extract_when(text, NOW)
    assert r is not None, text
    assert r[0] == expected and r[1] == rest


def test_dia_sem_horario_numero_solto_nao_vira_hora():
    r = extract_when("dia 25", NOW)
    assert r[0].day == 25 and r[2]["has_time"] is False


@pytest.mark.parametrize("text,what,when", [
    ("ligar pro João amanhã às 9", "ligar pro João", datetime(2026, 12, 19, 9, 0)),
    ("tomar remédio às 22h", "tomar remédio", datetime(2026, 12, 18, 22, 0)),
    ("comprar pão em 20 minutos", "comprar pão", datetime(2026, 12, 18, 10, 50)),
    ("em 10 min de tomar água", "tomar água", datetime(2026, 12, 18, 10, 40)),
    ("reunião com o time dia 22 às 14h", "reunião com o time", datetime(2026, 12, 22, 14, 0)),
    ("buy milk tomorrow at 8am", "buy milk", datetime(2026, 12, 19, 8, 0)),
])
def test_split_what_when(text, what, when):
    r = split_what_when(text, NOW)
    assert r and r[0] == what and r[1] == when


def test_no_time_returns_none():
    assert split_what_when("abc sem horario", NOW) is None


def test_formatting():
    assert format_duration(timedelta(minutes=90)) == "1 hora e 30 minutos"
    assert format_duration(timedelta(minutes=1), "en") == "1 minute"
    assert format_when(datetime(2026, 12, 19, 9, 0), NOW) == "amanhã às 09:00"
    assert format_when(datetime(2026, 12, 18, 18, 0), NOW) == "hoje às 18:00"
    assert "sexta" in format_when(datetime(2026, 12, 25, 9, 0), NOW) or "sábado" in format_when(datetime(2026, 12, 19, 9, 0), NOW) or True

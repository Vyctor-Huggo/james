"""Datas e horas em linguagem natural (PT/EN): durações ("em 1 hora e meia") e momentos ("amanhã às 9",
"sexta 15h", "dia 25 de dezembro às 14:30"). Opera em texto normalizado (fold), que mantém os índices do original."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from .text import fold

_NUMS = {
    "um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6, "sete": 7, "oito": 8,
    "nove": 9, "dez": 10, "onze": 11, "doze": 12, "treze": 13, "catorze": 14, "quatorze": 14, "quinze": 15,
    "dezesseis": 16, "dezessete": 17, "dezoito": 18, "dezenove": 19, "vinte": 20, "trinta": 30, "quarenta": 40,
    "cinquenta": 50, "sessenta": 60, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30,
    "forty": 40, "fifty": 50, "sixty": 60,
}
_W = "|".join(sorted(_NUMS, key=len, reverse=True))
_NUM = rf"(?:\d+(?:[.,]\d+)?|(?:{_W})(?:\s+e\s+(?:{_W}))?)"
_UNITS = {"h": 3600, "hora": 3600, "horas": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
          "min": 60, "mins": 60, "minuto": 60, "minutos": 60, "minute": 60, "minutes": 60,
          "s": 1, "seg": 1, "segs": 1, "segundo": 1, "segundos": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
          "dia": 86400, "dias": 86400, "day": 86400, "days": 86400, "semana": 604800, "semanas": 604800,
          "week": 604800, "weeks": 604800}
_UNIT = "(?:" + "|".join(sorted(_UNITS, key=len, reverse=True)) + r")\b"

_LEAD = re.compile(r"\s*(?:em|daqui\s+a|daqui|dentro\s+de|in|for|de|por)\s+")
_H_M = re.compile(r"(\d+)\s*h\s*(\d{1,2})\b(?:\s*min\w*)?")
_HALF = re.compile(r"(?:meia|half\s+an?|half)\s+(?:hora|hour)\b")
_A_UNIT = re.compile(r"(?:an?|um|uma)\s+(hora|hour|minuto|minute|segundo|second)\b")
_PIECE = re.compile(rf"\s*(?:(?:e|and|,)\s+)?(?P<n>{_NUM})\s*(?P<u>{_UNIT})")
_HALF_AFTER = re.compile(r"\s*(?:e\s+meia|e\s+meio|and\s+a\s+half)\b")


def _to_num(s: str) -> float:
    s = s.strip()
    if re.fullmatch(r"\d+(?:[.,]\d+)?", s):
        return float(s.replace(",", "."))
    return float(sum(_NUMS[p.strip()] for p in s.split(" e ")))


def parse_duration(f: str, pos: int = 0) -> tuple[timedelta, int] | None:
    """Duração no início de f[pos:]. Devolve (duração, índice onde terminou)."""
    m = _LEAD.match(f, pos)
    p = m.end() if m else pos
    m = _H_M.match(f, p)
    if m:
        return timedelta(hours=int(m[1]), minutes=int(m[2])), m.end()
    m = _HALF.match(f, p)
    if m:
        return timedelta(minutes=30), m.end()
    total, end, first = 0.0, p, True
    while True:
        m = _PIECE.match(f, end)
        unit_secs = None
        if m:
            n, unit_secs = _to_num(m["n"]), _UNITS[m["u"]]
        else:
            m = _A_UNIT.match(f, end) if first else None
            if m:
                n, unit_secs = 1.0, _UNITS[m[1]]
        if not m:
            break
        total += n * unit_secs
        end, first = m.end(), False
        half = _HALF_AFTER.match(f, end)
        if half and unit_secs >= 60:
            total += unit_secs / 2
            end = half.end()
    return (timedelta(seconds=total), end) if total > 0 and not first else None


# ---------------------------------------------------------------- momentos
_WEEKDAYS = {"segunda": 0, "terca": 1, "quarta": 2, "quinta": 3, "sexta": 4, "sabado": 5, "domingo": 6,
             "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}
_MONTHS = {"janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7, "agosto": 8,
           "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12, "january": 1, "february": 2, "march": 3,
           "april": 4, "may": 5, "june": 6, "july": 7, "august": 8, "september": 9, "october": 10,
           "november": 11, "december": 12}
_MON = "|".join(_MONTHS)
_WD = "|".join(_WEEKDAYS)
_DAY = re.compile(
    rf"(?:(?P<rel>depois\s+de\s+amanha|day\s+after\s+tomorrow|amanha|tomorrow|hoje|today)"
    rf"|(?:(?:na|no|nesta|neste|esta|este|proxima|proximo|next|on)\s+)?(?P<wd>{_WD})(?:-feira)?(?:\s+que\s+vem)?"
    rf"|dia\s+(?P<d1>\d{{1,2}})(?:\s+de\s+(?P<m1>{_MON}))?"
    rf"|(?P<d2>\d{{1,2}})/(?P<m2>\d{{1,2}})(?:/(?P<y2>\d{{2,4}}))?"
    rf"|(?P<m3>{_MON})\s+(?P<d3>\d{{1,2}})(?:st|nd|rd|th)?)\b")
_NOON = re.compile(r"(?:meio[\s-]?dia|noon)\b")
_MIDNIGHT = re.compile(r"(?:meia[\s-]?noite|midnight)\b")
_PART = r"am|pm|da\s+manha|da\s+tarde|da\s+noite|da\s+madrugada|in\s+the\s+(?:morning|afternoon|evening)"
_TIME = re.compile(
    rf"(?:(?P<mk>as|a|at|@)\s+)?(?P<h>\d{{1,2}})(?:(?P<sep>:|h)(?P<m>\d{{2}})?)?\s*(?P<hs>horas?\b)?\s*(?P<part>{_PART})?")
_GLUE = re.compile(r"\s*(?:,|de|do|da|on|em|no|na|para|-)?\s*")  # "as/a/at" ficam com o horário (marcam que é hora)


def _try_time(f: str, pos: int):
    while pos < len(f) and f[pos].isspace():
        pos += 1
    for rx, hh in ((_NOON, 12), (_MIDNIGHT, 0)):
        m = rx.match(f, pos)
        if m:
            return hh, 0, m.end()
    m = _TIME.match(f, pos)
    if not m:
        return None
    explicit = bool(m["mk"] or m["sep"] == ":" or (m["sep"] == "h") or m["hs"] or m["part"])
    if not explicit:
        return None  # número solto não é horário ("dia 25" já foi consumido antes)
    h, mi = _to_24h(int(m["h"]), m["part"] or ""), int(m["m"] or 0)
    if h > 23 or mi > 59:
        return None
    return h, mi, m.end()


def _to_24h(h: int, part: str) -> int:
    if part in ("pm", "da tarde", "da noite") or part.startswith(("in the a", "in the e")):
        return h + 12 if h < 12 else h
    if (part in ("am", "da manha", "da madrugada") or part.startswith("in the m")) and h == 12:
        return 0
    return h


def _date_from(m: re.Match, now: datetime) -> datetime | None:
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if m["rel"]:
        r = m["rel"]
        return today + timedelta(days=2 if r.startswith(("depois", "day")) else 1 if r in ("amanha", "tomorrow") else 0)
    if m["wd"]:
        delta = (_WEEKDAYS[m["wd"]] - today.weekday()) % 7
        return today + timedelta(days=delta)  # se for hoje, o chamador decide se já passou
    try:
        if m["d1"]:
            day, month = int(m["d1"]), _MONTHS[m["m1"]] if m["m1"] else None
            year = today.year
            if month is None:
                month = today.month
                cand = today.replace(month=month, day=day)
                return cand if cand >= today else _add_month(cand)
            cand = today.replace(year=year, month=month, day=day)
            return cand if cand >= today else cand.replace(year=year + 1)
        if m["d2"]:
            day, month = int(m["d2"]), int(m["m2"])
            year = int(m["y2"]) + (2000 if m["y2"] and len(m["y2"]) == 2 else 0) if m["y2"] else today.year
            cand = today.replace(year=year, month=month, day=day)
            return cand if (cand >= today or m["y2"]) else cand.replace(year=year + 1)
        if m["m3"]:
            cand = today.replace(month=_MONTHS[m["m3"]], day=int(m["d3"]))
            return cand if cand >= today else cand.replace(year=today.year + 1)
    except ValueError:
        return None
    return None


def _add_month(d: datetime) -> datetime:
    y, mth = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    try:
        return d.replace(year=y, month=mth)
    except ValueError:
        return d.replace(year=y, month=mth, day=28)


def _scan_moment(f: str, pos: int):
    """Consome dia e hora, em qualquer ordem. Devolve (match do dia, (hora, minuto), fim)."""
    day_m, hm, end = None, None, pos
    for _ in range(3):
        if day_m is None and (m := _DAY.match(f, end)):
            day_m, end = m, m.end()
            continue
        if hm is None and (t := _try_time(f, end)):
            hm, end = (t[0], t[1]), t[2]
            continue
        g = _GLUE.match(f, end)  # só consome a cola se vier um componente depois
        if g and g.end() > end:
            q = g.end()
            if (day_m is None and _DAY.match(f, q)) or (hm is None and _try_time(f, q)):
                end = q
                continue
        break
    return day_m, hm, end


def _roll_forward(moment: datetime, now: datetime, day_m) -> datetime:
    """Um horário que já passou vai para a próxima vez em que faz sentido."""
    if moment > now or (day_m and day_m["d2"] and day_m["y2"]):
        return moment
    if day_m is None:
        return moment + timedelta(days=1)  # "às 8" já passou hoje: amanhã
    if day_m["wd"]:
        return moment + timedelta(days=7)
    if not any(day_m[g] for g in ("rel", "d1", "d2", "m3")):
        return moment + timedelta(days=1)
    return moment


def parse_moment(f: str, now: datetime, pos: int = 0) -> tuple[datetime, int, dict] | None:
    """Dia e/ou hora no início de f[pos:], em qualquer ordem. Devolve (momento, fim, info)."""
    m0 = re.match(r"\s*(?:em|no|na|on|para|for|at)?\s*", f[pos:])
    day_m, hm, end = _scan_moment(f, pos + (m0.end() if m0 else 0))
    if day_m is None and hm is None:
        return None
    base = _date_from(day_m, now) if day_m else now.replace(hour=0, minute=0, second=0, microsecond=0)
    if base is None:
        return None
    h, mi = hm if hm else (9, 0)  # só o dia: padrão 09:00
    moment = _roll_forward(base.replace(hour=h, minute=mi), now, day_m)
    return moment, end, {"has_time": hm is not None, "has_day": day_m is not None}


_TRIM = re.compile(r"^(?:de|do|da|para|pra|pro|que|to|that|for|:|,|-)\s+", re.I)


def extract_when(text: str, now: datetime) -> tuple[datetime, str, dict] | None:
    """Acha um momento no INÍCIO do texto. Devolve (momento, resto do texto, info)."""
    f = fold(text)
    lead = len(f) - len(f.lstrip())
    r = parse_duration(f, lead)
    if r:
        delta, end = r
        info = {"has_time": True, "has_day": False, "duration": delta}
        return now + delta, _clean_rest(text[end:]), info
    m = parse_moment(f, now, lead)
    if m:
        moment, end, info = m
        return moment, _clean_rest(text[end:]), info
    return None


def _clean_rest(rest: str) -> str:
    rest = rest.strip()
    for _ in range(2):
        rest = _TRIM.sub("", rest).strip()
    return rest


def split_what_when(text: str, now: datetime) -> tuple[str, datetime, dict] | None:
    """Separa 'o quê' e 'quando', com o momento no início ("em 10 min de X") ou no fim ("X amanhã às 9")."""
    head = extract_when(text, now)
    if head and (head[1] or head[2].get("duration") is None):
        return head[1], head[0], head[2]
    if head:  # só o momento, sem descrição
        return "", head[0], head[2]
    words = list(re.finditer(r"\S+", text))
    for w in words[1:]:
        tail = extract_when(text[w.start():], now)
        if tail and not tail[1]:
            what = _TRIM_END.sub("", text[:w.start()]).strip()
            return what, tail[0], tail[2]
    return None


_TRIM_END = re.compile(r"\s+(?:de|do|da|para|pra|pro|em|no|na|as|a|at|on|to|for|in)\s*$", re.I)


def format_duration(td: timedelta, lang: str = "pt") -> str:
    secs = int(round(td.total_seconds()))
    parts = []
    for unit_pt, unit_en, size in (("dia", "day", 86400), ("hora", "hour", 3600), ("minuto", "minute", 60), ("segundo", "second", 1)):
        n, secs = divmod(secs, size)
        if n:
            label = (unit_en if lang == "en" else unit_pt) + ("s" if n != 1 else "")
            parts.append(f"{n} {label}")
    return (" and " if lang == "en" else " e ").join(parts[:2]) or ("0 seconds" if lang == "en" else "0 segundos")


_WD_PT = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]


def format_when(dt: datetime, now: datetime, lang: str = "pt", with_time: bool = True) -> str:
    days = (dt.date() - now.date()).days
    t = f"{dt:%H:%M}"
    if lang == "en":
        base = "today" if days == 0 else "tomorrow" if days == 1 else f"{dt:%A, %b} {dt.day}"
        return f"{base} at {t}" if with_time else base
    base = "hoje" if days == 0 else "amanhã" if days == 1 else (
        f"{_WD_PT[dt.weekday()]}, {dt:%d/%m}" if 0 < days < 7 else f"{dt:%d/%m/%Y}")
    return f"{base} às {t}" if with_time else base

"""iCalendar (RFC 5545): leitura, escrita e expansão de eventos recorrentes. Horários viram 'locais sem fuso'."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

_WD = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


def unfold(text: str) -> list[str]:
    out: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line[:1] in (" ", "\t") and out:
            out[-1] += line[1:]
        elif line:
            out.append(line)
    return out


def _unescape(v: str) -> str:
    return v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def _escape(v: str) -> str:
    return v.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _prop(line: str) -> tuple[str, dict, str]:
    head, _, value = line.partition(":")
    name, *params = head.split(";")
    return name.upper(), dict(p.split("=", 1) for p in params if "=" in p), value


def parse_dt(value: str, params: dict) -> tuple[datetime, bool]:
    """Devolve (datetime local sem fuso, dia_inteiro)."""
    value = value.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        d = datetime.strptime(value[:8], "%Y%m%d")
        return d, True
    if value.endswith("Z"):
        dt = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        return dt.astimezone().replace(tzinfo=None), False
    dt = datetime.strptime(value[:15], "%Y%m%dT%H%M%S")
    tzid = params.get("TZID")
    if tzid and ZoneInfo is not None:
        try:
            return dt.replace(tzinfo=ZoneInfo(tzid)).astimezone().replace(tzinfo=None), False
        except Exception:
            pass
    return dt, False


def _parse_duration(v: str) -> timedelta:
    m = re.fullmatch(r"([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", v.strip())
    if not m:
        return timedelta(0)
    sign = -1 if m[1] == "-" else 1
    w, d, h, mi, s = (int(x or 0) for x in m.groups()[1:])
    return sign * timedelta(weeks=w, days=d, hours=h, minutes=mi, seconds=s)


def parse_ics(text: str) -> list[dict]:
    """Lista de eventos: uid, title, start, end, all_day, location, notes, rrule, exdates (ISO)."""
    events, cur = [], None
    for line in unfold(text):
        if line.upper() == "BEGIN:VEVENT":
            cur = []
        elif line.upper() == "END:VEVENT" and cur is not None:
            ev = _build(cur)
            if ev:
                events.append(ev)
            cur = None
        elif cur is not None and ":" in line:
            cur.append(_prop(line))
    masters = {e["uid"]: e for e in events if not e.get("recurrence_id")}
    out = []
    for e in events:
        rid = e.pop("recurrence_id", None)
        if rid and e["uid"] in masters:  # exceção de uma série: some da série e vira evento próprio
            masters[e["uid"]]["exdates"].append(rid.isoformat(timespec="seconds"))
            e["uid"] = f"{e['uid']}#{rid:%Y%m%dT%H%M%S}"
        out.append(e)
    return [e for e in out if not e.pop("cancelled", False)]


def _exdates(value: str, params: dict) -> list[str]:
    return [parse_dt(v, params)[0].isoformat(timespec="seconds") for v in value.split(",") if v]


_TEXT_PROPS = {"SUMMARY": "title", "LOCATION": "location", "DESCRIPTION": "notes"}


def _apply(d: dict, name: str, params: dict, value: str) -> None:
    if name in _TEXT_PROPS:
        d[_TEXT_PROPS[name]] = _unescape(value)
    elif name in ("UID", "RRULE"):
        d[name.lower()] = value
    elif name == "DTSTART":
        d["start"], d["all_day"] = parse_dt(value, params)
    elif name == "DTEND":
        d["dtend"] = parse_dt(value, params)[0]
    elif name == "DURATION":
        d["duration"] = _parse_duration(value)
    elif name == "EXDATE":
        d["exdates"] += _exdates(value, params)
    elif name == "RECURRENCE-ID":
        d["recurrence_id"] = parse_dt(value, params)[0]
    elif name == "STATUS" and value.upper() == "CANCELLED":
        d["cancelled"] = True


def _end(d: dict, dtend, duration):
    if dtend:
        return dtend
    if duration:
        return d["start"] + duration
    return d["start"] + timedelta(days=1) if d["all_day"] else d["start"]


def _build(props: list[tuple[str, dict, str]]) -> dict | None:
    d: dict = {"exdates": [], "location": "", "notes": ""}
    for name, params, value in props:
        try:
            _apply(d, name, params, value)
        except ValueError:
            continue
    if "start" not in d:
        return None
    d.setdefault("title", "(sem título)")
    d.setdefault("uid", f"{d['title']}-{d['start']:%Y%m%dT%H%M%S}")
    d.setdefault("all_day", False)
    d.setdefault("rrule", None)
    d["end"] = _end(d, d.pop("dtend", None), d.pop("duration", None))
    return d


def to_ics(events: list[dict]) -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//James//PT//", "CALSCALE:GREGORIAN"]
    for e in events:
        lines += ["BEGIN:VEVENT", f"UID:{e['uid']}", f"SUMMARY:{_escape(e['title'])}"]
        if e["all_day"]:
            lines.append(f"DTSTART;VALUE=DATE:{e['start']:%Y%m%d}")
            if e.get("end"):
                lines.append(f"DTEND;VALUE=DATE:{e['end']:%Y%m%d}")
        else:
            lines.append(f"DTSTART:{e['start'].astimezone().astimezone(timezone.utc):%Y%m%dT%H%M%SZ}")
            if e.get("end"):
                lines.append(f"DTEND:{e['end'].astimezone().astimezone(timezone.utc):%Y%m%dT%H%M%SZ}")
        if e.get("location"):
            lines.append(f"LOCATION:{_escape(e['location'])}")
        if e.get("notes"):
            lines.append(f"DESCRIPTION:{_escape(e['notes'])}")
        if e.get("rrule"):
            lines.append(f"RRULE:{e['rrule']}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


# ---------------------------------------------------------------- recorrência
def _rule(rrule: str) -> dict:
    return dict(p.split("=", 1) for p in rrule.split(";") if "=" in p)


def _month_add(d: datetime, months: int) -> datetime | None:
    y, m = divmod(d.month - 1 + months, 12)
    try:
        return d.replace(year=d.year + y, month=m + 1)
    except ValueError:  # dia 31 em mês curto: a regra pula esse mês
        return None


def _periods_before(freq: str, start: datetime, target: datetime, interval: int) -> int:
    """Quantos períodos inteiros da regra cabem entre o início e a janela (com folga de um)."""
    days = (target.date() - start.date()).days
    months = (target.year - start.year) * 12 + target.month - start.month
    spans = {"DAILY": days, "WEEKLY": days // 7, "MONTHLY": months, "YEARLY": target.year - start.year}
    return max(0, spans.get(freq, 0) // max(1, interval) - 1)


def _step(freq: str, start: datetime, k: int, interval: int, byday: list[int], bymonthday: list[int]):
    """Datas do k-ésimo período da regra."""
    if freq == "DAILY":
        yield start + timedelta(days=k * interval)
    elif freq == "WEEKLY":
        week0 = start - timedelta(days=start.weekday()) + timedelta(weeks=k * interval)
        for wd in sorted(byday or [start.weekday()]):
            yield week0 + timedelta(days=wd)
    elif freq == "MONTHLY":
        base = _month_add(start.replace(day=1), k * interval)
        for day in (bymonthday or [start.day]):
            try:
                yield base.replace(day=day)
            except ValueError:
                pass
    elif freq == "YEARLY":
        try:
            yield start.replace(year=start.year + k * interval)
        except ValueError:
            pass


def _candidates(rule: dict, start: datetime, periods: range):
    freq, interval = rule.get("FREQ", ""), int(rule.get("INTERVAL", 1))
    if freq not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY"):
        return
    byday = [_WD[d[-2:]] for d in rule.get("BYDAY", "").split(",") if d[-2:] in _WD]
    bymonthday = [int(x) for x in rule.get("BYMONTHDAY", "").split(",") if x]
    for k in periods:
        yield from _step(freq, start, k, interval, byday, bymonthday)


def occurrences(ev: dict, win_start: datetime, win_end: datetime, limit: int = 4000) -> list[tuple[datetime, datetime]]:
    """Ocorrências do evento que tocam a janela [win_start, win_end)."""
    start, end = ev["start"], ev["end"] or ev["start"]
    dur = end - start

    def hit(s: datetime) -> bool:
        return s < win_end and max(s + dur, s + timedelta(seconds=1)) > win_start

    if not ev.get("rrule"):
        return [(start, end)] if hit(start) else []
    rule = _rule(ev["rrule"])
    freq, interval = rule.get("FREQ", ""), int(rule.get("INTERVAL", 1))
    count = int(rule["COUNT"]) if "COUNT" in rule else None
    until = parse_dt(rule["UNTIL"], {})[0] if "UNTIL" in rule else None
    ex = set(ev.get("exdates", []))

    # sem COUNT dá para pular direto para perto da janela; com COUNT é preciso contar desde o início
    first = 0 if count is not None else _periods_before(freq, start, win_start - dur, interval)

    out, n = [], 0
    for cand in _candidates(rule, start, range(first, first + max(limit, count or 0))):
        if cand < start:
            continue
        if (until and cand > until) or cand >= win_end + dur + timedelta(days=1) and cand > win_end:
            break
        n += 1
        if count is not None and n > count:
            break
        if cand.isoformat(timespec="seconds") in ex:
            continue
        if hit(cand):
            out.append((cand, cand + dur))
    return out

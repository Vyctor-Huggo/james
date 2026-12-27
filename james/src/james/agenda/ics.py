"""iCalendar (RFC 5545): leitura, escrita e expansão de eventos recorrentes. Horários viram 'locais sem fuso'."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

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


def _build(props: list[tuple[str, dict, str]]) -> dict | None:
    d: dict = {"exdates": [], "location": "", "notes": ""}
    dtend = duration = None
    for name, params, value in props:
        try:
            if name == "UID":
                d["uid"] = value
            elif name == "SUMMARY":
                d["title"] = _unescape(value)
            elif name == "DTSTART":
                d["start"], d["all_day"] = parse_dt(value, params)
            elif name == "DTEND":
                dtend = parse_dt(value, params)[0]
            elif name == "DURATION":
                duration = _parse_duration(value)
            elif name == "LOCATION":
                d["location"] = _unescape(value)
            elif name == "DESCRIPTION":
                d["notes"] = _unescape(value)
            elif name == "RRULE":
                d["rrule"] = value
            elif name == "EXDATE":
                d["exdates"] += [parse_dt(v, params)[0].isoformat(timespec="seconds") for v in value.split(",") if v]
            elif name == "RECURRENCE-ID":
                d["recurrence_id"] = parse_dt(value, params)[0]
            elif name == "STATUS" and value.upper() == "CANCELLED":
                d["cancelled"] = True
        except ValueError:
            continue
    if "start" not in d:
        return None
    d.setdefault("title", "(sem título)")
    d.setdefault("uid", f"{d['title']}-{d['start']:%Y%m%dT%H%M%S}")
    d.setdefault("all_day", False)
    d["rrule"] = d.get("rrule")
    d["end"] = dtend or (d["start"] + duration if duration else (d["start"] + timedelta(days=1) if d["all_day"] else d["start"]))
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
    byday = [_WD[d[-2:]] for d in rule.get("BYDAY", "").split(",") if d[-2:] in _WD]
    bymonthday = [int(x) for x in rule.get("BYMONTHDAY", "").split(",") if x]
    ex = set(ev.get("exdates", []))

    def candidates():
        k = 0
        while k < limit:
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
            else:
                return
            k += 1

    out, n = [], 0
    for cand in candidates():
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

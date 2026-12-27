"""Logs estruturados (JSON Lines). Uso: log.info("evento", extra={"data": {...}})."""
from __future__ import annotations

import json
import logging
import traceback
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path


def safe_traceback(exc: BaseException | None) -> str:
    """Tipos e posições do erro, sem mensagens nem linhas de código (podem conter dados do usuário)."""
    parts, seen = [], set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        frames = " < ".join(f"{Path(f.filename).name}:{f.lineno}:{f.name}"
                            for f in reversed(traceback.extract_tb(exc.__traceback__)[-6:]))
        parts.append(f"{type(exc).__name__} @ {frames}")
        exc = exc.__cause__ or exc.__context__
    return " | ".join(parts)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "event": record.getMessage(),
            "logger": record.name,
        }
        payload.update(getattr(record, "data", {}) or {})
        if record.exc_info:
            payload["exc"] = safe_traceback(record.exc_info[1])
        return json.dumps(payload, ensure_ascii=False, default=str)


def setup_logging(level: str = "INFO", log_file: Path | None = None, console: bool = False) -> None:
    root = logging.getLogger("james")
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    root.handlers.clear()
    root.propagate = False
    if log_file:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(JsonFormatter())
        root.addHandler(handler)
    if console:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        root.addHandler(handler)
    if not root.handlers:
        root.addHandler(logging.NullHandler())


def log_event(log: logging.Logger, event: str, level: int = logging.INFO, **data) -> None:
    log.log(level, event, extra={"data": data})

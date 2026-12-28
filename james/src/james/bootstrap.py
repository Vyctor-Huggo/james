"""Monta o assistente completo (usado pela CLI e pelos testes)."""
from __future__ import annotations

import logging

from .config import Config
from .core.assistant import Assistant
from .core.context import Context
from .core.scheduler import Scheduler
from .events import EventBus
from .llm.base import Planner, build_llm
from .memory.retention import delete_voice_commands
from .memory.semantic import SemanticMemory, build_embedder
from .memory.store import MemoryStore
from .nlu.parser import Parser
from .paths import config_dir, data_dir
from .skills import load_builtin, load_user_skills
from .skills.base import REGISTRY
from .system import get_adapter


def _days(cfg: Config, key: str, default: int) -> int:
    try:
        return int(cfg.get(key, default))
    except (TypeError, ValueError):
        return default


def _apply_retention(cfg: Config, memory: MemoryStore) -> None:
    memory.purge_history(_days(cfg, "privacy.history_days", 90))
    memory.purge_done_reminders(_days(cfg, "privacy.reminders_days", 30))
    memory.purge_expired_facts()
    memory.purge_tasks(_days(cfg, "privacy.history_days", 90))
    voice_days = _days(cfg, "privacy.voice_commands_days", 30)
    if voice_days > 0:
        delete_voice_commands(data_dir() / "voice", voice_days)


def build_assistant(config: Config | None = None, db_path=None, adapter=None, user_skills: bool = True,
                    llm=None, spotify=None) -> Assistant:
    cfg = config or Config.load()
    load_builtin()
    if user_skills:
        load_user_skills(config_dir() / "skills")
    memory = MemoryStore(db_path or data_dir() / "memory.db")
    _apply_retention(cfg, memory)
    memory.interrupt_tasks()
    llm = llm if llm is not None else build_llm(cfg)
    if spotify is None:
        from .spotify import SpotifyClient
        spotify = SpotifyClient.from_config(cfg)
    ctx = Context(
        config=cfg,
        adapter=adapter or get_adapter(),
        memory=memory,
        bus=EventBus(),
        log=logging.getLogger("james"),
        lang=cfg.get("language") if cfg.get("language") in ("pt", "en") else "pt",
        llm=llm,
        spotify=spotify,
    )
    ctx.semantic = SemanticMemory(memory, build_embedder(cfg, llm))
    parser = Parser(REGISTRY, procedures=memory.get_procedure)
    ctx.parser = parser
    assistant = Assistant(ctx, parser, Planner(llm, REGISTRY, int(cfg.get("llm.plan_retries", 1))) if llm is not None else None)
    assistant.scheduler = Scheduler(ctx)
    return assistant

"""Retenção dos áudios de comandos não entendidos (o treino da wake word nunca é tocado)."""
from __future__ import annotations

import time
from pathlib import Path


def delete_voice_commands(root: Path, older_than_days: int = 0) -> int:
    """Apaga voice/cmd/*.wav (todos, ou só os mais antigos) e as linhas correspondentes do índice."""
    limit = time.time() - older_than_days * 86400
    removed = set()
    for f in (root / "cmd").glob("*.wav"):
        if older_than_days <= 0 or f.stat().st_mtime < limit:
            f.unlink(missing_ok=True)
            removed.add(f"cmd/{f.name}")
    index = root / "index.jsonl"
    if removed and index.is_file():
        kept = [line for line in index.read_text(encoding="utf-8").splitlines(True)
                if not any(f'"{name}"' in line for name in removed)]
        index.write_text("".join(kept), encoding="utf-8")
    return len(removed)

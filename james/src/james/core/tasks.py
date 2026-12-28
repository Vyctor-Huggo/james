"""Agent Engine mínimo: planos de vários passos viram tarefas com estado, verificação, cancelamento e retomada."""
from __future__ import annotations

from pathlib import Path

from ..nlu.intent import Intent

_CONTROL = {"list_tasks", "cancel_task", "resume_task"}


def create(ctx, title: str, plan: list[Intent]) -> tuple[int, int] | None:
    if len(plan) < 2 or any(i.skill in _CONTROL for i in plan):
        return None
    steps = [{"skill": i.skill, "params": i.params, "source": i.source, "procedure": i.procedure} for i in plan]
    return ctx.memory.add_task(title[:80], steps), 0


def verify(res) -> bool:
    """Confere no mundo real o que o passo diz ter criado ou movido."""
    path = res.data.get("path")
    return not path or Path(path).exists()


def step(ctx, task: tuple[int, int], res) -> tuple[int, int] | None:
    """Registra o resultado de um passo; devolve a tarefa se ainda houver o que fazer."""
    tid, done = task
    total = next((t["total"] for t in ctx.memory.tasks() if t["id"] == tid), 0)
    if res.followup:
        ctx.memory.update_task(tid, "aguardando", done)
        return task
    if not res.ok or not verify(res):
        ctx.memory.update_task(tid, "falhou", done)
        return None
    done += 1
    ctx.memory.update_task(tid, "concluida" if done >= total else "executando", done)
    return None if done >= total else (tid, done)


def resume(ctx, tid: int) -> tuple[tuple[int, int], list[Intent]]:
    """Os passos que faltam passam de novo pela política de segurança."""
    t = next(t for t in ctx.memory.tasks() if t["id"] == tid)
    ctx.memory.update_task(tid, "executando")
    steps = [Intent(s["skill"], s["params"], source=s["source"], procedure=s["procedure"]) for s in t["steps"][t["done"]:]]
    return (tid, t["done"]), steps

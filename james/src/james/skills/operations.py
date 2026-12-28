"""Diagnóstico, serviços, ferramentas de desenvolvimento e os comandos `james status|memory|...`."""
from __future__ import annotations

import re
import shutil
import urllib.request

from .base import REGISTRY, Result, confirm, printable, skill

_UNIT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9@_.-]{0,63}")
_ACTIONS = {"inicie": "start", "iniciar": "start", "start": "start", "pare": "stop", "parar": "stop", "stop": "stop",
            "reinicie": "restart", "reiniciar": "restart", "restart": "restart"}


def _exact(*words: str) -> list[str]:
    return [rf"(?:{'|'.join(words)})"]


def _gb(n: int) -> str:
    return f"{n / 1024**3:.1f} GB"


def _online(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2):
            return True
    except Exception:
        return False


@skill("status", description="Resumo do James: cérebro, agenda, tarefas e rotinas", category="sistema",
       priority=95, atomic=True, llm=False, patterns=_exact("status", "status do james"), examples=["status"])
def status(ctx):
    m = ctx.memory
    open_tasks = [t for t in m.tasks() if t["state"] not in ("concluida", "cancelada")]
    return Result.success("\n".join([
        f"LLM: {ctx.config.get('llm.model') if ctx.llm else 'desligado'}",
        f"Agendador: {'ligado' if ctx.state.get('scheduler_running') else 'desligado'}",
        f"Calendários: {len(ctx.config.get('calendar.ics_urls', []) or [])} | eventos: {len(m.all_events())}",
        f"Lembretes pendentes: {len(m.pending_reminders())}",
        f"Tarefas abertas: {len(open_tasks)} | rotinas: {len(m.routines())}",
    ]))


@skill("memory_summary", description="O que há na memória, por categoria", category="sistema",
       priority=95, atomic=True, llm=False, patterns=_exact("memory", "memoria"), examples=["memória"])
def memory_summary(ctx):
    records = ctx.memory.fact_records()
    if not records:
        return Result.success(ctx.t("Memória vazia.", "Memory is empty."))
    lines = [f"[{r['category']}] {'(sensível, oculto)' if r['sensitive'] else r['text']}"
             f" — origem: {r['origin']}, confiança: {r['confidence']:.0%}"
             + (f", vale até {r['expires_at'][:16]}" if r["expires_at"] else "") for r in records]
    return Result.success("\n".join(lines))


@skill("permissions", description="Regras de segurança em vigor", category="sistema",
       priority=95, atomic=True, llm=False, patterns=_exact("permissions", "permissoes"), examples=["permissões"])
def permissions(ctx):
    get = ctx.config.get
    return Result.success("\n".join([
        f"Ações do modelo pedem confirmação a partir do risco {get('security.llm_confirm_from', 1)}",
        f"Seus comandos de nível 2: {get('security.confirm_level2', 'never')}",
        f"Skills bloqueadas: {', '.join(get('security.blocked_skills', []) or []) or 'nenhuma'}",
        f"Comandos de terminal sem confirmação: {', '.join(get('shell.safe', []))}",
    ]))


@skill("providers", description="Modelo, pesquisa e voz em uso", category="sistema",
       priority=95, atomic=True, llm=False, patterns=_exact("providers", "provedores"), examples=["provedores"])
def providers(ctx):
    get = ctx.config.get
    return Result.success("\n".join([
        f"LLM: {'ollama ' + get('llm.model') if ctx.llm else 'desligado'}",
        f"Pesquisa: {get('answer.provider')} {get('answer.searxng_url') or ''}".rstrip(),
        f"Memória (embeddings): {get('memory.embedder')}",
        f"STT: {get('voice.stt.model')} | TTS: {get('voice.tts.engine')}",
    ]))


@skill("list_skills", description="Lista as skills carregadas e o risco de cada uma", category="sistema",
       priority=95, atomic=True, llm=False, patterns=_exact("skills", "habilidades"), examples=["skills"])
def list_skills(ctx):
    from ..security.policy import risk_of

    return Result.success("\n".join(f"{n} (risco {risk_of(s)}) — {s.description}" for n, s in sorted(REGISTRY.items())))


@skill("diagnostics", description="Diagnóstico do Linux e das dependências do James", category="sistema",
       priority=95, atomic=True, patterns=_exact("diagnostics", "diagnostico", "diagnostico do sistema"),
       examples=["diagnóstico"])
def diagnostics(ctx):
    s = ctx.adapter.stats()
    lines = []
    if s.get("disk_total"):
        lines.append(f"Disco livre: {_gb(s['disk_free'])} de {_gb(s['disk_total'])}")
    if s.get("mem_total"):
        lines.append(f"Memória disponível: {_gb(s['mem_available'])} de {_gb(s['mem_total'])}")
    if "cpu_percent" in s:
        lines.append(f"CPU: {s['cpu_percent']}%")
    missing = [t for t in ("git", "docker", "ollama", "tesseract", "notify-send", "playerctl", "systemctl") if not shutil.which(t)]
    lines.append(f"Ferramentas ausentes: {', '.join(missing) or 'nenhuma'}")
    if ctx.llm is not None:
        lines.append(f"Ollama: {'respondendo' if _online(ctx.config.get('llm.host') + '/api/tags') else 'FORA DO AR'}")
    url = ctx.config.get("answer.searxng_url")
    if url and ctx.config.get("answer.provider") == "searxng":
        lines.append(f"SearXNG: {'respondendo' if _online(url) else 'FORA DO AR'}")
    if shutil.which("systemctl"):
        code, out = ctx.adapter.capture(["systemctl", "--failed", "--no-legend", "--plain"])
        if code == 0:
            lines.append("Serviços com falha: " + (", ".join(x.split()[0] for x in out.splitlines()) or "nenhum"))
    return Result.success("\n".join(lines))


def _scope(ctx, name: str) -> list[str]:
    """Serviço do seu usuário, se existir; senão, do sistema."""
    code, _ = ctx.adapter.capture(["systemctl", "--user", "cat", name])
    return ["--user"] if code == 0 else []


@skill("service_status", description="Mostra se um serviço do Linux está ativo", category="sistema",
       params={"name": "nome do serviço"}, priority=93, atomic=True,
       patterns=[r"(?:status|estado)\s+do\s+servico\s+(?P<name>\S+)", r"o\s+servico\s+(?P<name>\S+)\s+esta\s+(?:ativo|rodando)\??",
                 r"service\s+status\s+(?P<name>\S+)"],
       examples=["status do serviço docker"])
def service_status(ctx, name):
    if not _UNIT.fullmatch(name):
        return Result.error(ctx.t("Nome de serviço inválido.", "Invalid service name."))
    _, out = ctx.adapter.capture(["systemctl", *_scope(ctx, name), "is-active", name])
    return Result.success(f"{name}: {printable(out.splitlines()[0]) if out else '?'}")


@skill("service_control", description="Inicia, para ou reinicia um serviço (sempre confirma)", category="sistema",
       params={"action": "start | stop | restart", "name": "nome do serviço"}, priority=93, atomic=True, llm=False,
       patterns=[r"(?P<action>inicie|iniciar|start|pare|parar|stop|reinicie|reiniciar|restart)\s+(?:o\s+|the\s+)?(?:servico|service)\s+(?P<name>\S+)"],
       examples=["reinicie o serviço docker"])
def service_control(ctx, action, name):
    verb = _ACTIONS.get(action.lower())
    if not verb or not _UNIT.fullmatch(name):
        return Result.error(ctx.t("Serviço ou ação inválidos.", "Invalid service or action."))

    def do() -> Result:
        scope = _scope(ctx, name)
        code, out = ctx.adapter.capture(["systemctl", *scope, "--no-ask-password", verb, name], timeout=30)
        if code == 0:
            return Result.success(ctx.t(f"Feito: {verb} {name}.", f"Done: {verb} {name}."))
        hint = "" if scope else ctx.t(f"\nSe for falta de permissão, rode no terminal: sudo systemctl {verb} {name}",
                                      f"\nIf it needs permission, run: sudo systemctl {verb} {name}")
        return Result.error(printable(out[:300]) + hint)

    return confirm(ctx, ctx.t(f"Executar '{verb}' no serviço {name}?", f"Run '{verb}' on {name}?"), do)


@skill("dev_status", description="Estado do repositório git e versões das ferramentas", category="sistema",
       params={"what": "git | versoes"}, priority=93, atomic=True,
       patterns=[r"(?:status|estado)\s+do\s+(?P<what>git)", r"(?P<what>git)\s+status",
                 r"(?:(?P<what>versoes)\s+das\s+ferramentas|dev\s+tools)"],
       examples=["status do git", "versões das ferramentas"])
def dev_status(ctx, what=None):
    if (what or "").lower() == "git":
        folder = ctx.config.get("shell.cwd") or "."
        # core.fsmonitor de um repositório alheio poderia executar um programa: desligado
        code, out = ctx.adapter.capture(["git", "-C", str(folder), "-c", "core.fsmonitor=false", "status", "-sb"])
        text = "\n".join(printable(x) for x in out.splitlines()[:30])
        return Result.success(text) if code == 0 else Result.error(text)
    lines = []
    for tool in ("python3", "git", "docker", "node", "ollama"):
        if shutil.which(tool):
            _, out = ctx.adapter.capture([tool, "--version"])
            lines.append(printable(out.splitlines()[0]) if out else tool)
    return Result.success("\n".join(lines) or ctx.t("Nenhuma ferramenta encontrada.", "No tools found."))

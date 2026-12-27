from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from .base import Result, confirm, printable, skill

# O James executa programas diretamente. Apenas redirecionamento simples de
# stdout é interpretado aqui; operadores de shell nunca são enviados a um shell.
_MAX_COMMAND_LENGTH = 4096
_MAX_TIMEOUT = 120
# Um comando só dispensa confirmação se for um nome simples da lista `shell.safe` E resolver para um
# executável de sistema confiável (diretório de sistema, dono root, sem escrita para grupo/outros).
_DEFAULT_TRUSTED_DIRS = ("/bin", "/usr/bin", "/sbin", "/usr/sbin")
# Nível crítico: privilégio, permissões, contas e destruição de dados. É uma heurística sobre os
# nomes presentes na linha (pega `env sudo` e `sh -c "sudo ..."`), não uma sandbox.
_PRIVILEGED = {"sudo", "su", "doas", "pkexec", "run0", "runas", "gsudo", "chmod", "chown", "passwd", "useradd",
               "usermod", "userdel", "visudo", "mkfs", "dd", "shred", "chgrp", "truncate", "wipefs", "fdisk", "parted",
               "reboot", "shutdown", "poweroff", "halt"}
# Variáveis repassadas aos programas; o resto (tokens, chaves de API) é filtrado.
_ENV_PASS = {"PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TERM", "TZ", "TMPDIR", "DISPLAY",
             "WAYLAND_DISPLAY", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS", "SSH_AUTH_SOCK", "HTTP_PROXY",
             "HTTPS_PROXY", "NO_PROXY", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "USERPROFILE",
             "APPDATA", "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMDATA", "SYSTEMDRIVE"}


def _is_privileged(argv: list[str]) -> bool:
    words = [w for token in argv for w in re.split(r"[\s;|&()<>`$'\"={}]+", token) if w]
    words += [w[2:] for w in words if w.startswith("-S")]  # env -S'sudo ls'
    if "-delete" in words and any(w.rsplit("/", 1)[-1] == "find" for w in words):
        return True
    names = {w.replace("\\", "/").rsplit("/", 1)[-1].lower().removesuffix(".exe") for w in words}
    if names & _PRIVILEGED or any(n.startswith("mkfs.") for n in names):
        return True
    return "rm" in names and any(w == "--recursive" or (w.startswith("-") and not w.startswith("--")
                                                       and "r" in w.lower()) for w in words)


def _env(ctx) -> dict[str, str]:
    extra = ctx.config.get("shell.env_pass", [])
    allowed = _ENV_PASS | {str(x).upper() for x in (extra if isinstance(extra, list) else [])}
    return {k: v for k, v in os.environ.items()
            if k.upper() in allowed or k.upper().startswith(("LC_", "XDG_"))}


def _cwd(ctx) -> Path | None:
    """Pasta de trabalho dos comandos; None se a configurada não existir."""
    configured = str(ctx.config.get("shell.cwd", "") or "")
    path = Path(configured).expanduser() if configured else Path.cwd()
    return path.resolve() if path.is_dir() else None


def _trusted_dirs(ctx) -> set[str]:
    if sys.platform == "win32":
        dirs: tuple[str, ...] = (os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32"),)
    else:
        configured = ctx.config.get("shell.trusted_dirs")
        dirs = tuple(str(d) for d in configured) if isinstance(configured, list) and configured else _DEFAULT_TRUSTED_DIRS
    return {os.path.normcase(os.path.abspath(d)) for d in dirs}


def _resolve_trusted_executable(ctx, name: str) -> str | None:
    """Caminho absoluto de `name` se (e só se) ele for um executável de sistema confiável."""
    if not name or os.sep in name or (os.altsep and os.altsep in name):
        return None  # nome com caminho (/tmp/x/ls, ./ls) nunca é "seguro"
    found = shutil.which(name)
    if not found:
        return None
    if os.path.normcase(os.path.dirname(os.path.abspath(found))) not in _trusted_dirs(ctx):
        return None  # ex.: um 'ls' em ~/.local/bin que aparece antes no PATH
    if sys.platform != "win32":
        try:
            st = os.stat(found)
        except OSError:
            return None
        if st.st_uid != 0 or st.st_mode & 0o022:
            return None
    return found


def _expand_home(token: str) -> str:
    """Expande só `~` e `~/...` (determinístico). `$VAR`, `*.txt` e `$(...)` continuam literais, pois não há shell."""
    return os.path.expanduser(token) if token == "~" or token.startswith(("~/", "~\\")) else token


def _parse_command(cmd: str) -> tuple[list[str], Path | None, bool] | None:
    if not isinstance(cmd, str) or not cmd.strip() or len(cmd) > _MAX_COMMAND_LENGTH:
        return None
    try:
        tokens = shlex.split(cmd, posix=True)
    except ValueError:
        return None
    if not tokens:
        return None

    output: Path | None = None
    append = False
    argv: list[str] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token in (">", ">>"):
            if output is not None or i + 1 >= len(tokens) or i + 2 != len(tokens):
                return None
            output = Path(tokens[i + 1]).expanduser()
            append = token == ">>"
            i += 2
            continue
        # Não aceitar sintaxe de shell, mesmo que tenha sido citada.
        if token in ("|", "||", "&", "&&", ";", "<", "2>", "2>>"):
            return None
        argv.append(_expand_home(token))
        i += 1
    return (argv, output, append) if argv else None


def _execute(ctx, cmd: str, executable: str | None = None) -> Result:
    parsed = _parse_command(cmd)
    if parsed is None:
        return Result.error(ctx.t("Comando inválido ou sintaxe não suportada.",
                                  "Invalid command or unsupported shell syntax."))
    argv, output_path, append = parsed
    if executable:  # executa exatamente o binário que foi verificado, não o que o PATH resolver depois
        argv = [executable, *argv[1:]]
    try:
        configured_timeout = int(ctx.config.get("shell.timeout", 30))
    except (TypeError, ValueError):
        configured_timeout = 30
    timeout = max(1, min(configured_timeout, _MAX_TIMEOUT))
    cwd = _cwd(ctx)
    if cwd is None:
        return Result.error(ctx.t("A pasta shell.cwd não existe.", "The shell.cwd folder does not exist."))
    env = _env(ctx)
    if output_path is not None:
        output_path = cwd / output_path  # caminho absoluto continua absoluto

    try:
        if output_path is None:
            proc = subprocess.run(argv, shell=False, capture_output=True, text=True,
                                  timeout=timeout, check=False, cwd=cwd, env=env)
            out = (proc.stdout + proc.stderr).strip()[-2000:]
        else:
            # Redirecionamento controlado: o caminho é aberto pelo próprio Python.
            mode = "a" if append else "w"
            with output_path.open(mode, encoding="utf-8") as stream:
                proc = subprocess.run(argv, shell=False, stdout=stream, stderr=subprocess.PIPE,
                                      text=True, timeout=timeout, check=False, cwd=cwd, env=env)
            out = (proc.stderr or "").strip()[-2000:]
    except subprocess.TimeoutExpired:
        return Result.error(ctx.t(f"Tempo esgotado ({timeout}s).", f"Timed out ({timeout}s)."))
    except (OSError, subprocess.SubprocessError) as exc:
        return Result.error(ctx.t(f"Não consegui executar o comando: {exc}",
                                  f"Could not execute command: {exc}"))

    # Não registrar argumentos completos: eles podem conter dados sensíveis.
    ctx.log.info("shell.run", extra={"data": {"executable": Path(argv[0]).name,
                                                 "returncode": proc.returncode}})
    if proc.returncode != 0:
        return Result.error(ctx.t(f"Falhou (código {proc.returncode}).", f"Failed (code {proc.returncode}).")
                            + (f"\n{out}" if out else ""))
    return Result.success(out or ctx.t("Feito.", "Done."))


@skill(
    "run_shell",
    description="Executa um programa (pede confirmação, exceto comandos seguros da config)",
    category="sistema",
    params={"cmd": "comando"},
    priority=95,
    atomic=True,
    patterns=[r"(?:execute|rode|rodar|run)\s+(?:o\s+|the\s+)?(?:comando|command)\s+(?P<cmd>.+)"],
    examples=["execute o comando ls -la"],
)
def run_shell(ctx, cmd):
    parsed = _parse_command(cmd)
    if parsed is None:
        return Result.error(ctx.t("Comando inválido ou sintaxe não suportada.",
                                  "Invalid command or unsupported shell syntax."))
    argv, output_path, _ = parsed
    from_llm = ctx.state.get("intent_source") == "llm"
    privileged = _is_privileged(argv)
    if privileged and from_llm:
        return Result.error(ctx.t("O modelo não pode executar comandos privilegiados ou destrutivos.",
                                  "The model may not run privileged or destructive commands."))
    safe = ctx.config.get("shell.safe", [])
    if not (from_llm or privileged) and output_path is None and isinstance(safe, list) and argv[0] in safe:
        executable = _resolve_trusted_executable(ctx, argv[0])
        if executable:
            return _execute(ctx, cmd, executable)
    return confirm(ctx, ctx.t(f"Executar `{printable(cmd)}`?", f"Run `{printable(cmd)}`?"), lambda: _execute(ctx, cmd), strong=privileged)


@skill(
    "simulate_shell",
    description="Mostra o que um comando faria, sem executar",
    category="sistema",
    params={"cmd": "comando"},
    priority=95,
    atomic=True,
    llm=False,
    patterns=[r"(?:simule|simular|simula|simulate|dry[- ]?run)\s+(?:o\s+|the\s+)?(?:comando|command)\s+(?P<cmd>.+)"],
    examples=["simule o comando ls -la"],
)
def simulate_shell(ctx, cmd):
    parsed = _parse_command(cmd)
    if parsed is None:
        return Result.error(ctx.t("Comando inválido ou sintaxe não suportada.",
                                  "Invalid command or unsupported shell syntax."))
    argv, output_path, append = parsed
    privileged = _is_privileged(argv)
    safe = ctx.config.get("shell.safe", [])
    free = (not privileged and output_path is None and isinstance(safe, list) and argv[0] in safe
            and _resolve_trusted_executable(ctx, argv[0]) is not None)
    need = ctx.t("reforçada" if privileged else "nenhuma" if free else "sim/não",
                 "reinforced" if privileged else "none" if free else "yes/no")
    lines = [ctx.t("Simulação (nada foi executado):", "Dry run (nothing was executed):"),
             f"  argv: {argv}",
             f"  {ctx.t('programa', 'program')}: {shutil.which(argv[0]) or ctx.t('não encontrado', 'not found')}",
             f"  {ctx.t('pasta', 'folder')}: {_cwd(ctx) or ctx.t('inexistente', 'missing')}",
             f"  {ctx.t('confirmação', 'confirmation')}: {need}"]
    if output_path is not None:
        lines.append(f"  {ctx.t('saída', 'output')}: {output_path} ({'>>' if append else '>'})")
    return Result.success("\n".join(lines))

from __future__ import annotations

import difflib
import os
import shutil
from collections import deque
from pathlib import Path

from ..nlu.patterns import ART, INTO, NAMED, PREP_WITH, V_CREATE, V_MOVE, V_OPEN
from ..nlu.text import fold
from .apps import launch_with
from .base import Result, confirm, printable, skill

SKIP_DIRS = {"node_modules", "__pycache__", "venv", "site-packages"}


def workspace(ctx) -> Path:
    cfg = ctx.config.get("paths.workspace")
    p = Path(cfg).expanduser() if cfg else ctx.adapter.user_dir("DOCUMENTS")
    p.mkdir(parents=True, exist_ok=True)
    return p


def unique_path(p: Path, is_dir: bool = False) -> Path:
    if not p.exists():
        return p
    stem, suffix = (p.name, "") if is_dir else (p.stem, p.suffix)
    n = 2
    while (candidate := p.with_name(f"{stem} ({n}){suffix}")).exists():
        n += 1
    return candidate


def _walk(root: Path, depth: int, limit: int = 15000):
    queue, seen = deque([(root, 0)]), 0
    while queue:
        directory, level = queue.popleft()
        try:
            entries = list(os.scandir(directory))
        except OSError:
            continue
        for e in entries:
            if e.name.startswith("."):
                continue
            seen += 1
            if seen > limit:
                return
            is_dir = e.is_dir(follow_symlinks=False)
            yield Path(e.path), is_dir
            if is_dir and level + 1 < depth and e.name not in SKIP_DIRS:
                queue.append((Path(e.path), level + 1))


def _roots(ctx) -> list[tuple[Path, int]]:
    home = Path.home().resolve()
    roots: list[tuple[Path, int]] = [(workspace(ctx), 3), (Path.cwd(), 3)]
    for kind in ("DESKTOP", "DOWNLOAD", "DOCUMENTS"):
        roots.append((ctx.adapter.user_dir(kind), 3))
    out, seen = [], set()
    for path, depth in roots:
        rp = path.resolve()
        if rp in seen or (rp == home):
            continue
        seen.add(rp)
        out.append((rp, depth))
    out.append((home, 1))
    return out


def find_item(ctx, name: str, kind: str | None = None) -> list[Path]:
    """Procura arquivo/pasta pelo nome (sem acento/caixa) em locais comuns. kind: 'dir' | 'file' | None."""
    raw = name.strip()
    p = Path(raw).expanduser()
    if (p.is_absolute() or raw.startswith(("./", "../", "~"))) and p.exists():
        return [p.resolve()]
    target = fold(raw)
    exact: list[Path] = []
    pool: list[Path] = []
    seen: set[Path] = set()
    for root, depth in _roots(ctx):
        for path, is_dir in _walk(root, depth):
            if (kind == "dir" and not is_dir) or (kind == "file" and is_dir) or path in seen:
                continue
            seen.add(path)
            if fold(path.name) == target or (not is_dir and fold(path.stem) == target):
                exact.append(path)
            else:
                pool.append(path)
        if exact:
            return exact
    by_name = {fold(p.name): p for p in pool}
    return [by_name[m] for m in difflib.get_close_matches(target, list(by_name), n=3, cutoff=0.85)]


def _is_exact(asked: str, found: Path) -> bool:
    """O nome achado é o que foi pedido (sem acento/caixa; arquivo pode vir sem extensão)?"""
    wanted = fold(Path(asked.strip()).expanduser().name)
    return wanted == fold(found.name) or (found.is_file() and wanted == fold(found.stem))


@skill(
    "create_folder",
    description="Cria uma pasta",
    category="arquivos",
    params={"name": "nome da pasta (opcional)"},
    priority=50,
    patterns=[rf"{V_CREATE}\s+{ART}(?:pasta|diretorio|folder|directory)(?:\s+(?:{NAMED}\s+)?(?P<name>.+))?"],
    examples=["crie uma pasta chamada Projetos", "create a folder named Backup"],
)
def create_folder(ctx, name=None):
    base = (name or ctx.t("nova pasta", "new folder")).replace("/", "-").strip()
    path = unique_path(workspace(ctx) / base, is_dir=True)
    path.mkdir(parents=True)
    ctx.state["last_created"] = str(path)
    return Result.success(ctx.t(f"Pasta criada: {path}", f"Folder created: {path}"), path=str(path))


@skill(
    "create_file",
    description="Cria um arquivo de texto",
    category="arquivos",
    params={"name": "nome do arquivo (opcional)"},
    priority=50,
    patterns=[rf"{V_CREATE}\s+{ART}(?:arquivo|file|documento|document)(?:\s+(?:de\s+)?(?:texto|text))?(?:\s+(?:{NAMED}\s+)?(?P<name>.+))?"],
    examples=["crie um arquivo de texto", "create a text file named ideas"],
)
def create_file(ctx, name=None):
    base = (name or ctx.t("novo arquivo", "new file")).replace("/", "-").strip()
    if not Path(base).suffix:
        base += ".txt"
    path = unique_path(workspace(ctx) / base)
    path.touch()
    ctx.state["last_created"] = str(path)
    return Result.success(ctx.t(f"Arquivo criado: {path}", f"File created: {path}"), path=str(path))


@skill(
    "move_item",
    description="Move um arquivo ou pasta para dentro de outra pasta",
    category="arquivos",
    params={"item": "arquivo ou pasta a mover", "dest": "pasta de destino (padrão: a pasta recém-criada)"},
    priority=55,
    patterns=[
        rf"{V_MOVE}\s+{ART}(?:(?:pasta|folder|arquivo|file)\s+)?(?P<item>.+?)\s+(?:dentro|inside|in\s+it|there|nela)",
        rf"{V_MOVE}\s+{ART}(?:(?:pasta|folder|arquivo|file)\s+)?(?P<item>.+?)\s+{INTO}\s+{ART}(?:(?:pasta|folder)\s+)?(?P<dest>.+)",
    ],
    examples=["crie uma pasta e coloque a pasta Esquia 2.0 dentro", "mova notas.txt para a pasta Projetos"],
)
def move_item(ctx, item, dest=None):
    srcs = find_item(ctx, item)
    if not srcs:
        return Result.error(ctx.t(f"Não encontrei '{item}'.", f"I couldn't find '{item}'."))
    src = srcs[0]
    dest_matches: list[Path] = []
    if dest is None:
        last = ctx.state.get("last_created")
        if not last or not Path(last).is_dir():
            return Result.error(ctx.t("Dentro de qual pasta? Não há pasta recém-criada.",
                                      "Into which folder? There is no recently created folder."))
        dest_dir = Path(last)
    else:
        dest_matches = find_item(ctx, dest, kind="dir")
        if not dest_matches:
            return Result.error(ctx.t(f"Não encontrei a pasta '{dest}'.", f"I couldn't find the folder '{dest}'."))
        dest_dir = dest_matches[0]

    def move() -> Result:
        # valida aqui porque o disco pode mudar enquanto a confirmação está pendente
        if not src.exists() or not dest_dir.is_dir():
            return Result.error(ctx.t("A origem ou o destino não existe mais.",
                                      "The source or destination no longer exists."))
        s, d = src.resolve(), dest_dir.resolve()
        if s == d or s in d.parents:
            return Result.error(ctx.t("Não posso mover uma pasta para dentro dela mesma.",
                                      "Can't move a folder into itself."))
        target = d / src.name
        if target.exists():
            return Result.error(ctx.t(f"Já existe '{src.name}' em {dest_dir.name}.",
                                      f"'{src.name}' already exists in {dest_dir.name}."))
        shutil.move(str(src), str(target))
        return Result.success(ctx.t(f"Movi '{src.name}' para '{dest_dir.name}'.",
                                    f"Moved '{src.name}' into '{dest_dir.name}'."), path=str(target))

    doubtful = len(srcs) > 1 or not _is_exact(item, src)
    if dest is not None:
        doubtful = doubtful or len(dest_matches) > 1 or not _is_exact(dest, dest_dir)
    if doubtful:  # nome aproximado ou ambíguo: mostra os caminhos antes de mexer
        origin, goal = printable(str(src)), printable(str(dest_dir))
        return confirm(ctx, ctx.t(f"Mover '{origin}' para '{goal}'?", f"Move '{origin}' into '{goal}'?"), move)
    return move()


@skill(
    "open_path",
    description="Abre uma pasta ou arquivo (opcionalmente em um app específico)",
    category="arquivos",
    params={"name": "nome da pasta ou arquivo", "app": "aplicativo (opcional)"},
    priority=50,
    patterns=[rf"{V_OPEN}\s+{ART}(?:pasta|diretorio|folder|directory|arquivo|file)\s+(?:{NAMED}\s+)?(?P<name>.+?)(?:\s+{PREP_WITH}\s+{ART}(?P<app>.+))?"],
    examples=["abra a pasta Downloads", "abra o arquivo notas.txt no libreoffice"],
)
def open_path(ctx, name, app=None):
    paths = find_item(ctx, name)
    if not paths:
        return Result.error(ctx.t(f"Não encontrei '{name}'.", f"I couldn't find '{name}'."))
    path = paths[0]
    if app:
        return launch_with(ctx, app, path)
    ctx.adapter.open_target(str(path))
    return Result.success(ctx.t(f"Abrindo {path}", f"Opening {path}"), path=str(path))


@skill(
    "save_answer",
    description="Grava a última resposta ou pesquisa no arquivo recém-criado",
    category="arquivos",
    priority=96,
    llm=False,
    patterns=[r"(?:coloque|colocar|salve|salvar|escreva|escrever|anote|anotar|guarde|guardar)\s+"
              r"(?:(?:isso|o\s+resultado|a\s+resposta|o\s+texto)\s+)?(?:nesse|neste|no|dentro\s+(?:desse|deste|do))\s+"
              r"(?:mesmo\s+)?arquivo"],
    examples=["salve isso no arquivo"],
)
def save_answer(ctx):
    text = ctx.state.get("last_answer")
    if not text:
        return Result.error(ctx.t("Ainda não tenho um resultado para salvar.", "I have no result to save yet."))
    last = ctx.state.get("last_created")
    if not last or not Path(last).is_file():
        return Result.error(ctx.t("Em qual arquivo? Crie um primeiro.", "Which file? Create one first."))
    with Path(last).open("a", encoding="utf-8") as out:
        out.write(text + "\n")
    return Result.success(ctx.t(f"Salvei o resultado em {last}", f"Saved the result to {last}"), path=last)

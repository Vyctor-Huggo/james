from james.system.base import AppEntry, score_app
from james.system.linux import LinuxAdapter, build_argv, parse_desktop

DESKTOP = """[Desktop Entry]
Type=Application
Name=LibreOffice Writer
Name[pt_BR]=Editor de Texto LO
GenericName=Word Processor
Exec=libreoffice --writer %U
MimeType=text/plain;application/msword;
Keywords=document;text;
Terminal=false

[Desktop Action NewDoc]
Name=New
Exec=libreoffice --new
"""


def test_parse_desktop(tmp_path):
    f = tmp_path / "writer.desktop"
    f.write_text(DESKTOP)
    app = parse_desktop(f, "writer.desktop")
    assert app.name == "LibreOffice Writer"
    assert "Editor de Texto LO" in app.aliases and "text/plain" in app.mimetypes
    assert app.exec == "libreoffice --writer %U"  # não pega o Exec da seção Action


def test_parse_desktop_skips_hidden(tmp_path):
    f = tmp_path / "x.desktop"
    f.write_text("[Desktop Entry]\nType=Application\nName=X\nExec=x\nNoDisplay=true\n")
    assert parse_desktop(f, "x.desktop") is None


def test_build_argv():
    assert build_argv("firefox %u") == ["firefox"]
    assert build_argv("firefox %u", ["/a b.txt"]) == ["firefox", "/a b.txt"]
    assert build_argv("app --open", ["/f"]) == ["app", "--open", "/f"]
    assert build_argv('sh -c "echo 100%%"') == ["sh", "-c", "echo 100%"]


def test_score_app_handles_stt_spacing():
    app = AppEntry("writer.desktop", "LibreOffice Writer", "x")
    assert score_app("libre office", app) >= 85
    assert score_app("libreoffice", app) >= 85
    assert score_app("firefox", app) == 0


def test_linux_stats_runs():
    s = LinuxAdapter().stats()
    assert s["cpu_count"] >= 1 and s["mem_total"] > 0

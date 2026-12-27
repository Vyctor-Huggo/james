"""Provedor SearXNG: parsing, diagnósticos, integração com a pesquisa e gerador de arquivos."""
import json
import urllib.error

import pytest

from james import searxng_setup as S
from james.web.sources import SearchUnavailable, gather, is_local_url, searxng

PAGE = ("<html><nav>Menu</nav><p>Alberto Santos-Dumont nasceu em Minas Gerais em 1873 e ficou famoso "
        "por voar com o 14-Bis em Paris no ano de 1906.</p></html>")
RESULTS = {"results": [
    {"title": "  Santos   Dumont  ", "url": "https://www.exemplo.com.br/sd", "content": "Biografia\n do inventor."},
    {"title": "Duplicado do mesmo site", "url": "https://exemplo.com.br/outra", "content": "x"},
    {"title": "Sem esquema", "url": "javascript:alert(1)", "content": "x"},
    {"title": 42, "url": "https://outro.org/p", "content": None},
    "lixo", {"url": 5},
    {"title": "Terceiro", "url": "http://terceiro.net/a", "content": "ok"},
]}


def http_json(payload, seen=None):
    def http(url, **kw):
        if seen is not None:
            seen.append(url)
        return json.dumps(payload), url
    return http


def http_error(code):
    def http(url, **kw):
        raise urllib.error.HTTPError(url, code, "x", {}, None)
    return http


def run(j, text):
    return j.handle(text)


# ---------------------------------------------------------------- searxng()
def test_parses_results_dedupes_hosts_and_ignores_bad_entries():
    seen = []
    out = searxng("santos dumont", "http://127.0.0.1:8080/", n=4, lang="pt", http=http_json(RESULTS, seen))
    assert [s.name for s in out] == ["exemplo.com.br", "outro.org", "terceiro.net"]
    assert out[0].title == "Santos Dumont" and out[0].snippet == "Biografia do inventor." and out[1].title == "" and out[1].snippet == ""
    assert seen == ["http://127.0.0.1:8080/search?q=santos+dumont&format=json&language=pt-BR"]  # sem "//search"
    searxng("x", "http://h:1", lang="en", http=http_json(RESULTS, seen))
    assert seen[-1].endswith("&language=en")


def test_respects_limit_n():
    assert len(searxng("x", "http://h:1", n=2, http=http_json(RESULTS))) == 2


@pytest.mark.parametrize("code,needle", [(403, "settings.yml"), (429, "429"), (500, "HTTP 500")])
def test_http_errors_become_actionable_messages(code, needle):
    with pytest.raises(SearchUnavailable, match=needle):
        searxng("x", "http://h:1", http=http_error(code))


def test_403_message_points_to_the_fix():
    with pytest.raises(SearchUnavailable) as e:
        searxng("x", "http://h:1", http=http_error(403))
    assert "json" in str(e.value) and "james-setup searxng init" in str(e.value)


@pytest.mark.parametrize("body", ["<html>não é json</html>", json.dumps(["lista"]), json.dumps({"results": "x"}), json.dumps({})])
def test_non_json_or_unexpected_shapes_are_rejected(body):
    with pytest.raises(SearchUnavailable):
        searxng("x", "http://h:1", http=lambda url, **k: (body, url))


@pytest.mark.parametrize("url", ["", "127.0.0.1:8080", "ftp://x", None])
def test_invalid_url_is_rejected_before_any_request(url):
    called = []
    with pytest.raises(SearchUnavailable, match="URL"):
        searxng("x", url, http=lambda u, **k: called.append(u))
    assert called == []


def test_empty_results_distinguish_nothing_found_from_dead_engines():
    assert searxng("x", "http://h:1", http=http_json({"results": []})) == []
    dead = {"results": [], "unresponsive_engines": [["google", "CAPTCHA"], ["bing", "timeout"]]}
    with pytest.raises(SearchUnavailable, match="google, bing"):
        searxng("x", "http://h:1", http=http_json(dead))


def test_is_local_url():
    assert is_local_url("http://127.0.0.1:8080") and is_local_url("http://localhost:8080") and is_local_url("http://[::1]:8080")
    assert not is_local_url("http://192.168.0.5:8080") and not is_local_url("https://searx.exemplo.org")


# ---------------------------------------------------------------- gather()
def test_gather_uses_searxng_and_never_touches_duckduckgo():
    urls = []

    def http(url, **kw):
        urls.append(url)
        if "wikipedia.org/w/api.php" in url:
            return json.dumps({"query": {"search": []}}), url
        assert "duckduckgo" not in url, "provider=searxng não pode consultar o DuckDuckGo"
        return json.dumps(RESULTS), url

    sources, issues = gather("santos dumont", "pt", 4, http, provider="searxng", searxng_url="http://127.0.0.1:8080")
    assert [s.name for s in sources][0] == "exemplo.com.br" and issues == []
    assert not any("duckduckgo" in u for u in urls)


def test_gather_reports_provider_problems_with_their_own_kind():
    def wiki_ok_searx_down(url, **kw):
        if "wikipedia.org" in url:
            return json.dumps({"query": {"search": []}}), url
        raise ConnectionRefusedError(111, "Connection refused")

    _, issues = gather("x", "pt", 4, wiki_ok_searx_down, provider="searxng", searxng_url="http://127.0.0.1:8080")
    assert issues[0][0] == "provider" and "docker compose up" in issues[0][1]  # serviço local fora do ar, não "sem internet"
    _, issues = gather("x", "pt", 4, wiki_ok_searx_down, provider="searxng", searxng_url="")
    assert issues[0][0] == "provider" and "URL" in issues[0][1]


# ---------------------------------------------------------------- integração com o James
@pytest.fixture
def jx(james):
    james.ctx.config.set("answer.provider", "searxng")
    james.ctx.config.set("answer.searxng_url", "http://127.0.0.1:8080")
    return james


def wiki_nothing(url):
    return url and "wikipedia.org" in url


def route(searx_body=None, searx_exc=None):
    def http(url, **kw):
        if "wikipedia.org" in url:
            return json.dumps({"query": {"search": []}}), url
        if "duckduckgo" in url:
            raise AssertionError("DuckDuckGo consultado com provider=searxng")
        if "127.0.0.1:8080/search" in url:
            if searx_exc:
                raise searx_exc
            return searx_body, url
        if "exemplo.com.br" in url:
            return PAGE, url
        raise OSError(f"sem rota: {url}")
    return http


def test_explicit_search_lists_searxng_sources_and_reads_the_chosen_one(jx):
    jx.ctx.state["_http"] = route(json.dumps(RESULTS))
    res = run(jx, "pesquise santos dumont")[0]
    assert jx.awaiting_reply and "exemplo.com.br" in res.message and "terceiro.net" in res.message
    got = run(jx, "1")[0]
    assert got.ok and "14-Bis" in got.message and "Fonte: exemplo.com.br" in got.message


def test_searxng_down_is_explained_without_blaming_the_internet(jx, adapter):
    jx.ctx.state["_http"] = route(searx_exc=ConnectionRefusedError(111, "Connection refused"))
    res = run(jx, "pesquise python 3.14")[0]
    assert "SearXNG" in res.message and "docker compose" in res.message and "internet" not in res.message.lower()
    assert jx.awaiting_reply and adapter.opened == []  # oferece o navegador, mas só abre com "sim"


def test_searxng_json_disabled_tells_how_to_fix(jx):
    jx.ctx.state["_http"] = route(searx_exc=urllib.error.HTTPError("u", 403, "Forbidden", {}, None))
    assert "settings.yml" in run(jx, "pesquise python 3.14")[0].message


def test_default_provider_is_still_duckduckgo(james):
    assert james.ctx.config.get("answer.provider") == "duckduckgo" and james.ctx.config.get("answer.searxng_url") == ""


# ---------------------------------------------------------------- gerador de arquivos
def test_settings_and_compose_have_the_required_safe_values():
    settings, compose = S.render_settings("ab" * 32), S.render_compose(8099)
    assert "- json" in settings and "limiter: false" in settings and f'secret_key: "{"ab" * 32}"' in settings
    assert '"127.0.0.1:8099:8080"' in compose and "0.0.0.0:" not in compose and "./config:/etc/searxng" in compose
    yaml = pytest.importorskip("yaml")
    cfg = yaml.safe_load(settings)
    assert cfg["search"]["formats"] == ["html", "json"] and cfg["server"]["limiter"] is False and cfg["use_default_settings"] is True
    svc = yaml.safe_load(compose)["services"]["searxng"]
    assert svc["ports"] == ["127.0.0.1:8099:8080"]


def test_init_creates_keeps_and_regenerates(tmp_path):
    first = S.init_dir(tmp_path / "sx", 8099)
    settings = tmp_path / "sx" / "config" / "settings.yml"
    secret1 = settings.read_text()
    assert len(first["created"]) == 2 and first["url"] == "http://127.0.0.1:8099"
    assert (settings.stat().st_mode & 0o044) == 0o044  # legível pelo usuário do contêiner (não 600)
    again = S.init_dir(tmp_path / "sx", 8099)
    assert again["created"] == [] and len(again["kept"]) == 2 and settings.read_text() == secret1
    settings.write_text(secret1 + "# edição do usuário\n")
    S.init_dir(tmp_path / "sx", 8099)
    assert "edição do usuário" in settings.read_text()
    S.init_dir(tmp_path / "sx", 8099, force=True)
    assert "edição do usuário" not in settings.read_text() and settings.read_text() != secret1


@pytest.mark.parametrize("port", [0, 80, 1023, 70000])
def test_init_rejects_bad_ports(tmp_path, port):
    with pytest.raises(ValueError):
        S.init_dir(tmp_path, port)
    assert not (tmp_path / "config").exists()  # nada é criado quando a porta é inválida


def test_secret_keys_are_random_and_long(tmp_path):
    a = S.init_dir(tmp_path / "a")["dir"] / "config" / "settings.yml"
    b = S.init_dir(tmp_path / "b")["dir"] / "config" / "settings.yml"
    key = lambda p: next(l for l in p.read_text().splitlines() if "secret_key" in l).split('"')[1]
    assert len(key(a)) == 64 and key(a) != key(b)


# ---------------------------------------------------------------- check()
def test_check_success_and_each_failure():
    ok, lines = S.check("http://127.0.0.1:8080", http=http_json(RESULTS))
    assert ok and "✓" in lines[0] and "exemplo.com.br" in lines[0]
    ok, lines = S.check("http://127.0.0.1:8080", http=http_error(403))
    assert not ok and "settings.yml" in lines[0]
    ok, lines = S.check("http://127.0.0.1:8080", http=lambda u, **k: (_ for _ in ()).throw(ConnectionRefusedError("recusada")))
    assert not ok and "docker compose up" in " ".join(lines)
    ok, lines = S.check("http://127.0.0.1:8080", http=http_json({"results": []}))
    assert not ok and "sem resultados" in lines[0]
    ok, lines = S.check("http://127.0.0.1:8080", http=http_json({"results": [], "unresponsive_engines": [["google", "captcha"]]}))
    assert not ok and "google" in lines[0]


def test_check_warns_when_instance_is_not_local():
    ok, lines = S.check("https://searx.exemplo.org", http=http_json(RESULTS))
    assert ok and "⚠" in lines[0] and "vê tudo o que você pesquisa" in lines[0]
    assert not any("⚠" in l for l in S.check("http://127.0.0.1:8080", http=http_json(RESULTS))[1])


# ---------------------------------------------------------------- CLI
def test_setup_cli_init_and_bad_port(tmp_path, capsys):
    from james.setup_cli import main

    assert main(["--config", str(tmp_path / "c.toml"), "searxng", "init", "--dir", str(tmp_path / "sx"), "--port", "8099"]) == 0
    out = capsys.readouterr().out
    assert (tmp_path / "sx" / "docker-compose.yml").exists() and 'provider = "searxng"' in out and "8099" in out
    assert main(["--config", str(tmp_path / "c.toml"), "searxng", "init", "--dir", str(tmp_path / "y"), "--port", "80"]) == 2

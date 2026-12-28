import pytest
from pathlib import Path


def run(james, text):
    return james.handle(text)


def test_planner_cannot_trigger_web_search_without_explicit_request(james):
    from james.nlu.intent import Intent

    class SearchHappyPlanner:
        def plan(self, text, ctx):
            return [Intent("search_web", {"query": "qualquer coisa"}, source="llm")]

    james.planner = SearchHappyPlanner()
    result = run(james, "não tenho certeza sobre essa informação")
    assert not result[0].ok
    assert james.ctx.state.get("last_sources") is None


def test_open_site_uses_browser(james, adapter):
    res = run(james, "abra o youtube")
    assert res[0].ok and adapter.opened == ["https://www.youtube.com"]


def test_installed_app_beats_site(james, adapter):
    run(james, "abra o spotify")
    assert adapter.launched == [("Spotify", [])] and adapter.opened == []


def test_localized_app_name(james, adapter):
    run(james, "abra a calculadora")
    assert adapter.launched[0][0] == "Calculator"


def test_unknown_app(james):
    assert not run(james, "abra o programa inexistente")[0].ok


def test_create_folder_then_move_existing(james, home):
    (home / "ws").mkdir()
    (home / "ws" / "Esquia 2.0").mkdir()
    res = run(james, "crie uma pasta e coloque a pasta Esquia 2.0 dentro")
    assert all(r.ok for r in res), [r.message for r in res]
    assert (home / "ws" / "nova pasta" / "Esquia 2.0").is_dir()
    assert not (home / "ws" / "Esquia 2.0").exists()


def test_failed_step_stops_plan(james, home):
    res = run(james, "crie uma pasta e coloque a pasta Fantasma dentro")
    assert res[0].ok and not res[1].ok


def test_create_file_open_in_libreoffice(james, adapter, home):
    res = run(james, "crie um arquivo de texto e abra no libreoffice")
    assert all(r.ok for r in res), [r.message for r in res]
    created = home / "ws" / "novo arquivo.txt"
    assert created.exists()
    assert adapter.launched == [("LibreOffice Writer", [str(created)])]  # Writer, pois declara text/plain


def test_unique_names(james, home):
    run(james, "crie uma pasta chamada Teste")
    run(james, "crie uma pasta chamada Teste")
    assert (home / "ws" / "Teste").is_dir() and (home / "ws" / "Teste (2)").is_dir()


def test_move_into_named_folder(james, home):
    run(james, "crie uma pasta chamada Alvo")
    run(james, "crie um arquivo chamado notas.txt")
    res = run(james, "mova notas.txt para a pasta Alvo")
    assert res[0].ok, res[0].message
    assert (home / "ws" / "Alvo" / "notas.txt").exists()


def test_clipboard_selection(james, adapter):
    adapter.selection = "texto selecionado na tela"
    assert run(james, "copie esse texto")[0].ok
    assert adapter.clipboard == "texto selecionado na tela"
    adapter.selection = ""
    assert not run(james, "copy the selected text")[0].ok


def test_teach_interactive_and_replay(james, adapter):
    r = run(james, "ensine modo foco")
    assert r[0].followup is not None or james._followup
    run(james, "abra o spotify")
    done = run(james, "fim")
    assert done[0].ok, done[0].message
    adapter.launched.clear()
    res = run(james, "modo foco")
    assert res[0].ok and adapter.launched == [("Spotify", [])]


def test_teach_inline_with_multiple_steps(james, adapter):
    res = run(james, "quando eu disser modo foco, faça: abra o spotify; abra o firefox")
    assert res[0].ok, res[0].message
    run(james, "modo foco")
    assert [n for n, _ in adapter.launched] == ["Spotify", "Firefox Web Browser"]


def test_teach_rejects_builtin_and_unknown(james):
    assert not run(james, "quando eu disser abra o firefox, faça: abra o spotify")[0].ok
    assert not run(james, "quando eu disser x1, faça: dance macarena")[0].ok


def test_shell_requires_confirmation(james, home):
    res = run(james, "execute o comando echo oi > saida.txt")
    assert res[0].followup is not None or james._followup
    assert not (home / "saida.txt").exists()
    done = run(james, "sim")
    assert done[0].ok and (home / "saida.txt").read_text().strip() == "oi"


def test_shell_decline_and_safe(james):
    run(james, "execute o comando rm -rf nada")
    assert not run(james, "não")[0].ok
    safe = run(james, "execute o comando pwd")
    assert safe[0].ok and safe[0].followup is None


def test_confirmation_drops_queue_when_declined(james, home):
    run(james, "execute o comando touch a.txt")  # pede confirmação
    assert not run(james, "nao")[0].ok


def test_memory_remember_recall_forget(james):
    run(james, "lembre que meu aniversário é 3 de maio")
    assert "aniversário" in run(james, "o que você lembra sobre aniversario")[0].message
    assert run(james, "esqueça aniversario")[0].ok
    assert "nada" in run(james, "o que você lembra sobre aniversario")[0].message.lower()


def test_sysinfo_and_language(james):
    assert "Memória" in run(james, "quanto de memória livre")[0].message
    assert "Memory" in run(james, "what is the memory usage")[0].message


def test_media_and_music(james, adapter):
    run(james, "pausa")
    run(james, "next song")
    assert adapter.media_calls == ["pause", "next"]
    run(james, "quero ouvir Linkin Park")
    assert adapter.opened[-1] == "spotify:search:Linkin%20Park"


def test_wake_word_only(james):
    assert run(james, "Hey James")[0].message in ("Pois não?", "Yes?")


def test_open_then_search_uses_last_site(james, adapter):
    run(james, "abra o youtube e pesquise gatos")
    assert adapter.opened[-1] == "https://www.youtube.com/results?search_query=gatos"


def test_llm_planner_fallback(james):
    from james.llm.base import Planner
    from james.skills.base import REGISTRY

    class Fake:
        def complete(self, system, user):
            assert "open_app" in system
            return '```json\n{"steps":[{"skill":"open_app","params":{"target":"firefox"}}]}\n```'

    james.planner = Planner(Fake(), REGISTRY)
    res = run(james, "quero navegar na internet com aquele navegador laranja")
    assert res[0].ok


def test_llm_rejects_unknown_skill(james):
    from james.llm.base import parse_plan
    from james.skills.base import REGISTRY

    assert parse_plan('{"steps":[{"skill":"format_disk","params":{}}]}', REGISTRY) is None
    assert parse_plan('{"steps":[{"skill":"teach_inline","params":{}}]}', REGISTRY) is None
    assert parse_plan("lixo", REGISTRY) is None


def test_music_on_youtube_goes_to_youtube_not_spotify(james, adapter):
    # bug reportado: 'toque "living on a prayer" no youtube' abria o Spotify
    res = run(james, "toque living on a prayer no youtube")
    assert res[0].ok
    assert adapter.opened == ["https://www.youtube.com/results?search_query=living+on+a+prayer"]


def test_music_title_with_connector_is_kept(james, adapter):
    run(james, "toque Livin on a Prayer")
    assert adapter.opened == ["spotify:search:Livin%20on%20a%20Prayer"]
    run(james, "toque rock no spotify")
    assert adapter.opened[-1] == "spotify:search:rock"


def test_search_with_connector_in_query(james, adapter):
    james.ctx.config.set("answer.mode", "browser")  # modo antigo: abre o navegador
    run(james, "pesquise lugares no brasil")
    assert adapter.opened[-1] == "https://www.google.com/search?q=lugares+no+brasil"
    run(james, "pesquise lugares no brasil no youtube")
    assert adapter.opened[-1] == "https://www.youtube.com/results?search_query=lugares+no+brasil"


def test_shell_rejects_shell_operators(james, home):
    res = run(james, "execute o comando echo oi | touch pwned")
    assert not res[0].ok
    assert not (home / "pwned").exists()


def test_shell_redirection_always_requires_confirmation(james, home):
    res = run(james, "execute o comando ls > listado.txt")
    assert res[0].followup is not None or james._followup
    assert not (home / "listado.txt").exists()
    done = run(james, "sim")
    assert done[0].ok and (home / "listado.txt").exists()


def test_llm_plan_rejects_invalid_structure_and_unknown_params(james):
    from james.llm.base import parse_plan
    from james.skills.base import REGISTRY

    assert parse_plan('{"steps":"not-a-list"}', REGISTRY) is None
    assert parse_plan('{"steps":[{"skill":"open_app","params":[]}]}', REGISTRY) is None
    assert parse_plan('{"steps":[{"skill":"open_app","params":{"unknown":"x"}}]}', REGISTRY) is None
    assert parse_plan('{"steps":[{"skill":"open_app","params":{"app":["x"]}}]}', REGISTRY) is None
    assert parse_plan('{"steps":[' + ','.join('{"skill":"open_app","params":{}}' for _ in range(9)) + ']}', REGISTRY) is None


def test_small_talk_gets_a_local_model_reply_without_running_skills(james, adapter):
    from james.llm.base import LLMReply

    class Chat:
        def ask(self, system, user, image=None, ground=False):
            return LLMReply("Tudo ótimo!")

    james.ctx.llm = Chat()
    res = run(james, "tudo bem?")
    assert res[0].ok and "Tudo ótimo!" in res[0].message and not adapter.launched
    james.ctx.config.set("llm.chat", False)
    assert not run(james, "tudo bem?")[0].ok


@pytest.mark.parametrize("text,skill,params", [
    ("oi", "open_app", {"target": "Google"}),
    ("tudo bem?", "system_info", {"what": "time"}),
    ("bom dia, james!", "system_info", {"what": "date"}),
])
def test_model_cannot_invent_actions_for_small_talk(james, adapter, text, skill, params):
    from james.llm.base import LLMReply

    class Chat:
        def ask(self, system, user, image=None, ground=False):
            return LLMReply("Olá!")

    class Inventive:
        def plan(self, said, ctx):
            from james.nlu.intent import Intent

            return [Intent(skill, dict(params), raw=said, source="llm")]

    james.ctx.llm, james.planner = Chat(), Inventive()
    res = run(james, text)
    assert "Olá!" in res[0].message and len(res) == 1
    assert not james.awaiting_reply and not adapter.launched and not adapter.opened


def test_search_result_is_saved_into_the_new_file(james, monkeypatch):

    from james.skills import answer
    from james.web.sources import Source

    asked = []

    def fake_gather(query, *a, **k):
        asked.append(query)
        return [Source("Wikipedia", "t", "https://example.org/lula", "", text="Luiz Inácio Lula da Silva é um político.")], []

    monkeypatch.setattr(answer, "gather", fake_gather)
    res = run(james, "crie um arquivo chamado Lula e pesquise quem foi o Luiz Inácio Lula da Silva "
                     "para colocar nesse arquivo.")
    assert all(r.ok for r in res) and len(res) == 3
    assert "arquivo" not in asked[0]
    assert "político" in Path(james.ctx.state["last_created"]).read_text(encoding="utf-8")


def test_saving_without_a_result_is_refused(james):
    run(james, "crie um arquivo chamado vazio")
    assert not run(james, "salve isso no arquivo")[0].ok

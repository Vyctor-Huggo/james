from james.nlu.parser import split_steps
from james.nlu.text import detect_lang, fold, strip_wake_word
from james.skills import load_builtin
from james.skills.base import REGISTRY, validate_registry


def plan(james, text):
    p = james.parser.parse(text)
    return [(i.skill, i.params) for i in p] if p else None


def test_registry_is_consistent():
    load_builtin()
    assert validate_registry() == []


def test_fold_keeps_length():
    s = "Ação Ünïcode Çedilha İstanbul"
    assert len(fold(s)) == len(s)
    assert fold("Ação") == "acao"


def test_wake_word():
    assert strip_wake_word("Hey James, abra o firefox") == "abra o firefox"
    assert strip_wake_word("ok james abra") == "abra"
    assert strip_wake_word("abra o firefox") == "abra o firefox"
    assert strip_wake_word("James") == ""


def test_lang_detection():
    assert detect_lang("abra a pasta de downloads") == "pt"
    assert detect_lang("open the downloads folder") == "en"


def test_open_app(james):
    assert plan(james, "abra o Firefox") == [("open_app", {"target": "Firefox"})]
    assert plan(james, "open the browser") == [("open_app", {"target": "browser"})]


def test_multistep_folder_and_move(james):
    assert plan(james, "crie uma pasta e coloque a pasta Esquia 2.0 dentro") == [
        ("create_folder", {}), ("move_item", {"item": "Esquia 2.0"})]


def test_multistep_english(james):
    assert plan(james, "create a folder named Foo and put the file bar.txt inside") == [
        ("create_folder", {"name": "Foo"}), ("move_item", {"item": "bar.txt"})]


def test_move_with_destination(james):
    assert plan(james, "coloque a pasta X dentro da pasta Y") == [("move_item", {"item": "X", "dest": "Y"})]


def test_create_file_and_open_with(james):
    assert plan(james, "crie um arquivo de texto e abra no libreoffice") == [
        ("create_file", {}), ("open_with", {"app": "libreoffice"})]


def test_does_not_split_names_with_e(james):
    assert plan(james, "toque Rock e Roll") == [("play_music", {"query": "Rock e Roll"})]


def test_music_and_search(james):
    assert plan(james, "quero ouvir Linkin Park") == [("play_music", {"query": "Linkin Park"})]
    assert plan(james, "pesquise gatos no youtube") == [("search_web", {"query": "gatos", "conn": "no", "site": "youtube"})]


def test_media_vs_music(james):
    assert plan(james, "play") == [("media_control", {"action": "play"})]
    assert plan(james, "próxima música") == [("media_control", {"action": "next"})]


def test_sysinfo(james):
    assert plan(james, "que horas são?") == [("system_info", {"what": "time"})]
    assert plan(james, "quanto de memória livre") == [("system_info", {"what": "memory"})]


def test_teach_inline_not_split(james):
    p = plan(james, "quando eu disser modo foco, faça: abra o spotify; abra o vscode")
    assert p == [("teach_inline", {"trigger": "modo foco", "steps": "abra o spotify; abra o vscode"})]


def test_split_steps_only_before_verbs():
    assert split_steps("abra o youtube e pesquise gatos") == ["abra o youtube", "pesquise gatos"]
    assert split_steps("toque rock e roll") == ["toque rock e roll"]


def test_unknown(james):
    assert plan(james, "blablabla xyz") is None

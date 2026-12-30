"""Character memory: per-game file, updated by the model's <memoria> block."""

from decky_llm import chat as chat_mod
from decky_llm.chat import ChatSession
from decky_llm.memory import GameMemory, game_key, parse_updates
from decky_llm.providers import Reply
from decky_llm.settings import Settings

POE = {"name": "Path of Exile 2", "appid": 2694490, "steam": True}


class FakeProvider:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def complete(self, system, messages):
        self.calls.append({"system": system, "messages": messages})
        return Reply(text=self.reply, model="fake", provider="Fake")


def test_game_key_prefers_app_id_then_name():
    assert game_key(POE) == "steam-2694490"
    assert game_key({"name": "Pokémon Émeraude", "steam": False}) == "name-pokemon-emeraude"
    assert game_key(None) is None
    assert game_key({"name": "  "}) is None


def test_parse_strips_block_and_reads_changes():
    visible, adds, removes = parse_updates(
        "Use o cetro.\n<memoria>\n+ Nível 18\n- Nível 12\n</memoria>"
    )
    assert visible == "Use o cetro."
    assert adds == ["Nível 18"]
    assert removes == ["Nível 12"]


def test_unclosed_block_is_still_hidden():
    visible, adds, _ = parse_updates("Resposta.\n<memoria>\n+ Build: lacaios")
    assert visible == "Resposta."
    assert adds == ["Build: lacaios"]


def test_apply_adds_replaces_and_dedupes(tmp_path):
    memory = GameMemory(str(tmp_path))
    memory.set(POE, "Classe: Caçadora\nNível 12")
    visible, changes = memory.apply(
        POE, "Ok.\n<memoria>\n+ Nível 18\n- nível 12\n+ Classe: Caçadora\n</memoria>"
    )
    assert visible == "Ok."
    assert memory.get(POE) == "Classe: Caçadora\nNível 18"
    assert changes == {"added": ["Nível 18"], "removed": ["nível 12"]}


def test_memory_is_capped(tmp_path):
    memory = GameMemory(str(tmp_path))
    memory.set(POE, "\n".join(f"fato {i}" for i in range(200)))
    lines = memory.get(POE).splitlines()
    assert len(lines) == 60
    assert lines[-1] == "fato 199"


def test_clear_removes_file(tmp_path):
    memory = GameMemory(str(tmp_path))
    memory.set(POE, "algo")
    memory.clear(POE)
    assert memory.get(POE) == ""


def _session(tmp_path):
    settings = Settings(str(tmp_path / "settings"))
    settings.load()
    settings.update({"provider": "anthropic", "anthropic": {"api_key": "sk-test"}})
    return ChatSession(settings, str(tmp_path / "runtime"), str(tmp_path / "mem"))


def test_session_sends_memory_and_saves_updates(tmp_path, monkeypatch):
    session = _session(tmp_path)
    session.memory.set(POE, "Build: Spirit Walker")
    provider = FakeProvider("Fique com o Clamor.\n<memoria>\n+ Cetro: Clamor Oponente\n</memoria>")
    monkeypatch.setattr(chat_mod, "build_provider", lambda *a, **k: provider)

    result = session.ask("Qual cetro?", "fast", POE)

    sent = provider.calls[0]["messages"][-1]["text"]
    assert "Build: Spirit Walker" in sent
    assert "## Memória do personagem" in provider.calls[0]["system"]
    assert result["reply"] == "Fique com o Clamor."
    assert result["memory"]["added"] == ["Cetro: Clamor Oponente"]
    assert session.history()[-1]["text"] == "Fique com o Clamor."
    assert "Cetro: Clamor Oponente" in session.memory.get(POE)


def test_memory_off_still_hides_stray_block(tmp_path, monkeypatch):
    session = _session(tmp_path)
    session.settings.update({"memory_enabled": False})
    provider = FakeProvider("Oi.\n<memoria>\n+ x\n</memoria>")
    monkeypatch.setattr(chat_mod, "build_provider", lambda *a, **k: provider)

    result = session.ask("Oi", "fast", POE)

    assert result["reply"] == "Oi."
    assert "## Memória do personagem" not in provider.calls[0]["system"]
    assert session.memory.get(POE) == ""

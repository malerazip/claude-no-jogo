"""Several prints with one question: Steam screenshots and plugin captures."""

import os
import time

from decky_llm import chat as chat_mod
from decky_llm.album import Album, steam_screenshots
from decky_llm.chat import ChatSession
from decky_llm.claude_code import ClaudeCodeProvider
from decky_llm.providers import AnthropicProvider, Reply
from decky_llm.settings import Settings


def _steam_shot(home, name, when):
    folder = home / ".local/share/Steam/userdata/123/760/remote/2694490/screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"\xff\xd8jpeg" + name.encode())
    os.utime(path, (when, when))
    thumbs = folder / "thumbnails"
    thumbs.mkdir(exist_ok=True)
    (thumbs / name).write_bytes(b"thumb")
    return str(path)


def test_only_new_steam_prints_count_and_thumbnails_are_ignored(tmp_path):
    now = time.time()
    _steam_shot(tmp_path, "old.jpg", now - 100)
    new = _steam_shot(tmp_path, "new.jpg", now + 1)
    found = steam_screenshots(str(tmp_path), now)
    assert [f["path"] for f in found] == [new]


def test_album_mixes_sources_in_order_and_can_skip_and_clear(tmp_path):
    album = Album(str(tmp_path))
    album.since = time.time() - 10
    a = _steam_shot(tmp_path, "a.jpg", time.time() - 5)
    capture = tmp_path / "frame-1.jpg"
    capture.write_bytes(b"x")
    album.add_capture(str(capture))
    assert [i["path"] for i in album.items()] == [a, str(capture)]
    album.remove(a)
    assert [i["path"] for i in album.items()] == [str(capture)]
    album.clear()
    assert album.items() == []


def test_album_keeps_the_newest_eight(tmp_path):
    album = Album(None)
    for i in range(12):
        path = tmp_path / f"f{i}.jpg"
        path.write_bytes(b"x")
        album.add_capture(str(path))
    assert len(album.items()) == 8
    assert album.items()[-1]["path"].endswith("f11.jpg")


class Recorder:
    def __init__(self):
        self.calls = []

    def complete(self, system, messages):
        self.calls.append(messages)
        return Reply(text="ok", model="m", provider="P")


def test_all_prints_go_with_one_question_then_the_album_empties(tmp_path, monkeypatch):
    settings = Settings(str(tmp_path / "s"))
    settings.load()
    settings.update({"provider": "anthropic", "anthropic": {"api_key": "sk-test"}})
    session = ChatSession(settings, str(tmp_path / "rt"), home=str(tmp_path))
    session.album.since = time.time() - 60
    _steam_shot(tmp_path, "item1.jpg", time.time() - 30)
    _steam_shot(tmp_path, "item2.jpg", time.time() - 20)
    _steam_shot(tmp_path, "item3.jpg", time.time() - 10)
    recorder = Recorder()
    monkeypatch.setattr(chat_mod, "build_provider", lambda *a, **k: recorder)
    monkeypatch.setattr(chat_mod.capture_mod, "postprocess", lambda src, base, *a: src)

    session.ask("Qual desses itens uso?", "fast", None)

    sent = recorder.calls[0][-1]
    assert len(sent["images"]) == 3
    assert "3 prints anexados" in sent["text"]
    assert session.history()[0]["imageCount"] == 3
    # The next question starts with no prints.
    session.ask("E agora?", "fast", None)
    assert recorder.calls[1][-1]["images"] == []


def test_providers_send_every_image():
    images = [{"media_type": "image/jpeg", "data": d} for d in ("A", "B")]
    msg = {"role": "user", "text": "oi", "images": images, "image": images[0]}
    content = AnthropicProvider._message(msg)["content"]
    assert [c["type"] for c in content] == ["image", "image", "text"]
    prompt = ClaudeCodeProvider._turn_prompt({"text": "oi", "image_paths": ["/a/1.jpg", "/a/2.jpg"]})
    assert "2 screenshots" in prompt and "/a/2.jpg" in prompt


def test_prints_with_future_times_do_not_come_back(tmp_path):
    album = Album(str(tmp_path))
    album.since = time.time() - 10
    _steam_shot(tmp_path, "skew.jpg", time.time() + 3600)  # Deck clock behind
    sent = album.items()
    assert len(sent) == 1
    album.clear(sent)
    assert album.items() == []

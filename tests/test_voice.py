"""Voice helpers that run without a microphone or downloads."""

import os
import stat
import subprocess
import tarfile
import io

import pytest

from decky_llm import voice as voice_mod
from decky_llm.voice import Voice, VoiceError, speakable, voice_files


def test_voice_files_build_hugging_face_paths():
    onnx, config = voice_files("pt_BR-faber-medium")
    assert onnx.endswith("/pt/pt_BR/faber/medium/pt_BR-faber-medium.onnx")
    assert config == onnx + ".json"


def test_bad_voice_name_is_rejected():
    with pytest.raises(Exception):
        voice_files("../../etc")


def test_speakable_strips_markdown_and_links():
    text = speakable("**Use o Clamor** ⚠️ veja https://x.com/a e `isso`")
    assert "*" not in text and "http" not in text and "`" not in text
    assert text.startswith("Use o Clamor Atenção:")


def test_speakable_cuts_at_sentence():
    text = speakable("Frase um. " * 200, limit=100)
    assert len(text) <= 100 and text.endswith(".")


def _fake_whisper(tmp_path, output="Qual cetro eu uso?"):
    bundled = tmp_path / "bundled"
    bundled.mkdir()
    script = bundled / "whisper-cli"
    script.write_text(f"#!/bin/sh\necho ' [Música] {output}'\n")
    return str(bundled)


def test_transcribe_runs_bundled_binary_and_cleans_tags(tmp_path):
    root = tmp_path / "voice"
    v = Voice(str(root), _fake_whisper(tmp_path))
    model = root / "models" / "ggml-base.bin"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"x")
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"\0" * 9000)

    assert v.transcribe(str(wav), {"stt_model": "base"}) == "Qual cetro eu uso?"
    copied = root / "bin" / "whisper-cli"
    assert copied.stat().st_mode & stat.S_IXUSR


def test_transcribe_without_model_explains(tmp_path):
    v = Voice(str(tmp_path / "voice"), _fake_whisper(tmp_path))
    with pytest.raises(VoiceError, match="não foi instalada"):
        v.transcribe(str(tmp_path / "a.wav"), {"stt_model": "base"})


def test_stop_without_recording_explains(tmp_path):
    v = Voice(str(tmp_path / "voice"), _fake_whisper(tmp_path))
    with pytest.raises(VoiceError, match="Não estava gravando"):
        v.stop_and_transcribe({})


def test_record_commands_are_16k_mono(tmp_path):
    v = Voice(str(tmp_path), str(tmp_path))
    for tool in ("pw-record", "parecord", "arecord"):
        cmd = " ".join(v._record_cmd(tool))
        assert "16000" in cmd and ("1" in cmd)


def test_extract_refuses_escaping_paths(tmp_path):
    archive = tmp_path / "evil.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        data = b"x"
        info = tarfile.TarInfo("../evil")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    with pytest.raises(VoiceError):
        Voice._extract(str(archive), str(tmp_path / "out"))


def test_status_reports_missing_parts(tmp_path, monkeypatch):
    monkeypatch.setattr(voice_mod.shutil, "which", lambda tool: None)
    v = Voice(str(tmp_path / "voice"), str(tmp_path))
    status = v.status({"stt_model": "base", "tts_voice": "pt_BR-faber-medium"})
    assert status["sttReady"] is False and status["ttsReady"] is False
    assert status["recorder"] == "" and status["recording"] is False


def test_speak_is_noop_until_installed(tmp_path):
    v = Voice(str(tmp_path / "voice"), str(tmp_path))
    assert v.speak("oi", {"tts_voice": "pt_BR-faber-medium"}) is False


def test_downloads_use_the_system_certificates(tmp_path, monkeypatch):
    """Decky's bundled Python has no CA bundle of its own (CERTIFICATE_VERIFY_FAILED)."""
    import io
    seen = {}

    class Response(io.BytesIO):
        headers = {"Content-Length": "3"}
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_urlopen(request, timeout=None, context=None):
        seen["context"] = context
        return Response(b"abc")

    monkeypatch.setattr(voice_mod.urllib.request, "urlopen", fake_urlopen)
    Voice(str(tmp_path), str(tmp_path))._download("https://x/y", str(tmp_path / "f"), "x")
    assert seen["context"] is not None

    from decky_llm import pob as pob_mod, update as update_mod
    seen.clear()
    monkeypatch.setattr(pob_mod.urllib.request, "urlopen", fake_urlopen)
    import hashlib
    pob_mod.Pob2(str(tmp_path), "/dev/null")._download("https://x/y", str(tmp_path / "g"), "x", hashlib.sha256(b"abc").hexdigest())
    assert seen["context"] is not None


def test_child_env_drops_decky_bundle_library_path(monkeypatch):
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/_MEIxyz")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "")
    env = voice_mod.child_env()
    assert "LD_LIBRARY_PATH" not in env or "_MEI" not in env["LD_LIBRARY_PATH"]
    assert env["XDG_RUNTIME_DIR"]

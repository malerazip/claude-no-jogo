"""Voice: record a spoken question, transcribe it offline, read answers aloud.

* Listening: the microphone is recorded with PipeWire (`pw-record`, with
  `parecord` / `arecord` as fallbacks) into a 16 kHz mono WAV, which
  whisper.cpp turns into text. The whisper binary ships inside the plugin;
  its model is downloaded once. Audio never leaves the device.
* Speaking: Piper, an offline text-to-speech engine, with a Brazilian
  Portuguese voice. Piper and the voice are downloaded once, Piper from its
  GitHub release (checked against a known SHA-256).

Nothing here imports `decky`.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import signal
import subprocess
import tarfile
import threading
import time
import urllib.request
from typing import Any, Dict, List, Optional

from .errors import ConfigError, DeckyLLMError
from .capture import host_env
from .http import _shared_context
from .log import logger

RECORD_RATE = 16000

PIPER_URL = (
    "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/"
    "piper_linux_x86_64.tar.gz"
)
PIPER_SHA256 = "a50cb45f355b7af1f6d758c1b360717877ba0a398cc8cbe6d2a7a3a26e225992"

WHISPER_MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-{name}.bin"
#: Rough download sizes, for the progress text.
WHISPER_MODEL_MB = {"tiny": 75, "base": 142, "small": 466}

PIPER_VOICES_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0"

_MARKDOWN = re.compile(r"[*_`#>|~]+")
_URL = re.compile(r"https?://\S+")


class VoiceError(DeckyLLMError):
    code = "voice"


def voice_files(voice: str) -> List[str]:
    """`pt_BR-faber-medium` -> the two Hugging Face URLs for it."""
    match = re.fullmatch(r"([a-z]{2})_([A-Z]{2})-([a-z0-9_]+)-(x_low|low|medium|high)", voice)
    if not match:
        raise ConfigError(f"Nome de voz inválido: {voice}")
    lang, region, name, quality = match.groups()
    base = f"{PIPER_VOICES_URL}/{lang}/{lang}_{region}/{name}/{quality}/{voice}.onnx"
    return [base, base + ".json"]


def child_env() -> Dict[str, str]:
    """Environment for audio tools: without Decky's bundled library paths
    (see capture.host_env), and with the session vars its service may lack."""
    env = host_env()
    runtime = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    env["XDG_RUNTIME_DIR"] = runtime
    env.setdefault("PULSE_SERVER", f"unix:{runtime}/pulse/native")
    return env


def speakable(text: str, limit: int = 700) -> str:
    """Strip what sounds bad read aloud: markdown, links, emoji-ish symbols."""
    text = _URL.sub("", text or "")
    text = _MARKDOWN.sub("", text)
    text = text.replace("⚠️", "Atenção:").replace("→", ", depois ")
    text = re.sub(r"[^\w\s.,;:!?()%+\-–/'\"ºª°áéíóúâêôãõàçÁÉÍÓÚÂÊÔÃÕÀÇ]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        cut = text[:limit]
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        text = cut[: end + 1] if end > limit // 2 else cut
    return text


class Voice:
    """Owns the voice folder, the setup job, the recorder and the speaker."""

    def __init__(self, root: str, bundled_bin_dir: str) -> None:
        self.root = root
        self.bundled_bin_dir = bundled_bin_dir
        self._lock = threading.Lock()
        self._job: Dict[str, Any] = {"running": False, "step": "", "progress": 0, "error": ""}
        self._recorder: Optional[subprocess.Popen] = None
        self._record_path = os.path.join(root, "pergunta.wav")
        self._record_started = 0.0
        self._record_timer: Optional[threading.Timer] = None
        self._speaker: Optional[subprocess.Popen] = None
        self._speak_thread: Optional[threading.Thread] = None

    # -- paths ------------------------------------------------------------

    def _whisper_model(self, name: str) -> str:
        return os.path.join(self.root, "models", f"ggml-{name}.bin")

    def _voice_model(self, voice: str) -> str:
        return os.path.join(self.root, "voices", f"{voice}.onnx")

    def _piper_bin(self) -> str:
        return os.path.join(self.root, "piper", "piper")

    def _whisper_bin(self) -> str:
        """The bundled whisper-cli, copied out of the plugin folder.

        Decky unpacks plugin ZIPs without the executable bit, and the plugin
        folder belongs to root, so the binary is copied to our own folder and
        marked executable there.
        """
        source = os.path.join(self.bundled_bin_dir, "whisper-cli")
        target = os.path.join(self.root, "bin", "whisper-cli")
        try:
            if not os.path.exists(target) or os.path.getsize(target) != os.path.getsize(source):
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.copyfile(source, target)
            os.chmod(target, 0o755)
        except OSError as exc:
            raise VoiceError(
                "O reconhecimento de voz não veio no plugin.", detail=str(exc)
            ) from exc
        return target

    # -- status -------------------------------------------------------------

    def status(self, config: Dict[str, Any]) -> Dict[str, Any]:
        stt = config.get("stt_model", "base")
        voice = config.get("tts_voice", "pt_BR-faber-medium")
        return {
            "sttReady": os.path.isfile(self._whisper_model(stt))
            and os.path.isfile(os.path.join(self.bundled_bin_dir, "whisper-cli")),
            "ttsReady": os.path.isfile(self._piper_bin())
            and os.path.isfile(self._voice_model(voice)),
            "recorder": self._recorder_tool() or "",
            "player": self._player_tool() or "",
            "recording": self._recorder is not None,
            "speaking": self._speaker is not None and self._speaker.poll() is None,
            "job": dict(self._job),
        }

    # -- setup --------------------------------------------------------------

    def install(self, config: Dict[str, Any]) -> Dict[str, Any]:
        """Start downloading what is missing; poll `status()` for progress."""
        with self._lock:
            if self._job["running"]:
                return dict(self._job)
            self._job = {"running": True, "step": "Começando", "progress": 0, "error": ""}
        thread = threading.Thread(target=self._install, args=(dict(config),), daemon=True)
        thread.start()
        return dict(self._job)

    def _set(self, **values: Any) -> None:
        self._job.update(values)

    def _install(self, config: Dict[str, Any]) -> None:
        try:
            stt = config.get("stt_model", "base")
            voice = config.get("tts_voice", "pt_BR-faber-medium")
            os.makedirs(self.root, exist_ok=True)
            self._whisper_bin()
            model = self._whisper_model(stt)
            if not os.path.isfile(model):
                self._download(
                    WHISPER_MODEL_URL.format(name=stt),
                    model,
                    f"Baixando o modelo de fala ({WHISPER_MODEL_MB.get(stt, 150)} MB)",
                )
            if not os.path.isfile(self._piper_bin()):
                archive = os.path.join(self.root, "piper.tar.gz")
                self._download(PIPER_URL, archive, "Baixando o Piper (26 MB)", PIPER_SHA256)
                self._set(step="Instalando o Piper")
                self._extract(archive, self.root)
                os.unlink(archive)
            onnx_url, json_url = voice_files(voice)
            target = self._voice_model(voice)
            if not os.path.isfile(target + ".json"):
                self._download(json_url, target + ".json", "Baixando a voz em português")
            if not os.path.isfile(target):
                self._download(onnx_url, target, "Baixando a voz em português (60 MB)")
            self._set(running=False, step="Voz pronta", progress=100)
        except Exception as exc:  # noqa: BLE001 - reported through status()
            logger.warning("decky-llm: voice setup failed: %s", exc)
            message = exc.message if isinstance(exc, DeckyLLMError) else (
                f"Não consegui baixar ({exc}). Confira a internet do Deck e tente de novo."
            )
            self._set(running=False, step="Falhou", error=message)

    def _download(self, url: str, target: str, label: str, sha256: str = "") -> None:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        partial = target + ".part"
        digest = hashlib.sha256()
        self._set(step=label, progress=0)
        request = urllib.request.Request(url, headers={"User-Agent": "claude-jogo"})
        with urllib.request.urlopen(request, timeout=60, context=_shared_context()) as response, open(partial, "wb") as out:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = response.read(1 << 16)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if total:
                    self._set(progress=int(done * 100 / total))
        if sha256 and digest.hexdigest() != sha256:
            os.unlink(partial)
            raise VoiceError("O arquivo baixado não confere (checksum).", detail=url)
        os.replace(partial, target)

    @staticmethod
    def _extract(archive: str, dest: str) -> None:
        with tarfile.open(archive) as tar:
            root = os.path.realpath(dest)
            members = []
            for member in tar.getmembers():
                path = os.path.realpath(os.path.join(dest, member.name))
                if not path.startswith(root + os.sep) or member.isdev():
                    raise VoiceError("Arquivo do Piper inesperado.", detail=member.name)
                if member.issym() or member.islnk():
                    link = os.path.realpath(os.path.join(os.path.dirname(path), member.linkname))
                    if not link.startswith(root + os.sep):
                        raise VoiceError("Arquivo do Piper inesperado.", detail=member.name)
                members.append(member)
            tar.extractall(dest, members=members)

    # -- recording ----------------------------------------------------------

    @staticmethod
    def _recorder_tool() -> Optional[str]:
        for tool in ("pw-record", "parecord", "arecord"):
            if shutil.which(tool):
                return tool
        return None

    @staticmethod
    def _player_tool() -> Optional[str]:
        for tool in ("pw-play", "paplay", "aplay"):
            if shutil.which(tool):
                return tool
        return None

    def _record_cmd(self, tool: str) -> List[str]:
        path = self._record_path
        if tool == "pw-record":
            return ["pw-record", "--rate", str(RECORD_RATE), "--channels", "1",
                    "--format", "s16", path]
        if tool == "parecord":
            return ["parecord", f"--rate={RECORD_RATE}", "--channels=1",
                    "--format=s16le", "--file-format=wav", path]
        return ["arecord", "-q", "-f", "S16_LE", "-r", str(RECORD_RATE), "-c", "1",
                "-t", "wav", path]

    def start_recording(self, max_seconds: int = 20) -> Dict[str, Any]:
        self.stop_speaking()
        with self._lock:
            if self._recorder is not None:
                return {"recording": True}
            tool = self._recorder_tool()
            if not tool:
                raise VoiceError("Não achei um programa para gravar o microfone (pw-record).")
            os.makedirs(self.root, exist_ok=True)
            try:
                os.unlink(self._record_path)
            except OSError:
                pass
            self._recorder = subprocess.Popen(
                self._record_cmd(tool), env=child_env(),
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            )
            self._record_started = time.time()
            self._record_timer = threading.Timer(max_seconds, self._stop_recorder)
            self._record_timer.daemon = True
            self._record_timer.start()
        return {"recording": True, "tool": tool}

    def _stop_recorder(self) -> float:
        with self._lock:
            proc, self._recorder = self._recorder, None
            if self._record_timer:
                self._record_timer.cancel()
                self._record_timer = None
        if proc is None:
            return 0.0
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
        return time.time() - self._record_started

    def cancel_recording(self) -> None:
        self._stop_recorder()

    def stop_and_transcribe(self, config: Dict[str, Any]) -> str:
        was_recording = self._recorder is not None
        seconds = self._stop_recorder()
        if not os.path.isfile(self._record_path) or os.path.getsize(self._record_path) < 8000:
            if not was_recording and not os.path.isfile(self._record_path):
                raise VoiceError("Não estava gravando.")
            raise VoiceError("Não ouvi nada. Segure o botão enquanto fala.")
        if 0 < seconds < 0.6:
            raise VoiceError("Fala muito curta. Segure o botão enquanto fala.")
        return self.transcribe(self._record_path, config)

    def transcribe(self, wav: str, config: Dict[str, Any]) -> str:
        model = self._whisper_model(config.get("stt_model", "base"))
        if not os.path.isfile(model):
            raise VoiceError("A voz ainda não foi instalada. Vá em Configurações → Voz.")
        cmd = [self._whisper_bin(), "-m", model, "-l", "pt", "-f", wav,
               "-nt", "-np", "-t", str(max(1, min(4, os.cpu_count() or 2)))]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False, env=child_env())
        if proc.returncode != 0:
            raise VoiceError("Não consegui entender o áudio.", detail=proc.stderr[-500:])
        text = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", proc.stdout)
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            raise VoiceError("Não entendi o que você falou. Tente de novo mais perto do microfone.")
        return text

    # -- speaking -----------------------------------------------------------

    def speak(self, text: str, config: Dict[str, Any], wait: bool = False) -> bool:
        """Read `text` aloud in the background. False when TTS is not set up."""
        voice = self._voice_model(config.get("tts_voice", "pt_BR-faber-medium"))
        if not (os.path.isfile(self._piper_bin()) and os.path.isfile(voice)):
            return False
        player = self._player_tool()
        line = speakable(text)
        if not player or not line:
            return False
        self.stop_speaking()
        thread = threading.Thread(target=self._speak, args=(line, voice, player), daemon=True)
        self._speak_thread = thread
        thread.start()
        if wait:
            thread.join()
        return True

    def _speak(self, line: str, voice: str, player: str) -> None:
        out = os.path.join(self.root, "resposta.wav")
        piper_dir = os.path.dirname(self._piper_bin())
        env = child_env()
        env["LD_LIBRARY_PATH"] = piper_dir + os.pathsep + env.get("LD_LIBRARY_PATH", "")
        try:
            subprocess.run(
                [self._piper_bin(), "--model", voice, "--output_file", out,
                 "--espeak_data", os.path.join(piper_dir, "espeak-ng-data")],
                input=line, text=True, capture_output=True, timeout=90, env=env, check=True,
            )
            if threading.current_thread() is not self._speak_thread:
                return  # superseded while synthesising
            self._speaker = subprocess.Popen(
                [player, out], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            self._speaker.wait()
        except Exception as exc:  # noqa: BLE001 - speaking is best effort
            logger.warning("decky-llm: speaking failed: %s", exc)
        finally:
            if threading.current_thread() is self._speak_thread:
                self._speaker = None

    def stop_speaking(self) -> None:
        self._speak_thread = None
        proc = self._speaker
        if proc is not None and proc.poll() is None:
            proc.terminate()
        self._speaker = None


from typing import Protocol
from pathlib import Path
import hashlib
import subprocess


CACHE_DIR = Path("./tts_cache")
CACHE_DIR.mkdir(exist_ok=True)


def text_hash(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


class TTSBackend(Protocol):
    def synthesize(self, text: str, output_path: Path) -> None: ...


class Mimic3Backend:
    def __init__(self, voice: str = "en_US/vctk_low", length_scale: float = 1.8):
        self.voice = voice
        self.length_scale = length_scale

    def synthesize(self, text: str, output_path: Path) -> None:
        subprocess.run(
            [
                "mimic3",
                "--voice",
                self.voice,
                "--length-scale",
                str(self.length_scale),
            ],
            input=text,
            stdout=output_path.open("wb"),
            text=True,
            check=True,
        )


class PiperBackend:
    def __init__(self, model: str = "en_US-lessac-medium", length_scale: float = 1.7):
        self.model = model
        self.length_scale = length_scale

    def synthesize(self, text: str, output_path: Path) -> None:
        subprocess.run(
            [
                "piper",
                "--model",
                self.model,
                "--output_file",
                str(output_path),
                "--length-scale",
                str(self.length_scale),
            ],
            input=text,
            text=True,
            check=True,
        )


def synthesize(text: str, backend: TTSBackend) -> Path:
    path = CACHE_DIR / f"{text_hash(text)}.wav"
    if not path.exists():
        backend.synthesize(text, path)
    return path

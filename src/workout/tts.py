from pathlib import Path
import hashlib
import subprocess

VOICE = "en_US/vctk_low"
CACHE_DIR = Path("./tts_cache")
CACHE_DIR.mkdir(exist_ok=True)


def text_hash(text):
    return hashlib.sha1(text.encode()).hexdigest()


def synthesize(text):
    """
    Generate cached audio using mimic3
    """
    filename = CACHE_DIR / f"{text_hash(text)}.wav"

    if not filename.exists():
        subprocess.run(
            [
                "mimic3",
                "--voice",
                VOICE,
                "--length-scale",
                "1.8",
            ],
            input=text,
            stdout=filename.open("wb"),
            text=True,
            check=True,
        )

    return filename

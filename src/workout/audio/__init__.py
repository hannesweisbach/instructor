import pathlib
import sys
import warnings

from typing import Protocol


class Player(Protocol):
    def play(self, file: pathlib.Path): ...


if sys.platform == "linux":
    from ._linux import platform_options, load_player_linux as load_player
elif sys.platform == "darwin":
    from ._macos import platform_options, load_player_macos as load_player
else:
    warnings.warn(
        f"Unsupported platform {sys.platform!r}, platform-specific options disabled"
    )

    def platform_options(f):
        return f

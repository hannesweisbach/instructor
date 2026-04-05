#!/usr/bin/env python3
"""
macOS CoreAudio audio ducking for workout.

Process discovery uses kAudioHardwarePropertyProcessObjectList (macOS 12+)
to enumerate running audio processes, matching the per-sink inspection that
pulsectl does on Linux.

Volume control uses kAudioHardwareServiceDeviceProperty_VirtualMainVolume on
the default output device.  macOS has no public per-process volume API without
a custom HAL plugin (e.g. Background Music), so ducking affects all output
audio equally.  True per-process control would require routing audio through a
virtual device driver.
"""

import asyncio
import ctypes
import ctypes.util
import math
import struct
import subprocess
from dataclasses import dataclass
from typing import Callable

import click

# ---------------------------------------------------------------------------
# CoreAudio ctypes bindings
# ---------------------------------------------------------------------------

_ca = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")


class _PropertyAddress(ctypes.Structure):
    _fields_ = [
        ("mSelector", ctypes.c_uint32),
        ("mScope", ctypes.c_uint32),
        ("mElement", ctypes.c_uint32),
    ]


def _fourcc(s: str) -> int:
    return struct.unpack(">I", s.encode("ascii"))[0]


# AudioObjectPropertySelector constants
_kAudioObjectSystemObject = 1
_kScopeGlobal = _fourcc("glob")
_kScopeOutput = _fourcc("outp")
_kElementMain = 0

_kDefaultOutputDevice = _fourcc("dOut")
_kProcessObjectList = _fourcc("prs#")   # AudioObjectID[]  macOS 12+
_kProcessPID = _fourcc("ppid")          # pid_t
_kProcessIsRunningOutput = _fourcc("pnro")  # UInt32 bool

# Virtual main volume on an output device (linear 0.0–1.0)
_kVirtualMainVolume = _fourcc("vmvc")

_noErr = 0


def _addr(selector: int, scope: int = _kScopeGlobal) -> _PropertyAddress:
    return _PropertyAddress(selector, scope, _kElementMain)


def _data_size(obj_id: int, selector: int, scope: int = _kScopeGlobal) -> int:
    a = _addr(selector, scope)
    size = ctypes.c_uint32(0)
    err = _ca.AudioObjectGetPropertyDataSize(
        ctypes.c_uint32(obj_id), ctypes.byref(a), 0, None, ctypes.byref(size)
    )
    if err != _noErr:
        raise OSError(f"AudioObjectGetPropertyDataSize({selector:#010x}) failed: {err}")
    return size.value


def _get(obj_id: int, selector: int, scope: int, ctype) -> list:
    a = _addr(selector, scope)
    n = _data_size(obj_id, selector, scope) // ctypes.sizeof(ctype)
    buf = (ctype * n)()
    size = ctypes.c_uint32(ctypes.sizeof(buf))
    err = _ca.AudioObjectGetPropertyData(
        ctypes.c_uint32(obj_id), ctypes.byref(a), 0, None, ctypes.byref(size), buf
    )
    if err != _noErr:
        raise OSError(f"AudioObjectGetPropertyData({selector:#010x}) failed: {err}")
    return list(buf)


def _set_float(obj_id: int, selector: int, scope: int, value: float) -> None:
    a = _addr(selector, scope)
    v = ctypes.c_float(value)
    size = ctypes.c_uint32(ctypes.sizeof(v))
    err = _ca.AudioObjectSetPropertyData(
        ctypes.c_uint32(obj_id), ctypes.byref(a), 0, None, size, ctypes.byref(v)
    )
    if err != _noErr:
        raise OSError(f"AudioObjectSetPropertyData({selector:#010x}) failed: {err}")


# ---------------------------------------------------------------------------
# Process enumeration
# ---------------------------------------------------------------------------

@dataclass
class AudioProcess:
    obj_id: int
    pid: int
    name: str


def _process_name(pid: int) -> str:
    try:
        out = subprocess.run(
            ["ps", "-p", str(pid), "-o", "comm="],
            capture_output=True, text=True, timeout=1,
        ).stdout.strip()
        return out.rsplit("/", 1)[-1]
    except Exception:
        return ""


def list_audio_processes(output_only: bool = True) -> list[AudioProcess]:
    """Return AudioProcess entries for all running audio processes.

    With output_only=True (default) only processes currently producing
    output are returned, matching what pulsectl's sink_input_list() shows.
    """
    try:
        obj_ids = _get(
            _kAudioObjectSystemObject,
            _kProcessObjectList,
            _kScopeGlobal,
            ctypes.c_uint32,
        )
    except OSError as e:
        raise RuntimeError(
            "kAudioHardwarePropertyProcessObjectList unavailable — requires macOS 12+"
        ) from e

    result = []
    for oid in obj_ids:
        try:
            pid = _get(oid, _kProcessPID, _kScopeGlobal, ctypes.c_int32)[0]
        except OSError:
            continue

        if output_only:
            try:
                if not _get(oid, _kProcessIsRunningOutput, _kScopeGlobal, ctypes.c_uint32)[0]:
                    continue
            except OSError:
                pass  # property missing on older OS; include the process

        result.append(AudioProcess(obj_id=oid, pid=pid, name=_process_name(pid)))

    return result


def find_app(name: str) -> AudioProcess | None:
    """Find a running audio process by name (case-insensitive).

    Prints available processes and returns None when not found, matching
    the behaviour of audio.py's find_app().
    """
    processes = list_audio_processes()
    for p in processes:
        if p.name.lower() == name.lower():
            return p

    print(f"Application '{name}' not found. Active audio processes:")
    for p in processes:
        print(f"  {p.name:30s}  (pid {p.pid})")
    return None


# ---------------------------------------------------------------------------
# Output device volume
# ---------------------------------------------------------------------------

def _default_output_device() -> int:
    return _get(
        _kAudioObjectSystemObject,
        _kDefaultOutputDevice,
        _kScopeGlobal,
        ctypes.c_uint32,
    )[0]


def _get_volume(device_id: int) -> float:
    return _get(device_id, _kVirtualMainVolume, _kScopeOutput, ctypes.c_float)[0]


def _set_volume(device_id: int, volume: float) -> None:
    _set_float(device_id, _kVirtualMainVolume, _kScopeOutput, max(0.0, min(1.0, volume)))


# ---------------------------------------------------------------------------
# MusicPlayer
# ---------------------------------------------------------------------------

class MusicPlayer:
    """Duck/unduck the system output volume around TTS cues.

    The constructor signature mirrors audio.py's MusicPlayer so that
    workout.py can swap implementations with minimal changes.  The pulse
    argument is unused on macOS.

    Args:
        process: AudioProcess returned by find_app().
        fade_fn: One of the fade_* coroutines in this module.
        background_volume: Target volume during ducking (0.0–1.0).
    """

    def __init__(
        self,
        process: AudioProcess,
        fade_fn: Callable,
        background_volume: float,
    ) -> None:
        self._process = process
        self._fade_fn = fade_fn
        self._background_volume = background_volume
        self._device_id = _default_output_device()
        self._pre_duck_volume: float = _get_volume(self._device_id)

    async def duck(self, duration: float = 0.8) -> None:
        self._pre_duck_volume = _get_volume(self._device_id)
        await self._fade_fn(self._device_id, self._background_volume, duration)

    async def unduck(self, duration: float = 0.8) -> None:
        await self._fade_fn(self._device_id, self._pre_duck_volume, duration)


# ---------------------------------------------------------------------------
# Fade functions
#
# Signature: async (device_id, to_vol, duration) — note: no pulse/sink args
# unlike audio.py, since volume is applied to a device, not a sink input.
# ---------------------------------------------------------------------------

STEP_INTERVAL = 0.02


def _to_db(vol: float) -> float:
    return 20 * math.log10(max(vol, 1e-9))


def _from_db(db: float) -> float:
    return 10 ** (db / 20)


def _ease(t: float) -> float:
    return 3 * t**2 - 2 * t**3  # smoothstep


async def fade_volume(device_id: int, to_vol: float, duration: float = 0.5) -> None:
    """Linear fade in linear amplitude."""
    steps = max(10, int(duration / STEP_INTERVAL))
    from_vol = _get_volume(device_id)
    for i in range(1, steps + 1):
        _set_volume(device_id, from_vol + (to_vol - from_vol) * (i / steps))
        await asyncio.sleep(STEP_INTERVAL)
    _set_volume(device_id, to_vol)


async def fade_db(device_id: int, to_vol: float, duration: float = 1.0) -> None:
    """Linear fade in dB."""
    steps = int(duration / STEP_INTERVAL)
    from_db, to_db = _to_db(_get_volume(device_id)), _to_db(to_vol)
    for i in range(1, steps + 1):
        _set_volume(device_id, _from_db(from_db + (to_db - from_db) * (i / steps)))
        await asyncio.sleep(STEP_INTERVAL)
    _set_volume(device_id, to_vol)


async def fade_db_smooth(device_id: int, to_vol: float, duration: float = 1.0) -> None:
    """Smoothstep fade in dB (default)."""
    steps = int(duration / STEP_INTERVAL)
    from_db, to_db = _to_db(_get_volume(device_id)), _to_db(to_vol)
    for i in range(1, steps + 1):
        _set_volume(device_id, _from_db(from_db + (to_db - from_db) * _ease(i / steps)))
        await asyncio.sleep(STEP_INTERVAL)
    _set_volume(device_id, to_vol)


async def fade_smooth(device_id: int, to_vol: float, duration: float = 1.0) -> None:
    """Smoothstep fade in linear amplitude."""
    steps = int(duration / STEP_INTERVAL)
    from_vol = _get_volume(device_id)
    for i in range(1, steps + 1):
        _set_volume(device_id, from_vol + (to_vol - from_vol) * _ease(i / steps))
        await asyncio.sleep(STEP_INTERVAL)
    _set_volume(device_id, to_vol)


async def fade_equal_power(device_id: int, to_vol: float, duration: float = 1.0) -> None:
    """Equal-power crossfade curve."""
    steps = int(duration / STEP_INTERVAL)
    from_vol = _get_volume(device_id)
    for i in range(1, steps + 1):
        t = i / steps
        weight = math.cos(t * math.pi / 2) ** 2
        _set_volume(device_id, from_vol * weight + to_vol * (1 - weight))
        await asyncio.sleep(STEP_INTERVAL)
    _set_volume(device_id, to_vol)


FADES = {
    "db": fade_db,
    "db_smooth": fade_db_smooth,
    "equal_power": fade_equal_power,
    "smooth": fade_smooth,
    "linear": fade_volume,
}


def platform_options(f):
    """No platform-specific CLI options on macOS."""
    return f


class MacOSPlayer:
    async def play(self, file: pathlib.Path):
        proc = await asyncio.create_subprocess_exec(
            "afplay",
            str(file),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await proc.wait()


@contextlib.asynccontextmanager
async def load_player_macos(**kwargs):
    yield MacOSPlayer()


# ---------------------------------------------------------------------------
# Smoke test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import time

    async def _demo() -> None:
        processes = list_audio_processes()
        if not processes:
            print("No active audio processes found.")
            return

        print("Active audio processes:")
        for p in processes:
            print(f"  {p.name:30s}  pid={p.pid}  obj={p.obj_id}")

        device = _default_output_device()
        original = _get_volume(device)
        print(f"\nDefault output device: {device}, volume: {original:.3f}")
        print("Ducking to 0.3 …")
        await fade_db_smooth(device, 0.3, duration=0.8)
        await asyncio.sleep(2.0)
        print("Unducking …")
        await fade_db_smooth(device, original, duration=0.8)

    asyncio.run(_demo())

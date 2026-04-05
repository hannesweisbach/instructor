#!/usr/bin/env python3

import contextlib
import pathlib
import typing as t

import click
import pulsectl


@contextlib.contextmanager
def pa_module(pulse: pulsectl.Pulse, name: str, *args) -> t.Generator[int, None, None]:
    idx = pulse.module_load(name, *args)
    try:
        yield idx
    finally:
        pulse.module_unload(idx)


class AudioSink:
    def __init__(self, pulse: pulsectl.Pulse, name: str) -> None:
        self._p = pulse
        self._name = name
        self._stack = contextlib.ExitStack()
        self._sink = None

    @property
    def sink_name(self):
        return f"{self._name.lower()}_sink"

    @property
    def sink(self) -> pulsectl.PulseSinkInfo:
        return self._sink

    def volume(self, volume: float):
        self._p.volume_set_all_chans(self.sink, volume)

    def __enter__(self):
        with contextlib.ExitStack() as stack:
            idx = self._sink = stack.enter_context(
                pa_module(
                    self._p,
                    "module-null-sink",
                    f"sink_name={self.sink_name} "
                    f"sink_properties=device.description={self._name}",
                )
            )
            self._sink = next(
                (s for s in self._p.sink_list() if s.owner_module == idx), None
            )
            if self._sink is None:
                raise RuntimeError(f"sink {self.sink_name} not found.")
            stack.enter_context(
                pa_module(
                    self._p,
                    "module-loopback",
                    f"source={self.sink_name}.monitor sink=@DEFAULT_SINK@",
                )
            )
            self._stack = stack.pop_all()

        return self

    def __exit__(self, *exc):
        if self._stack is not None:
            self._stack.__exit__(*exc)


@contextlib.asynccontextmanager
async def link(
    pulse: pulsectl.Pulse, src: pulsectl.PulseSinkInputInfo | None, dst: AudioSink
):
    if src is None:
        yield None
        return
    original_sink: int | None = src.sink
    pulse.sink_input_move(src.index, dst.index)
    print(f"Link: {src} -> {dst}")
    try:
        yield None
    finally:
        if original_sink:
            pulse.sink_input_move(src.index, original_sink)


from typing import Callable


class NoneDucker:
    async def duck(self, duration: float = 0.8) -> None:
        await asyncio.sleep(duration)

    async def unduck(self, duration: float = 0.8) -> None:
        await asyncio.sleep(duration)


# TODO: MusicPlayer needs to register for pulsectl events to get notified when its sink disappears (music paused/stopped(?)) and/or re-appears.
class PulseDucker:
    def __init__(
        self,
        pulse: pulsectl.Pulse,
        sink: pulsectl.PulseSinkInputInfo,
        fade_fn: Callable,
        background_volume: float,
    ):
        self.pulse = pulse
        self.sink = sink
        self.fade_fn = fade_fn
        self.background_volume = background_volume
        self._pre_duck_volume = self.pulse.volume_get_all_chans(self.sink)

    async def duck(self, duration: float = 0.8) -> None:
        # self._pre_duck_volume = self.pulse.volume_get_all_chans(self.sink)
        await self.fade_fn(self.pulse, self.sink, self.background_volume, duration)

    async def unduck(self, duration: float = 0.8) -> None:
        await self.fade_fn(self.pulse, self.sink, self._pre_duck_volume, duration)


def find_app(pulse: pulsectl.Pulse, name: str) -> pulsectl.PulseSinkInputInfo:
    sinks = pulse.sink_input_list()
    for s in sinks:
        if s.proplist.get("application.name") == name:
            return s
    print(f"Application '{name}' not found. Available sink inputs:")
    for s in sinks:
        app = s.proplist.get("application.name", "<unknown>")
        print(f"  {app}")

    # TODO: register event listener
    raise RuntimeError(f"Application {name} not found.")


STEP_INTERVAL = 0.02
import asyncio
import math


def linear_to_db(vol):
    return 20 * math.log10(max(vol, 1e-9))


def db_to_linear(db):
    return 10 ** (db / 20)


async def fade_db(pulse, sink_input, to_vol, duration=1.0):
    steps = int(duration // STEP_INTERVAL)
    from_vol = pulse.volume_get_all_chans(sink_input)
    from_db = linear_to_db(from_vol)
    to_db = linear_to_db(to_vol)
    for i in range(1, steps):
        db = from_db + (to_db - from_db) * (i / steps)
        pulse.volume_set_all_chans(sink_input, db_to_linear(db))
        await asyncio.sleep(STEP_INTERVAL)
    pulse.volume_set_all_chans(sink_input, to_vol)


async def fade_equal_power(pulse, sink_input, to_vol, duration=1.0):
    """good for cross-fades"""
    steps = int(duration // STEP_INTERVAL)
    from_vol = pulse.volume_get_all_chans(sink_input)

    for i in range(1, steps):
        t = i / steps  # 0.0 → 1.0
        angle = t * (math.pi / 2)
        weight = math.cos(angle) ** 2  # or use sin for the other source
        vol = from_vol * weight + to_vol * (1 - weight)
        pulse.volume_set_all_chans(sink_input, vol)
        await asyncio.sleep(STEP_INTERVAL)
    pulse.volume_set_all_chans(sink_input, to_vol)


async def fade_volume(
    pulse: pulsectl.Pulse,
    sink: pulsectl.PulseSinkInputInfo,
    target_volume: float,
    duration: float = 0.5,
):
    steps = max(10, int(duration // STEP_INTERVAL))
    current_volume = pulse.volume_get_all_chans(sink)
    step = (target_volume - current_volume) / steps
    print(current_volume)
    for _ in range(steps):
        pulse.volume_change_all_chans(sink, step)
        await asyncio.sleep(STEP_INTERVAL)
    pulse.volume_set_all_chans(sink, target_volume)


def ease_in_out(t):
    return 3 * t**2 - 2 * t**3  # smoothstep


async def fade_smooth(pulse, sink_input, to_vol, duration=1.0):
    steps = int(duration // STEP_INTERVAL)
    from_vol = pulse.volume_get_all_chans(sink_input)
    for i in range(1, steps):
        t = ease_in_out(i / steps)
        vol = from_vol + (to_vol - from_vol) * t
        pulse.volume_set_all_chans(sink_input, vol)
        await asyncio.sleep(STEP_INTERVAL)
    pulse.volume_set_all_chans(sink_input, to_vol)


async def fade_db_smooth(pulse, sink_input, to_vol, duration=1.0):
    steps = int(duration // STEP_INTERVAL)
    from_vol = pulse.volume_get_all_chans(sink_input)
    from_db = linear_to_db(from_vol)
    to_db = linear_to_db(to_vol)
    for i in range(1, steps):
        db = from_db + (to_db - from_db) * ease_in_out(i / steps)
        pulse.volume_set_all_chans(sink_input, db_to_linear(db))
        await asyncio.sleep(STEP_INTERVAL)
    pulse.volume_set_all_chans(sink_input, to_vol)


FADES = {
    "db": fade_db,
    "db_smooth": fade_db_smooth,
    "equal_power": fade_equal_power,
    "smooth": fade_smooth,
    "linear": fade_volume,
}


def platform_options(f):
    """Linux-specific CLI options."""
    f = click.option(
        "--fade", type=click.Choice(list(FADES)), default="db_smooth", show_default=True
    )(f)
    return f


class LinuxPlayer:

    def __init__(self, ducker: PulseDucker, tts_sink: str | None):
        self.ducker = ducker
        self._tts_args = ["-D", f"pulse:{tts_sink}"] if tts_sink else []

    async def play(self, file: pathlib.Path):
        await self.ducker.duck()

        proc = await asyncio.create_subprocess_exec(
            "aplay",
            *self._tts_args,
            str(file),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await proc.wait()
        await self.ducker.unduck()


import asyncio


@contextlib.asynccontextmanager
async def load_player_linux(
    player: str | None, fade: str = "", background_volume: float = 0.4
):
    async with asyncio.AsyncExitStack() as stack:
        if player:
            pulse = stack.enter_context(pulsectl.Pulse())
            sink = find_app(pulse, player)
            ducker = PulseDucker(pulse, sink, FADES[fade], background_volume)
            tts_mod = stack.enter_context(AudioSink(pulse, "TTS"))
            m = stack.enter_context(AudioSink(pulse, "Music"))
            stack.enter_async_context(link(pulse, src=sink, dst=m))
            tts_mod.volume(0.4)
            tts_sink = tts_mod.sink_name
        else:
            ducker = NoneDucker()
            tts_sink = None
        stack.push_async_callback(ducker.unduck)
        yield LinuxPlayer(ducker=ducker, tts_sink=tts_sink)


if __name__ == "__main__":
    import asyncio as _asyncio

    async def _main():
        pulse = pulsectl.Pulse("workout")
        brave = find_app(pulse, "Brave")
        # with Module(pulse, "Music") as m:
        # with link(brave, m) as l:
        #    print("linked.")
        for _ in range(10):
            await _asyncio.sleep(2)
            # pulse.sink_input_volume_set()
            # await fade_volume(pulse, brave, 0.3)
            # await fade_equal_power(pulse, brave, 0.3, 0.5)
            # await fade_smooth(pulse, brave, 0.3, 0.75)
            # await fade_db(pulse, brave, 0.3, 0.75)
            await fade_db_smooth(pulse, brave, 0.3, 0.75)
            # pulse.volume_set_all_chans(brave, 0.3)
            # m.volume(0.3)
            await _asyncio.sleep(2)
            # m.volume(1.0)
            await fade_volume(pulse, brave, 1.0)
            # pulse.volume_set_all_chans(brave, 1.0)

    _asyncio.run(_main())

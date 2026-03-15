#!/usr/bin/env python3

import subprocess

import pulsectl


class Module:
    def __init__(self, name: str) -> None:
        self._name = name
        self._id = ""
        self._sink = None

    @property
    def sink_name(self):
        return f"{self._name.lower()}_sink"

    @property
    def sink(self):
        return self._sink

    def __enter__(self):
        proc = subprocess.run(
            [
                "pactl",
                "load-module",
                "module-null-sink",
                f"sink_name={self.sink_name}",
                f"sink_properties=device.description={self._name}",
            ],
            stdout=subprocess.PIPE,
            check=True,
            encoding="utf-8",
        )
        self._id = proc.stdout.strip()
        p = pulsectl.Pulse()
        self._sink = next(
            iter(s for s in p.sink_list() if s.name == self.sink_name), None
        )
        if self._sink is None:
            raise RuntimeError(f"sink {self.sink_name} not found.")
        return self

    def __exit__(self, *_):
        subprocess.call(["pactl", "unload-module", self._id])


class LinkCM:
    def __init__(
        self,
        pulse: pulsectl.Pulse,
        src: pulsectl.PulseSinkInputInfo,
        dst: pulsectl.PulseSinkInfo,
    ):
        self.pulse = pulse
        self.src = src
        self.dst = dst
        self.original_sink: pulsectl.PulseSinkInputInfo | None = src.sink

    def __enter__(self):
        print(f"{self.src} -> {self.dst}")
        self.pulse.sink_input_move(self.src.index, self.dst.index)

    def __exit__(self, *_):
        if self.original_sink:
            self.pulse.sink_input_move(self.src.index, self.original_sink)


def link(src: pulsectl.PulseSinkInputInfo, dst: str = Module):
    p = pulsectl.Pulse("")

    print(f"Link {src} -> {dst}")
    return LinkCM(p, src, dst.sink)


def find_app(name: str) -> pulsectl.PulseSinkInputInfo:
    with pulsectl.Pulse("workout") as pulse:
        for s in pulse.sink_input_list():
            if s.proplist.get("application.name") == name:
                print(f"Found {name}: {s}")
                return s


import time

if __name__ == "__main__":
    brave = find_app("Brave")
    with Module("Music") as m:
        with link(brave, m) as l:
            print("linked.")
            time.sleep(50)

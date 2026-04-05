import asyncio

import tts
from workout.audio._linux import PulseDucker


class SpeechEngine:
    class Sentinel:
        pass

    _sentinel = Sentinel()

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        backend: tts.TTSBackend,
        music_player: PulseDucker | None = None,
        tts_sink_name: str | None = None,
    ):
        self._loop = loop
        self._backend = backend
        self._music_player = music_player
        self.queue: asyncio.Queue[tuple[str, float, bool]] = asyncio.Queue()
        self._task = asyncio.create_task(self._worker())
        self._sync = False
        self._playing = asyncio.Event()
        self._playing.set()
        self._paused_at: float | None = None
        self._tts_sink_name = ["-D", f"pulse:{tts_sink_name}"] if tts_sink_name else []

    async def _play_audio(self, path):
        proc = await asyncio.create_subprocess_exec(
            "aplay",
            *self._tts_sink_name,
            str(path),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await proc.wait()

    async def _worker(self):
        duck_duration = 0.8
        epoch = self._loop.time()
        while True:
            text, ts, sync = await self.queue.get()
            print(f"{ts}:{sync} ({epoch:.1f}) {text}")
            if text == self._sentinel:
                self.queue.task_done()
                break

            audio = tts.synthesize(text, self._backend)

            if sync:
                epoch = self._loop.time()
            delay = epoch + ts - self._loop.time() - duck_duration
            if delay > 0:
                await asyncio.sleep(delay)

            if not self._playing.is_set():
                paused_at = self._paused_at
                await self._playing.wait()
                if paused_at is not None:
                    epoch += self._loop.time() - paused_at
                    self._paused_at = None

            if self._music_player:
                await self._music_player.duck(duck_duration)
            else:
                await asyncio.sleep(duck_duration)
            start = self._loop.time()
            await self._play_audio(audio)
            end = self._loop.time()
            duration = end - start
            print(
                f"{start - epoch:.1f} ({ts}/{duration:.1f}, {self._loop.time():.1f}) {epoch:.1f} {text}"
            )
            if self._music_player:
                await self._music_player.unduck(duck_duration)
            else:
                await asyncio.sleep(duck_duration)

            self.queue.task_done()

    def sync(self) -> None:
        self._sync = True

    def pause(self) -> None:
        self._paused_at = self._loop.time()
        self._playing.clear()

    def resume(self) -> None:
        self._playing.set()

    async def say(self, text, timestamp: int = 0):
        await self.queue.put((text, timestamp, self._sync))
        self._sync = False

    async def stop(self):
        await self.queue.put((self._sentinel, 0, False))
        await self.queue.join()
        await self._task

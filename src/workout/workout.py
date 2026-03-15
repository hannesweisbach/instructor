#!/usr/bin/env python3

import asyncio
import json
import time

from typing import Protocol

import pydantic
import tts


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


class Engine(Protocol):
    async def say(self, text: str, timestamp: int) -> None: ...
    def sync(self, epoch: int) -> None: ...
    async def stop(self) -> None: ...


class PrintEngine:
    def __init__(self, *_):
        self._epoch = 0
        self._last = 0

    async def say(self, text: str, timestamp: int = 0) -> None:
        hours = self._epoch + timestamp
        secs = hours % 60
        hours = hours // 60
        min = hours % 60
        hours = hours // 60
        print(f"{hours:02d}:{min:02d}:{secs:02d}: {text}")

    def sync(self, epoch: int) -> None:
        self._epoch += self._last
        self._last = 0

    async def stop(self) -> None:
        pass

class SpeechEngine:
    class Sentinel:
        pass

    _sentinel = Sentinel()

    def __init__(self, loop):
        self._epoch = None
        self._loop = loop
        self._last_ts = 0
        self.queue: asyncio.Queue[tuple[str, float]] = asyncio.Queue()
        self._task = asyncio.create_task(self._worker())

    async def _play_audio(self, path):
        proc = await asyncio.create_subprocess_exec(
            "aplay",
            str(path),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await proc.wait()

    async def _worker(self):
        while True:
            text, ts = await self.queue.get()
            if text == self._sentinel:
                self.queue.task_done()
                break

            audio = tts.synthesize(text)
            await self._play_audio(audio)

            self.queue.task_done()

    async def say(self, text, timestamp):
        if self._epoch is None:
            self._epoch = self._loop.time()
        self._last_ts += timestamp
        await self.queue.put((text, timestamp))

    async def stop(self):
        await self.queue.put((self._sentinel, 0))
        await self.queue.join()
        await self._task


def merge_workout(exercise_db, workout_plan):
    """
    Combine workout order with exercise definitions.
    """
    merged = []
    missing = []
    for step in workout_plan:
        name = step["exercise"]

        if name not in exercise_db:
            missing.append(name)
            continue

        exercise = exercise_db[name].copy()

        # Override duration or repetitions if defined in workout
        timing = exercise.get("timing", {}).copy()

        if "duration_seconds" in step:
            timing["duration_seconds"] = step["duration_seconds"]

        if "repetitions" in step:
            timing["repetitions"] = step["repetitions"]

        exercise["timing"] = timing
        merged.append(exercise)

    for m in missing:
        print(f"  {m}")

    return merged


async def run_exercise(engine, exercise):
    engine.sync(asyncio.get_running_loop().time())
    timing = exercise["timing"]
    reps = timing.get("repetitions", 0)
    duration = timing.get("duration_seconds", 0)

    print(f"Exercise {exercise['name']}, r: {reps} d: {duration}")
    await engine.say(f"Next exercise. {exercise['name'].replace('_',' ')}")

    for line in exercise.get("explanation", []):
        print(f"  {line}")
        await engine.say(line)

    events = iter(timing.get("events", []))
    pause = timing.get("rep_interval_seconds", 0)
    for rep in range(reps):
        event = next(events, None)
        if event is not None and event.get("rep", 0) == rep:
            await engine.say(event["say"], rep * pause)
        else:
            await engine.say(str(rep + 1), rep * pause)

    if duration:
        await engine.say(f"Repeat exercise for {duration} seconds.")

    for event in events:
        t = event.get("t")
        if "say" in event:
            await engine.say(event["say"], t)
        if countdown := event.get("countdown", 0):
            for i in range(countdown, 0, -1):
                await engine.say(str(i), t)
                t += 1

    await engine.say("Stop.")

    await engine.say("Exercise complete.")


async def run_workout(workout):
    engine = SpeechEngine(asyncio.get_running_loop())
    engine = PrintEngine()
    await engine.say("Workout starting.")

    for exercise in workout:
        await run_exercise(engine, exercise)

    await engine.say("Workout complete. Well done.")

    await engine.stop()


def main():
    exercises = load_json("db/exercises.json")
    workout = load_json("db/workout.json")

    merged_workout = merge_workout(exercises, workout)

    asyncio.run(run_workout(merged_workout))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3

import asyncio
import contextlib
import functools

import click
import pulsectl

from schema import (
    ExcerciseDB,
    Exercise,
    SpeechCue,
    Workout,
    resolve_workout,
)
from audio import (
    MusicPlayer,
    fade_db,
    fade_db_smooth,
    fade_equal_power,
    fade_smooth,
    fade_volume,
    find_app,
    link,
    AudioSink,
)
import tts
from tts import Mimic3Backend, PiperBackend, TTSBackend


def print_workout(workout: list[list[SpeechCue]]) -> None:
    for exercise_cues in workout:
        for cue in exercise_cues:
            if cue.sync:
                continue
            click.echo(f"  {cue.timestamp:6.1f}  {cue.text}")
        click.echo()


def presynth_workout(workout: list[list[SpeechCue]], backend: TTSBackend) -> None:
    texts = {cue.text for ex in workout for cue in ex if cue.text and not cue.sync}
    total = len(texts)
    for i, text in enumerate(texts, 1):
        click.echo(f"  [{i}/{total}] {text}")
        tts.synthesize(text, backend)


async def play_workout(
    workout: list[list[SpeechCue]],
    backend: TTSBackend,
    player: MusicPlayer | None,
    tts_sink: str,
) -> None:
    loop = asyncio.get_running_loop()
    duck_duration = 0.8
    epoch = loop.time()
    tts_args = ["-D", f"pulse:{tts_sink}"] if tts_sink else []

    async def play_audio(path):
        proc = await asyncio.create_subprocess_exec(
            "aplay",
            *tts_args,
            str(path),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await proc.wait()

    for exercise_cues in workout:
        for cue in exercise_cues:
            if cue.sync:
                epoch = loop.time()
                continue
            if not cue.text:
                continue

            audio = tts.synthesize(cue.text, backend)
            delay = epoch + cue.timestamp - loop.time() - duck_duration
            if delay > 0:
                await asyncio.sleep(delay)

            if player:
                await player.duck(duck_duration)
            else:
                await asyncio.sleep(duck_duration)

            await play_audio(audio)

            if player:
                await player.unduck(duck_duration)
            else:
                await asyncio.sleep(duck_duration)


BACKENDS = {"piper": PiperBackend, "mimic3": Mimic3Backend}
FADES = {
    "db": fade_db,
    "db_smooth": fade_db_smooth,
    "equal_power": fade_equal_power,
    "smooth": fade_smooth,
    "linear": fade_volume,
}
MODES = ["print", "presynth", "speech"]


def load_exercise_db(path: str) -> ExcerciseDB:
    with open(path, "rb") as f:
        return ExcerciseDB.model_validate_json(f.read())


@click.group()
@click.option(
    "--exercises",
    type=click.Path(exists=True),
    default="db/exercises.json",
    show_default=True,
)
@click.pass_context
def cli(ctx: click.Context, exercises: str) -> None:
    ctx.ensure_object(dict)
    ctx.obj["exercise_db"] = load_exercise_db(exercises)


@cli.command("list-exercises")
@click.pass_context
def list_exercises(ctx: click.Context) -> None:
    """List all exercises in the exercise database."""
    db: ExcerciseDB = ctx.obj["exercise_db"]
    for key, ex in db.root.items():
        click.echo(f"  {key:30s}  {ex.name}")


def common_options(f):
    """Shared Click options."""
    f = click.option(
        "--mode",
        type=click.Choice(MODES),
        default="speech",
        show_default=True,
    )(f)
    f = click.option(
        "--presynth",
        "mode",
        flag_value="presynth",
        help="Shorthand for --mode presynth.",
    )(f)
    f = click.option(
        "--backend",
        type=click.Choice(list(BACKENDS)),
        default="piper",
        show_default=True,
    )(f)
    f = click.option(
        "--fade", type=click.Choice(list(FADES)), default="db_smooth", show_default=True
    )(f)
    f = click.option(
        "--music-player",
        default=None,
        help="Application name of the music player to duck.",
    )(f)
    f = click.option(
        "--background-volume",
        default=0.3,
        show_default=True,
        help="Ducked volume level (0.0–1.0).",
    )(f)
    return f


def dispatch_workout(
    mode: str,
    workout_cues: list[list[SpeechCue]],
    backend: str,
    fade: str,
    music_player: str | None,
    background_volume: float,
) -> None:
    if mode == "print":
        print_workout(workout_cues)
        return

    tts_backend = BACKENDS[backend]()

    if mode == "presynth":
        presynth_workout(workout_cues, tts_backend)
        return

    pulse = pulsectl.Pulse("workout")

    player: MusicPlayer | None = None
    sink = None
    if music_player:
        sink = find_app(pulse, music_player)
        if not sink:
            raise click.Abort()
        player = MusicPlayer(pulse, sink, FADES[fade], background_volume)

    async def _run() -> None:
        with AudioSink(pulse, "TTS") as tts_mod, AudioSink(pulse, "Music") as m, link(pulse, src=sink, dst=m):
            tts_mod.volume(0.4)
            try:
                await play_workout(workout_cues, tts_backend, player, tts_mod.sink_name)
            finally:
                if player:
                    await player.unduck()

    asyncio.run(_run())


@cli.command("run")
@common_options
@click.argument("workout_path", type=click.Path(exists=True), default="db/workout.json")
@click.pass_context
def run(
    ctx: click.Context,
    mode: str,
    backend: str,
    fade: str,
    music_player: str | None,
    background_volume: float,
    workout_path: str,
) -> None:
    """Run a workout."""
    exercise_db: ExcerciseDB = ctx.obj["exercise_db"]

    with open(workout_path, "rb") as f:
        workout = Workout.model_validate_json(f.read())

    workout_cues = resolve_workout(exercise_db, workout)
    dispatch_workout(mode, workout_cues, backend, fade, music_player, background_volume)


@cli.command("run-exercise")
@common_options
@click.argument("exercise_key")
@click.pass_context
def run_single_exercise(
    ctx: click.Context,
    mode: str,
    backend: str,
    fade: str,
    music_player: str | None,
    background_volume: float,
    exercise_key: str,
) -> None:
    """Run a single exercise by its key (e.g. dead_bug)."""
    exercise_db: ExcerciseDB = ctx.obj["exercise_db"]

    if exercise_key not in exercise_db.root:
        click.echo(f"Exercise '{exercise_key}' not found. Available exercises:")
        for key in exercise_db.root:
            click.echo(f"  {key}")
        raise click.Abort()

    workout = Workout(
        name="", description="", exercises=[Exercise(exercise=exercise_key)]
    )
    workout_cues = resolve_workout(exercise_db, workout)
    dispatch_workout(mode, workout_cues, backend, fade, music_player, background_volume)


if __name__ == "__main__":
    cli()

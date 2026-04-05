#!/usr/bin/env python3

import asyncio

import click
from schema import (
    ExcerciseDB,
    Exercise,
    SpeechCue,
    Workout,
    resolve_workout,
)
from workout.audio import platform_options, load_player, Player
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
    player: Player,
) -> None:
    loop = asyncio.get_running_loop()
    duck_duration = 0.8
    epoch = loop.time()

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

            await player.play(audio)


BACKENDS = {"piper": PiperBackend, "mimic3": Mimic3Backend}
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
    f = platform_options(f)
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
    music_player: str | None = None,
    background_volume: float = 0.3,
    fade: str = "db_smooth",
) -> None:
    if mode == "print":
        print_workout(workout_cues)
        return

    tts_backend = BACKENDS[backend]()

    if mode == "presynth":
        presynth_workout(workout_cues, tts_backend)
        return

    async def _run() -> None:
        async with load_player(music_player) as player:
            await play_workout(workout_cues, tts_backend, player)

    asyncio.run(_run())


@cli.command("run")
@common_options
@click.argument("workout_path", type=click.Path(exists=True), default="db/workout.json")
@click.pass_context
def run(
    ctx: click.Context,
    mode: str,
    backend: str,
    music_player: str | None,
    background_volume: float,
    workout_path: str,
    **platform_kwargs,
) -> None:
    """Run a workout."""
    exercise_db: ExcerciseDB = ctx.obj["exercise_db"]

    with open(workout_path, "rb") as f:
        workout = Workout.model_validate_json(f.read())

    workout_cues = resolve_workout(exercise_db, workout)
    dispatch_workout(
        mode,
        workout_cues,
        backend,
        music_player=music_player,
        background_volume=background_volume,
        **platform_kwargs,
    )


@cli.command("run-exercise")
@common_options
@click.argument("exercise_key")
@click.pass_context
def run_single_exercise(
    ctx: click.Context,
    mode: str,
    backend: str,
    music_player: str | None,
    background_volume: float,
    exercise_key: str,
    **platform_kwargs,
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
    dispatch_workout(
        mode,
        workout_cues,
        backend,
        music_player=music_player,
        background_volume=background_volume,
        **platform_kwargs,
    )


if __name__ == "__main__":
    cli()

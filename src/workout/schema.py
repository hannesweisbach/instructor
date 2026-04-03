#!/usr/bin/env python3

# pylint: disable=missing-class-docstring
from dataclasses import dataclass

from pydantic import BaseModel, Field, RootModel


class TimingEvent(BaseModel):
    t: float | int | None = Field(
        None,
        description="When this event fires (time-based exercises). "
        "float in [0.0, 1.0]: proportional position within duration. "
        "negative int: seconds from end (-10 = 10s before end). "
        "positive int: absolute seconds from start.",
    )
    rep: float | int | None = Field(
        None,
        description="When this event fires (rep-based exercises). "
        "float in [0.0, 1.0]: proportional position (0.0=first, 0.5=halfway, 1.0=last). "
        "negative int: end-relative (-1=last, -2=penultimate).",
    )
    say: str | None = Field(None, description="Text to speak")
    countdown: int | None = Field(None, description="Countdown length in seconds")


def resolve_t(t: float | int, duration: int) -> int:
    """Map a hybrid time address to an absolute second within the duration.

    Floats are scaled by duration: 0.5 → duration//2.
    Negative values: end-relative (-1 → last second = duration - 1,
    -5 → duration - 5, -10 → duration - 10).
    Positive ints: absolute pass-through.
    Zero maps to 0.
    """
    if isinstance(t, float):
        t = int(t * duration)
    if t < 0:
        return max(0, duration + t)
    return min(t, duration)


def resolve_rep(rep: float | int, total: int) -> int:
    """Map a hybrid rep address to a concrete 1-based rep number.

    Floats are scaled by total first: 0.5 → total//2, -0.5 → -total//2.
    Negative values (int or scaled float): end-relative (-1 → last, -2 → penultimate).
    Positive values (int or scaled float): absolute (1 → first).
    Zero maps to first rep.
    """
    if isinstance(rep, float):
        rep = int(rep * total)
    if rep < 0:
        return max(1, total + 1 + rep)
    return max(min(rep, total), 1)


class ExerciseTiming(BaseModel):
    events: list[TimingEvent]
    duration_seconds: int | None = None
    repetitions: int | None = None
    rep_interval_seconds: float = 0
    sides: int = 1
    side_switch_time: float = 4


class ExerciseDesc(BaseModel):
    name: str
    description: str
    explanation: list[str]
    timing: ExerciseTiming


class ExcerciseDB(RootModel[dict[str, ExerciseDesc]]):
    pass

class Exercise(BaseModel):
    exercise: str
    repetitions: int | None = None
    duration_seconds: int | None = None


class Workout(BaseModel):
    name: str
    description: str
    exercises: list[Exercise]

@dataclass
class SpeechCue:
    text: str
    timestamp: float = 0
    sync: bool = False


def exercise_cues(exercise: ExerciseDesc) -> list[SpeechCue]:
    """Generate a flat list of speech cues for an exercise.

    Expects all hybrid TimingEvent values to be resolved:
    rep values to positive ints, t values to absolute seconds.
    """
    result: list[SpeechCue] = []
    timing = exercise.timing
    reps = timing.repetitions or 0
    duration = timing.duration_seconds
    pause = timing.rep_interval_seconds

    result.append(SpeechCue(f"Next exercise: {exercise.name}"))
    for line in exercise.explanation:
        result.append(SpeechCue(line))

    for side in range(timing.sides):
        events = iter(timing.events)
        event = None
        result.append(SpeechCue("", sync=True))

        if side:
            result.append(SpeechCue("Switch sides."))
            t = timing.side_switch_time
        else:
            t = 0.0

        for rep in range(1, reps + 1):
            event = next(events, None) if event is None else event
            now = (rep - 1) * pause
            if event is not None and event.rep == rep:
                result.append(SpeechCue(f"{rep}: {event.say}", t + now))
                event = None
            else:
                result.append(SpeechCue(str(rep), t + now))

        if duration:
            result.append(SpeechCue(f"Repeat exercise for {duration} seconds."))
            for event in events:
                t += event.t
                if event.say:
                    result.append(SpeechCue(event.say, t))
                if event.countdown:
                    for i in range(event.countdown, 0, -1):
                        result.append(SpeechCue(str(i), t))
                        t += 1

    result.append(SpeechCue("Exercise complete."))
    return result


def resolve_workout(
    exercise_db: ExcerciseDB, workout: Workout
) -> list[list[SpeechCue]]:
    """Resolve a workout into speech cues per exercise.

    Deep-copies each exercise, applies per-step overrides (repetitions,
    duration), resolves hybrid addresses (floats, negative ints) for both
    rep and t values, then generates speech cues.
    """
    result = []
    missing = []
    for step in workout.exercises:
        if step.exercise not in exercise_db.root:
            missing.append(step.exercise)
            continue
        exercise = exercise_db.root[step.exercise].model_copy(deep=True)
        if step.duration_seconds is not None:
            exercise.timing.duration_seconds = step.duration_seconds
        if step.repetitions is not None:
            exercise.timing.repetitions = step.repetitions
        reps = exercise.timing.repetitions
        duration = exercise.timing.duration_seconds
        for ev in exercise.timing.events:
            if ev.rep is not None and reps:
                ev.rep = resolve_rep(ev.rep, reps)
            if ev.t is not None and duration:
                ev.t = resolve_t(ev.t, duration)
        result.append(exercise_cues(exercise))

    if missing:
        print(f"Missing exercises: {', '.join(missing)}")

    return result
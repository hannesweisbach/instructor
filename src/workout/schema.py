#!/usr/bin/env python3

# pylint: disable=missing-class-docstring
from dataclasses import dataclass

from pydantic import BaseModel, Field, RootModel


class TimingEvent(BaseModel):
    t: int | None = Field(None, description="Time in seconds from start of exercise")
    rep: int | None = Field(None, description="On which rep this event occurs")
    say: str | None = Field(None, description="Text to speak")
    countdown: int | None = Field(None, description="Countdown length in seconds")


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
    result = []
    missing = []
    for step in workout.exercises:
        if step.exercise not in exercise_db.root:
            missing.append(step.exercise)
            continue
        exercise = exercise_db.root[step.exercise]
        if step.duration_seconds is not None:
            exercise.timing.duration_seconds = step.duration_seconds
        if step.repetitions is not None:
            exercise.timing.repetitions = step.repetitions
        result.append(exercise_cues(exercise))

    if missing:
        print(f"Missing exercises: {', '.join(missing)}")

    return result
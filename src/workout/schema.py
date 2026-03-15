#!/usr/bin/env python3

# pylint: disable=missing-class-docstring
from pydantic import BaseModel, Field, RootModel


class TimingEvent(BaseModel):
    t: int | None = Field(None, description="Time in seconds from start of exercise")
    rep: int | None = Field(None, description="On which rep this event occurs")
    repetitions: int | None = None
    say: str | None = Field(None, description="Text to speak")
    countdown: int | None = Field(None, description="Countdown length in seconds")


class ExerciseTiming(BaseModel):
    events: list[TimingEvent]
    duration_seconds: int = 0
    rep_interval_seconds: int = 0


class ExerciseDesc(BaseModel):
    name: str
    explanation: list[str]
    timing: ExerciseTiming


class ExcerciseDB(RootModel[dict[str, ExerciseDesc]]):
    pass

class Exercise(BaseModel):
    exercise: str
    repetitions: int = 0
    duration_seconds: int = 0

class Workout(RootModel[list[Exercise]]):
    pass

if __name__ == "__main__":
    with open("db/exercises.json", "rb") as f:
        db = ExcerciseDB.model_validate_json(f.read())

    with open("db/workout.json", "rb") as f:
        db = Workout.model_validate_json(f.read())

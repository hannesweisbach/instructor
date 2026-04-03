from schema import (
    ExcerciseDB,
    Exercise,
    ExerciseDesc,
    ExerciseTiming,
    SpeechCue,
    TimingEvent,
    Workout,
    exercise_cues,
    resolve_rep,
    resolve_t,
    resolve_workout,
)


def make_exercise(
    name="Test Exercise",
    description="A test exercise.",
    explanation=None,
    events: list[TimingEvent] | None = None,
    duration_seconds=None,
    repetitions=None,
    rep_interval_seconds=0,
    sides=1,
    side_switch_time=4,
):
    return ExerciseDesc(
        name=name,
        description=description,
        explanation=explanation or [],
        timing=ExerciseTiming(
            events=events or [],
            duration_seconds=duration_seconds,
            repetitions=repetitions,
            rep_interval_seconds=rep_interval_seconds,
            sides=sides,
            side_switch_time=side_switch_time,
        ),
    )


class TestIntroAndOutro:
    def test_first_cue_announces_exercise(self):
        ex = make_exercise(name="Dead Bug")
        cues = exercise_cues(ex)
        assert cues[0] == SpeechCue("Next exercise: Dead Bug")

    def test_last_cue_is_exercise_complete(self):
        ex = make_exercise()
        cues = exercise_cues(ex)
        assert cues[-1] == SpeechCue("Exercise complete.")

    def test_explanation_lines_follow_intro(self):
        ex = make_exercise(explanation=["Lie on your back.", "Bend your knees."])
        cues = exercise_cues(ex)
        assert cues[1] == SpeechCue("Lie on your back.")
        assert cues[2] == SpeechCue("Bend your knees.")


class TestSync:
    def test_sync_cue_before_each_side(self):
        ex = make_exercise(
            sides=2,
            duration_seconds=30,
            events=[TimingEvent(t=0, say="Go.")],
        )
        cues = exercise_cues(ex)
        syncs = [c for c in cues if c.sync]
        assert len(syncs) == 2

    def test_single_side_has_one_sync(self):
        ex = make_exercise()
        cues = exercise_cues(ex)
        syncs = [c for c in cues if c.sync]
        assert len(syncs) == 1


class TestRepetitions:
    def test_rep_counting(self):
        ex = make_exercise(repetitions=3, rep_interval_seconds=2)
        cues = exercise_cues(ex)
        rep_cues = [c for c in cues if c.text in ("1", "2", "3")]
        assert len(rep_cues) == 3

    def test_rep_timestamps_spaced_by_interval(self):
        ex = make_exercise(repetitions=3, rep_interval_seconds=4)
        cues = exercise_cues(ex)
        rep_cues = [c for c in cues if c.text in ("1", "2", "3")]
        assert rep_cues[0].timestamp == 0
        assert rep_cues[1].timestamp == 4
        assert rep_cues[2].timestamp == 8

    def test_event_on_rep_overrides_count(self):
        ex = make_exercise(
            repetitions=3,
            rep_interval_seconds=2,
            events=[TimingEvent(rep=2, say="Halfway.")],
        )
        cues = exercise_cues(ex)
        rep_cues = [
            c
            for c in cues
            if not c.sync
            and c.text
            not in (
                "Next exercise: Test Exercise",
                "Exercise complete.",
                "",
            )
        ]
        assert rep_cues[0].text == "1"
        assert rep_cues[1].text == "2: Halfway."
        assert rep_cues[2].text == "3"

    def test_zero_reps_produces_no_rep_cues(self):
        ex = make_exercise(repetitions=0)
        cues = exercise_cues(ex)
        numbered = [c for c in cues if c.text.isdigit()]
        assert numbered == []


class TestDuration:
    def test_duration_announcement(self):
        ex = make_exercise(duration_seconds=30, events=[])
        cues = exercise_cues(ex)
        assert any(c.text == "Repeat exercise for 30 seconds." for c in cues)

    def test_no_duration_no_announcement(self):
        ex = make_exercise(duration_seconds=None, events=[])
        cues = exercise_cues(ex)
        assert not any("Repeat exercise" in c.text for c in cues)

    def test_timed_events_with_say(self):
        ex = make_exercise(
            duration_seconds=30,
            events=[
                TimingEvent(t=0, say="Begin."),
                TimingEvent(t=20, say="Almost done."),
            ],
        )
        cues = exercise_cues(ex)
        say_cues = [c for c in cues if c.text in ("Begin.", "Almost done.")]
        assert len(say_cues) == 2
        assert say_cues[0].timestamp == 0
        assert say_cues[1].timestamp == 20

    def test_countdown_generates_descending_cues(self):
        ex = make_exercise(
            duration_seconds=10,
            events=[TimingEvent(t=7, countdown=3)],
        )
        cues = exercise_cues(ex)
        countdown_cues = [c for c in cues if c.text in ("3", "2", "1")]
        assert len(countdown_cues) == 3
        assert countdown_cues[0].text == "3"
        assert countdown_cues[1].text == "2"
        assert countdown_cues[2].text == "1"
        assert countdown_cues[0].timestamp == 7
        assert countdown_cues[1].timestamp == 8
        assert countdown_cues[2].timestamp == 9


class TestSides:
    def test_two_sides_produces_switch_cue(self):
        ex = make_exercise(
            sides=2,
            duration_seconds=10,
            events=[TimingEvent(t=0, say="Go.")],
        )
        cues = exercise_cues(ex)
        assert any(c.text == "Switch sides." for c in cues)

    def test_single_side_no_switch(self):
        ex = make_exercise(sides=1)
        cues = exercise_cues(ex)
        assert not any(c.text == "Switch sides." for c in cues)

    def test_two_sides_rep_exercise_doubles_reps(self):
        ex = make_exercise(sides=2, repetitions=3, rep_interval_seconds=2)
        cues = exercise_cues(ex)
        rep_cues = [c for c in cues if c.text in ("1", "2", "3")]
        assert len(rep_cues) == 6

    def test_two_sides_rep_timestamps_side_0(self):
        ex = make_exercise(sides=2, repetitions=3, rep_interval_seconds=2, side_switch_time=5)
        cues = exercise_cues(ex)
        rep_cues = [c for c in cues if c.text in ("1", "2", "3")]
        # Side 0: base_time=0, reps at 0, 2, 4
        assert rep_cues[0].timestamp == 0
        assert rep_cues[1].timestamp == 2
        assert rep_cues[2].timestamp == 4

    def test_two_sides_rep_timestamps_side_1(self):
        """Side 1 timestamps reset to 0 — sync resets the epoch."""
        ex = make_exercise(sides=2, repetitions=3, rep_interval_seconds=2, side_switch_time=5)
        cues = exercise_cues(ex)
        rep_cues = [c for c in cues if c.text in ("1", "2", "3")]
        assert rep_cues[3].timestamp == 5
        assert rep_cues[4].timestamp == 7
        assert rep_cues[5].timestamp == 9

    def test_two_sides_duration_timestamps(self):
        """Events reused per side, timestamps reset. Side 1 starts from switch_time."""
        ex = make_exercise(
            sides=2,
            duration_seconds=30,
            side_switch_time=5,
            events=[
                TimingEvent(t=0, say="Begin."),
                TimingEvent(t=25, say="Almost."),
                TimingEvent(t=27, countdown=3),
            ],
        )
        cues = exercise_cues(ex)
        say_cues = [c for c in cues if c.text in ("Begin.", "Almost.")]
        assert len(say_cues) == 4
        # Side 0: t starts at 0
        assert say_cues[0].timestamp == 0
        assert say_cues[1].timestamp == 25
        # Side 1: t starts at switch_time=5, events accumulate from there
        assert say_cues[2].timestamp == 5
        assert say_cues[3].timestamp == 30

    def test_two_sides_each_get_duration_announcement(self):
        ex = make_exercise(sides=2, duration_seconds=20, events=[
            TimingEvent(t=0, say="Go."),
        ])
        cues = exercise_cues(ex)
        dur_cues = [c for c in cues if "Repeat exercise" in c.text]
        assert len(dur_cues) == 2

    def test_switch_cue_only_on_side_gt_0(self):
        ex = make_exercise(sides=3, duration_seconds=10, events=[
            TimingEvent(t=0, say="Go."),
        ])
        cues = exercise_cues(ex)
        switch_cues = [c for c in cues if c.text == "Switch sides."]
        assert len(switch_cues) == 2


class TestResolveRep:
    def test_float_zero_is_first(self):
        assert resolve_rep(0.0, 10) == 1

    def test_float_one_is_last(self):
        assert resolve_rep(1.0, 10) == 10

    def test_float_half_is_middle(self):
        assert resolve_rep(0.5, 10) == 5
        assert resolve_rep(0.5, 20) == 10

    def test_float_half_odd_total(self):
        assert resolve_rep(0.5, 9) == 4

    def test_negative_minus_one_is_last(self):
        assert resolve_rep(-1, 10) == 10

    def test_negative_minus_two_is_penultimate(self):
        assert resolve_rep(-2, 10) == 9

    def test_negative_minus_three(self):
        assert resolve_rep(-3, 20) == 18

    def test_positive_int_passthrough(self):
        assert resolve_rep(5, 10) == 5

    def test_negative_clamps_to_one(self):
        assert resolve_rep(-10, 3) == 1

    def test_float_clamps_to_bounds(self):
        assert resolve_rep(0.0, 1) == 1
        assert resolve_rep(1.0, 1) == 1


class TestResolveT:
    def test_positive_int_passthrough(self):
        assert resolve_t(15, 30) == 15

    def test_zero_is_start(self):
        assert resolve_t(0, 30) == 0

    def test_negative_one_is_last_second(self):
        assert resolve_t(-1, 30) == 29

    def test_negative_five(self):
        assert resolve_t(-5, 45) == 40

    def test_negative_ten(self):
        assert resolve_t(-10, 45) == 35

    def test_negative_clamps_to_zero(self):
        assert resolve_t(-50, 10) == 0

    def test_positive_clamps_to_duration(self):
        assert resolve_t(100, 30) == 30

    def test_float_half_is_middle(self):
        assert resolve_t(0.5, 30) == 15

    def test_float_zero_is_start(self):
        assert resolve_t(0.0, 30) == 0

    def test_float_one_is_end(self):
        assert resolve_t(1.0, 30) == 30


class TestResolveWorkoutTimeAddressing:
    """Test that resolve_workout resolves hybrid t addresses before generating cues."""

    def test_negative_t_resolved(self):
        db = make_db({"ex": make_exercise(
            name="Ex",
            duration_seconds=30,
            events=[
                TimingEvent(t=0, say="Begin."),
                TimingEvent(t=-10, say="Ten seconds."),
                TimingEvent(t=-5, countdown=5),
            ],
        )})
        workout = make_workout(Exercise(exercise="ex"))
        cues = resolve_workout(db, workout)[0]
        ten_sec = [c for c in cues if "Ten seconds" in c.text]
        assert len(ten_sec) == 1
        assert ten_sec[0].timestamp == 20

    def test_t_scales_with_duration_override(self):
        db = make_db({"ex": make_exercise(
            name="Ex",
            duration_seconds=30,
            events=[
                TimingEvent(t=0, say="Hold."),
                TimingEvent(t=-10, say="Ten seconds."),
                TimingEvent(t=-5, countdown=5),
            ],
        )})
        workout = make_workout(Exercise(exercise="ex", duration_seconds=60))
        cues = resolve_workout(db, workout)[0]
        ten_sec = [c for c in cues if "Ten seconds" in c.text]
        assert ten_sec[0].timestamp == 50

    def test_resolve_does_not_mutate_db(self):
        db = make_db({"ex": make_exercise(
            name="Ex",
            duration_seconds=30,
            events=[TimingEvent(t=-10, say="Ten seconds.")],
        )})
        workout = make_workout(Exercise(exercise="ex"))
        resolve_workout(db, workout)
        assert db.root["ex"].timing.events[0].t == -10


class TestResolveWorkoutRepAddressing:
    """Test that resolve_workout resolves hybrid rep addresses before generating cues."""

    def test_float_event_at_halfway(self):
        db = make_db({"ex": make_exercise(
            name="Ex",
            repetitions=10,
            rep_interval_seconds=2,
            events=[TimingEvent(rep=0.5, say="Halfway.")],
        )})
        workout = make_workout(Exercise(exercise="ex"))
        cues = resolve_workout(db, workout)[0]
        halfway = [c for c in cues if "Halfway" in c.text]
        assert len(halfway) == 1
        assert halfway[0].text == "5: Halfway."

    def test_negative_event_last_rep(self):
        db = make_db({"ex": make_exercise(
            name="Ex",
            repetitions=8,
            rep_interval_seconds=2,
            events=[TimingEvent(rep=-1, say="Rest.")],
        )})
        workout = make_workout(Exercise(exercise="ex"))
        cues = resolve_workout(db, workout)[0]
        rest = [c for c in cues if "Rest" in c.text]
        assert len(rest) == 1
        assert rest[0].text == "8: Rest."

    def test_negative_event_penultimate(self):
        db = make_db({"ex": make_exercise(
            name="Ex",
            repetitions=10,
            rep_interval_seconds=2,
            events=[TimingEvent(rep=-2, say="One more.")],
        )})
        workout = make_workout(Exercise(exercise="ex"))
        cues = resolve_workout(db, workout)[0]
        one_more = [c for c in cues if "One more" in c.text]
        assert len(one_more) == 1
        assert one_more[0].text == "9: One more."

    def test_events_scale_with_override(self):
        """Events using hybrid addressing adapt when reps are overridden."""
        db = make_db({"ex": make_exercise(
            name="Ex",
            repetitions=10,
            rep_interval_seconds=2,
            events=[
                TimingEvent(rep=0.0, say="Begin."),
                TimingEvent(rep=0.5, say="Halfway."),
                TimingEvent(rep=-1, say="Done."),
            ],
        )})
        workout = make_workout(Exercise(exercise="ex", repetitions=20))
        cues = resolve_workout(db, workout)[0]
        begin = [c for c in cues if "Begin" in c.text]
        halfway = [c for c in cues if "Halfway" in c.text]
        done = [c for c in cues if "Done" in c.text]
        assert begin[0].text == "1: Begin."
        assert halfway[0].text == "10: Halfway."
        assert done[0].text == "20: Done."

    def test_resolve_does_not_mutate_db(self):
        """Deep copy ensures the original db exercises keep hybrid rep values."""
        db = make_db({"ex": make_exercise(
            name="Ex",
            repetitions=10,
            rep_interval_seconds=2,
            events=[TimingEvent(rep=0.5, say="Halfway.")],
        )})
        workout = make_workout(Exercise(exercise="ex"))
        resolve_workout(db, workout)
        assert db.root["ex"].timing.events[0].rep == 0.5


class TestMinimalExercise:
    def test_no_reps_no_duration_no_events(self):
        ex = make_exercise()
        cues = exercise_cues(ex)
        texts = [c.text for c in cues if not c.sync]
        assert texts == ["Next exercise: Test Exercise", "Exercise complete."]


def make_db(exercises: dict[str, ExerciseDesc]) -> ExcerciseDB:
    return ExcerciseDB.model_validate(exercises)


def make_workout(*steps: Exercise) -> Workout:
    return Workout(name="Test", description="", exercises=list(steps))


class TestResolveWorkout:
    def test_single_exercise(self):
        ex = make_exercise(name="Push Up")
        db = make_db({"push_up": ex})
        workout = make_workout(Exercise(exercise="push_up"))
        result = resolve_workout(db, workout)
        assert len(result) == 1
        assert result[0][0] == SpeechCue("Next exercise: Push Up")

    def test_multiple_exercises(self):
        db = make_db({
            "a": make_exercise(name="A"),
            "b": make_exercise(name="B"),
        })
        workout = make_workout(
            Exercise(exercise="a"),
            Exercise(exercise="b"),
        )
        result = resolve_workout(db, workout)
        assert len(result) == 2
        assert result[0][0].text == "Next exercise: A"
        assert result[1][0].text == "Next exercise: B"

    def test_missing_exercise_skipped(self):
        db = make_db({"a": make_exercise(name="A")})
        workout = make_workout(
            Exercise(exercise="a"),
            Exercise(exercise="missing"),
        )
        result = resolve_workout(db, workout)
        assert len(result) == 1

    def test_duration_override(self):
        ex = make_exercise(name="Plank", duration_seconds=60, events=[
            TimingEvent(t=0, say="Hold."),
        ])
        db = make_db({"plank": ex})
        workout = make_workout(Exercise(exercise="plank", duration_seconds=30))
        result = resolve_workout(db, workout)
        dur_cues = [c for c in result[0] if "Repeat exercise" in c.text]
        assert dur_cues[0].text == "Repeat exercise for 30 seconds."

    def test_repetitions_override(self):
        ex = make_exercise(name="Squat", repetitions=10, rep_interval_seconds=2)
        db = make_db({"squat": ex})
        workout = make_workout(Exercise(exercise="squat", repetitions=5))
        result = resolve_workout(db, workout)
        rep_cues = [c for c in result[0] if c.text.isdigit()]
        assert len(rep_cues) == 5

    def test_no_override_keeps_defaults(self):
        ex = make_exercise(name="Squat", repetitions=3, rep_interval_seconds=2)
        db = make_db({"squat": ex})
        workout = make_workout(Exercise(exercise="squat"))
        result = resolve_workout(db, workout)
        rep_cues = [c for c in result[0] if c.text.isdigit()]
        assert len(rep_cues) == 3

    def test_all_missing_returns_empty(self):
        db = make_db({})
        workout = make_workout(Exercise(exercise="nope"))
        result = resolve_workout(db, workout)
        assert result == []

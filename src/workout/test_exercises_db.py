import json
import re
from pathlib import Path

import pytest
from schema import ExcerciseDB

DB_PATH = Path(__file__).resolve().parents[2] / "db" / "exercises.json"

# Pairs of keys that are intentionally similar (not duplicates).
# Each tuple is sorted alphabetically so order doesn't matter when comparing.
KNOWN_SIMILAR_PAIRS: set[tuple[str, str]] = {
    ("prone_t_raise", "prone_y_raise"),  # different arm angles
    ("side_lying_top_leg_circles", "standing_leg_circles"),  # different positions
}


def _normalise_pair(a: str, b: str) -> tuple[str, str]:
    return (min(a, b), max(a, b))


def _load_raw() -> dict:
    with open(DB_PATH) as f:
        return json.load(f)


class TestJsonValidity:
    def test_file_exists(self):
        assert DB_PATH.exists(), f"exercises database not found at {DB_PATH}"

    def test_validates_against_schema(self):
        db = ExcerciseDB.model_validate_json(DB_PATH.read_bytes())
        assert len(db.root) > 0

    def test_keys_are_snake_case(self):
        data = _load_raw()
        for key in data:
            assert re.fullmatch(r"[a-z][a-z0-9]*(_[a-z0-9]+)*", key), (
                f"key {key!r} is not snake_case"
            )

    def test_no_empty_explanations(self):
        data = _load_raw()
        for key, ex in data.items():
            assert len(ex["explanation"]) > 0, (
                f"{key!r} has an empty explanation list"
            )

    def test_every_exercise_has_timing_events(self):
        data = _load_raw()
        for key, ex in data.items():
            assert len(ex["timing"]["events"]) > 0, (
                f"{key!r} has no timing events"
            )


class TestNoDuplicates:
    def test_no_duplicate_names(self):
        data = _load_raw()
        names: dict[str, str] = {}
        for key, ex in data.items():
            name = ex["name"]
            assert name not in names, (
                f"duplicate name {name!r}: keys {names[name]!r} and {key!r}"
            )
            names[name] = key

    def test_no_similar_descriptions(self, similarity_threshold: float = 0.65):
        data = _load_raw()
        items = list(data.items())
        duplicates = []
        for i, (k1, v1) in enumerate(items):
            words1 = set(v1["description"].lower().split())
            for k2, v2 in items[i + 1 :]:
                words2 = set(v2["description"].lower().split())
                union = words1 | words2
                if not union:
                    continue
                overlap = len(words1 & words2) / len(union)
                pair = _normalise_pair(k1, k2)
                if overlap >= similarity_threshold and pair not in KNOWN_SIMILAR_PAIRS:
                    duplicates.append((k1, k2, overlap))
        assert duplicates == [], (
            "exercises with suspiciously similar descriptions:\n"
            + "\n".join(
                f"  {a!r} <-> {b!r} ({sim:.0%})" for a, b, sim in duplicates
            )
            + "\nIf these are intentional, add them to KNOWN_SIMILAR_PAIRS."
        )

    def test_no_similar_explanations(self, similarity_threshold: float = 0.55):
        data = _load_raw()
        items = list(data.items())
        duplicates = []
        for i, (k1, v1) in enumerate(items):
            steps1 = set(v1["explanation"])
            for k2, v2 in items[i + 1 :]:
                steps2 = set(v2["explanation"])
                union = steps1 | steps2
                if not union:
                    continue
                overlap = len(steps1 & steps2) / len(union)
                pair = _normalise_pair(k1, k2)
                if overlap >= similarity_threshold and pair not in KNOWN_SIMILAR_PAIRS:
                    duplicates.append((k1, k2, overlap))
        assert duplicates == [], (
            "exercises with suspiciously similar explanations:\n"
            + "\n".join(
                f"  {a!r} <-> {b!r} ({sim:.0%})" for a, b, sim in duplicates
            )
            + "\nIf these are intentional, add them to KNOWN_SIMILAR_PAIRS."
        )

    def test_known_pairs_still_exist(self):
        """Ensure skip-list entries refer to keys that actually exist."""
        data = _load_raw()
        for a, b in KNOWN_SIMILAR_PAIRS:
            assert a in data, f"KNOWN_SIMILAR_PAIRS references missing key {a!r}"
            assert b in data, f"KNOWN_SIMILAR_PAIRS references missing key {b!r}"


class TestRepAddressing:
    def test_rep_values_are_valid_type(self):
        data = _load_raw()
        for key, ex in data.items():
            for ev in ex["timing"]["events"]:
                if "rep" not in ev:
                    continue
                r = ev["rep"]
                assert isinstance(r, (int, float)), (
                    f"{key!r}: rep={r!r} is not int or float"
                )

    def test_float_reps_in_unit_range(self):
        data = _load_raw()
        for key, ex in data.items():
            for ev in ex["timing"]["events"]:
                if "rep" not in ev:
                    continue
                r = ev["rep"]
                if isinstance(r, float):
                    assert 0.0 <= r <= 1.0, (
                        f"{key!r}: float rep={r} outside [0.0, 1.0]"
                    )

    def test_negative_int_reps_are_valid(self):
        data = _load_raw()
        for key, ex in data.items():
            for ev in ex["timing"]["events"]:
                if "rep" not in ev:
                    continue
                r = ev["rep"]
                if isinstance(r, int) and r < 0:
                    total = ex["timing"].get("repetitions")
                    if total is not None:
                        assert abs(r) <= total, (
                            f"{key!r}: rep={r} exceeds total={total}"
                        )


class TestTimeAddressing:
    def test_t_values_are_valid_type(self):
        data = _load_raw()
        for key, ex in data.items():
            for ev in ex["timing"]["events"]:
                if "t" not in ev:
                    continue
                t = ev["t"]
                assert isinstance(t, (int, float)), (
                    f"{key!r}: t={t!r} is not int or float"
                )

    def test_float_t_in_unit_range(self):
        data = _load_raw()
        for key, ex in data.items():
            for ev in ex["timing"]["events"]:
                if "t" not in ev:
                    continue
                t = ev["t"]
                if isinstance(t, float):
                    assert 0.0 <= t <= 1.0, (
                        f"{key!r}: float t={t} outside [0.0, 1.0]"
                    )

    def test_negative_int_t_within_duration(self):
        data = _load_raw()
        for key, ex in data.items():
            for ev in ex["timing"]["events"]:
                if "t" not in ev:
                    continue
                t = ev["t"]
                if isinstance(t, int) and t < 0:
                    dur = ex["timing"].get("duration_seconds")
                    if dur is not None:
                        assert abs(t) <= dur, (
                            f"{key!r}: t={t} exceeds duration={dur}"
                        )

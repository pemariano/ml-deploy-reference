"""
tests/src/storage/test_unit_champion_handler.py — Unit tests for the champion pointer.

Run with:
    uv run pytest tests/src/storage/test_unit_champion_handler.py -v
"""

from src.storage.champion_handler import ChampionPointer


class TestChampionPointer:
    def test_given_a_full_pointer_when_converting_to_json_and_back_then_it_is_unchanged(
        self,
    ):
        pointer = ChampionPointer(
            version="3",
            key="models/v3/model.joblib",
            run_id="run-abc",
            metric_name="roc_auc",
            metric_value=0.93,
        )

        assert ChampionPointer.from_json(pointer.to_json()) == pointer

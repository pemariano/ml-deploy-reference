"""
tests/src/model/test_unit_dataset.py — Unit tests for the synthetic dataset.

Run with:
    uv run pytest tests/src/model/test_unit_dataset.py -v
"""

import numpy as np

from src.model import dataset as dataset_module


class TestBuildDataset:
    def test_given_a_seed_when_building_the_dataset_then_splits_it_into_train_and_test(
        self,
    ):
        data = dataset_module.build_dataset(seed=0)

        assert data.X_train.shape == (210, dataset_module.N_FEATURES)
        assert data.X_test.shape == (90, dataset_module.N_FEATURES)
        assert data.y_train.shape == (210,)
        assert data.y_test.shape == (90,)

    def test_given_the_same_seed_when_building_the_dataset_twice_then_returns_identical_data(
        self,
    ):
        first = dataset_module.build_dataset(seed=3)
        second = dataset_module.build_dataset(seed=3)

        np.testing.assert_array_equal(first.X_train, second.X_train)
        np.testing.assert_array_equal(first.y_test, second.y_test)

    def test_given_different_seeds_when_building_the_dataset_then_returns_different_data(
        self,
    ):
        first = dataset_module.build_dataset(seed=1)
        second = dataset_module.build_dataset(seed=2)

        assert not np.array_equal(first.X_train, second.X_train)

    def test_given_a_seed_when_building_the_dataset_then_both_classes_are_in_both_sets(
        self,
    ):
        data = dataset_module.build_dataset(seed=0)

        assert set(np.unique(data.y_train)) == {0, 1}
        assert set(np.unique(data.y_test)) == {0, 1}

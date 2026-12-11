"""
tests/src/mlops/test_unit_experiment_runner.py — Unit tests for the experiment runner.

Run with:
    uv run pytest tests/src/mlops/test_unit_experiment_runner.py -v
"""

from unittest.mock import create_autospec

import pytest

from src.mlops import run_experiments as run_experiments_module
from src.mlops.mlflow_handler import LoggedRun, MlflowHandler
from src.mlops.run_experiments import ExperimentRunner


@pytest.fixture
def handler():
    mock = create_autospec(MlflowHandler, instance=True)
    counter = iter(range(1, 100))

    def fake_log_run(**kwargs):
        number = next(counter)
        return LoggedRun(run_id=f"run-{number}", version=str(number))

    mock.log_run.side_effect = fake_log_run
    return mock


@pytest.fixture
def runner(handler):
    return ExperimentRunner(mlflow_handler=handler)


def logged_params(handler):
    """Hyperparameters of every run that was logged, in order."""
    return [call.kwargs["params"] for call in handler.log_run.call_args_list]


class TestRun:
    def test_given_n_runs_when_running_then_logs_each_candidate_and_returns_the_run_ids(
        self, runner, handler
    ):
        run_ids = runner.run(n_runs=3, seed=0)

        assert run_ids == ["run-1", "run-2", "run-3"]
        calls = [call.kwargs for call in handler.log_run.call_args_list]
        assert [call["run_name"] for call in calls] == [
            "candidate-0",
            "candidate-1",
            "candidate-2",
        ]
        for call in calls:
            assert set(call["metrics"]) == {"roc_auc", "accuracy"}
            assert call["sample_input"].shape == (210, 4)

    def test_given_n_runs_when_running_then_logs_a_fitted_model_trained_with_the_logged_params(
        self, runner, handler
    ):
        runner.run(n_runs=3, seed=0)

        for call in handler.log_run.call_args_list:
            model = call.kwargs["model"]
            params = call.kwargs["params"]
            assert model.C == params["C"]
            assert model.class_weight == params["class_weight"]
            assert hasattr(model, "coef_")

    def test_given_the_same_seed_when_running_twice_then_samples_the_same_hyperparameters(
        self, runner, handler
    ):
        runner.run(n_runs=3, seed=7)
        first = logged_params(handler)
        handler.log_run.reset_mock()

        runner.run(n_runs=3, seed=7)

        assert logged_params(handler) == first

    def test_given_different_seeds_when_running_then_samples_different_hyperparameters(
        self, runner, handler
    ):
        runner.run(n_runs=3, seed=1)
        first = logged_params(handler)
        handler.log_run.reset_mock()

        runner.run(n_runs=3, seed=2)

        assert logged_params(handler) != first

    def test_given_many_runs_when_running_then_hyperparameters_are_inside_the_search_space(
        self, runner, handler
    ):
        runner.run(n_runs=20, seed=0)

        low, high = run_experiments_module.C_LOG10_RANGE
        for params in logged_params(handler):
            assert 10**low <= params["C"] <= 10**high
            assert params["class_weight"] in run_experiments_module.CLASS_WEIGHT_CHOICES

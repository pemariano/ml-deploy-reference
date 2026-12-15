"""
tests/src/model/test_unit_classifier_model.py — Unit tests for the classifier functions.

Run with:
    uv run pytest tests/src/model/test_unit_classifier_model.py -v
"""

from unittest.mock import create_autospec

import numpy as np
from sklearn.linear_model import LogisticRegression

from src.model import classifier_model as classifier_module
from src.model.dataset import build_dataset
from src.storage.champion_handler import ChampionModel, ChampionPointer


def fake_estimator(*, probabilities):
    """A model that answers with fixed probabilities, so the expected values are exact."""
    estimator = create_autospec(LogisticRegression, instance=True)
    estimator.predict_proba.return_value = np.array(probabilities)
    return estimator


class TestFitClassifier:
    def test_given_hyperparameters_when_fitting_then_returns_a_model_fitted_with_them(
        self,
    ):
        data = build_dataset(seed=0)

        model = classifier_module.fit_classifier(
            X=data.X_train, y=data.y_train, C=0.5, class_weight="balanced"
        )

        assert model.n_features_in_ == data.X_train.shape[1]
        assert model.C == 0.5
        assert model.class_weight == "balanced"
        assert model.max_iter == classifier_module.MAX_ITER


class TestEvaluateClassifier:
    def test_given_known_probabilities_when_evaluating_then_returns_the_exact_metrics(
        self,
    ):
        model = fake_estimator(
            probabilities=[[0.9, 0.1], [0.4, 0.6], [0.6, 0.4], [0.1, 0.9]]
        )

        metrics = classifier_module.evaluate_classifier(
            model=model, X=np.zeros((4, 4)), y=np.array([0, 0, 1, 1])
        )

        assert metrics == {"roc_auc": 0.75, "accuracy": 0.5}
        assert all(type(value) is float for value in metrics.values())


class TestPredict:
    def test_given_features_when_predicting_then_returns_class_rounded_probability_and_version(
        self,
    ):
        estimator = fake_estimator(probabilities=[[0.123457, 0.876543]])
        estimator.predict.return_value = np.array([1])
        champion = ChampionModel(
            estimator=estimator,
            pointer=ChampionPointer(version="7", key="models/v7/model.joblib"),
        )

        result = classifier_module.predict(
            champion=champion, features=[1.0, 2.0, 3.0, 4.0]
        )

        assert result == {"prediction": 1, "probability": 0.8765, "model_version": "7"}
        np.testing.assert_array_equal(
            estimator.predict_proba.call_args.args[0], [[1.0, 2.0, 3.0, 4.0]]
        )

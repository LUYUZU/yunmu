import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler

from ml_models.data_collector import BehaviorDataCollector
from ml_models.posture_predictor import MLPostureClassifier
from ml_models.trainer import PostureTrainer
from utils.feature_extractor import FEATURE_NAMES, batch_extract_features, extract_features


class FeatureTests(unittest.TestCase):
    def test_vectorized_features_match_existing_feature_schema(self):
        axes = np.random.default_rng(42).normal(size=(100, 6))
        keys = ('accel_x', 'accel_y', 'accel_z', 'gyro_x', 'gyro_y', 'gyro_z')
        samples = [dict(zip(keys, row)) for row in axes]
        np.testing.assert_allclose(batch_extract_features(samples),
                                   np.array([extract_features(*row) for row in axes]))
        self.assertEqual(batch_extract_features([]).shape, (0, 13))


class PredictorTests(unittest.TestCase):
    def classifier(self, probabilities=None, classes=None):
        with patch.object(MLPostureClassifier, '_load_latest_model'):
            classifier = MLPostureClassifier()
        if probabilities is not None:
            model = Mock()
            model.classes_ = np.array(classes)
            model.predict_proba.side_effect = lambda data: np.tile(probabilities, (len(data), 1))
            classifier.model = model
            classifier.scaler = StandardScaler().fit(np.zeros((2, 13)))
            classifier.model_loaded = True
            classifier.model_info = {'model_type': 'test_model'}
        return classifier

    def test_class_columns_are_mapped_by_model_classes(self):
        classifier = self.classifier([0.1, 0.9], [0, 4])
        result = classifier.predict(0, 0, 9.8)
        self.assertEqual(result['posture_type'], 'running')
        self.assertAlmostEqual(result['probabilities']['running'], 0.9)
        self.assertEqual(result['probabilities']['lying'], 0)
        classifier.model.predict.assert_not_called()

    def test_batch_uses_one_inference_and_matches_single_results(self):
        classifier = self.classifier([0.1, 0.9], [0, 4])
        result = classifier.batch_predict([{'accel_z': 9.8}] * 20)
        self.assertEqual(len(result), 20)
        self.assertTrue(all(row['posture_type'] == 'running' for row in result))
        classifier.model.predict_proba.assert_called_once()
        self.assertEqual(classifier.batch_predict([]), [])

    def test_low_confidence_returns_the_actual_fallback(self):
        classifier = self.classifier([0.2] * 5, list(range(5)))
        result = classifier.predict(0, 0, 9.8, 3, 0, 0)
        self.assertTrue(result['fallback_used'])
        self.assertEqual(result['posture_type'], 'running')
        self.assertEqual(result['posture_type'], result['fallback_posture'])
        self.assertEqual(result['model_type'], 'rule_based')
        self.assertEqual(result['ml_posture'], 'standing')
        self.assertEqual(result['probabilities']['running'], result['confidence'])

    def test_invalid_values_are_rejected_before_inference(self):
        with self.assertRaises(ValueError):
            self.classifier().predict(0, np.nan, 9.8)

    def test_failed_reload_keeps_previous_model_and_scaler(self):
        classifier = self.classifier([0.1, 0.9], [0, 4])
        original_model, original_scaler = classifier.model, classifier.scaler
        with tempfile.TemporaryDirectory() as directory:
            classifier.model_dir = Path(directory)
            (classifier.model_dir / 'bad.pkl').touch()
            with patch('ml_models.posture_predictor.joblib.load', side_effect=ValueError('bad artifact')):
                with self.assertRaises(ValueError):
                    classifier.load_model('bad')
        self.assertIs(classifier.model, original_model)
        self.assertIs(classifier.scaler, original_scaler)


class TrainingTests(unittest.TestCase):
    def test_saved_scaler_matches_training_split_and_round_trip(self):
        rng = np.random.default_rng(42)
        X = rng.normal(size=(100, 13))
        y = np.repeat([0, 4], 50)
        X[y == 4] += 10
        X_train, _, _, _ = train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            trainer = PostureTrainer(directory)
            results = trainer.train(X, y, n_estimators=5)
            np.testing.assert_allclose(trainer.scaler.mean_, X_train.mean(axis=0))
            self.assertEqual(results['cv_samples'], results['train_samples'])
            self.assertEqual(np.array(results['confusion_matrix']).shape, (5, 5))
            expected = trainer.predict(X)[1]
            trainer.save_model('posture_test')
            loaded = PostureTrainer(directory)
            loaded.load_model('posture_test')
            np.testing.assert_allclose(loaded.predict(X)[1], expected)
            with patch.object(MLPostureClassifier, '_load_latest_model'):
                classifier = MLPostureClassifier()
            classifier.model_dir = Path(directory)
            classifier.load_model('posture_test')
            self.assertEqual(classifier.get_model_info()['feature_count'], len(FEATURE_NAMES))

    def test_buffer_flush_persists_each_sample_once(self):
        with tempfile.TemporaryDirectory() as directory:
            collector = BehaviorDataCollector(directory)
            for i in range(51):
                collector.add_sample(0, 0, 9.8, 0, 0, 0, posture='standing', timestamp=i)
            collector.flush()
            raw = json.loads((Path(directory) / 'raw_behavior_data.json').read_text(encoding='utf-8'))
            labeled = json.loads((Path(directory) / 'labeled_behavior_data.json').read_text(encoding='utf-8'))
            self.assertEqual(len(raw), 51)
            self.assertEqual(len(labeled), 51)
            self.assertEqual(raw[0]['timestamp'], 0)
            self.assertEqual(len(BehaviorDataCollector(directory).get_training_data()[1]), 51)


if __name__ == '__main__':
    unittest.main()

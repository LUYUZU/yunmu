"""CPU 微基准，使用固定随机数与内存模型，不读写项目数据或已有模型。"""
import argparse
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.preprocessing import StandardScaler

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml_models.posture_predictor import MLPostureClassifier
from models.step_counter import _moving_average
from utils.feature_extractor import batch_extract_features, extract_features


def measure(operation, repeats):
    operation()
    durations = []
    for _ in range(repeats):
        start = perf_counter()
        operation()
        durations.append((perf_counter() - start) * 1000)
    return median(durations)


def compare(reference, optimized, repeats):
    before, after = measure(reference, repeats), measure(optimized, repeats)
    return {'reference_ms': round(before, 3), 'optimized_ms': round(after, 3),
            'speedup': round(before / after, 2)}


class InMemoryClassifier(MLPostureClassifier):
    def _load_latest_model(self):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', type=int, default=4000)
    parser.add_argument('--repeats', type=int, default=5)
    parser.add_argument('--batch-size', type=int, default=128)
    args = parser.parse_args()
    if min(args.samples, args.repeats, args.batch_size) < 1 or args.batch_size > args.samples:
        parser.error('参数须为正整数，batch-size 须不大于 samples')
    rng = np.random.default_rng(42)
    axes = rng.normal(size=(args.samples, 6))
    keys = ('accel_x', 'accel_y', 'accel_z', 'gyro_x', 'gyro_y', 'gyro_z')
    samples = [dict(zip(keys, row)) for row in axes]
    reference_features = lambda: np.asarray([extract_features(*row) for row in axes])
    optimized_features = lambda: batch_extract_features(samples)
    np.testing.assert_allclose(reference_features(), optimized_features())

    values, window = axes[:, 0].tolist(), 25
    reference_average = lambda: [float(np.mean(values[max(0, i - window + 1):i + 1]))
                                 for i in range(len(values))]
    optimized_average = lambda: _moving_average(values, window)
    np.testing.assert_allclose(reference_average(), optimized_average(), atol=1e-12)

    features = optimized_features()
    scaler = StandardScaler().fit(features)
    # 合成类别仅用于测量计算开销，不评估识别效果。
    labels = np.arange(args.samples) % 5
    model = RandomForestClassifier(n_estimators=50, max_depth=8, random_state=42, n_jobs=1)
    model.fit(scaler.transform(features), labels)
    classifier = InMemoryClassifier()
    classifier.model, classifier.scaler, classifier.model_loaded = model, scaler, True
    classifier.confidence_threshold = 0.0
    batch = samples[:args.batch_size]

    def reference_inference():
        results = []
        for sample in batch:
            row = extract_features(*(sample[key] for key in keys)).reshape(1, -1)
            scaled = scaler.transform(row)
            model.predict(scaled)
            results.append(model.predict_proba(scaled)[0])
        return np.asarray(results)

    def optimized_inference():
        return np.asarray([list(result['probabilities'].values())
                           for result in classifier.batch_predict(batch)])

    np.testing.assert_allclose(reference_inference(), optimized_inference())
    print(json.dumps({
        'samples': args.samples, 'batch_size': args.batch_size, 'repeats': args.repeats,
        'batch_features': compare(reference_features, optimized_features, args.repeats),
        'moving_average': compare(reference_average, optimized_average, args.repeats),
        'batch_inference': compare(reference_inference, optimized_inference, args.repeats),
    }, indent=2))


if __name__ == '__main__':
    main()

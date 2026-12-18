import unittest
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from models.step_counter import StepCounter, _moving_average
from models.step_alert import StepAlert
from utils.sensor_data import normalize_accel_samples, resolve_step_timestamps


class StepCounterTests(unittest.TestCase):
    def counter(self):
        return StepCounter(filter_window=1)

    def signal(self):
        return [0.0, 2.0, 0.0] * 12, (np.arange(36) / 3).tolist()

    def test_regular_gait_has_timestamps_and_cadence(self):
        values, times = self.signal()
        result = self.counter().count_steps(values, times, 'walking')
        self.assertEqual(result['total_steps'], 12)
        self.assertEqual(len(result['step_times']), 12)
        self.assertAlmostEqual(result['step_frequency'], 60.0)

    def test_broad_peak_counts_once(self):
        result = self.counter().count_steps([0, 2, 2, 2, 2, 0], list(range(6)))
        self.assertEqual(result['total_steps'], 1)

    def test_single_sample_requests_keep_cadence_between_events(self):
        values, times = self.signal()
        counter = self.counter()
        events = [result for value, time in zip(values, times)
                  if (result := counter.count_steps([value], [time]))['total_steps']]
        self.assertEqual(len(events), 12)
        self.assertEqual(events[0]['step_frequency'], 0.0)
        for event in events[1:]:
            self.assertAlmostEqual(event['step_frequency'], 60.0)

    def test_reset_allows_a_new_measurement_session(self):
        counter = self.counter()
        values, times = self.signal()
        counter.count_steps(values, times)
        counter.reset()
        self.assertEqual(counter.count_steps(values, times)['total_steps'], 12)

    def test_overlapping_windows_and_retries_count_each_event_once(self):
        values, times = self.signal()
        counter = self.counter()
        first = counter.count_steps(values[:17], times[:17])
        second = counter.count_steps(values[10:], times[10:])
        retry = counter.count_steps(values, times)
        self.assertEqual(first['total_steps'] + second['total_steps'], 12)
        self.assertEqual(second['cumulative_steps'], 12)
        self.assertEqual(retry['total_steps'], 0)
        self.assertEqual(retry['cumulative_steps'], 12)

    def test_peak_on_window_boundary_is_deferred_and_recovered(self):
        counter = self.counter()
        self.assertEqual(counter.count_steps([0, 2], [0, 0.5])['total_steps'], 0)
        self.assertEqual(counter.count_steps([0], [1.0])['step_times'], [0.5])

    def test_filtering_is_consistent_across_single_sample_chunks(self):
        values = [0.0, 0.0, 0.0, 3.0, 0.0, 0.0, 0.0, 0.0] * 10
        times = (np.arange(len(values)) / 10).tolist()
        expected = StepCounter(filter_window=3).count_steps(values, times)['total_steps']
        counter = StepCounter(filter_window=3)
        actual = sum(counter.count_steps([value], [time])['total_steps']
                     for value, time in zip(values, times))
        self.assertGreater(expected, 0)
        self.assertEqual(actual, expected)

    def test_lying_and_static_signal_do_not_count(self):
        values, times = self.signal()
        self.assertEqual(self.counter().count_steps(values, times, 'lying')['total_steps'], 0)
        self.assertEqual(self.counter().count_steps([2] * 10, list(range(10)))['total_steps'], 0)

    def test_invalid_time_series_does_not_mutate_counter(self):
        counter = self.counter()
        for values, times in [([], []), ([1, 2], [1]), ([1, 2], [1, 1]),
                              ([1, 2], [2, 1]), ([1, np.nan], [1, 2])]:
            with self.subTest(values=values, times=times), self.assertRaises(ValueError):
                counter.count_steps(values, times)
        self.assertEqual(counter.total_steps, 0)

    def test_concurrent_retries_do_not_duplicate(self):
        counter = self.counter()
        values, times = self.signal()
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(lambda _: counter.count_steps(values, times), range(8)))
        self.assertEqual(sum(result['total_steps'] for result in results), 12)
        self.assertEqual(counter.total_steps, 12)

    def test_moving_average_matches_causal_reference(self):
        values = np.random.default_rng(42).normal(size=100)
        for window in (1, 3, 5, 120):
            expected = [np.mean(values[max(0, i - window + 1):i + 1]) for i in range(len(values))]
            np.testing.assert_allclose(_moving_average(values, window), expected, atol=1e-12)

    def test_timestamp_resolution_preserves_measurement_times(self):
        samples = normalize_accel_samples([{'ay': 1, 'az': 0, 'timestamp': 0},
                                           {'ay': 0, 'az': 0, 'timestamp': 0.1}])
        self.assertEqual(samples[0]['az'], 0)
        self.assertEqual(resolve_step_timestamps({}, samples), ([0.0, 0.1], 'provided'))
        times, source = resolve_step_timestamps({'timestamp': 10, 'sample_rate_hz': 10}, [{}, {}])
        self.assertEqual(source, 'sample_rate')
        np.testing.assert_allclose(times, [9.9, 10])


class StepAlertTests(unittest.TestCase):
    def test_baselines_are_isolated_by_device(self):
        alert = StepAlert()
        alert.update_baseline([100] * 12, 'cow')
        alert.update_baseline([1000] * 12, 'sheep')
        self.assertFalse(alert.check_anomaly(100, animal_id='cow')['is_anomaly'])
        self.assertTrue(alert.check_anomaly(100, animal_id='sheep')['is_anomaly'])
        self.assertEqual(alert.check_anomaly(100, animal_id='new')['reason'], '基线未建立')
        self.assertEqual(alert.get_alert_summary('cow')['total_alerts'], 0)
        self.assertEqual(alert.get_alert_summary('sheep')['total_alerts'], 1)

    def test_constant_and_zero_history_are_valid_baselines(self):
        alert = StepAlert()
        alert.update_baseline([0] * 10)
        self.assertFalse(alert.check_anomaly(0)['is_anomaly'])
        self.assertTrue(alert.check_anomaly(100)['is_anomaly'])
        self.assertGreaterEqual(alert.lower_bound, 0)


if __name__ == '__main__':
    unittest.main()

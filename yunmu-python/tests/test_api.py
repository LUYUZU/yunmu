"""使用 Flask 测试客户端，不连接 Java、MQTT、LLM 或项目数据文件。"""
import importlib
import unittest
from unittest.mock import patch

from behavior import create_behavior_pipeline
from ml_models.posture_predictor import MLPostureClassifier
from models.step_alert import StepAlert
from models.step_counter import StepCounter, DailyStepTracker


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch('ml_models.data_collector.BehaviorDataCollector'), \
                patch.object(MLPostureClassifier, '_load_latest_model'), patch('signal.signal'):
            cls.service = importlib.import_module('app')
        cls.service.app.config['TESTING'] = True
        cls.service.data_collector = None

    def setUp(self):
        self.service.step_counters.clear()
        self.service.device_data.clear()
        self.service.device_step_history.clear()
        self.service.device_last_cumulative_steps.clear()
        self.service.step_alert = StepAlert()
        self.service.daily_tracker = DailyStepTracker()
        self.service.behavior_pipeline = create_behavior_pipeline()
        self.client = self.service.app.test_client()
        self.headers = {'X-API-Token': self.service.API_TOKEN}

    def post(self, path, body):
        return self.client.post(path, json=body, headers=self.headers)

    def test_behavior_legacy_fields_and_response_are_compatible(self):
        response = self.post('/api/predict/behavior', {'animal_id': 'cow', 'accel_data': [{'az': 9.8}]})
        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(result['behavior'], 'standing')
        self.assertEqual(result['data_modality'], 'accel')
        self.assertTrue({'jaw_movement_rate', 'chewing_count', 'sound_intensity', 'activity_level'}
                        <= result['features'].keys())

    def test_new_envelope_and_missing_modality(self):
        response = self.post('/api/predict/behavior', {'modalities': {'sound': [0, 0, 0]}})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['behavior'], 'unknown')
        self.assertEqual(response.get_json()['modalities_used'], ['sound'])

    def test_invalid_behavior_payloads_return_400(self):
        for body in ({}, {'accel_data': [{'az': float('nan')}]},
                     {'accel_data': [{'az': None}]}, {'accel_data': [{}]}, {'modalities': []},
                     {'modalities': {'vision': [1]}},
                     {'accel_data': [], 'modalities': {'accel': []}}, [1]):
            with self.subTest(body=body):
                self.assertEqual(self.post('/api/predict/behavior', body).status_code, 400)

    def test_step_retry_and_overlapping_windows_are_idempotent(self):
        self.service.step_counters['cow'] = StepCounter(filter_window=1)
        payload = {'animal_id': 'cow', 'accel_data': [{'ay': v} for v in [0, 2, 0] * 4],
                   'timestamps': [i / 3 for i in range(12)]}
        first = self.post('/api/count/steps', payload)
        retry = self.post('/api/count/steps', payload)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.get_json()['steps'], 4)
        self.assertEqual(first.get_json()['timestamp_source'], 'provided')
        self.assertEqual(retry.get_json()['steps'], 0)
        self.assertEqual(retry.get_json()['cumulative_steps'], 4)

    def test_step_api_marks_assumed_sample_rate(self):
        response = self.post('/api/count/steps', {'accel_data': [{'ay': 0}, {'ay': 1}, {'ay': 0}],
                                                'timestamp': '2026-12-18T12:00:00+00:00'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['timestamp_source'], 'assumed_1hz')

    def test_invalid_step_timestamps_return_400(self):
        payload = {'accel_data': [{'ay': 0}, {'ay': 1}], 'timestamps': [1, 1]}
        self.assertEqual(self.post('/api/count/steps', payload).status_code, 400)

    def test_device_anomaly_uses_previous_device_history(self):
        for i in range(12):
            response = self.post('/api/device/data', {'device_id': 'cow', 'steps': i * 100})
            self.assertEqual(response.status_code, 200)
        new_device = self.post('/api/device/data', {'device_id': 'sheep', 'steps': 0}).get_json()
        self.assertEqual(new_device['anomaly']['reason'], '基线未建立')
        high = self.post('/api/device/data', {'device_id': 'cow', 'steps': 3000}).get_json()
        self.assertTrue(high['anomaly']['is_anomaly'])
        self.assertEqual(high['anomaly']['normal_range'], [98.5, 101.5])
        summary = self.client.get('/api/alert/summary?device_id=sheep', headers=self.headers).get_json()
        self.assertEqual(summary['alert_summary']['total_alerts'], 0)

    def test_capabilities_require_auth_and_only_advertise_registered_modalities(self):
        self.assertEqual(self.client.get('/api/algorithms/capabilities').status_code, 401)
        result = self.client.get('/api/algorithms/capabilities', headers=self.headers).get_json()
        self.assertEqual(set(result['modalities']), {'accel', 'sound'})

    def test_public_ml_api_uses_same_rule_fallback(self):
        response = self.client.post('/api/ml/predict', json={'accel_z': 9.8, 'gyro_x': 3})
        self.assertEqual(response.status_code, 200)
        result = response.get_json()['result']
        self.assertEqual(result['posture_type'], 'running')
        self.assertTrue(result['fallback_used'])

    def test_device_and_public_prediction_reject_invalid_sensor_values(self):
        invalid = {'accel_x': 0, 'accel_y': 0, 'accel_z': float('nan')}
        self.assertEqual(self.post('/api/device/data', {'device_id': 'cow', **invalid}).status_code, 400)
        self.assertEqual(self.client.post('/api/ml/predict', json=invalid).status_code, 400)


if __name__ == '__main__':
    unittest.main()

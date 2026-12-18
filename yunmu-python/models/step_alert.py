# models/step_alert.py - 步数异常预警模块
import numpy as np
from typing import Dict, List  # 确保导入
import logging
import threading

logger = logging.getLogger(__name__)


class StepAlert:
    """按设备保存 IQR 基线，历史值应使用相同采样间隔。"""

    def __init__(self, history_days: int = 10):
        self.step_history = []
        self.alert_history = []
        self.history_days = history_days
        self.q1 = self.q3 = self.iqr = self.lower_bound = self.upper_bound = 0
        self._baselines = {}
        self._lock = threading.RLock()

    def update_baseline(self, steps: List[int], animal_id: str = None):
        if len(steps) < 10:
            with self._lock:
                self._baselines.pop(animal_id, None)
            return
        steps_array = np.asarray(steps, dtype=float)
        if steps_array.ndim != 1 or not np.isfinite(steps_array).all() or (steps_array < 0).any():
            raise ValueError('步数基线须为有限非负数序列')
        q1, q3 = np.percentile(steps_array, [25, 75])
        iqr = q3 - q1
        # 恒定历史也属于有效基线，保留最小容差以容纳整数计数波动。
        spread = max(float(iqr), 1.0)
        baseline = (float(q1), float(q3), float(iqr),
                    max(0.0, float(q1 - 1.5 * spread)), float(q3 + 1.5 * spread))
        with self._lock:
            self._baselines[animal_id] = baseline
            if animal_id is None:
                self.q1, self.q3, self.iqr, self.lower_bound, self.upper_bound = baseline

    def check_anomaly(self, current_steps: int, timestamp: float = None,
                      animal_id: str = None) -> Dict:
        with self._lock:
            baseline = self._baselines.get(animal_id)
        if baseline is None:
            return {'is_anomaly': False, 'reason': '基线未建立'}

        _, _, _, lower, upper = baseline
        is_anomaly = bool(current_steps < lower or current_steps > upper)
        severity = self._calculate_severity(current_steps, baseline)

        result = {
            'is_anomaly': is_anomaly,
            'current_steps': int(current_steps),
            'normal_range': [lower, upper],
            'severity': severity,
            'timestamp': timestamp,
            'animal_id': animal_id
        }

        if is_anomaly:
            with self._lock:
                self.alert_history.append(result)

        return result

    def _calculate_severity(self, steps: int, baseline=None) -> str:
        q1, q3, _, lower, upper = baseline or (
            self.q1, self.q3, self.iqr, self.lower_bound, self.upper_bound)
        if steps < lower:
            deviation = (lower - steps) / (q1 or 1)
        else:
            deviation = (steps - upper) / (q3 or 1)

        if deviation > 2.0:
            return 'critical'
        elif deviation > 1.0:
            return 'warning'
        else:
            return 'info'

    def get_alert_summary(self, animal_id: str = None) -> Dict:
        with self._lock:
            alerts = [a for a in self.alert_history if animal_id is None or a['animal_id'] == animal_id]
            baseline = self._baselines.get(animal_id)
            ranges = {key: list(b[3:]) for key, b in self._baselines.items() if key is not None}
        severity_counts = {'critical': 0, 'warning': 0, 'info': 0}
        for alert in alerts:
            severity_counts[alert.get('severity', 'info')] += 1

        return {
            'total_alerts': len(alerts),
            'severity_distribution': severity_counts,
            'current_normal_range': list(baseline[3:]) if baseline else [0.0, 0.0],
            'device_normal_ranges': ranges,
            'latest_alerts': alerts[-5:]
        }

    def get_frontend_alert_data(self, animal_id: str = None) -> Dict:
        summary = self.get_alert_summary(animal_id)
        lower, upper = summary['current_normal_range']
        return {
            'has_anomaly': summary['total_alerts'] > 0,
            'current_bound': {'lower': lower, 'upper': upper},
            'device_normal_ranges': summary['device_normal_ranges'],
            'alert_count': summary['total_alerts']
        }

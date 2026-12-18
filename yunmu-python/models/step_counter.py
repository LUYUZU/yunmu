# models/step_counter.py - 步数统计模块
import numpy as np
from typing import Dict, List, Tuple
import logging
import threading

logger = logging.getLogger(__name__)

# -----------------------------------------------------------------------------
# 工具函数（纯函数，无状态）
# -----------------------------------------------------------------------------


def _moving_average(data: List[float], window: int) -> List[float]:
    """O(N) 因果滑动平均，序列开头使用已有样本。"""
    values = np.asarray(data, dtype=float)
    indices = np.arange(len(values))
    starts = np.maximum(0, indices - window + 1)
    sums = np.concatenate(([0.0], np.cumsum(values)))
    return ((sums[indices + 1] - sums[starts]) / (indices + 1 - starts)).tolist()


def _estimate_angular_accel(accel: List[float], timestamps: List[float]) -> List[float]:
    """加速度变化率的经验代理量，并非陀螺仪实测角加速度。"""
    angular_accel = []
    for i in range(len(accel) - 1):
        dt = timestamps[i + 1] - timestamps[i]
        if dt > 0:
            accel_rate = (accel[i + 1] - accel[i]) / dt
            angular_accel.append(abs(accel_rate) * 0.5)
        else:
            angular_accel.append(0.0)
    if len(angular_accel) < len(accel):
        angular_accel.append(angular_accel[-1] if angular_accel else 0.0)
    return angular_accel


def _detect_steps_in_batch(
    accel_filtered: List[float],
    timestamps: List[float],
    gyro_accel: List[float],
    posture: str,
    accel_threshold: float = 0.3,
    gyro_threshold: float = 0.5,
    min_step_interval: float = 0.15,
    last_step_time: float = float('-inf'),
    evaluated_until: float = float('-inf'),
) -> Tuple[int, List[float], float]:
    """正向局部峰值计步，同一平台只计一次，并保留规律步态。"""
    if posture == 'lying':
        return 0, [], 0.0

    step_times = []
    for i in range(1, len(accel_filtered) - 1):
        value, ts = accel_filtered[i], timestamps[i]
        if ts <= evaluated_until or ts - last_step_time < min_step_interval:
            continue
        is_peak = value > accel_filtered[i - 1] and value >= accel_filtered[i + 1]
        change = max(gyro_accel[i - 1:i + 1])
        if is_peak and value >= accel_threshold and change >= gyro_threshold:
            step_times.append(ts)
            last_step_time = ts

    frequency = 60.0 / float(np.mean(np.diff(step_times))) if len(step_times) > 1 else 0.0
    return len(step_times), step_times, frequency


# -----------------------------------------------------------------------------
# StepCounter — 线程安全的全局步数累加器
# -----------------------------------------------------------------------------


class StepCounter:
    """设备级连续窗口计步，时间戳使用秒。状态仅保存在当前进程。"""

    def __init__(self, accel_threshold: float = 0.3, gyro_threshold: float = 0.5,
                 min_step_interval: float = 0.15, filter_window: int = 5):
        if (not np.isfinite([accel_threshold, gyro_threshold, min_step_interval]).all()
                or min(accel_threshold, gyro_threshold, min_step_interval) < 0
                or not isinstance(filter_window, int) or filter_window < 1):
            raise ValueError('计步阈值须为有限非负数，滤波窗口须为正整数')
        self.accel_threshold = accel_threshold
        self.gyro_threshold = gyro_threshold
        self.min_step_interval = min_step_interval
        self.filter_window = filter_window

        # 全局步数（跨多次调用累加）
        self._lock = threading.Lock()
        self.total_steps = 0
        self.last_processed_timestamp = float('-inf')
        self._last_step_timestamp = float('-inf')
        self._evaluated_until = float('-inf')
        self._tail_accel = []
        self._tail_timestamps = []

    def set_posture(self, posture: str):
        """姿态联动（留空，行为已整合到 count_steps）"""
        pass

    def count_steps(self, accel_y: List[float], timestamps: List[float],
                    posture: str = 'standing') -> Dict:
        """只累计新样本中的峰值，保留尾部上下文以检测跨窗口峰值。"""
        values = np.asarray(accel_y, dtype=float)
        times = np.asarray(timestamps, dtype=float)
        if (values.ndim != 1 or times.ndim != 1 or len(values) != len(times)
                or not len(values) or not np.isfinite(values).all()
                or not np.isfinite(times).all() or np.any(np.diff(times) <= 0)):
            raise ValueError('加速度和秒级时间戳须等长、非空、有限，时间戳须严格递增')

        with self._lock:
            new_mask = times > self.last_processed_timestamp
            step_times, step_freq = [], 0.0
            if new_mask.any():
                combined_values = self._tail_accel + values[new_mask].tolist()
                combined_times = self._tail_timestamps + times[new_mask].tolist()
                filtered = _moving_average(combined_values, self.filter_window)
                change = _estimate_angular_accel(filtered, combined_times)
                _, step_times, step_freq = _detect_steps_in_batch(
                    filtered, combined_times, change, posture,
                    self.accel_threshold, self.gyro_threshold, self.min_step_interval,
                    self._last_step_timestamp, self._evaluated_until)
                if step_times and np.isfinite(self._last_step_timestamp):
                    cadence_times = [self._last_step_timestamp] + step_times
                    step_freq = 60.0 / float(np.mean(np.diff(cadence_times)))
                self.total_steps += len(step_times)
                if step_times:
                    self._last_step_timestamp = step_times[-1]
                # 最后一个样本等待下一包的右邻居，卧地样本则全部跳过。
                if posture == 'lying':
                    self._evaluated_until = combined_times[-1]
                elif len(combined_times) >= 2:
                    self._evaluated_until = combined_times[-2]
                self.last_processed_timestamp = combined_times[-1]
                tail_size = self.filter_window + 2
                self._tail_accel = combined_values[-tail_size:]
                self._tail_timestamps = combined_times[-tail_size:]
            cumulative = self.total_steps

        return {
            'success': True,
            'total_steps': len(step_times),
            'cumulative_steps': cumulative,
            'step_frequency': step_freq,
            'walking_distance': len(step_times) * 0.6,
            'activity_level': _determine_activity_level(len(step_times)),
            'step_times': step_times,
        }

    def reset(self):
        """手动重置计数器（测试用）"""
        with self._lock:
            self.total_steps = 0
            self.last_processed_timestamp = float('-inf')
            self._last_step_timestamp = float('-inf')
            self._evaluated_until = float('-inf')
            self._tail_accel.clear()
            self._tail_timestamps.clear()


def _determine_activity_level(step_count: int) -> str:
    if step_count < 500:
        return 'low'
    elif step_count < 2000:
        return 'medium'
    return 'high'


# -----------------------------------------------------------------------------
# DailyStepTracker — 每日步数追踪
# -----------------------------------------------------------------------------


class DailyStepTracker:
    """每日步数追踪（线程安全）"""

    def __init__(self):
        self._lock = threading.Lock()
        self.daily_steps: Dict[str, int] = {}
        self.current_date: str = None
        self.current_steps: int = 0

    def add_steps(self, steps: int) -> Dict:
        import datetime
        today = datetime.datetime.now().strftime('%Y-%m-%d')

        with self._lock:
            if self.current_date != today:
                if self.current_date:
                    self.daily_steps[self.current_date] = self.current_steps
                self.current_date = today
                self.current_steps = 0

            if steps > 0:
                self.current_steps += steps

            return {
                'date': today,
                'steps_today': self.current_steps,
                'total_steps': self.current_steps
            }

    def get_daily_summary(self) -> Dict:
        import datetime
        date = datetime.datetime.now().strftime('%Y-%m-%d')

        with self._lock:
            steps = self.current_steps if date == self.current_date \
                else self.daily_steps.get(date, 0)

        goal = 10000
        return {
            'date': date,
            'steps': steps,
            'goal': goal,
            'completion': min(steps / goal * 100, 100),
            'status': 'achieved' if steps >= goal else 'in_progress'
        }

    def get_weekly_summary(self) -> Dict:
        import datetime
        weekly_data = {}
        today = datetime.datetime.now()

        with self._lock:
            for i in range(7):
                date = (today - datetime.timedelta(days=i)).strftime('%Y-%m-%d')
                steps = self.daily_steps.get(date, 0)
                if date == self.current_date:
                    steps = self.current_steps
                weekly_data[date] = steps
            total = sum(weekly_data.values())

        return {
            'weekly_data': weekly_data,
            'total_steps': total,
            'average_daily': total / 7 if total > 0 else 0
        }

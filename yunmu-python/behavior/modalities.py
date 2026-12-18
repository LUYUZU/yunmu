"""现有 CPU 规则算法。音频输入为音量或能量序列，分数未经概率校准。"""
import numpy as np

from utils.sensor_data import normalize_accel_samples, normalize_sound_samples
from .contracts import ModalityResult


class AccelAdapter:
    name = 'accel'
    description = '加速度和可选陀螺仪窗口，使用运动强度规则'

    def analyze(self, payload):
        samples = normalize_accel_samples(payload)
        if not samples:
            return None
        axes = np.asarray([[s[k] for k in ('ax', 'ay', 'az', 'gx', 'gy', 'gz')]
                           for s in samples])
        magnitudes = np.linalg.norm(axes[:, :3], axis=1)
        avg_mag = float(magnitudes.mean())
        avg_gyro = float(np.linalg.norm(axes[:, 3:], axis=1).mean())
        activity = float(magnitudes.std())
        if avg_gyro > 2.0 or activity > 3.5:
            behavior, confidence = 'running', 0.85
        elif avg_gyro > 0.6 or activity > 1.2:
            behavior, confidence = 'walking', 0.8
        elif avg_mag < 9.0 and avg_gyro < 0.3:
            behavior, confidence = 'lying', 0.75
        else:
            behavior, confidence = 'standing', 0.75
        return ModalityResult(behavior, confidence, {
            'avg_accel_magnitude': avg_mag, 'avg_gyro_magnitude': avg_gyro,
            'activity_level': activity,
        }, sample_count=len(samples))


class SoundAdapter:
    name = 'sound'
    description = '音量或能量序列的阈值峰值规则，提供采食辅助证据'

    def analyze(self, payload):
        samples = normalize_sound_samples(payload)
        if not samples:
            return None
        values = np.asarray(samples)
        intensity = float(values.mean())
        std = float(values.std())
        count = 0
        if len(values) >= 3 and std > 0:
            above = values > intensity + 0.5 * std
            count = int(np.count_nonzero(above & ~np.r_[False, above[:-1]]))
        # 保留旧字段的每样本比例定义，尚不能解释为每秒咀嚼次数。
        ratio = count / len(values)
        feeding = intensity > 0.3 and ratio > 0.05
        return ModalityResult('feeding' if feeding else None, 0.8 if feeding else 0.0, {
            'jaw_movement_rate': ratio, 'chewing_count': count, 'sound_intensity': intensity,
        }, sample_count=len(values))

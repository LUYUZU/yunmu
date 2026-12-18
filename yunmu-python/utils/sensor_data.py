"""HTTP 边界的数据归一化，保留零值并拒绝非有限或不完整的样本。"""
from datetime import datetime
import math


def finite_number(value):
    if isinstance(value, bool):
        raise ValueError('传感器数据不能是布尔值')
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('传感器数据必须是有限数值') from exc
    if not math.isfinite(number):
        raise ValueError('传感器数据必须是有限数值')
    return number


def normalize_accel_samples(payload):
    if payload is None:
        return []
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, (list, tuple)):
        raise ValueError('accel_data 须为样本列表或样本对象')
    samples = []
    aliases = {
        'ax': ('accel_x', 'x'), 'ay': ('accel_y', 'y'), 'az': ('accel_z', 'z'),
        'gx': ('gyro_x',), 'gy': ('gyro_y',), 'gz': ('gyro_z',),
    }
    for item in payload:
        if isinstance(item, dict):
            accel_keys = ('ax', 'ay', 'az', 'accel_x', 'accel_y', 'accel_z', 'x', 'y', 'z')
            if not any(key in item for key in accel_keys):
                raise ValueError('加速度样本至少须包含一个加速度轴')
            sample = {}
            for axis, names in aliases.items():
                value = next((item[key] for key in (axis,) + names if key in item),
                             9.8 if axis == 'az' else 0.0)
                sample[axis] = finite_number(value)
            if 'timestamp' in item:
                sample['timestamp'] = item['timestamp']
        elif isinstance(item, (list, tuple)) and len(item) >= 3:
            sample = {axis: finite_number(item[i]) if i < len(item) else 0.0
                      for i, axis in enumerate(aliases)}
        elif isinstance(item, (int, float)) and not isinstance(item, bool):
            sample = dict(ax=finite_number(item), ay=0.0, az=9.8, gx=0.0, gy=0.0, gz=0.0)
        else:
            raise ValueError('加速度样本须为对象、至少三轴的数组或数值')
        samples.append(sample)
    return samples


def normalize_sound_samples(payload):
    if payload is None:
        return []
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, (list, tuple)):
        raise ValueError('sound_data 须为音量或能量样本列表')
    samples = []
    for item in payload:
        if isinstance(item, dict):
            keys = ('level', 'sound_level', 'sound_intensity', 'db')
            if not any(key in item for key in keys):
                raise ValueError('音频样本缺少 level 字段')
            item = next(item[key] for key in keys if key in item)
        samples.append(abs(finite_number(item)))
    return samples


def _timestamp_seconds(value):
    if isinstance(value, str):
        try:
            return finite_number(value)
        except ValueError:
            try:
                return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
            except ValueError as exc:
                raise ValueError('timestamp 须为秒级数值或 ISO 8601 时间') from exc
    return finite_number(value)


def resolve_step_timestamps(request_data, samples):
    """优先真实时间戳，缺省时按采样率和窗口结束时间推算。"""
    timestamps = request_data.get('timestamps')
    if timestamps is None and any('timestamp' in sample for sample in samples):
        if not all('timestamp' in sample for sample in samples):
            raise ValueError('每个加速度样本都须提供 timestamp')
        timestamps = [sample['timestamp'] for sample in samples]
    if timestamps is not None:
        if not isinstance(timestamps, list) or len(timestamps) != len(samples):
            raise ValueError('timestamps 须与加速度样本等长')
        return [_timestamp_seconds(value) for value in timestamps], 'provided'
    rate = finite_number(request_data.get('sample_rate_hz', 1.0))
    if rate <= 0:
        raise ValueError('sample_rate_hz 须大于零')
    end = _timestamp_seconds(request_data.get('timestamp', datetime.now().timestamp()))
    source = 'sample_rate' if 'sample_rate_hz' in request_data else 'assumed_1hz'
    return [end - (len(samples) - 1 - i) / rate for i in range(len(samples))], source

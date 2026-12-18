# utils/feature_extractor.py - 统一特征提取（消除重复代码）
"""
所有模块共享的特征提取逻辑
从加速度+角速度原始数据中提取13维特征向量
"""
import numpy as np
from typing import Dict, List

FEATURE_NAMES = [
    'accel_magnitude', 'accel_xy', 'accel_x', 'accel_y', 'accel_z',
    'accel_angle_y', 'accel_angle_z',
    'gyro_magnitude', 'gyro_x', 'gyro_y', 'gyro_z',
    'accel_gyro_ratio', 'activity_index'
]


def extract_features(
    accel_x: float, accel_y: float, accel_z: float,
    gyro_x: float = 0.0, gyro_y: float = 0.0, gyro_z: float = 0.0
) -> np.ndarray:
    """
    从6轴传感器原始数据提取13维特征向量

    Args:
        accel_x, accel_y, accel_z: 加速度数据 (m/s²)
        gyro_x, gyro_y, gyro_z: 角速度数据 (rad/s)

    Returns:
        np.ndarray: 13维特征向量
    """
    # 加速度幅值特征
    accel_magnitude = np.sqrt(accel_x**2 + accel_y**2 + accel_z**2)
    accel_xy = np.sqrt(accel_x**2 + accel_y**2)

    # 角速度幅值
    gyro_magnitude = np.sqrt(gyro_x**2 + gyro_y**2 + gyro_z**2)

    # 加速度角度特征（body-frame orientation）
    accel_angle_y = np.arctan2(accel_y, np.sqrt(accel_x**2 + accel_z**2 + 1e-10))
    accel_angle_z = np.arctan2(accel_z, np.sqrt(accel_x**2 + accel_y**2 + 1e-10))

    # 组合特征
    accel_gyro_ratio = accel_magnitude / (gyro_magnitude + 1e-6)
    activity_index = accel_magnitude * gyro_magnitude

    return np.array([
        accel_magnitude, accel_xy,
        accel_x, accel_y, accel_z,
        accel_angle_y, accel_angle_z,
        gyro_magnitude, gyro_x, gyro_y, gyro_z,
        accel_gyro_ratio, activity_index
    ], dtype=np.float64)


def features_to_dict(
    accel_x: float, accel_y: float, accel_z: float,
    gyro_x: float = 0.0, gyro_y: float = 0.0, gyro_z: float = 0.0
) -> Dict[str, float]:
    """返回字典格式的特征（用于存储/日志）"""
    feat = extract_features(accel_x, accel_y, accel_z, gyro_x, gyro_y, gyro_z)
    return {name: float(val) for name, val in zip(FEATURE_NAMES, feat)}


def features_to_list(
    accel_x: float, accel_y: float, accel_z: float,
    gyro_x: float = 0.0, gyro_y: float = 0.0, gyro_z: float = 0.0
) -> List[float]:
    """返回列表格式的特征（用于模型推理）"""
    return extract_features(accel_x, accel_y, accel_z, gyro_x, gyro_y, gyro_z).tolist()


def batch_extract_features(samples: List[Dict]) -> np.ndarray:
    """
    批量提取特征（用于离线训练数据处理）

    Args:
        samples: [{'accel_x', 'accel_y', 'accel_z', 'gyro_x', 'gyro_y', 'gyro_z'}, ...]

    Returns:
        np.ndarray: (N, 13) 特征矩阵
    """
    if not samples:
        return np.empty((0, len(FEATURE_NAMES)), dtype=np.float64)
    axes = np.asarray([
        [s.get('accel_x', 0.0), s.get('accel_y', 0.0), s.get('accel_z', 9.8),
         s.get('gyro_x', 0.0), s.get('gyro_y', 0.0), s.get('gyro_z', 0.0)]
        for s in samples
    ], dtype=np.float64)
    if not np.isfinite(axes).all():
        raise ValueError('传感器数据必须是有限数值')
    ax, ay, az, gx, gy, gz = axes.T
    accel_magnitude = np.sqrt(ax**2 + ay**2 + az**2)
    gyro_magnitude = np.sqrt(gx**2 + gy**2 + gz**2)
    features = np.column_stack((
        accel_magnitude, np.sqrt(ax**2 + ay**2), ax, ay, az,
        np.arctan2(ay, np.sqrt(ax**2 + az**2 + 1e-10)),
        np.arctan2(az, np.sqrt(ax**2 + ay**2 + 1e-10)),
        gyro_magnitude, gx, gy, gz,
        accel_magnitude / (gyro_magnitude + 1e-6),
        accel_magnitude * gyro_magnitude,
    ))
    if not np.isfinite(features).all():
        raise ValueError('传感器数值过大，无法计算有限特征')
    return features

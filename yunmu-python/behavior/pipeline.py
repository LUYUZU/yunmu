"""注册模态并执行融合。适配器和策略在服务启动时装配。"""
from dataclasses import asdict
import math
from typing import Mapping

from .contracts import ModalityResult, POSTURE_LABELS
from .modalities import AccelAdapter, SoundAdapter


class PriorityFusion:
    """沿用音频采食证据优先的现有策略，可通过 priority 调整新增模态顺序。"""
    def __init__(self, priority=('sound', 'accel')):
        self.priority = tuple(priority)

    def fuse(self, results: Mapping[str, ModalityResult]) -> ModalityResult:
        for name in self.priority:
            if name in results and results[name].behavior is not None:
                return results[name]
        candidates = [r for r in results.values() if r.behavior is not None]
        if candidates:
            return max(candidates, key=lambda result: result.confidence)
        return ModalityResult(None, 0.0)


class BehaviorPipeline:
    def __init__(self, adapters=(), fusion=None):
        self.adapters = {}
        self.fusion = fusion if fusion is not None else PriorityFusion()
        for adapter in adapters:
            self.register(adapter)

    def register(self, adapter):
        if not isinstance(adapter.name, str) or not adapter.name or adapter.name in self.adapters:
            raise ValueError('模态名称须为未注册的非空字符串')
        self.adapters[adapter.name] = adapter

    def capabilities(self):
        return {
            'schema_version': 1,
            'fusion_strategy': type(self.fusion).__name__,
            'modalities': {name: {'description': adapter.description}
                           for name, adapter in self.adapters.items()},
        }

    @staticmethod
    def _validate(result):
        if (not isinstance(result, ModalityResult)
                or result.behavior not in (*POSTURE_LABELS, None)
                or not math.isfinite(result.confidence) or not 0 <= result.confidence <= 1
                or (result.behavior is None and result.confidence != 0)
                or any(not math.isfinite(value) for value in result.features.values())):
            raise ValueError('模态或融合结果不符合 ModalityResult 契约')

    def analyze(self, modalities):
        if not isinstance(modalities, dict):
            raise ValueError('modalities 须为模态名称到数据的对象')
        unknown = modalities.keys() - self.adapters.keys()
        if unknown:
            raise ValueError(f'尚未注册的模态 {sorted(unknown)}')
        results = {}
        for name, payload in modalities.items():
            result = self.adapters[name].analyze(payload)
            if result is not None:
                self._validate(result)
                results[name] = result
        if not results:
            raise ValueError('至少需要一个模态的有效样本')
        decision = self.fusion.fuse(results)
        self._validate(decision)
        features = dict(jaw_movement_rate=0.0, chewing_count=0,
                        sound_intensity=0.0, activity_level=0.0)
        for name in ('accel', 'sound'):
            if name in results:
                features.update(results[name].features)
        return {
            'behavior': decision.behavior or 'unknown',
            'confidence': decision.confidence,
            'model_type': decision.model_type,
            'data_modality': 'combined' if len(results) > 1 else next(iter(results)),
            'features': features,
            'modalities_used': list(results),
            'modality_results': {name: asdict(result) for name, result in results.items()},
            'fusion_strategy': type(self.fusion).__name__,
        }


def create_behavior_pipeline():
    return BehaviorPipeline((AccelAdapter(), SoundAdapter()))

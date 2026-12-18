"""模态适配器及融合策略的最小契约，无 Flask、模型框架或设备依赖。"""
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional, Protocol

POSTURE_LABELS = ('standing', 'lying', 'walking', 'feeding', 'running')


@dataclass(frozen=True)
class ModalityResult:
    behavior: Optional[str]
    confidence: float
    features: Dict[str, float] = field(default_factory=dict)
    model_type: str = 'rule_based'
    sample_count: int = 0


class ModalityAdapter(Protocol):
    name: str
    description: str

    def analyze(self, payload: Any) -> Optional[ModalityResult]:
        """无样本返回 None，无判定证据时 behavior 返回 None。"""
        ...


class FusionStrategy(Protocol):
    def fuse(self, results: Mapping[str, ModalityResult]) -> ModalityResult:
        ...

"""行为识别扩展接口，新增模态通过 register() 接入。"""
from .pipeline import BehaviorPipeline, PriorityFusion, create_behavior_pipeline
from .contracts import ModalityResult, ModalityAdapter, FusionStrategy

__all__ = ['BehaviorPipeline', 'PriorityFusion', 'create_behavior_pipeline',
           'ModalityResult', 'ModalityAdapter', 'FusionStrategy']

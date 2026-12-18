import unittest

from behavior import BehaviorPipeline, ModalityResult, PriorityFusion, create_behavior_pipeline


class StubVisionAdapter:
    name = 'vision'
    description = '测试用视觉适配器'

    def analyze(self, payload):
        return ModalityResult('walking', 0.95, {'motion_score': 0.8},
                              model_type='test_vision', sample_count=1)


class BehaviorTests(unittest.TestCase):
    def test_accel_only_preserves_legacy_behavior(self):
        result = create_behavior_pipeline().analyze({'accel': [{'ax': 0, 'ay': 0, 'az': 9.8}]})
        self.assertEqual(result['behavior'], 'standing')
        self.assertEqual(result['model_type'], 'rule_based')
        self.assertEqual(result['modalities_used'], ['accel'])

    def test_sound_only_without_evidence_cannot_infer_posture(self):
        result = create_behavior_pipeline().analyze({'sound': [0, 0, 0, 0]})
        self.assertEqual(result['behavior'], 'unknown')
        self.assertEqual(result['confidence'], 0)
        self.assertEqual(result['modalities_used'], ['sound'])

    def test_combined_audio_evidence_can_select_feeding(self):
        result = create_behavior_pipeline().analyze({
            'accel': [{'az': 9.8}], 'sound': [0, 1, 0, 1, 0, 1],
        })
        self.assertEqual(result['behavior'], 'feeding')
        self.assertEqual(result['data_modality'], 'combined')
        self.assertEqual(result['features']['chewing_count'], 3)

    def test_new_modality_and_priority_can_be_registered(self):
        pipeline = create_behavior_pipeline()
        pipeline.register(StubVisionAdapter())
        pipeline.fusion = PriorityFusion(('vision', 'sound', 'accel'))
        result = pipeline.analyze({'accel': [{'az': 9.8}], 'vision': {'frame': 'fixture'}})
        self.assertEqual(result['behavior'], 'walking')
        self.assertEqual(result['model_type'], 'test_vision')
        self.assertIn('vision', pipeline.capabilities()['modalities'])
        self.assertEqual(result['modality_results']['vision']['features']['motion_score'], 0.8)

    def test_fusion_strategy_is_replaceable(self):
        class CustomFusion:
            def fuse(self, results):
                return ModalityResult('lying', 0.9, model_type='test_fusion')
        pipeline = BehaviorPipeline((StubVisionAdapter(),), fusion=CustomFusion())
        self.assertEqual(pipeline.analyze({'vision': {}})['behavior'], 'lying')

    def test_unsupported_or_empty_modalities_are_reported(self):
        for payload in ({}, {'accel': []}, {'vision': []}, {'sound': [float('nan')]}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                create_behavior_pipeline().analyze(payload)

    def test_duplicate_registration_and_bad_results_are_rejected(self):
        pipeline = BehaviorPipeline((StubVisionAdapter(),))
        with self.assertRaises(ValueError):
            pipeline.register(StubVisionAdapter())
        class BadAdapter(StubVisionAdapter):
            name = 'bad'
            def analyze(self, payload):
                return ModalityResult('walking', 2.0)
        pipeline.register(BadAdapter())
        with self.assertRaises(ValueError):
            pipeline.analyze({'bad': {}})


if __name__ == '__main__':
    unittest.main()

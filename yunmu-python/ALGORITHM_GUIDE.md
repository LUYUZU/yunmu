# 算法维护与扩展指南

本轮改动优先解决现有计数、训练和推理中的错误，并提供可直接接入的模态接口。运行仍使用现有 Flask、NumPy 和 scikit-learn 依赖，默认算法可以在 CPU 上运行。

当前的窗口行为融合与音频检测属于规则算法，置信度是经验分数。项目现有的合成训练数据和本文的性能测试数据只能用于联调、回归测试及测量计算开销。现场识别准确率仍需通过人工标注的真实项圈数据验证。

## 代码入口

| 文件 | 职责与扩展位置 |
| --- | --- |
| `models/step_counter.py` | 连续窗口计步、去重、峰值时间、步频 |
| `models/step_alert.py` | 按设备保存 IQR 基线与告警记录 |
| `models/posture_model.py` | 设备实时识别和 ML 回退共用的姿态规则 |
| `utils/feature_extractor.py` | 固定顺序的 13 维特征与向量化批处理 |
| `utils/sensor_data.py` | 请求样本校验、字段别名与采样时间解析 |
| `ml_models/trainer.py` | 模型训练、独立测试集与折内标准化 |
| `ml_models/posture_predictor.py` | 模型加载、批量推理、低置信回退 |
| `behavior/contracts.py` | 模态适配器、模态结果和融合策略的契约 |
| `behavior/modalities.py` | 当前加速度窗口及音频能量规则 |
| `behavior/pipeline.py` | 模态注册、融合策略装配和能力查询 |
| `app.py` | HTTP 协议与各模块装配 |

设备实时数据通过 `/api/device/data` 进入单样本 ML 姿态分类链路，低置信或模型不可用时采用共用的姿态规则。计步及异常检测在这条链路上运行。

窗口行为请求通过 `/api/predict/behavior` 进入模态注册和融合模块。默认的加速度适配器沿用窗口运动强度规则，音频适配器提供采食辅助证据。后续可以替换其中任一适配器或融合策略。

```mermaid
flowchart TD
    A[Java 转发设备数据] --> B[单样本 ML 姿态分类]
    B --> C[低置信时采用姿态规则]
    B --> D[连续窗口计步及设备异常检测]
    C --> D
    E[Java 发送行为窗口] --> F[已注册的模态适配器]
    F --> G[加速度窗口规则]
    F --> H[音频能量规则]
    F --> I[后续注册的新模态]
    G --> J[可替换的融合策略]
    H --> J
    I --> J
    J --> K[行为及各模态证据]
```

## 已修复的问题

- 计步输出现在包含实际检测到的峰值时间，并据此计算每分钟步频。
- 同一个波峰或平台只计一次，规律步态不会因间隔相近而被连续剔除。
- 计数器保留少量尾部上下文，识别跨窗口峰值。重叠窗口与相同时间戳的重试不会再次累计。
- 滑动平均采用累计和，计算复杂度为 O(N)。
- IQR 基线按设备隔离，当前样本先检测、后加入历史。恒定历史也能建立有效基线，IQR 的最小计算尺度为 1 步。
- 交叉验证在训练部分进行，每折单独拟合标准化器。随模型保存的标准化器保持与主训练集一致。
- 推理通过 `model.classes_` 对应概率列，支持只包含部分姿态类别的模型。
- 一批样本只执行一次标准化和 `predict_proba`。实时加载的随机森林使用一个任务执行推理，减少小请求的任务调度开销。
- ML 低置信时，主结果字段直接返回采用的规则结果，原 ML 结果保存在 `ml_posture`、`ml_confidence` 和 `ml_probabilities`。
- 模型与标准化器成功读取及校验后一起切换。加载失败保留已加载的模型。
- 采集缓冲区写盘时使用完整样本快照，修复同一批样本被重复拼接写入的问题。

历史文件中已经存在的重复样本需要结合设备、采样时间和来源核查。本轮没有批量清理历史数据，也没有替换已有模型文件。

## 计步输入约定

加速度单位为 m/s²，陀螺仪单位为 rad/s。当前计步使用 Y 轴正向局部峰值和加速度变化率代理量，代理量并非实测角加速度。项圈安装朝向、阈值、滤波窗口和估计步长需要现场标定。`walking_distance` 沿用每步 0.6 米的经验值。

每个设备的样本须按时间递增，时间戳使用秒。相同或更早的已处理样本会被忽略。尚无右邻居的最后一个样本会等待下一包再判断，因此窗口末尾的峰值可能延后一个样本上报。连续窗口应保持相同采样方式，离线会话切换或设备时钟重新开始时可创建新的计数器或调用 `reset()`。

`/api/count/steps` 优先使用请求中的 `timestamps`，其次使用每个样本的 `timestamp`。缺少真实采样时间时，按 `sample_rate_hz` 与窗口结束时间 `timestamp` 推算。采样率也缺失时兼容旧请求，暂按 1 Hz 推算，并返回 `timestamp_source=assumed_1hz`，此时步频与采样时间精度有限。

```json
{
  "animal_id": "cow_001",
  "accel_data": [
    {"ay": 0.0},
    {"ay": 1.2},
    {"ay": 0.0}
  ],
  "timestamps": [1760000000.0, 1760000000.1, 1760000000.2]
}
```

示例只展示协议格式。阈值及滤波会影响短窗口能否产生步数。

设备累计字段 `steps` 仍按前后差值处理，首次上报与累计值回退只建立新基线。异常检测使用最近最多 30 个历史增量，至少需要 10 个历史值。不同上报间隔对应的增量不可直接比较，接入可变间隔设备时应先换算为统一时间窗口的步数或步频。

设备计数器、历史、基线和每日统计保存在当前 Python 进程内。进程重启会丢失这些运行状态，多进程部署需要按设备路由或把状态放入共享存储。每日统计沿用服务机器当天时间，历史回放的权威按日统计应从数据库按采样时间聚合。

## 模态协议与兼容性

原有 `accel_data`、`sound_data` 仍可使用。通用 `modalities` 对象为后续新增模态提供入口，名称需先在服务启动时注册。同一个模态不能同时通过旧字段与 `modalities` 重复提交。

```json
{
  "animal_id": "cow_001",
  "modalities": {
    "accel": [{"ax": 0.0, "ay": 0.0, "az": 9.8}],
    "sound": [0.0, 0.9, 0.0, 0.8, 0.0]
  }
}
```

请求窗口应属于同一个个体和同一时间段。当前接口处理已整理好的窗口，尚未实现跨设备时钟同步、音视频流缓存或自动时间对齐。

默认适配器接受以下数据。

| 模态 | 输入格式与含义 |
| --- | --- |
| `accel` | 单个轴数据对象、对象列表、至少三轴的样本数组列表，或旧版单轴数值列表。支持 `ax/ay/az`、`accel_x/accel_y/accel_z`、`x/y/z`，以及可选 `gx/gy/gz`。缺失轴沿用旧默认值，明确传入的零值会保留 |
| `sound` | 音量或能量数值列表，或含 `level` 的样本对象。兼容 `sound_level`、`sound_intensity`、`db` 别名，实际数值尺度需要校准 |

音频规则统计能量阈值以上的片段数量。`chewing_count` 是候选事件数，尚未验证每个事件都对应真实咀嚼。旧字段 `jaw_movement_rate` 保持“事件数除以样本数”的定义，不能解释为每秒次数。原始波形识别需要另外实现音频事件模型及采样率约定。

缺失模态不参与判断。只有音频且没有采食证据时，行为现在返回 `unknown`，置信度为 0，防止把缺少加速度当作躺卧。所有模态都无有效样本时返回 HTTP 400，非法数值和未注册模态也返回 HTTP 400。

旧响应字段保留，新增 `modalities_used`、`modality_results` 和 `fusion_strategy`。四个旧特征字段在对应模态缺失时仍为 0，调用方应通过 `modalities_used` 判断实际使用的数据。单一有效模态的 `data_modality` 为模态名称，多个模态为 `combined`。

可通过 `GET /api/algorithms/capabilities` 查询已注册模态和融合策略。此接口与其他内部算法接口一样需要 `X-API-Token`。摄像头等未来模态不会提前标记为可用。

`GET /api/alert/summary?device_id=cow_001` 可以查询指定设备的预警摘要。全局摘要新增 `device_normal_ranges`，未指定设备时的旧范围字段为默认基线范围，通常为 `[0, 0]`，不代表所有设备共用的正常范围。

## 接入新模态

实现 `ModalityAdapter` 的 `name`、`description` 和 `analyze(payload)`，返回 `ModalityResult`。无样本时返回 `None`，有样本但证据不足时返回 `behavior=None`、`confidence=0`。行为标签沿用五种标准姿态，模态内部的其他输出可以放入数值特征或另建任务接口。

下面展示对已有视觉预测函数的封装。预测函数由维护者注入，默认服务不会加载摄像头框架或视觉模型。

```python
from behavior import ModalityResult, PriorityFusion


class VisionAdapter:
    name = 'vision'
    description = '视觉模型提供的姿态证据'

    def __init__(self, predictor):
        self.predictor = predictor

    def analyze(self, payload):
        if payload is None:
            return None
        result = self.predictor(payload)
        return ModalityResult(
            behavior=result['behavior'],
            confidence=float(result['confidence']),
            model_type='vision_model',
            sample_count=int(result.get('sample_count', 1)),
        )


def configure_vision(pipeline, predictor):
    pipeline.register(VisionAdapter(predictor))
    pipeline.fusion = PriorityFusion(('vision', 'sound', 'accel'))
```

在 `app.py` 的 `behavior_pipeline` 初始化后、启动服务前调用装配函数，即可接受 `modalities.vision`。适配器应复用已加载模型，并负责该模态的数据校验。注册表在服务启动阶段配置。

默认 `PriorityFusion` 优先采用音频的采食证据，其次采用加速度判断。新模态需要按需要加入 `priority`。未列入优先级的模态只会在前述模态都没有行为证据时，按最高置信度选用。

后续可实现新的 `FusionStrategy.fuse(results)`，读取各模态结果并返回 `ModalityResult`。这样可以逐步加入概率融合、个体差异或时序模型，HTTP 接口仍保持同一套结构。

## 模型训练与交接

13 维输入的权威顺序定义在 `FEATURE_NAMES` 中。保存元信息包含 `feature_schema_version=1`，推理加载时检查特征顺序与维数。新增特征应配套更新训练和推理实现，并使用新的模型文件名及特征版本。

当前 `train()` 使用分层随机划分，以及训练集内最多 5 折交叉验证。这可以验证实现正确性，真实连续采样可能仍有同个体、相邻时间样本之间的相关性。现场效果评估宜采用按动物、采集会话或时间段隔离的验证集，并报告各姿态的召回率、混淆矩阵和回退比例。

运行时样本继续以未标注形式保存，模型预测不会自动成为监督标签。现有 `train_model.py` 会生成合成数据并保存模型，执行前应区分演示训练与现场训练。本轮验证使用临时目录与内存模型，已有训练产物没有被覆盖。

## 验证与性能复现

在 `yunmu-python` 目录使用项目解释器运行以下命令。

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -B benchmarks/benchmark_algorithms.py
```

测试涵盖计步窗口边界、重试与并发去重、设备基线隔离、模型和标准化器的保存加载、ML 回退、新模态接入及 Flask 协议。HTTP 测试替换数据采集器和模型自动加载，不访问 Java、MQTT、LLM 或实际项目数据文件。

本轮 39 项回归测试全部通过，22 个 Python 文件通过语法检查。已有 `posture_random_forest` 模型另行完成只读加载与单样本推理检查，能够正常返回结果。没有启动完整 Java、MQTT、数据库及前端链路，也没有进行现场准确率评估。

2026-12-18 在当前 Windows 环境以 Python 3.12.7、NumPy 2.5.3 和 scikit-learn 1.9.1 执行默认微基准，5 次测量取中位数。

| 测量项 | 参考实现 | 优化实现 | 加速比 |
| --- | --- | --- | --- |
| 4000 个样本特征提取 | 19.429 ms | 1.825 ms | 10.64 倍 |
| 4000 个样本、25 点滑动平均 | 15.369 ms | 0.144 ms | 106.44 倍 |
| 128 个样本的随机森林推理 | 546.053 ms | 3.424 ms | 159.50 倍 |

特征及滤波参考实现逐样本计算。推理参考实现按旧流程逐个样本执行 `predict` 与 `predict_proba`，优化实现一次执行整批预测。两者先验证数值一致，再测量耗时。随机森林为临时构造的 50 棵树模型，推理测量关闭低置信回退以比较相同计算任务。

这些结果反映批处理与向量化的计算收益，不能推算为每个实时 HTTP 请求的相同加速比，也不反映真实姿态准确率。默认单样本 HTTP 接口仍逐请求返回，当前没有增加请求合批等待。

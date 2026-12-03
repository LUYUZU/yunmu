# llm_gateway.py - LLM 网关模块（支持 DeepSeek / OpenAI 兼容接口）
"""
统一 LLM 网关：封装 DeepSeek / 通义 / OpenAI 兼容接口
用于：行为语义化、异常解释、报告生成、数据质量诊断
全部旁路异步，不影响实时主链路
"""
import os
import json
import time
import logging
from typing import Dict, List, Optional, Any
from datetime import datetime
import urllib.request
import urllib.error

logger = logging.getLogger(__name__)

# ========== 配置 ==========
DEEPSEEK_API_KEY = os.environ.get('DEEPSEEK_API_KEY', '')
DEEPSEEK_BASE_URL = os.environ.get('DEEPSEEK_BASE_URL', 'https://api.deepseek.com')
DEEPSEEK_MODEL = os.environ.get('DEEPSEEK_MODEL', 'deepseek-chat')
OPENAI_API_KEY = os.environ.get('OPENAI_API_KEY', '')
OPENAI_BASE_URL = os.environ.get('OPENAI_BASE_URL', 'https://api.openai.com/v1')
OPENAI_MODEL = os.environ.get('OPENAI_MODEL', 'gpt-4o-mini')

# LLM 供应商：deepseek / openai / custom
LLM_PROVIDER = os.environ.get('LLM_PROVIDER', 'deepseek')

# 单次生成最大 token 数。推理类模型（deepseek-reasoner / deepseek-flash）会消耗
# 一部分额度用于内部推理，建议不低于 2000，否则正文可能被截断为空。
# 实测：四类典型提问的完成 token 在 450~950 之间（含推理），2000 有余量，
# 但遇到长问题建议调到 4096，避免推理过程吃满额度导致正文为空。
LLM_MAX_TOKENS = int(os.environ.get('LLM_MAX_TOKENS', '2000'))

# 单次 HTTP 请求超时（秒）。推理类模型首 token 较慢，30 秒容易在高峰期超时，
# 而超时此前被静默吞成「LLM 生成失败」，前端完全看不出原因。
LLM_TIMEOUT = int(os.environ.get('LLM_TIMEOUT', '60'))

# 瞬时故障（超时 / 429 / 5xx）自动重试次数（含首次尝试）。
LLM_RETRIES = int(os.environ.get('LLM_RETRIES', '3'))

# 缓存 TTL（秒）
CACHE_TTL = 300  # 5分钟缓存


class LLMCache:
    """简单内存缓存"""

    def __init__(self, ttl: int = CACHE_TTL):
        self._cache: Dict[str, Dict] = {}
        self._ttl = ttl

    def _key(self, prompt: str, **kwargs) -> str:
        import hashlib
        ctx = json.dumps({'prompt': prompt[:200], **kwargs}, sort_keys=True)
        return hashlib.md5(ctx.encode()).hexdigest()

    def get(self, prompt: str, **kwargs) -> Optional[str]:
        key = self._key(prompt, **kwargs)
        entry = self._cache.get(key)
        if entry and (time.time() - entry['ts']) < self._ttl:
            return entry['result']
        return None

    def set(self, prompt: str, result: str, **kwargs):
        key = self._key(prompt, **kwargs)
        self._cache[key] = {'result': result, 'ts': time.time()}

    def clear(self):
        self._cache.clear()


class LLMGateway:
    """
    统一 LLM 网关
    支持 DeepSeek、通义、OpenAI 兼容接口
    全部旁路调用，不影响主链路
    """

    # ========== 系统提示词模板 ==========
    SYSTEM_PROMPT = """你是一位高原畜牧养殖 AI 助手，服务于云牧智感高原牛羊行为AI监测系统。

你的职责：
1. 基于传感器数据（加速度、陀螺仪、GPS、心率、体温）给出专业、可信的解读
2. 所有数字必须来自系统提供的数据，不得编造
3. 异常分析需给出可能原因和处置建议
4. 回复需简洁专业，适合养殖户理解

高原牛羊正常生理参考范围：
- 牛：体温 38.0-39.5°C，心率 60-80 bpm，每日步数 3000-8000 步
- 羊：体温 38.5-40.0°C，心率 70-90 bpm，每日步数 2000-5000 步

姿态行为定义：
- standing（站立）：正常直立静止
- lying（卧地）：躺卧或静卧（含休息、反刍）
- walking（行走）：正常行走活动
- feeding（采食）：低头采食或饮水
- running（奔跑）：快速奔跑

异常级别：
- info：轻微波动，注意观察
- warning：偏离正常，建议关注
- critical：严重异常，需要立即处理"""

    def __init__(self, provider: str = None, cache_ttl: int = CACHE_TTL):
        self.provider = provider or LLM_PROVIDER
        self.cache = LLMCache(ttl=cache_ttl)
        # 最近一次调用失败的结构化原因（供上层接口透传给前端，避免只看到一句
        # 无信息量的「LLM 生成失败，请稍后重试」）
        self._last_error: Optional[Dict[str, Any]] = None
        self._init_provider()

    def get_last_error(self) -> Optional[Dict[str, Any]]:
        """返回最近一次调用失败的结构化原因。

        结构：{'reason': 'timeout'|'rate-limit'|'auth'|'quota'|'upstream'|
                        'network'|'not-configured'|'empty-response'|'unknown',
              'detail': '人类可读的细节', 'status': HTTP 状态码或 None}
        """
        return self._last_error

    def _set_error(self, reason: str, detail: str, status: Optional[int] = None) -> None:
        self._last_error = {'reason': reason, 'detail': detail, 'status': status}

    @staticmethod
    def _classify_http_status(status: int) -> str:
        """把上游 HTTP 状态码归类为可读的失败原因。"""
        if status in (401, 403):
            return 'auth'
        if status == 402:
            return 'quota'
        if status == 429:
            return 'rate-limit'
        if status == 408 or status == 504:
            return 'timeout'
        if 500 <= status < 600:
            return 'upstream'
        return 'unknown'

    @staticmethod
    def _extract_upstream_message(raw: str) -> str:
        """从上游错误响应中提炼一句人话。

        DeepSeek/OpenAI 的错误体形如
        {"error":{"message":"Authentication Fails ...","type":"authentication_error"}}，
        直接透传整段 JSON 到界面会很难读；这里优先取 error.message / message。
        解析失败则原样返回（由调用方截断）。
        """
        if not raw:
            return ''
        try:
            data = json.loads(raw)
        except Exception:
            return raw
        if isinstance(data, dict):
            inner = data.get('error')
            if isinstance(inner, dict) and inner.get('message'):
                return str(inner['message'])
            if isinstance(inner, str) and inner:
                return inner
            for key in ('message', 'msg', 'error'):
                value = data.get(key)
                if isinstance(value, str) and value:
                    return value
        return raw

    def _init_provider(self):
        if self.provider == 'deepseek':
            self._api_key = DEEPSEEK_API_KEY
            self._base_url = DEEPSEEK_BASE_URL
            self._model = DEEPSEEK_MODEL
            self._endpoint = f"{self._base_url.rstrip('/')}/chat/completions"
        elif self.provider == 'openai':
            self._api_key = OPENAI_API_KEY
            self._base_url = OPENAI_BASE_URL
            self._model = OPENAI_MODEL
            self._endpoint = f"{self._base_url.rstrip('/')}/chat/completions"
        elif self.provider == 'custom':
            self._api_key = os.environ.get('CUSTOM_API_KEY', '')
            self._base_url = os.environ.get('CUSTOM_BASE_URL', '')
            self._model = os.environ.get('CUSTOM_MODEL', '')
            self._endpoint = f"{self._base_url.rstrip('/')}/chat/completions"
        else:
            raise ValueError(f"不支持的 LLM 供应商: {self.provider}")

        logger.info(f"LLM 网关初始化: provider={self.provider}, model={self._model}")

    def is_available(self) -> bool:
        """检查 LLM 是否可用（有 API Key）"""
        return bool(self._api_key and self._base_url)

    def _extract_text(self, result: Optional[Dict]) -> Optional[str]:
        """从 API 响应中提取正文。

        推理类模型（如 deepseek-reasoner / deepseek-flash）在 max_tokens 被推理过程
        耗尽时，content 可能为空而 reasoning_content 有内容——此时返回明确的提示语，
        避免上层拿到 None 后静默失败。
        """
        if not result or 'choices' not in result or not result['choices']:
            return None
        msg = result['choices'][0].get('message') or {}
        text = (msg.get('content') or '').strip()
        if text:
            return text
        # 正文为空：区分「被长度截断」与「其他空响应」
        finish = result['choices'][0].get('finish_reason')
        if finish == 'length':
            logger.warning("LLM 回复被 max_tokens 截断（推理模型可能耗尽额度），content 为空")
            return ('（模型推理过程占用了全部输出额度，未能生成正文。'
                    '请把问题描述得更简短，或调大 LLM_MAX_TOKENS 后重试。）')
        if msg.get('reasoning_content'):
            logger.warning("LLM 仅返回 reasoning_content，content 为空")
            return '（模型未输出正文内容，请重试或换一种问法。）'
        return None

    def _call_api(self, messages: List[Dict], **kwargs) -> Optional[Dict]:
        """调用 LLM API。

        对「瞬时故障」（连接失败、超时、429、5xx）自动重试；永久性错误
        （401/403/402/400）立即失败，不做无谓重试。
        无论成功或失败，失败原因都会记录到 self._last_error，供上层透传。
        """
        if not self.is_available():
            self._set_error('not-configured', '未配置 API Key 或 Base URL，请在 yunmu-python/.env 中设置')
            return None

        payload = {
            'model': self._model,
            'messages': messages,
            'temperature': kwargs.get('temperature', 0.7),
            'max_tokens': kwargs.get('max_tokens', LLM_MAX_TOKENS),
        }

        timeout = kwargs.get('timeout', LLM_TIMEOUT)
        attempts = max(1, int(kwargs.get('retries', LLM_RETRIES)))
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        last_status: Optional[int] = None

        for attempt in range(1, attempts + 1):
            try:
                req = urllib.request.Request(
                    self._endpoint,
                    data=body,
                    headers={
                        'Content-Type': 'application/json',
                        'Authorization': f'Bearer {self._api_key}'
                    },
                    method='POST'
                )

                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    result = json.loads(resp.read().decode('utf-8'))
                    self._last_error = None
                    return result

            except urllib.error.HTTPError as e:
                # HTTPError 是 URLError 的子类，必须先捕获
                try:
                    raw_detail = e.read().decode('utf-8', 'replace')
                except Exception:
                    raw_detail = ''
                detail = self._extract_upstream_message(raw_detail)[:300]
                last_status = e.code
                reason = self._classify_http_status(e.code)
                retryable = e.code in (408, 429, 500, 502, 503, 504)
                logger.warning(
                    "LLM API HTTP %s（第 %s/%s 次，%s）：%s",
                    e.code, attempt, attempts,
                    '将重试' if retryable else '不重试', detail or '(无响应体)'
                )
                self._set_error(reason, detail or f'上游返回 HTTP {e.code}', e.code)
                if not retryable:
                    return None

            except (urllib.error.URLError, TimeoutError, OSError) as e:
                # 含 socket 读超时、DNS 失败、连接被拒等
                detail = str(getattr(e, 'reason', e)) or e.__class__.__name__
                is_timeout = isinstance(e, TimeoutError) or 'timed out' in detail.lower()
                last_status = None
                logger.warning(
                    "LLM API %s（第 %s/%s 次，将重试）：%s",
                    '请求超时' if is_timeout else '连接失败', attempt, attempts, detail
                )
                self._set_error('timeout' if is_timeout else 'network', detail)
                retryable = True

            except Exception as e:
                detail = f'{e.__class__.__name__}: {e}'
                logger.error("LLM API 调用异常（不重试）：%s", detail)
                self._set_error('unknown', detail)
                return None

            # 退避后重试：0.6s → 1.2s
            if attempt < attempts:
                time.sleep(0.6 * attempt)

        logger.error("LLM API 重试 %s 次后仍失败（最后状态码 %s）", attempts, last_status)
        return None

    def generate(self, user_prompt: str, system_prompt: str = None,
                 use_cache: bool = True, **kwargs) -> Optional[str]:
        """
        生成文本（带缓存）

        Args:
            user_prompt: 用户提示词
            system_prompt: 系统提示词（可选）
            use_cache: 是否使用缓存
            **kwargs: temperature, max_tokens 等

        Returns:
            LLM 生成的文本，失败返回 None
        """
        if use_cache:
            cached = self.cache.get(user_prompt)
            if cached:
                logger.debug("LLM 缓存命中")
                return cached

        messages = [
            {'role': 'system', 'content': system_prompt or self.SYSTEM_PROMPT},
            {'role': 'user', 'content': user_prompt}
        ]

        result = self._call_api(messages, **kwargs)

        text = self._extract_text(result)
        if text:
            if use_cache:
                self.cache.set(user_prompt, text)

            logger.info(f"LLM 生成完成，长度: {len(text)} 字")
            return text

        if self._last_error is None:
            self._set_error('empty-response', '模型返回了响应，但正文内容为空')
        return None

    # ========== 业务场景接口 ==========

    def explain_anomaly(self, animal_id: str, anomaly_type: str,
                        sensor_data: Dict, history_trend: Dict = None) -> Optional[str]:
        """
        异常行为解释（从"报警"升级为"解释+建议"）

        生成三段式解释：
        1. 异常原因分析
        2. 可能原因
        3. 建议处置动作
        """
        if not self.is_available():
            return None

        prompt = self._build_anomaly_prompt(animal_id, anomaly_type, sensor_data, history_trend)
        return self.generate(
            prompt,
            system_prompt=self.SYSTEM_PROMPT + "\n\n你专门负责异常行为分析，必须给出具体、可操作的建议。",
            use_cache=False  # 异常数据不缓存
        )

    def generate_behavior_report(self, animal_id: str, date: str,
                                  behavior_stats: Dict,
                                  health_data: Dict = None,
                                  location_data: Dict = None) -> Optional[str]:
        """
        生成养殖日报/周报（自然语言）

        Args:
            animal_id: 动物编号
            date: 报告日期
            behavior_stats: 行为统计数据（durationByBehavior, countByBehavior 等）
            health_data: 健康指标（体温、心率等）
            location_data: 位置统计（移动距离、活动范围等）

        Returns:
            自然语言报告文本
        """
        if not self.is_available():
            return None

        prompt = self._build_report_prompt(animal_id, date, behavior_stats, health_data, location_data)
        return self.generate(prompt, use_cache=True)

    def summarize_behavior_sequence(self, animal_id: str,
                                     posture_sequence: List[Dict],
                                     step_summary: Dict) -> Optional[str]:
        """
        行为序列语义化：将传感器时序数据转为自然语言叙述

        Args:
            animal_id: 动物编号
            posture_sequence: 姿态序列 [{posture, confidence, timestamp}, ...]
            step_summary: 步数汇总 {daily_steps, step_frequency, anomaly}

        Returns:
            行为叙述文本
        """
        if not self.is_available():
            return None

        prompt = f"""请根据以下传感器数据，生成动物 {animal_id} 的行为活动叙述。

姿态序列：
{json.dumps(posture_sequence[-20:], ensure_ascii=False, indent=2)}

步数统计：
{json.dumps(step_summary, ensure_ascii=False, indent=2)}

要求：
- 用一段话概括该动物当日的行为活动规律
- 指出与正常模式的差异
- 指出值得注意的行为特征
- 字数控制在150字以内
- 不得编造数据中不存在的信息"""

        return self.generate(prompt, use_cache=True)

    def _build_anomaly_prompt(self, animal_id: str, anomaly_type: str,
                               sensor_data: Dict, history_trend: Dict = None) -> str:
        prompt = f"""【异常分析任务】

动物编号：{animal_id}
异常类型：{anomaly_type}
时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}

当前传感器数据：
{json.dumps(sensor_data, ensure_ascii=False, indent=2)}"""

        if history_trend:
            prompt += f"\n\n历史趋势（近24小时）：\n{json.dumps(history_trend, ensure_ascii=False, indent=2)}"

        prompt += """
\n请生成三段式分析报告（固定格式）：
【原因分析】...（简述当前异常是什么）
【可能原因】...（列出2-3种可能原因，按可能性排序）
【处置建议】...（给出具体可操作建议，如"建议兽医检查"等）"""

        return prompt

    def _build_report_prompt(self, animal_id: str, date: str,
                              behavior_stats: Dict,
                              health_data: Dict = None,
                              location_data: Dict = None) -> str:
        prompt = f"""【养殖日报生成任务】

动物编号：{animal_id}
报告日期：{date}

行为统计：
{json.dumps(behavior_stats, ensure_ascii=False, indent=2)}"""

        if health_data:
            prompt += f"\n\n健康指标：\n{json.dumps(health_data, ensure_ascii=False, indent=2)}"

        if location_data:
            prompt += f"\n\n位置活动：\n{json.dumps(location_data, ensure_ascii=False, indent=2)}"

        prompt += """
\n请生成一份简洁的养殖日报（150-200字），内容包含：
1. 当日主要行为概况（采食、行走、休息时长）
2. 与正常范围的对比（如有异常则重点说明）
3. 总体健康评价
4. 养殖建议（如有需要）

语气：专业但不晦涩，适合养殖户阅读"""

        return prompt

    def chat(self, history: List[Dict], message: str,
             system_prompt: str = None, **kwargs) -> Optional[str]:
        """
        多轮对话（前端 AI 助手使用，不做缓存）。

        Args:
            history: 历史消息列表 [{'role': 'user'|'assistant'|'system', 'content': str}, ...]
            message: 用户最新输入
            system_prompt: 自定义系统提示词（默认使用畜牧场景提示词）
            **kwargs: temperature / max_tokens / timeout 等透传

        Returns:
            LLM 回复文本；失败或无 Key 返回 None
        """
        if not self.is_available():
            return None

        msgs: List[Dict] = []
        if system_prompt:
            msgs.append({'role': 'system', 'content': system_prompt})

        for item in history:
            if not isinstance(item, dict):
                continue
            role = item.get('role')
            if role not in ('user', 'assistant', 'system'):
                role = 'user'
            content = str(item.get('content', '')).strip()
            if content:
                msgs.append({'role': role, 'content': content})

        # 最新一轮用户输入
        message = str(message).strip()
        if not message:
            return None
        msgs.append({'role': 'user', 'content': message})

        # 兜底注入系统提示词（放在首位，保证上下文连贯）
        if not any(m['role'] == 'system' for m in msgs):
            msgs.insert(0, {
                'role': 'system',
                'content': system_prompt or self.SYSTEM_PROMPT
            })

        # 限制上下文长度，避免超出模型窗口（最多保留最近 20 条 + 系统提示词）
        if len(msgs) > 21:
            msgs = [msgs[0]] + msgs[-20:]

        result = self._call_api(msgs, **kwargs)
        text = self._extract_text(result)
        if text:
            logger.info(f"LLM 多轮对话完成，长度: {len(text)} 字")
            return text

        if self._last_error is None:
            # 上游有响应但没解析出正文（finish_reason 非 length 且 content 为空）
            self._set_error('empty-response', '模型返回了响应，但正文内容为空')
        return None

    def check_data_quality(self, device_id: str,
                           missing_rate: float,
                           anomaly_rate: float,
                           jump_rate: float) -> Optional[str]:
        """
        数据质量诊断：分析设备数据质量并输出诊断报告

        Args:
            device_id: 设备编号
            missing_rate: 数据缺失率（0-1）
            anomaly_rate: 异常数据率（0-1）
            jump_rate: 数据跳变率（0-1）
        """
        if not self.is_available():
            return None

        prompt = f"""【数据质量诊断任务】

设备编号：{device_id}
统计时间：近24小时

数据质量指标：
- 缺失率：{missing_rate*100:.1f}%
- 异常率：{anomaly_rate*100:.1f}%
- 跳变率：{jump_rate*100:.1f}%

请判断该设备数据质量等级（优/良/中/差），并给出简要原因和改进建议。
仅基于以上指标回答，不得推测。"""

        return self.generate(prompt, use_cache=True)

    def get_capabilities(self) -> Dict:
        """获取 LLM 网关能力清单"""
        return {
            'provider': self.provider,
            'model': self._model,
            'available': self.is_available(),
            'features': [
                'chat',
                'explain_anomaly',
                'generate_behavior_report',
                'summarize_behavior_sequence',
                'check_data_quality'
            ]
        }


# 全局实例（延迟初始化）
_llm_gateway: Optional[LLMGateway] = None


def get_llm_gateway() -> Optional[LLMGateway]:
    """获取全局 LLM 网关实例"""
    global _llm_gateway
    if _llm_gateway is None:
        try:
            _llm_gateway = LLMGateway()
        except Exception as e:
            logger.warning(f"LLM 网关初始化失败: {e}")
            return None
    return _llm_gateway

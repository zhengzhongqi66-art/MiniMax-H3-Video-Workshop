"""Per-segment T8 dispatch and resource lifetime; prompt authoring belongs to T8."""
from __future__ import annotations

import copy

MAX_TEXT = 100_000


class OptimizationError(ValueError):
    pass


class PromptOptimizer:
    def __init__(self, config, check, progress, backend=None):
        if not isinstance(config, dict) or config.get('schema_version') not in ('t8-llm-provider-config/v1','h3wb-t8-enhancer/v1'):
            raise OptimizationError('请连接完整 T8 提示词增强器的 enhanced_prompt 到 prompt_optimizer。')
        if any(key in config for key in ('api_key', 'token', 'secret')):
            raise OptimizationError('旁路请使用 T8 本地凭据别名，不传入明文凭据。')
        self.check = check
        self.progress = progress
        if backend is None:
            from .t8_adapter import T8Backend
            backend = T8Backend(config, check)
        self.backend = backend
        self.released = False
        self.records = []

    def optimize(self, segment, *, project=None, external=None):
        if self.released:
            raise OptimizationError('优化阶段已结束，不能在视频生成中重新加载优化模型。')
        self.check()
        source = segment['compiled_prompt']
        if len(source) > MAX_TEXT:
            raise OptimizationError('原始提示词过长，请缩短后重试。')
        self.progress(f'片段 {segment["index"]+1}：正在调用 T8 提示词增强器')
        text = self.backend.enhance(segment, project=project, external=external)
        self.check()
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
            raise OptimizationError('T8 返回为空、不是文本或过长，未进入视频生成。')
        result = copy.deepcopy(segment)
        result['compiled_prompt'] = result['prompt'] = text
        self.records.append({'segment_id': segment['id'], 'index': segment['index'],
                             'source': source, 'text': text, 'engine': 'T8-native'})
        if getattr(self.backend, 'last_dispatch', None) is not None:
            self.records[-1]['dispatch'] = dict(self.backend.last_dispatch)
        return result

    def close(self):
        if not self.released:
            self.backend.close()
            self.released = True

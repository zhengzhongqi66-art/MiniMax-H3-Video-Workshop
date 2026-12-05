"""Dispatch through the installed, unmodified full T8 node. T8 owns prompt authoring."""
from __future__ import annotations

import copy
import importlib
import math
import sys
import threading
import uuid

from .prompt_optimizer import OptimizationError
from .t8_graph import ENHANCER, SCHEMA

_BUSY = threading.Lock()


def find_backend():
    import nodes
    cls = nodes.NODE_CLASS_MAPPINGS.get(ENHANCER)
    module = sys.modules.get(getattr(cls, '__module__', ''))
    if module is None or not callable(getattr(cls, 'execute', None)):
        raise OptimizationError('未找到完整 T8 提示词增强器，请安装原版并重启 ComfyUI。')
    return cls, module


def defaults(cls):
    values = {}
    for group in ('required', 'optional'):
        for name, spec in cls.INPUT_TYPES().get(group, {}).items():
            options = spec[1] if len(spec) > 1 else {}
            if 'default' in options:
                values[name] = copy.deepcopy(options['default'])
            elif isinstance(spec[0], list) and spec[0]:
                values[name] = spec[0][0]
    return values


class T8Backend:
    def __init__(self, config, check):
        self.cls, self.module = find_backend()
        self.check = check
        self.closed = False
        self.local_started = False
        self.owned = False
        self.last_dispatch = None
        self.legacy = config['schema_version'] != SCHEMA
        self.inputs = defaults(self.cls)
        if self.legacy:
            self.inputs['provider_config'] = copy.deepcopy(config)
        else:
            self.inputs.update(config['inputs'])
        m = self.module
        provider = importlib.import_module(m.__package__ + '.provider_config')
        self.runtime = importlib.import_module(m.__package__ + '.local_qwen_runtime')
        try:
            effective = provider.merge_provider_config(self.inputs, self.inputs.get('provider_config'), api_mode_map={
                provider.PROVIDER_SEEDANCE: m.SEEDANCE_API_MODE,
                provider.PROVIDER_WORKSHOP: m.AI_WORKSHOP_API_MODE,
                provider.PROVIDER_OPENAI: m.OPENAI_API_MODE,
                provider.PROVIDER_LOCAL: m.LOCAL_QWEN_API_MODE})
            if effective.get('api_mode') == provider.STRATA_API_MODE:
                raise OptimizationError('Strata 服务没有由工坊控制的模型卸载接口，请使用 T8 本地 GGUF 或云端渠道。')
            self.local = m.is_local_qwen_api_mode(effective.get('api_mode'))
        except OptimizationError:
            raise
        except Exception as error:
            raise OptimizationError('T8 配置无效，请检查原版节点及其共享渠道配置。') from error
        if not _BUSY.acquire(blocking=False):
            raise OptimizationError('另一组 T8 优化仍在运行，请稍后重试。')
        self.owned = True

    def enhance(self, segment, *, project=None, external=None):
        from .t8_media import segment_media
        self.check()
        values = dict(self.inputs)
        values.update(segment_media(project, segment, external))
        values['first_frame'] = values['last_frame'] = None
        values['prompt'] = segment['compiled_prompt']
        # Segment routing belongs to the Workshop, independent of the T8 canvas draft.
        values['task_type'] = 'Ref2VA' if values['reference_images'] or values['reference_videos'] else 'T2VA'
        frames = int(segment['frames'])
        seconds = frames / 24
        # Native Normal enhancement casts duration to int; never silently truncate the segment.
        values['duration_seconds'] = math.ceil(seconds)
        values['relay_duration_seconds'] = seconds
        if frames % 24 and values.get('relay_mode') != self.module.RELAY:
            context = values.get('reference_context', '')
            timing = f'Workbench timing metadata: frame_count={frames}; fps=24; exact_duration_seconds={seconds:.9f}.'
            values['reference_context'] = context + ('\n' if context else '') + timing
        self.last_dispatch = {'task_type': values['task_type'], 'frames': frames, 'fps': 24,
                              'exact_duration_seconds': seconds,
                              't8_duration_seconds': seconds if values.get('relay_mode') == self.module.RELAY else values['duration_seconds']}
        # Runtime isolation only: never restore another segment's previous paid result.
        values['recovery_slot'] = 'h3wb-' + uuid.uuid4().hex
        values['recovery_action'] = self.module.RECOVERY_ACTION_NORMAL
        if self.local:
            # Reuse one native model during preparation; force release at the H3 barrier.
            values['local_unload_policy'] = self.runtime.LOCAL_KEEP_WARM
            if values.get('provider_config') is not None:
                values['provider_config'] = {**values['provider_config'], 'local_unload_policy': self.runtime.LOCAL_KEEP_WARM}
            self.local_started = True
        result = self.cls.execute(**values)
        self.check()
        return result.args[0]

    def close(self):
        if self.closed:
            return
        try:
            if self.local_started:
                provider = importlib.import_module(self.module.__package__ + '.local_qwen_provider')
                provider.LOCAL_QWEN_MANAGER.release()
            self.closed = True
        finally:
            if self.owned:
                self.owned = False
                _BUSY.release()

"""Queue-only adapter: retain the canvas T8 node's configuration without running its draft."""
import copy

ENHANCER = 'MiniMaxH3PromptEnhancerT8'
ADAPTER = 'H3WorkbenchT8DispatchConfig'
SCHEMA = 'h3wb-t8-enhancer/v1'
MANAGED = {'prompt', 'first_frame', 'last_frame', 'reference_images', 'reference_videos',
           'task_type', 'duration_seconds', 'relay_duration_seconds'}


def managed(name):
    return name in MANAGED or name.startswith(('reference_images.', 'reference_videos.'))


class T8DispatchConfig:
    """Internal queue node; upstream optional configuration uses ordinary Comfy dependency resolution."""
    CATEGORY = '_internal/H3Workbench'
    DEPRECATED = True  # Queue helper, hidden from the normal add-node menu.
    FUNCTION = 'collect'
    RETURN_TYPES = ('T8_LLM_PROVIDER_CONFIG',)

    @classmethod
    def INPUT_TYPES(cls):
        import nodes
        enhancer = nodes.NODE_CLASS_MAPPINGS.get(ENHANCER)
        schema = enhancer.INPUT_TYPES() if enhancer else {}
        result = {}
        for group in ('required', 'optional'):
            result[group] = {}
            for name, spec in schema.get(group, {}).items():
                if managed(name):continue
                spec = copy.deepcopy(spec)
                if len(spec)>1:spec[1].pop('lazy', None)
                result[group][name] = spec
        result['optional']['_h3wb_output'] = ('INT', {'default': 0})
        return result

    def collect(self, _h3wb_output=0, **inputs):
        if _h3wb_output != 0:
            raise ValueError('请连接完整 T8 增强器的 enhanced_prompt 输出。')
        return ({'schema_version': SCHEMA, 'inputs': inputs},)


def _linked(value):
    return isinstance(value, list) and len(value) == 2 and isinstance(value[1], int)


def resolve_optimizer_config(prompt, unique_id):
    """Read T8 widget values from the submitted graph. Do not rewrite other nodes."""
    from .prompt_optimizer import OptimizationError
    if not isinstance(prompt, dict):
        raise OptimizationError('缺少工作流快照，无法读取 T8 设置。')
    entry = prompt.get(str(unique_id)) or {}
    edge = (entry.get('inputs') or {}).get('prompt_optimizer')
    if not _linked(edge):
        raise OptimizationError('请连接完整 T8 提示词增强器的 enhanced_prompt 到 prompt_optimizer。')
    source = prompt.get(str(edge[0])) or {}
    if source.get('class_type') != ENHANCER:
        raise OptimizationError('请连接完整 T8 提示词增强器的 enhanced_prompt 到 prompt_optimizer。')
    if edge[1] != 0:
        raise OptimizationError('请连接完整 T8 增强器的 enhanced_prompt 输出。')
    values = {}
    for name, value in (source.get('inputs') or {}).items():
        if managed(name):
            continue
        if _linked(value):
            raise OptimizationError(f'T8 的 {name} 是连线。请把该项直接写在 T8 节点上；工坊不会改写其他节点。')
        values[name] = value
    return {'schema_version': SCHEMA, 'inputs': values}


def register_prompt_adapter():
    """Kept for older imports. Queue graphs are not rewritten."""
    return None

"""Queue-only adapter: retain the canvas T8 node's configuration without running its draft."""
import copy
import json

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


def adapt_prompt(payload):
    """Replace only the submitted dependency; the saved workflow and visible nodes stay intact."""
    graph = payload.get('prompt', {})
    candidates = set()
    for node_id, entry in list(graph.items()):
        if entry.get('class_type') != 'H3DirectorWorkbench':continue
        try:enabled = json.loads(entry['inputs']['project_data'])['settings'].get('prompt_optimization', False)
        except (KeyError, TypeError, ValueError):continue
        edge = entry['inputs'].get('prompt_optimizer')
        if not isinstance(edge, list) or len(edge)!=2:continue
        source_id = str(edge[0]);source = graph.get(source_id, {})
        if source.get('class_type') != ENHANCER:continue
        candidates.add(source_id)
        if not enabled:
            del entry['inputs']['prompt_optimizer']
            continue
        adapter_id = f'{node_id}:t8-dispatch'
        while adapter_id in graph:adapter_id += '_'
        values = {name:value for name,value in source.get('inputs', {}).items() if not managed(name)}
        values['_h3wb_output'] = edge[1]
        graph[adapter_id] = {'class_type': ADAPTER, 'inputs': values}
        entry['inputs']['prompt_optimizer'] = [adapter_id, 0]
    for source_id in candidates:
        if source_id in {str(value) for value in payload.get('partial_execution_targets', [])}:
            continue
        used = any(isinstance(value, list) and len(value)==2 and str(value[0])==source_id
                   for entry in graph.values() for value in entry.get('inputs', {}).values())
        if not used:graph.pop(source_id, None)
    return payload


def register_prompt_adapter():
    from server import PromptServer
    server = PromptServer.instance
    if server is not None and hasattr(server, 'add_on_prompt_handler') and not getattr(server, '_h3wb_t8_dispatch', False):
        server.add_on_prompt_handler(adapt_prompt)
        server._h3wb_t8_dispatch = True

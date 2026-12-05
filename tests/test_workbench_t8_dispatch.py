"""Single-wire native T8 dispatch, media alignment and queue dependency tests."""
import copy
import asyncio
import importlib
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

import test_workbench_runtime as fixture
from h3_workbench_test.workbench import t8_graph as graph, t8_adapter as adapter
from h3_workbench_test.workbench.project import default_project, compile_project
from h3_workbench_test.workbench.t8_media import segment_media


class GraphTests(unittest.TestCase):
    def payload(self, enabled=True):
        return {'prompt': {
            'workshop': {'class_type': 'H3DirectorWorkbench', 'inputs': {
                'project_data': json.dumps({'settings': {'prompt_optimization': enabled}}),
                'prompt_optimizer': ['t8', 0]}},
            't8': {'class_type': graph.ENHANCER, 'inputs': {
                'prompt': 'unused canvas draft', 'task_type': 'Ref2VA', 'duration_seconds': 8,
                'reference_images.reference_image_0': ['image', 0],
                'provider_config': ['provider', 0], 'storyboard_director_config': ['storyboard', 0]}},
            'provider': {'class_type': 'T8LLMProviderConfig', 'inputs': {}}},
            'extra_data': {'extra_pnginfo': {'workflow': {'original': True}}}}

    def test_single_wire_captures_native_settings_without_evaluating_canvas_draft(self):
        payload = self.payload(); saved = copy.deepcopy(payload['extra_data'])
        graph.adapt_prompt(payload); prompt = payload['prompt']
        self.assertNotIn('t8', prompt)
        config = prompt['workshop:t8-dispatch']['inputs']
        self.assertNotIn('prompt', config)
        self.assertNotIn('reference_images.reference_image_0', config)
        self.assertEqual(config['provider_config'], ['provider', 0])
        self.assertEqual(config['storyboard_director_config'], ['storyboard', 0])
        self.assertNotIn('duration_seconds', config)
        self.assertNotIn('task_type', config)
        self.assertEqual(payload['extra_data'], saved)
        self.assertEqual(prompt['workshop']['inputs']['prompt_optimizer'], ['workshop:t8-dispatch', 0])

    def test_off_removes_dependency_and_shared_native_consumers_are_preserved(self):
        payload = self.payload(False)
        graph.adapt_prompt(payload)
        self.assertNotIn('prompt_optimizer', payload['prompt']['workshop']['inputs'])
        self.assertNotIn('t8', payload['prompt'])
        payload = self.payload()
        payload['prompt']['preview'] = {'class_type': 'Preview', 'inputs': {'text': ['t8', 0]}}
        graph.adapt_prompt(payload)
        self.assertIn('t8', payload['prompt'])

    def test_wrong_output_is_rejected_before_any_model_call(self):
        with self.assertRaisesRegex(ValueError, 'enhanced_prompt'):
            graph.T8DispatchConfig().collect(_h3wb_output=1)

    def test_explicit_native_partial_execution_target_is_preserved(self):
        payload=self.payload();payload['partial_execution_targets']=['t8']
        graph.adapt_prompt(payload)
        self.assertIn('t8',payload['prompt'])


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.RuntimeTests(); self.f.setUp()

    def tearDown(self):
        self.f.tearDown()

    def test_assigned_images_follow_segment_ordinals_including_unmentioned_images(self):
        from PIL import Image
        import torch
        p = default_project(); p['segments'][0]['prompt'] = '<Picture 1> meets <Picture 3>'
        p['assets'] = []
        for name, color in [('c', 'red'), ('a', 'green'), ('b', 'blue')]:
            Image.new('RGB', (24, 32), color).save(self.f.root / (name + '.png'))
            p['assets'].append({'id': name, 'name': name, 'kind': 'image', 'file': name + '.png'})
        p['segments'][0]['assignments'] = [{'asset_id': name} for name in ('b', 'c', 'a')]
        plan = compile_project(p)
        refs = segment_media(plan['project'], plan['segments'][0])['reference_images']
        self.assertEqual(list(refs), ['reference_image_0', 'reference_image_1', 'reference_image_2'])
        self.assertTrue(torch.equal(refs['reference_image_0'][0, 0, 0], torch.tensor([0., 0., 1.])))
        self.assertTrue(torch.equal(refs['reference_image_1'][0, 0, 0], torch.tensor([1., 0., 0.])))
        external = {'ref_images': {'image_0': torch.zeros(1, 12, 12, 3)}}
        plan = compile_project(p, external_counts=[{'image': 1, 'video': 0, 'audio': 0}])
        refs = segment_media(plan['project'], plan['segments'][0], external)['reference_images']
        self.assertEqual(len(refs), 4)
        self.assertEqual(float(refs['reference_image_0'].sum()), 0)

    def test_video_reference_windows_match_h3_split_and_source_trim(self):
        p = default_project(); p['segments'][0].update(prompt='<Video 1> then <Video 2>', frames=413)
        p['assets'] = [{'id':'v','name':'v','kind':'video','file':'test.mp4','duration':30}]
        p['segments'][0]['assignments'] = [{'asset_id':'v','source_in':2,'source_out':22}]
        (self.f.root/'test.mp4').touch()
        plan = compile_project(p)
        from comfy_api.latest import InputImpl
        with patch.object(InputImpl, 'VideoFromFile', side_effect=lambda *args, **kw:kw):
            refs = segment_media(plan['project'], plan['segments'][0])['reference_videos']
        self.assertEqual(refs['reference_video_0'], {'start_time':2.,'duration':15})
        self.assertAlmostEqual(refs['reference_video_1']['start_time'],17)
        self.assertAlmostEqual(refs['reference_video_1']['duration'],413/24-15)


class NativeT8Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = fixture.COMFY/'custom_nodes/comfyui-minimax-h3-prompt-enhancer-T8'
        if not (root/'nodes.py').exists():
            raise unittest.SkipTest('Original T8 installation required for native integration checks')
        name = 'h3wb_native_t8_test'
        package = ModuleType(name); package.__path__ = [str(root)]
        sys.modules[name] = package
        cls.m = importlib.import_module(name+'.nodes')
        cls.native = cls.m.MiniMaxH3PromptEnhancer

    def test_native_entry_receives_exact_raw_text_media_and_advanced_settings(self):
        import nodes
        from comfy_api.latest import io
        m = self.m
        descriptor = {'schema_version':graph.SCHEMA, 'inputs': {
            'task_type':'Ref2VA', 'api_mode':m.LOCAL_QWEN_API_MODE,
            'duration_seconds':8, 'rewrite_mode':'balanced',
            'constraints':'User-configured native constraints', 'description_word_target':0}}
        original = copy.deepcopy(descriptor); calls = []
        def native_call(**kwargs):
            calls.append(kwargs); return io.NodeOutput('native output')
        segment = {'compiled_prompt':'原文 <Picture 1>。', 'reference_map':[], 'frames':192}
        with patch.dict(nodes.NODE_CLASS_MAPPINGS, {graph.ENHANCER:self.native}), \
             patch.object(self.native, 'execute', side_effect=native_call), \
             patch('h3_workbench_test.workbench.t8_media.segment_media', return_value={'reference_images':{'reference_image_0':'image'},'reference_videos':None}), \
             patch.object(importlib.import_module(m.__package__+'.local_qwen_provider').LOCAL_QWEN_MANAGER, 'release') as release:
            backend = adapter.T8Backend(descriptor, lambda:None)
            for _ in range(3):
                self.assertEqual(backend.enhance(segment), 'native output')
                release.assert_not_called()
            backend.close(); backend.close(); release.assert_called_once()
        self.assertEqual(descriptor, original)
        self.assertEqual([c['prompt'] for c in calls], ['原文 <Picture 1>。']*3)
        self.assertEqual(calls[0]['reference_images'], {'reference_image_0':'image'})
        self.assertEqual(calls[0]['constraints'], original['inputs']['constraints'])
        self.assertEqual(calls[0]['duration_seconds'],8)
        self.assertEqual(len({c['recovery_slot'] for c in calls}),3)
        self.assertEqual(calls[0]['recovery_action'],m.RECOVERY_ACTION_NORMAL)

    def test_original_execute_builds_result_using_native_authoring_function(self):
        import nodes
        m = self.m
        values = adapter.defaults(self.native)
        values.update(prompt='raw original', task_type='T2VA', api_mode=m.OPENAI_API_MODE,
                      custom_model='test-model', openai_base_url='http://127.0.0.1:9/v1',
                      recovery_slot='h3wb-unit-native-entry')
        with patch.object(m, 'enhance_prompt', return_value='original T8 output') as enhance:
            result = self.native.execute(**values)
        self.assertEqual(result.args[0], 'original T8 output')
        self.assertEqual(enhance.call_args.kwargs['prompt'],'raw original')

    def test_original_t8_builds_visual_llm_request_with_each_ordered_reference(self):
        import torch
        import nodes
        captured=[]
        class Provider:
            def __init__(self, settings, vision=False):
                captured.append({'vision':vision})
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def complete(self,messages,**kwargs):
                captured.append(messages)
                return 'subject_definitions: <Subject 1> is the person in <Picture 1>.\nintegrated_multimodal_description: [Shot 1] 人物平静站立。\noverall_soundscape: N/A\nnon_diegetic_music: N/A'
        descriptor={'schema_version':graph.SCHEMA,'inputs':{
            'api_mode':self.m.LOCAL_QWEN_API_MODE,'task_type':self.m.TASK_TYPE_LABELS['Ref2VA'],
            'local_context_size':32768,'local_max_tokens':4096}}
        segment={'compiled_prompt':'<Picture 1> 与 <Picture 2> 平静站立。','reference_map':[], 'frames':39}
        external={'ref_images':{'image_0':torch.zeros(1,32,32,3),'image_1':torch.ones(1,32,32,3)}}
        with patch.dict(nodes.NODE_CLASS_MAPPINGS,{graph.ENHANCER:self.native}), \
             patch.object(self.m,'LocalQwenProvider',Provider), \
             patch.object(importlib.import_module(self.m.__package__+'.local_qwen_provider').LOCAL_QWEN_MANAGER,'release'):
            backend=adapter.T8Backend(descriptor,lambda:None)
            try:output=backend.enhance(segment,external=external)
            finally:backend.close()
        self.assertTrue(captured[0]['vision'])
        parts=[part for msg in captured[1] if isinstance(msg['content'],list) for part in msg['content']]
        images=[part for part in parts if part.get('type')=='image_url']
        self.assertEqual(len(images),2)
        self.assertNotEqual(images[0]['image_url'],images[1]['image_url'])
        request=json.dumps(captured[1],ensure_ascii=False)
        self.assertIn('Target duration: 2.00 seconds',request)
        self.assertIn('exact_duration_seconds=1.625000000',request)
        self.assertIn('人物平静站立',output)

    def test_queue_collector_schema_matches_native_controls_and_config_links(self):
        import nodes
        with patch.dict(nodes.NODE_CLASS_MAPPINGS, {graph.ENHANCER:self.native}):
            schema = graph.T8DispatchConfig.INPUT_TYPES()
        self.assertNotIn('prompt', schema['required'])
        self.assertNotIn('task_type', schema['required'])
        self.assertNotIn('duration_seconds', schema['required'])
        self.assertIn('rewrite_mode', schema['required'])
        self.assertIn('provider_config', schema['optional'])
        self.assertNotIn('reference_images', schema['optional'])

    def test_mixed_segments_route_from_actual_media_and_own_frame_counts(self):
        import nodes
        import torch
        from comfy_api.latest import io
        from h3_workbench_test.workbench.prompt_optimizer import PromptOptimizer
        inputs={'task_type':self.m.TASK_TYPE_LABELS['Ref2VA'],'duration_seconds':99,
                'relay_duration_seconds':99,'api_mode':self.m.LOCAL_QWEN_API_MODE,
                'reference_context':'User context','output_language':'English','rewrite_mode':'strict'}
        config={'schema_version':graph.SCHEMA,'inputs':inputs}
        original=copy.deepcopy(config);calls=[]
        def native_call(**values):calls.append(values);return io.NodeOutput('Native output')
        segments=[{'id':f's{i}','index':i,'frames':frames,'compiled_prompt':f'Original {i}','reference_map':[]}
                  for i,frames in enumerate([192,39,73,192])]
        external=[None,{'ref_images':{'image_0':torch.ones(1,16,16,3)}},
                  {'ref_videos':{'video_0':torch.zeros(5,16,16,3)}},None]
        with patch.dict(nodes.NODE_CLASS_MAPPINGS,{graph.ENHANCER:self.native}), \
             patch.object(self.native,'execute',side_effect=native_call), \
             patch.object(importlib.import_module(self.m.__package__+'.local_qwen_provider').LOCAL_QWEN_MANAGER,'release') as release:
            service=PromptOptimizer(config,lambda:None,lambda message:None)
            try:
                for s,refs in zip(segments,external):service.optimize(s,external=refs)
            finally:service.close()
            release.assert_called_once()
        self.assertEqual([c['task_type'] for c in calls],['T2VA','Ref2VA','Ref2VA','T2VA'])
        self.assertEqual([c['duration_seconds'] for c in calls],[8,2,4,8])
        self.assertEqual([c['prompt'] for c in calls],[s['compiled_prompt'] for s in segments])
        self.assertEqual(calls[0]['reference_context'],'User context')
        self.assertIn('exact_duration_seconds=1.625000000',calls[1]['reference_context'])
        self.assertTrue(calls[1]['reference_context'].startswith('User context\n'))
        self.assertIsNone(calls[3]['reference_images']);self.assertIsNone(calls[3]['reference_videos'])
        self.assertEqual([c['output_language'] for c in calls],['English']*4)
        self.assertEqual(service.records[1]['dispatch']['exact_duration_seconds'],39/24)
        self.assertEqual(service.records[1]['dispatch']['t8_duration_seconds'],2)
        self.assertEqual(config,original)

    def test_explicit_native_relay_mode_gets_exact_segment_duration(self):
        import nodes
        from comfy_api.latest import io
        config={'schema_version':graph.SCHEMA,'inputs':{'relay_mode':self.m.RELAY,
                'api_mode':self.m.OPENAI_API_MODE,'relay_duration_seconds':99}}
        with patch.dict(nodes.NODE_CLASS_MAPPINGS,{graph.ENHANCER:self.native}), \
             patch.object(self.native,'execute',return_value=io.NodeOutput('native')) as execute:
            backend=adapter.T8Backend(config,lambda:None)
            try:backend.enhance({'frames':39,'compiled_prompt':'Original','reference_map':[]})
            finally:backend.close()
        self.assertEqual(execute.call_args.kwargs['relay_duration_seconds'],1.625)
        self.assertEqual(backend.last_dispatch['t8_duration_seconds'],1.625)
        self.assertEqual(execute.call_args.kwargs['relay_mode'],self.m.RELAY)

    def test_real_comfy_executor_dispatches_each_segment_without_running_t8_canvas_draft(self):
        import execution
        import nodes
        from comfy_api.latest import io
        from h3_workbench_test import H3DirectorWorkbench
        from h3_workbench_test.workbench.prompt_optimizer import PromptOptimizer
        events = []
        class Models:
            FUNCTION='run'; RETURN_TYPES=('MODEL','VAE','CLIP')
            @classmethod
            def INPUT_TYPES(cls): return {'required':{}}
            def run(self): return object(),object(),object()
        class Workshop(H3DirectorWorkbench):
            def generate(self, project_data, prompt_optimizer=None, **kwargs):
                plan = compile_project(json.loads(project_data))
                service = PromptOptimizer(prompt_optimizer,lambda:None,lambda message:None)
                try:
                    for segment in plan['segments']:
                        service.optimize(segment,project=plan['project'])
                finally:
                    service.close()
                events.append('video barrier')
                return None,None,None,24.,0,'report'
        class Output:
            FUNCTION='run'; RETURN_TYPES=(); OUTPUT_NODE=True
            @classmethod
            def INPUT_TYPES(cls): return {'required':{'text':('STRING',{'forceInput':True})}}
            def run(self,text): return ()
        p=default_project();p['settings']['prompt_optimization']=True
        p['segments']=[{**copy.deepcopy(p['segments'][0]),'id':f's{i}','prompt':f'原文 {i}'} for i in range(3)]
        values=adapter.defaults(self.native)
        values.update(prompt='Canvas draft must not execute',task_type=self.m.TASK_TYPE_LABELS['T2VA'],
                      api_mode=self.m.OPENAI_API_MODE,custom_model='test',openai_base_url='http://127.0.0.1:9/v1')
        prompt={
            'models':{'class_type':'T8ProbeModels','inputs':{}},
            't8':{'class_type':graph.ENHANCER,'inputs':values},
            'workshop':{'class_type':'H3DirectorWorkbench','inputs':{'model':['models',0],
                'video_vae':['models',1],'audio_vae':['models',1],'clip':['models',2],
                'project_data':json.dumps(p),'prompt_optimizer':['t8',0]}},
            'output':{'class_type':'T8ProbeOutput','inputs':{'text':['workshop',5]}}}
        graph.adapt_prompt({'prompt':prompt})
        mapping={graph.ENHANCER:self.native,graph.ADAPTER:graph.T8DispatchConfig,
                 'H3DirectorWorkbench':Workshop,'T8ProbeModels':Models,'T8ProbeOutput':Output}
        def native_call(**kwargs):
            events.append(kwargs['prompt']);return io.NodeOutput('native output')
        with patch.dict(nodes.NODE_CLASS_MAPPINGS,mapping), patch.object(self.native,'execute',side_effect=native_call):
            valid,_,outputs,errors=asyncio.run(execution.validate_prompt('single-wire',prompt,None))
            self.assertTrue(valid,errors)
            server=SimpleNamespace(client_id=None,send_sync=lambda *args:None,last_node_id=None)
            executor=execution.PromptExecutor(server,cache_type=execution.CacheType.NONE,cache_args={'ram':0,'ram_inactive':0})
            executor.execute(prompt,'single-wire',execute_outputs=outputs)
            self.assertTrue(executor.success,executor.status_messages)
        self.assertEqual(events,['原文 0','原文 1','原文 2','video barrier'])


if __name__ == '__main__':
    unittest.main()

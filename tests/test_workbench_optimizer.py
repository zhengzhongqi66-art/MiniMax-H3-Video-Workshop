"""Dispatcher tests: T8 owns all prompt content and format decisions."""
import copy
import asyncio
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import test_workbench_runtime as fixture
from h3_workbench_test import H3DirectorWorkbench
from h3_workbench_test.workbench import prompt_optimizer as opt
from h3_workbench_test.workbench.project import default_project,compile_project
CONFIG={'schema_version':'t8-llm-provider-config/v1','provider':'fixture'}
def native(body='A scene.'):
    return 'integrated_multimodal_description: [Shot 1] '+body+'\noverall_soundscape: N/A\nnon_diegetic_music: N/A'
class FakeBackend:
    def __init__(self,text=None):
        self.text=native() if text is None else text
        self.calls=0;self.closed=False;self.requests=[]
    def enhance(self,segment,**kwargs):
        self.requests.append((copy.deepcopy(segment),kwargs))
        return self.complete(segment['compiled_prompt'])
    def complete(self,messages):
        self.calls+=1;self.messages=messages;return self.text
    def close(self):self.closed=True
class OptimizerTests(unittest.TestCase):
    def test_t8_text_is_forwarded_verbatim_without_workbench_content_rules(self):
        self.segment['compiled_prompt']='原文保持原样。'
        text='T8 的返回文本，包含“引号”、镜头变化和原版格式。\n'
        backend=FakeBackend(text);service=self.service(backend)
        result=service.optimize(self.segment,project={'id':'source-project'},external={'fixture':True})
        self.assertEqual(result['compiled_prompt'],text)
        self.assertEqual(backend.messages,'原文保持原样。')
        self.assertEqual(backend.requests[0][1],{'project':{'id':'source-project'},'external':{'fixture':True}})
        self.assertEqual(service.records[0]['engine'],'T8-native')
        self.assertNotIn('rules',service.records[0])

    def test_only_transport_integrity_is_checked_after_t8_returns(self):
        for value in ('','   ',None,{},'x'*(opt.MAX_TEXT+1)):
            with self.subTest(value_type=type(value).__name__):
                backend=FakeBackend();backend.text=value
                with self.assertRaisesRegex(opt.OptimizationError,'T8 返回'):
                    self.service(backend).optimize(self.segment)

    def test_dispatch_cannot_reload_after_the_resource_barrier(self):
        backend=FakeBackend();service=self.service(backend);service.close();service.close()
        self.assertTrue(backend.closed)
        with self.assertRaisesRegex(opt.OptimizationError,'优化阶段已结束'):service.optimize(self.segment)
        self.assertEqual(backend.calls,0)

    def setUp(self):
        self.f = fixture.RuntimeTests();self.f.setUp()
        p = default_project();p['segments'][0]['prompt'] = 'A scene'
        self.segment = compile_project(p)['segments'][0]

    def tearDown(self):self.f.tearDown()


    def service(self, backend, check=lambda:None):
        return opt.PromptOptimizer(CONFIG, check, lambda message:None, backend=backend)

    def test_every_segment_call_is_fresh_and_original_segment_never_changes(self):
        original = copy.deepcopy(self.segment);backend = FakeBackend()
        service = self.service(backend)
        first = service.optimize(self.segment);second = service.optimize(self.segment)
        self.assertEqual(self.segment, original)
        self.assertEqual(first['compiled_prompt'], native())
        self.assertEqual(second, first);self.assertEqual(backend.calls, 2)
        self.assertNotIn('reused', service.records[0])
        self.assertEqual(list(self.f.root.rglob('*.json')), [])
        service.close();self.assertTrue(backend.closed)

    def test_old_cache_is_ignored_and_a_new_execution_calls_backend_again(self):
        backend = FakeBackend();service = self.service(backend);service.optimize(self.segment)
        path=self.f.root/'prompt-optimization';path.mkdir()
        (path/'old-result.json').write_text(json.dumps({'text':native('Old cached text.')}),encoding='utf-8')
        self.service(backend).optimize(self.segment);self.assertEqual(backend.calls, 2)
        self.segment['compiled_prompt'] = 'Different original'
        service.optimize(self.segment);self.assertEqual(backend.calls, 3)

    def test_cancellation_after_provider_return_cannot_commit_a_late_result(self):
        backend = FakeBackend();cancelled = False
        def complete(messages):
            nonlocal cancelled
            cancelled = True
            return native()
        backend.complete = complete
        def check():
            if cancelled:raise RuntimeError('cancelled')
        with self.assertRaisesRegex(RuntimeError, 'cancelled'):self.service(backend, check).optimize(self.segment)
        self.assertEqual(list(self.f.root.rglob('*.json')), [])

    def test_optional_config_is_lazy_and_old_workflows_default_to_off(self):
        p=default_project();node=H3DirectorWorkbench()
        self.assertEqual(node.check_lazy_status(json.dumps(p)), [])
        p['settings']['prompt_optimization']=True
        self.assertEqual(node.check_lazy_status(json.dumps(p)), ['prompt_optimizer'])
        self.assertEqual(node.check_lazy_status(json.dumps(p), CONFIG), [])
        schema=node.INPUT_TYPES()
        self.assertEqual(schema['optional']['prompt_optimizer'], ('STRING,T8_LLM_PROVIDER_CONFIG', {'lazy':True}))
        with self.assertRaisesRegex(opt.OptimizationError, '连接'):
            opt.PromptOptimizer(None,lambda:None,lambda message:None)

    def test_native_executor_skips_connected_t8_branch_when_disabled(self):
        import execution
        import nodes
        events=[];received=[]
        class Models:
            FUNCTION='run';RETURN_TYPES=('MODEL','VAE','CLIP')
            @classmethod
            def INPUT_TYPES(cls):return {'required':{}}
            def run(self):return (object(),object(),object())
        class T8Branch:
            FUNCTION='run';RETURN_TYPES=('T8_LLM_PROVIDER_CONFIG',)
            @classmethod
            def INPUT_TYPES(cls):return {'required':{}}
            def run(self):events.append('T8 executed');return (CONFIG,)
        class Workshop(H3DirectorWorkbench):
            def generate(self,model,video_vae,audio_vae,clip,project_data,prompt_optimizer=None,**kwargs):
                received.append(prompt_optimizer)
                return (None,None,None,24.0,0,'probe')
        class Output:
            FUNCTION='run';RETURN_TYPES=();OUTPUT_NODE=True
            @classmethod
            def INPUT_TYPES(cls):return {'required':{'report':('STRING',{'forceInput':True})}}
            def run(self,report):return ()
        mappings={'OptimizerTestModels':Models,'OptimizerTestT8':T8Branch,
                  'OptimizerTestWorkshop':Workshop,'OptimizerTestOutput':Output}
        server=SimpleNamespace(client_id=None,send_sync=lambda *args:None)
        setattr(server,'last'+'_node_id',None)
        with patch.dict(nodes.NODE_CLASS_MAPPINGS,mappings):
            for active in (False,True):
                p=default_project();p['settings']['prompt_optimization']=active
                graph={'models':{'class_type':'OptimizerTestModels','inputs':{}},
                       't8':{'class_type':'OptimizerTestT8','inputs':{}},
                       'workshop':{'class_type':'OptimizerTestWorkshop','inputs':{
                           'model':['models',0],'video_vae':['models',1],'audio_vae':['models',1],
                           'clip':['models',2],'project_data':json.dumps(p),'prompt_optimizer':['t8',0]}},
                       'output':{'class_type':'OptimizerTestOutput','inputs':{'report':['workshop',5]}}}
                valid,_,outputs,errors=asyncio.run(execution.validate_prompt('bypass-probe',graph,None))
                self.assertTrue(valid,errors)
                executor=execution.PromptExecutor(server,cache_type=execution.CacheType.NONE,
                                                  cache_args={'ram':0,'ram_inactive':0})
                executor.execute(graph,'bypass-probe',execute_outputs=outputs)
                self.assertTrue(executor.success,executor.status_messages)
                self.assertEqual(len(events),int(active))
                self.assertEqual(received[-1],CONFIG if active else None)

if __name__=="__main__":unittest.main()

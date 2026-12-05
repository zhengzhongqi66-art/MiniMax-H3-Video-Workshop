"""Text bypass contracts; fixtures never call a paid provider or load a model."""
import copy
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_workbench_runtime as fixture
from h3_workbench_test import H3DirectorWorkbench
from h3_workbench_test.workbench import prompt_optimizer as opt
from h3_workbench_test.workbench import t8_adapter
from h3_workbench_test.workbench.project import default_project, compile_project

CONFIG = {'schema_version': 't8-llm-provider-config/v1', 'provider': 'fixture'}


def native(body='A scene.'):
    return ('integrated_multimodal_description: [Shot 1] ' + body +
            '\n\noverall_soundscape: N/A\n\nnon_diegetic_music: N/A')


class FakeBackend:
    def __init__(self, text=None):
        self.text = text or native()
        self.calls = 0
        self.closed = False

    def complete(self, messages):
        self.calls += 1
        self.messages = messages
        return self.text
    def close(self):self.closed = True


class OptimizerTests(unittest.TestCase):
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

    def test_native_dialogue_is_verbatim_including_negative_words_and_order(self):
        source = '女孩说：<d>[Chinese] 你别走。</d>'
        self.assertEqual(opt.validate_result(source, native('<d>[Chinese] 你别走。</d>')), native('<d>[Chinese] 你别走。</d>'))
        for text in (native('<d>[Chinese] 留下来。</d>'), native('<d>[Chinese] 你别走。</d><d>[Chinese] 好。</d>')):
            with self.assertRaises(opt.OptimizationError):opt.validate_result(source, text)
        with self.assertRaises(opt.OptimizationError):opt.validate_result('招牌写着“别走”', native('The sign reads Stay.'))

    def test_quoted_visual_composition_is_semantic_but_spoken_or_visible_text_is_literal(self):
        source='最后镜头停留在“三人背影与行李箱”的完整构图上。'
        self.assertEqual(opt.protected_text(source),[])
        self.assertEqual(opt.validate_result(source,native('The final composition shows three people from behind and a suitcase.')),native('The final composition shows three people from behind and a suitcase.'))
        for source in ('招牌写着“三人背影与行李箱”的画面。','人物说“三人背影与行李箱”的镜头。'):
            self.assertEqual(opt.protected_text(source),['三人背影与行李箱'])
            with self.assertRaises(opt.OptimizationError):opt.validate_result(source,native('A scene.'))

    def test_visual_motion_quotes_use_context_while_dialogue_and_written_words_stay_exact(self):
        visual=['使列车真正“横贯画面”。','让纸飞机“从画面右侧飞到左侧”。','镜头强调“浅景深与柔和光影”。','采用“手持跟拍”的镜头。']
        for source in visual:
            with self.subTest(source=source):self.assertEqual(opt.protected_text(source),[])
        literal=['人物说：\n\n“横贯画面”。','爸爸回应：\n\n“横贯画面”。','画面中的招牌写着“横贯画面”。',
                 '镜头拍到“横贯画面”四字。','画面上显示“横贯画面”。','镜头里写出“横贯画面”。',
                 '旁白：“横贯画面”。','角色名为“横贯画面”。','“横贯画面”。']
        for source in literal:
            with self.subTest(source=source):
                self.assertEqual(opt.protected_text(source),['横贯画面'])
                with self.assertRaisesRegex(opt.OptimizationError,'横贯画面'):opt.validate_result(source,native('A scene.'))

    def test_negative_production_rules_are_text_only_and_not_a_negative_channel(self):
        source = '镜头不要抖动，人物说“你别走”。'
        text = native('The camera remains steady. She says <d>[Chinese] 你别走</d>.')
        self.assertEqual(opt.validate_result(source, text), text)
        self.assertIn('NEVER rewrite negation inside spoken dialogue', opt.messages(source)[0]['content'])
        with self.assertRaises(opt.OptimizationError):opt.validate_result(source, text+'\nnegative_prompt: shaky')
        with self.assertRaisesRegex(opt.OptimizationError,'正面目标'):
            opt.validate_result('不要背景音乐',native('No background music.'))

    def test_reference_format_keeps_the_exact_existing_reference_set(self):
        source = '<Picture 1> 是人，<Audio 1> 是其音色。'
        text = ('subject_definitions: <Subject 1> is the person in <Picture 1>. <Audio 1> is their voice reference.\n'
                'summary: [reference generation + audio reference] The person speaks.\n'
                'retention_analysis: <Subject 1>: fully_preserved.\n'
                'detailed_description: [Shot 1] <Subject 1> speaks using <Audio 1>.\n'
                'overall_soundscape: N/A\nnon_diegetic_music: N/A')
        self.assertEqual(opt.validate_result(source, text), text)
        for bad in (text.replace('<Picture 1>', '<Picture 2>'), text.replace('<Audio 1>', ''), text+' <Video 1>'):
            with self.assertRaises(opt.OptimizationError):opt.validate_result(source, bad)

    def test_missing_duplicate_fields_new_cuts_and_incomplete_outputs_are_rejected(self):
        for bad in ('', 'CLARIFICATION_REQUIRED: Which person?', '```text\n'+native()+'\n```',
                    native().replace('overall_soundscape:', 'non_diegetic_music:'),
                    native('[Shot 2] At 00:01.000, another scene.'),
                    native().replace('N/A', '')):
            with self.subTest(bad=bad), self.assertRaises(opt.OptimizationError):opt.validate_result('A scene',bad)
        unlabeled=native().replace('[Shot 1] ','')
        self.assertEqual(opt.validate_result('A scene',unlabeled),native())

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
        self.assertEqual(schema['optional']['prompt_optimizer'], ('T8_LLM_PROVIDER_CONFIG', {'lazy':True}))
        with self.assertRaisesRegex(opt.OptimizationError, '连接'):
            opt.PromptOptimizer(None,lambda:None,lambda message:None)

    def test_chinese_numbered_shots_are_existing_shots_not_new_cuts(self):
        source='镜头1，中全景，人物站在门口。\n镜头2，人物走到桌边。\n镜头3，人物放下杯子。'
        text=native('A person stands.\n[Shot 2] The person approaches the table.\n[Shot 3] The person sets down the cup.')
        self.assertEqual(opt.shot_ids(source),['1','2','3'])
        self.assertEqual(opt.validate_result(source,text),text)
        self.assertEqual(opt.shot_ids('镜头一：站立。镜头二：落座。'),['1','2'])
        self.assertIn('["1", "2", "3"]',opt.messages(source)[1]['content'])
        with self.assertRaises(opt.OptimizationError):opt.validate_result(source,text.replace('[Shot 3]','[Shot 4]'))

    def test_bracketed_and_markdown_shot_headings_preserve_the_existing_cuts(self):
        source='【镜头一：0—3秒｜室内】\n一个人站着。\n【镜头二：3—6秒｜室外】\n人物走出门。\n切入镜头二时保留声音。'
        text=native('A person stands indoors.\n[Shot 2] The person walks outside.')
        self.assertEqual(opt.shot_ids(source),['1','2'])
        self.assertEqual(opt.validate_result(source,text),text)
        self.assertEqual(opt.shot_ids('### 镜头一：站立。\n- 镜头二：落座。'),['1','2'])
        with self.assertRaises(opt.OptimizationError):opt.validate_result(source,text.replace('[Shot 2]','[Shot 3]'))

    def test_unnumbered_framing_changes_are_not_assumed_to_be_one_continuous_shot(self):
        source='女孩特写，指向远处建筑。父母双人特写，互相看了一眼。'
        text=native('Close-up of the girl pointing.\n[Shot 2] A close-up of the parents exchanging glances.')
        self.assertEqual(opt.validate_result(source,text),text)
        self.assertIn('Explicit single-shot constraint: False',opt.messages(source)[1]['content'])
        with self.assertRaisesRegex(opt.OptimizationError,'连续递增'):
            opt.validate_result(source,text.replace('[Shot 2]','[Shot 3]'))

    def test_explicit_one_take_constraints_are_still_enforced_without_numbering(self):
        multi=native('A person stands.\n[Shot 2] A close-up.')
        for source in ('一镜到底，镜头从全景推到特写。','采用“一镜到底”的拍摄方式。','一个镜头拍完人物动作。','Single continuous shot of a person.','No cuts. A person stands.'):
            with self.subTest(source=source):
                self.assertTrue(opt.requires_single_shot(source))
                with self.assertRaisesRegex(opt.OptimizationError,'要求单镜头'):opt.validate_result(source,multi)
        self.assertFalse(opt.requires_single_shot('不要一镜到底，分别拍全景和特写。'))
        self.assertFalse(opt.requires_single_shot('人物说：“一镜到底。”'))

    def test_cloud_call_has_no_automatic_retry_and_preserves_cancellation(self):
        calls=[];closed=[]
        m=SimpleNamespace(requests=SimpleNamespace(Session=lambda:SimpleNamespace(close=lambda:closed.append(True))),
                          request_chat_completion=lambda **kwargs:calls.append(kwargs) or SimpleNamespace(text=native()),
                          apply_chat_request_options=lambda payload,**kwargs:payload,
                          _is_seedance_chat_endpoint=lambda url:False,REQUEST_TIMEOUT=(20,300))
        backend=object.__new__(t8_adapter.T8Backend)
        backend.module=m;backend.check=lambda:None;backend.api_key='not-a-real-secret';backend.url='http://fixture.invalid'
        backend.model='test';backend.options={};backend.local=backend.strata=None
        self.assertEqual(backend.complete(opt.messages('A scene')),native())
        self.assertEqual(calls[0]['retry_delays'],());self.assertTrue(calls[0]['require_complete']);self.assertTrue(closed)

    def test_local_failures_keep_the_specific_cause_and_never_retry(self):
        cases=[('Local GGUF output was truncated/interrupted. Increase output/context tokens or disable thinking.','被截断'),
               ('Local GGUF context budget is too small for the connected prompt','上下文不足'),
               ('Qwen returned no final answer. Disable thinking','最终回答'),
               ('CUDA error: out of memory','显存不足'),
               ('llama-server response is missing choices','前置异常')]
        for reason,expected in cases:
            with self.subTest(reason=reason):
                original=RuntimeError(reason);calls=[]
                def complete(*args,**kwargs):calls.append(True);raise original
                backend=object.__new__(t8_adapter.T8Backend);backend.check=lambda:None
                backend.local=SimpleNamespace(complete=complete)
                with self.assertRaisesRegex(opt.OptimizationError,expected) as caught:
                    backend.complete(opt.messages('A scene'))
                self.assertIs(caught.exception.__cause__,original);self.assertEqual(len(calls),1)

    def test_local_backend_keeps_one_provider_until_explicit_release(self):
        events=[]
        provider=SimpleNamespace(complete=lambda *args,**kwargs:events.append('text') or native(),
                                 close=lambda **kwargs:events.append(('release',kwargs)))
        backend=object.__new__(t8_adapter.T8Backend);backend.local=provider;backend.check=lambda:None
        backend.complete(opt.messages('First'));backend.complete(opt.messages('Second'))
        self.assertEqual(events,['text','text'])
        backend.close();self.assertEqual(events[-1],('release',{'force':True}))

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
        server=SimpleNamespace(client_id=None,send_sync=lambda *args:None,last_node_id=None)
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


if __name__=='__main__':unittest.main()

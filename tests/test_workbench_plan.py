"""Boundary and dependency regressions for the product plan, without ComfyUI."""
import copy
import importlib.util
import json
from pathlib import Path
import unittest

spec=importlib.util.spec_from_file_location('workbench_plan',Path(__file__).resolve().parents[1]/'workbench/project.py')
plan=importlib.util.module_from_spec(spec);spec.loader.exec_module(plan)

class PlanTests(unittest.TestCase):
    def project(self):
        p=plan.default_project();p['segments'][0]['prompt']='First shot'
        p['segments'].extend([{'id':'second','frames':192,'context':22,'prompt':'Second','assignments':[]},
                              {'id':'third','frames':192,'context':0,'prompt':'Independent','assignments':[]}])
        return p

    def test_av_runtime_windows_own_their_overlap_without_tail_padding(self):
        p=self.project();p['segments'][0]['frames']=360
        result=plan.compile_project(p)
        self.assertEqual([s['frames'] for s in result['segments']],[362,192,192])
        self.assertEqual(result['frames'],724)
        self.assertEqual(result['segments'][1]['sample_frames'],192)
        self.assertEqual(result['segments'][1]['visible_frames'],170)
        self.assertEqual(result['segments'][1]['tail_padding'],0)
        self.assertEqual(result['segments'][1]['start'],340)

    def test_inventory_is_not_a_reference(self):
        p=self.project();p['assets']=[{'id':'a','kind':'image','file':'a.png'}]
        self.assertEqual(plan.compile_project(p)['segments'][0]['assignments'],[])
        p['segments'][0]['prompt']='A @[a]'
        with self.assertRaisesRegex(ValueError,'未分配'):plan.compile_project(p)

    def test_reference_order_is_segment_local(self):
        p=self.project();p['assets']=[{'id':x,'kind':'image','file':x+'.png'} for x in ['a','b']]
        p['segments'][0].update(prompt='@[a] and @[b]',assignments=[{'asset_id':'b'},{'asset_id':'a'}])
        self.assertEqual(plan.compile_project(p)['segments'][0]['compiled_prompt'],'<Picture 2> and <Picture 1>')

    def test_no_unknown_native_reference(self):
        p=self.project();p['segments'][0]['prompt']='Look at <Video 1>'
        with self.assertRaisesRegex(ValueError,'不存在'):plan.compile_project(p)

    def test_positional_prompt_never_changes_when_actual_reference_order_changes(self):
        p=self.project();p['assets']=[{'id':x,'kind':'image','file':x+'.png'} for x in ['a','b']]
        text='<Picture 1> is the person; <Picture 2> is the product.'
        p['segments'][0].update(prompt=text,assignments=[{'asset_id':'b'},{'asset_id':'a'}])
        segment=plan.compile_project(p)['segments'][0]
        self.assertEqual(segment['compiled_prompt'],text)
        self.assertEqual([(x['asset_id'],x['ordinal']) for x in segment['reference_map']],[('b',1),('a',2)])

    def test_audio_source_preflight_distinguishes_reference_and_locked(self):
        p=self.project();p['assets']=[{'id':'voice','kind':'audio','file':'voice.wav'}]
        plan.validate_audio_source(plan.normalize(p))
        p['audio']={'mode':'original','master':''}
        with self.assertRaisesRegex(ValueError,'锁定来源'):plan.validate_audio_source(plan.normalize(p))
        p['audio']['master']='voice';plan.validate_audio_source(plan.normalize(p))

    def test_dependency_stops_at_disconnected_segment(self):
        result=plan.compile_project(self.project())
        self.assertEqual(plan.affected_segments(result,0),[0,1])

    def test_source_and_context_bounds(self):
        for context in [1,23,1000]:
            p=self.project();p['segments'][1]['context']=context
            with self.assertRaises(ValueError):plan.compile_project(p)
        p=self.project();p['segments'][0]['frames']=5;p['segments'][1]['context']=22
        with self.assertRaisesRegex(ValueError,'超过前段'):plan.compile_project(p)

    def test_reference_canvas_grid_validation_and_legacy_follow_output(self):
        p=self.project();p['assets']=[{'id':'v','kind':'video','file':'v.mp4','duration':8}]
        p['segments'][0]['assignments']=[{'asset_id':'v'}]
        ref=plan.normalize(p)['segments'][0]['assignments'][0]
        self.assertEqual((ref['reference_width'],ref['reference_height']),(0,0))
        for width,height in [(513,288),(512,0),(-32,288),(float('nan'),288),(16385,32)]:
            p['segments'][0]['assignments'][0].update(reference_width=width,reference_height=height)
            with self.assertRaises(ValueError):plan.normalize(p)
        p['segments'][0]['assignments'][0].update(reference_width=512,reference_height=288)
        result=plan.compile_project(p);self.assertEqual(result['frames'],554)

    def test_uint64_survives_json(self):
        p=self.project();p['settings']['seed']=str(2**64-1)
        self.assertEqual(plan.normalize(json.dumps(p))['settings']['seed'],str(2**64-1))

    def test_version_paths_nonfinite_and_shape_rejected(self):
        for mutate in [lambda p:p.update(schema_version=99),lambda p:p.update(id='../escape'),
                       lambda p:p['settings'].update(width=129),lambda p:p['settings'].update(rho=float('nan'))]:
            p=self.project();mutate(p)
            with self.assertRaises(ValueError):plan.compile_project(p)

if __name__=='__main__':unittest.main()

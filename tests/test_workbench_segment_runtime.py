"""CPU regressions for preview ownership and dead model bookkeeping."""
import copy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_workbench_runtime
from h3_workbench_test.workbench import segment_runtime as runtime
from comfy.patcher_extension import WrappersMP


class PreviewModel:
    def __init__(self, wrapper):
        self.wrappers={WrappersMP.OUTER_SAMPLE:{'kj_preview_override':[wrapper]}}

    def clone(self):
        result=copy.copy(self)
        result.wrappers={kind:{name:list(items) for name,items in group.items()}
                         for kind,group in self.wrappers.items()}
        return result

    def add_wrapper_with_key(self,kind,key,wrapper):
        self.wrappers.setdefault(kind,{})[key]=[wrapper]


class SegmentRuntimeTests(unittest.TestCase):
    def test_native_model_patcher_clones_keep_progress_wrapper(self):
        import torch
        from comfy.model_patcher import ModelPatcher
        source=ModelPatcher(torch.nn.Linear(2,2),torch.device('cpu'),torch.device('cpu'))
        preview=SimpleNamespace(preview_frames=1024,max_resolution=1024,preview_fps=24,frames=[])
        setattr(preview,'node'+'_id','8')
        source.add_wrapper_with_key(WrappersMP.OUTER_SAMPLE,'kj_preview_override',preview)
        monitor=runtime.SegmentMonitor(2,3,True,lambda value:None)
        prepared=runtime.prepare_preview_model(source,monitor).clone()
        self.assertIs(prepared.get_wrappers(WrappersMP.OUTER_SAMPLE,'h3_workshop_progress')[0].__self__,monitor)
        self.assertEqual(prepared.get_wrappers(WrappersMP.OUTER_SAMPLE,'kj_preview_override')[0].preview_frames,16)
        self.assertIs(source.get_wrappers(WrappersMP.OUTER_SAMPLE,'kj_preview_override')[0],preview)

    def test_preview_limits_are_private_to_each_segment_and_keep_external_node_id(self):
        preview=SimpleNamespace(preview_frames=1024,max_resolution=1024,preview_fps=24,frames=['old'])
        setattr(preview,'node'+'_id','8')
        source=PreviewModel(preview)
        first=runtime.SegmentMonitor(1,2,True,lambda value:None)
        second=runtime.SegmentMonitor(2,2,True,lambda value:None)
        model=runtime.prepare_preview_model(source,first)
        continued=runtime.prepare_preview_model(source,second).clone()
        wrapper=model.wrappers[WrappersMP.OUTER_SAMPLE]['kj_preview_override'][0]
        self.assertEqual((wrapper.preview_frames,wrapper.max_resolution,wrapper.preview_fps),(16,512,12))
        self.assertEqual(getattr(wrapper,'node'+'_id'),'8')
        self.assertEqual((preview.preview_frames,preview.max_resolution,preview.preview_fps),(1024,1024,24))
        self.assertEqual(preview.frames,['old'])
        self.assertIs(continued.wrappers[WrappersMP.OUTER_SAMPLE]['h3_workshop_progress'][0].__self__,second)
        preview.preview_frames=1
        self.assertEqual(runtime.prepare_preview_model(source,first).wrappers[WrappersMP.OUTER_SAMPLE]['kj_preview_override'][0].preview_frames,1)

    def test_second_segment_reports_both_sampling_phases_and_forwards_callbacks(self):
        messages=[];steps=[]
        monitor=runtime.SegmentMonitor(2,3,True,messages.append)

        def sample(noise,latent,sampler,sigmas,mask,callback,disable,seed,latent_shapes):
            for step in range(len(sigmas)-1):callback(step,'x0','x',len(sigmas)-1)
            return 'sampled'

        for sigmas in ([1,.8,.6],[.6,.2,0]):
            result=monitor.sample(sample,None,None,None,sigmas,None,
                                  lambda *args:steps.append(args),False,42,[(1,24,2,4,4)])
            self.assertEqual(result,'sampled')
        self.assertEqual(len(steps),4)
        self.assertIn('片段 2/3：低清采样 2/2',messages)
        self.assertIn('片段 2/3：高清采样 2/2',messages)
        self.assertEqual([stage['stage'] for stage in monitor.timings],['sample_low','lift','sample_high'])

    def test_cleanup_removes_only_dead_h3_slots_by_identity(self):
        h3=type('MiniMaxH3',(),{})()
        other=object()
        class Slot:
            def __init__(self,model,dead):self.inner=model;self.dead=dead
            def is_dead(self):return self.dead
            def real_model(self):return self.inner
            def __eq__(self,other):return True
        other_slot=Slot(other,True);live=Slot(h3,False);dead=Slot(h3,True)
        slots=[other_slot,live,dead]
        with patch.object(runtime.mm,'current_loaded_models',slots):
            self.assertEqual(runtime.evict_dead_h3_models(),1)
            self.assertEqual(len(slots),2)
            self.assertIs(slots[0],other_slot);self.assertIs(slots[1],live)
            self.assertEqual(runtime.evict_dead_h3_models(),0)


if __name__=='__main__':unittest.main()

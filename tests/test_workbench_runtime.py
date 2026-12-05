"""Real PCM, nested checkpoint and portable-project tests on CPU."""
import asyncio
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
import wave
import zipfile
import io
import os
from unittest.mock import patch

PLUGIN=Path(__file__).resolve().parents[1]
COMFY=Path(os.environ.get('COMFYUI_ROOT',str(PLUGIN.parent.parent)))
if not (COMFY/'nodes.py').is_file():raise unittest.SkipTest('Set COMFYUI_ROOT to the ComfyUI source directory')
sys.path.insert(0,str(COMFY))
from comfy.cli_args import args
args.cpu=True
from aiohttp import web
from server import PromptServer
PromptServer.instance=SimpleNamespace(routes=web.RouteTableDef(),send_sync=lambda *x:None)
import folder_paths
import torch
import numpy as np

spec=importlib.util.spec_from_file_location('h3_workbench_test',PLUGIN/'__init__.py',submodule_search_locations=[str(PLUGIN)])
package=importlib.util.module_from_spec(spec);sys.modules[spec.name]=package;spec.loader.exec_module(package)
from h3_workbench_test.workbench.project import default_project,compile_project,digest
from h3_workbench_test.workbench.cache import SegmentCache
from h3_workbench_test.workbench import media
from h3_workbench_test.workbench.http import _archive,_import_archive
from comfy.nested_tensor import NestedTensor

class RuntimeTests(unittest.TestCase):
    def setUp(self):
        parent=Path(tempfile.gettempdir())/'h3-workbench-testcases';parent.mkdir(parents=True,exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(dir=parent)
        self.root=Path(self.tmp.name).resolve();self.root.relative_to(parent.resolve())
        folder_paths.set_input_directory(str(self.root))
        samples=((np.arange(44100*3,dtype=np.int32)%20000)-10000).astype(np.int16)
        with wave.open(str(self.root/'original.wav'),'wb') as f:
            f.setparams((1,2,44100,0,'NONE','not compressed'));f.writeframes(samples.tobytes())
        self.samples=torch.from_numpy(samples.astype(np.float32)/32768).reshape(1,1,-1)
        self.project=default_project();self.project['segments'][0]['prompt']='A scene'
        self.project['assets']=[{'id':'voice','name':'Original','file':'original.wav','kind':'audio','duration':3}]
        self.project['audio']={'mode':'original','master':'voice','source_in':.25}

    def tearDown(self):self.tmp.cleanup()

    def test_original_pcm_matches_av_runtime_exact_interval_and_padding(self):
        plan=compile_project(self.project);s=plan['segments'][0]
        material=media.make_plan(plan['project'],s)
        actual=media.original_audio(material)
        begin=round(.25*44100);count=round(s['sample_frames']/24*44100)
        expected=self.samples[...,begin:begin+count]
        expected=torch.nn.functional.pad(expected,(0,count-expected.shape[-1]))
        self.assertTrue(torch.equal(actual['waveform'],expected))

    def test_original_second_window_uses_av_runtime_global_start_once(self):
        import copy
        first=self.project['segments'][0];first['frames']=39
        second=copy.deepcopy(first);second.update(id='second',context=22)
        self.project['segments'].append(second)
        plan=compile_project(self.project);segment=plan['segments'][1]
        material=media.make_plan(plan['project'],segment)
        self.assertEqual(material['timeline']['selection']['start'],17/24)
        actual=media.original_audio(material)
        begin=round((.25+17/24)*44100);count=round(39/24*44100)
        expected=self.samples[...,begin:begin+count]
        expected=torch.nn.functional.pad(expected,(0,count-expected.shape[-1]))
        self.assertTrue(torch.equal(actual['waveform'],expected))

    def test_audio_zero_mask_preserves_video_mask(self):
        video=torch.rand(1,24,7,2,2);audio=torch.rand(1,32,1,37)
        mask=torch.rand(1,1,7,1,1)
        target={'samples':NestedTensor((video,audio)),'noise_mask':NestedTensor((mask,torch.ones(1,1,1,37)))}
        encoded={'samples':torch.full_like(audio,.25)}
        out=media.finite.MiniMaxH3LockAudioLatent.execute(target,encoded).args[0]
        vm,am=out['noise_mask'].unbind();v,a=out['samples'].unbind()
        self.assertTrue(torch.equal(vm,mask));self.assertEqual(torch.count_nonzero(am),0)
        self.assertTrue(torch.equal(v,video));self.assertTrue(torch.equal(a,encoded['samples']))

    def test_reference_audio_uses_local_trim_in_every_segment(self):
        import copy
        p=copy.deepcopy(self.project);p['audio']['mode']='generate'
        p['segments'][0].update(frames=39,assignments=[{'asset_id':'voice','source_in':.5,'source_out':1.5}])
        s=copy.deepcopy(p['segments'][0]);s.update(id='next',context=22);p['segments'].append(s)
        plan=compile_project(p)
        for segment in plan['segments']:
            material=media.make_plan(plan['project'],segment)
            self.assertEqual(material['timeline']['audios'][0]['trimStart'],.5)
            self.assertEqual(material['timeline']['audios'][0]['audioMode'],'reference')
            with patch.object(media.timeline,'_decode_audio',return_value={'waveform':torch.zeros(1,1,44100),'sample_rate':44100}) as decode:
                refs=media.timeline._build_references(material['timeline'],64,64,39)
                self.assertEqual(len(refs[3]),1);self.assertEqual(decode.call_args.args[1:],(.5,1.))

    def test_actual_image_encoder_order_matches_cards(self):
        p=default_project();p['segments'][0].update(prompt='<Picture 1> <Picture 2>',assignments=[{'asset_id':'b'},{'asset_id':'a'}])
        p['assets']=[{'id':v,'kind':'image','file':v+'.png'} for v in ['a','b']]
        for v in ['a','b']:(self.root/(v+'.png')).write_bytes(b'fixture')
        plan=compile_project(p);material=media.make_plan(plan['project'],plan['segments'][0])
        with patch.object(media.timeline,'_load_image',side_effect=lambda path,*args:torch.full((1,2,2,3),1. if path.stem=='b' else 2.)):
            refs=media.timeline._build_references(material['timeline'],64,64,192)
        self.assertEqual([float(x[0,0,0,0]) for x in refs[0].values()],[1.,2.])

    def test_actual_video_reference_order_is_independent_of_timeline_position(self):
        p=default_project();p['segments'][0].update(prompt='<Video 1> <Video 2>',frames=192,
            assignments=[{'asset_id':'late','start_frame':48},{'asset_id':'early','start_frame':0},{'asset_id':'guide','mode':'guide'}])
        p['assets']=[{'id':v,'kind':'video','file':v+'.mp4','duration':2} for v in ['early','late','guide']]
        plan=compile_project(p);material=media.make_plan(plan['project'],plan['segments'][0])
        specs=media.timeline._video_reference_specs(material['timeline'],64,64)
        self.assertEqual([x['clip_id'] for x in specs],['late','early'])
        self.assertEqual([x['timeline_start'] for x in specs],[2.,0.])
        self.assertEqual([x['asset_id'] for x in plan['segments'][0]['reference_map']],['late','early'])

    def test_image_reference_canvas_and_fit_are_applied_then_restored(self):
        from PIL import Image
        Image.new('RGB',(128,64),'red').save(self.root/'picture.png')
        p=default_project();p['settings'].update(width=64,height=64)
        p['assets']=[{'id':'pic','kind':'image','file':'picture.png'}]
        p['segments'][0].update(prompt='<Picture 1>',assignments=[{'asset_id':'pic','fit':'fit'}])
        def image():
            plan=compile_project(p);s=plan['segments'][0];material=media.make_plan(plan['project'],s)
            with media.reference_fit(plan['project'],s):
                return media.timeline._build_references(material['timeline'],64,64,s['sample_frames'])[0]['ref_image_0']
        original=image();self.assertEqual(tuple(original.shape),(1,64,128,3))
        self.assertTrue(torch.all(original[...,0]==1))
        p['segments'][0]['assignments'][0].update(reference_width=64,reference_height=64)
        fitted=image();self.assertEqual(tuple(fitted.shape),(1,64,64,3))
        self.assertEqual(float(fitted[0,0,32,0]),0.)
        p['segments'][0]['assignments'][0]['fit']='crop'
        self.assertEqual(float(image()[0,0,32,0]),1.)
        p['segments'][0]['assignments'][0].update(reference_width=128,reference_height=64)
        self.assertEqual(tuple(image().shape),(1,64,128,3))
        # The context must not leak a custom canvas to a later material decode.
        raw=media.timeline._load_image(self.root/'picture.png',64,64)
        self.assertEqual(tuple(raw.shape),(1,64,64,3))

    def test_portrait_picture_reaches_h3_without_landscape_padding(self):
        from PIL import Image
        Image.new('RGB',(64,96),'red').save(self.root/'portrait.png')
        p=default_project();p['settings'].update(width=128,height=64)
        p['assets']=[{'id':'person','kind':'image','file':'portrait.png'}]
        p['segments'][0].update(prompt='A landscape shot of <Picture 1>',assignments=[{'asset_id':'person','fit':'fit'}])
        plan=compile_project(p);s=plan['segments'][0]
        # Capture the actual hand-off to H3 without loading a model or VAE.
        with patch.object(media.timeline,'_execute_h3_independent_first',return_value=('positive','latent')) as encode:
            with patch.object(media.timeline,'_apply_h3_guides',return_value='positive'):
                media.encode(plan['project'],s,None,None,None)
        image=encode.call_args.args[-4]['ref_image_0']
        self.assertEqual(tuple(image.shape),(1,96,64,3))
        self.assertTrue(torch.all(image[...,0]==1))
        self.assertEqual(encode.call_args.args[4:6],(128,64))

    def test_low_resolution_video_references_keep_frame_times_and_original_pcm(self):
        import av
        import copy
        from fractions import Fraction
        with av.open(str(self.root/'source.mkv'),'w',format='matroska') as container:
            video=container.add_stream('ffv1',rate=24);video.width=128;video.height=96;video.pix_fmt='bgr0'
            audio=container.add_stream('pcm_s16le',rate=44100);audio.layout='mono'
            for i in range(24):
                frame=av.VideoFrame.from_ndarray(np.full((96,128,3),i*10,dtype=np.uint8),format='rgb24')
                frame.pts=i;frame.time_base=Fraction(1,24)
                for packet in video.encode(frame):container.mux(packet)
            for packet in video.encode():container.mux(packet)
            samples=((np.arange(44100,dtype=np.int32)%20000)-10000).astype(np.int16).reshape(1,-1)
            frame=av.AudioFrame.from_ndarray(samples,format='s16',layout='mono')
            frame.sample_rate=44100;frame.pts=0;frame.time_base=Fraction(1,44100)
            for packet in audio.encode(frame):container.mux(packet)
            for packet in audio.encode():container.mux(packet)
        p=default_project();p['settings'].update(width=192,height=64)
        p['assets']=[{'id':'v','kind':'video','file':'source.mkv','duration':1,'has_audio':True}]
        p['segments'][0].update(prompt='<Video 1>',frames=22,assignments=[{'asset_id':'v','source_in':.125,'source_out':.875,'start_frame':2}])
        p['audio']={'mode':'original','master':'','source_in':0}
        def materialize(value):
            plan=compile_project(value);s=plan['segments'][0]
            master=media.make_plan(plan['project'],s,master=True,output_frames=plan['frames'])
            waveform=media.original_audio(master)
            ref_project=copy.deepcopy(plan['project']);ref_project['audio']['mode']='generate'
            material=media.make_plan(ref_project,s)
            specs=media.timeline._video_reference_specs(material['timeline'],192,64)
            with media.reference_fit(ref_project,s):
                refs=media.timeline._build_references(material['timeline'],192,64,s['sample_frames'])
            return refs[1]['ref_video_0'],specs[0],waveform
        before,spec_before,pcm_before=materialize(p)
        p['segments'][0]['assignments'][0].update(reference_width=64,reference_height=32)
        after,spec_after,pcm_after=materialize(p)
        self.assertEqual(tuple(before.shape),(18,96,128,3))
        self.assertTrue(torch.allclose(before[:,0,0],before[:,48,64],atol=1/255))
        self.assertEqual(tuple(after.shape),(18,32,64,3))
        # Constant-color frames expose temporal resampling or dropped frames.
        self.assertTrue(torch.allclose(before[:,48,64],after[:,16,32],atol=1/255))
        for key in ['source_start','duration','timeline_start','timeline_end']:
            self.assertEqual(spec_before[key],spec_after[key])
        self.assertEqual(pcm_before['sample_rate'],pcm_after['sample_rate'])
        self.assertTrue(torch.equal(pcm_before['waveform'],pcm_after['waveform']))
        self.assertGreater(torch.count_nonzero(pcm_after['waveform']),0)
        # Both guide routes receive the same reduced canvas.
        for mode in ['guide','boundary']:
            p['segments'][0].update(prompt='Continue',assignments=[{**p['segments'][0]['assignments'][0],'mode':mode}])
            plan=compile_project(p);s=plan['segments'][0]
            ref_project={**plan['project'],'audio':{'mode':'generate'}}
            material=media.make_plan(ref_project,s)
            with media.reference_fit(ref_project,s):
                refs=media.timeline._build_references(material['timeline'],128,96,s['sample_frames'])
            self.assertTrue(refs[4])
            self.assertTrue(all(tuple(g['image'].shape[1:3])==(32,64) for g in refs[4]))

    def test_nested_checkpoint_recovery_and_incomplete_state(self):
        cache=SegmentCache(self.root/'cache');key=digest({'seed':'18446744073709551615'})
        d=cache.directory(key);(d/'video.mkv').write_bytes(b'video-fixture')
        state={'latent':{'samples':NestedTensor((torch.ones(1,24,7,2,2),torch.zeros(1,32,1,37)))},
               'low':torch.ones(1,24,7,1,1),'seed':'18446744073709551615'}
        self.assertIsNone(cache.load(key));cache.save(key,state,{'frames':22})
        loaded,meta=cache.load(key)
        self.assertTrue(torch.equal(loaded['latent']['samples'].unbind()[0],state['latent']['samples'].unbind()[0]))
        self.assertTrue(torch.equal(loaded['low'],state['low']));self.assertEqual(loaded['seed'],state['seed'])
        cache.invalidate(key);self.assertIsNone(cache.load(key))

    def test_zip_restores_assets_and_rejects_traversal(self):
        exported=_archive(self.project);restored=_import_archive(exported)
        self.assertNotEqual(restored['id'],self.project['id'])
        file=media.safe_file(restored['assets'][0]['file'])
        self.assertEqual(file.read_bytes(),(self.root/'original.wav').read_bytes())
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,'w') as archive:
            archive.writestr('../escape.txt','bad');archive.writestr('project.json',json.dumps(self.project))
        with self.assertRaisesRegex(ValueError,'越界'):_import_archive(buffer.getvalue())

if __name__=='__main__':unittest.main()

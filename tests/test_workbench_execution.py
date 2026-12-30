"""Recovery/cancellation behavior through the executor, with a CPU sampler fixture."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import test_workbench_runtime as fixture
from h3_workbench_test.workbench import execution as ex
from comfy_api.latest import io
from comfy.nested_tensor import NestedTensor
import torch

class VideoVAE:
    def decode(self,video):
        frames=5+17*((video.shape[2]-2)//5)
        return torch.full((1,frames,64,64,3),.5)
    def encode(self,pixels):
        t=2+5*((pixels.shape[0]-5)//17)
        return torch.full((1,24,t,2,2),.5)

class AudioVAE:
    audio_sample_rate=44100
    def encode(self,pixels):return torch.zeros(1,32,1,round(pixels.shape[1]/44100*40))

class ExecutorTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.RuntimeTests();self.f.setUp();fixture.folder_paths.set_output_directory(str(self.f.root/'output'))
        self.p=fixture.default_project();self.p['settings'].update(width=64,height=64,selflift=False,seed_mode='fixed',seed='42')
        self.p['segments']=[{'id':f's{i}','frames':22,'context':0 if i==0 else 5,
                            'prompt':'A scene','assignments':[],'sound':'generate'} for i in range(3)]
        self.calls=0;self.fail_at=None
        def encode(project,seg,*args):
            t=2+5*((seg['sample_frames']-5)//17)
            return [],{'samples':NestedTensor((torch.zeros(1,24,t,2,2),torch.zeros(1,32,1,round(seg['sample_frames']/24*40))))}
        def sample(noise,guider,sampler,sigmas,target):
            self.calls+=1
            if self.fail_at==self.calls:raise ex.mm.InterruptProcessingException()
            return io.NodeOutput(target,target)
        def decode_audio(vae,samples):
            video=samples['samples'].unbind()[0];frames=5+17*((video.shape[2]-2)//5)
            return {'waveform':torch.zeros(1,1,round(frames/24*44100)),'sample_rate':44100}
        continuation=SimpleNamespace(execute=lambda positive,target,index,c,soft,model,sigmas,**kwargs:io.NodeOutput(positive,target,c,model))
        self.stack=[patch.object(ex,'recipe_signature',return_value=({'fixture':'known'},True)),
                    patch.object(ex.media,'encode',side_effect=encode),
                    patch.object(ex,'BasicGuider',SimpleNamespace(execute=lambda *args:io.NodeOutput('guider'))),
                    patch.object(ex,'RandomNoise',SimpleNamespace(execute=lambda *args:io.NodeOutput('noise'))),
                    patch.object(ex,'SamplerCustomAdvanced',SimpleNamespace(execute=sample)),
                    patch.object(ex,'vae_decode_audio',side_effect=decode_audio),
                    patch.object(ex.finite,'MiniMaxH3FiniteLatentContinuation',continuation)]
        for item in self.stack:item.start()
    def tearDown(self):
        for item in reversed(self.stack):item.stop()
        self.f.tearDown()
    def run_project(self,project=None,sigmas=None,prompt_optimizer=None):
        return ex.execute(object(),VideoVAE(),AudioVAE(),object(),json.dumps(project or self.p),None,None,
                          object(),sigmas if sigmas is not None else torch.linspace(1,0,13),{},'12',
                          prompt_optimizer=prompt_optimizer)
    def report(self,result):return result['ui']['h3_workbench'][0]

    def test_cancelled_chain_recovers_from_completed_predecessor(self):
        self.fail_at=2
        with self.assertRaises(ex.mm.InterruptProcessingException):self.run_project()
        completed=list((self.f.root/'output').rglob('complete.json'))
        self.assertEqual(len(completed),1)
        self.fail_at=None;result=self.run_project();report=self.report(result)
        self.assertEqual(report['cache_hits'],[1]);self.assertEqual(report['recomputed'],[2,3]);self.assertTrue(report['complete'])
        self.assertEqual(report['frames'],56)

    def test_forced_middle_rerun_cannot_reuse_old_descendant_even_on_retry(self):
        self.run_project()
        root=self.f.root/'output/h3_workbench'/self.p['id']
        full_manifest=(root/'manifest.json').read_bytes()
        current=copy.deepcopy(self.p);current['settings'].update(run_scope='current',selected_segment='s1',force_rerun=True)
        partial=self.run_project(current);r=self.report(partial)
        self.assertEqual(r['recomputed'],[2]);self.assertFalse(r['complete']);self.assertNotIn('videos',partial['ui'])
        self.assertEqual(r['output_scope'],'current');self.assertEqual(r['frames'],17)
        self.assertEqual(len(partial['result'][1]),17)
        self.assertEqual((root/'manifest.json').read_bytes(),full_manifest)
        single=json.loads((root/'current-segment-manifest.json').read_text('utf-8'))
        self.assertEqual(single['segment_id'],'s1');self.assertEqual(len(single['keys']),1)
        restored=self.report(self.run_project())
        self.assertEqual(restored['cache_hits'],[1,2]);self.assertEqual(restored['recomputed'],[3]);self.assertTrue(restored['complete'])
        self.assertEqual(restored['frames'],56);self.assertEqual(restored['output_scope'],'all')

    def test_current_middle_exports_only_its_visible_frames_and_generated_audio_to_official_save(self):
        import av
        from fractions import Fraction
        from comfy_extras.nodes_video import CreateVideo,SaveVideo
        self.p['settings'].update(run_scope='current',selected_segment='s1')
        waves=[]
        def decode_audio(vae,samples):
            wave=torch.arange(44000,dtype=torch.float32).reshape(1,1,-1)/88000+self.calls/10
            waves.append(wave)
            return {'waveform':wave,'sample_rate':48000}
        def decode_video(vae,video):return torch.full((1,22,64,64,3),self.calls/10)
        with patch.object(ex,'vae_decode_audio',side_effect=decode_audio), \
             patch.object(VideoVAE,'decode',decode_video), \
             patch.object(ex,'assemble',side_effect=AssertionError('Standard output must not encode internally')):
            result=self.run_project()
        report=self.report(result);_,images,audio,fps,count,_=result['result']
        self.assertEqual(self.calls,2);self.assertEqual(report['recomputed'],[1,2])
        self.assertEqual(report['output_start_frame'],22);self.assertEqual(report['processed_frames'],39)
        self.assertEqual(report['output_segment'],2);self.assertEqual(report['output_segment_id'],'s1')
        self.assertEqual(count,17);self.assertEqual(len(images),17);self.assertEqual(fps,24)
        self.assertTrue(torch.allclose(images,torch.full_like(images,.2)))
        self.assertTrue(torch.equal(audio['waveform'],waves[1][...,10000:44000]))
        created=CreateVideo.execute(images=images,fps=fps,audio=audio).args[0]
        with patch.object(SaveVideo,'hidden',SimpleNamespace(prompt=None,extra_pnginfo=None)):
            SaveVideo.execute(video=created,filename_prefix='single/H3',format={'format':'mp4','codec':{'codec':'h264','encoding':{'encoding':'auto'}}})
        target=next((self.f.root/'output/single').glob('*.mp4'))
        with av.open(str(target)) as source:
            self.assertEqual(len(source.streams.audio),1)
            times=[Fraction(f.pts)*f.time_base for f in source.decode(video=0)]
        self.assertEqual(times,[Fraction(i,24) for i in range(17)])

    def test_current_first_middle_and_last_ignore_later_cached_independent_segments(self):
        for segment in self.p['segments']:segment['context']=0
        self.run_project();calls=self.calls
        for index in range(3):
            with self.subTest(index=index):
                current=copy.deepcopy(self.p)
                current['settings'].update(run_scope='current',selected_segment=f's{index}')
                result=self.run_project(current);report=self.report(result)
                self.assertEqual(self.calls,calls)
                self.assertEqual(report['cache_hits'],list(range(1,index+2)))
                self.assertEqual(report['output_start_frame'],index*22)
                self.assertEqual(report['complete'],index==2)
                self.assertEqual(report['output_scope'],'current')
                self.assertEqual(len(result['result'][1]),22);self.assertEqual(result['result'][4],22)

    def test_current_fixed_audio_is_silent_or_exact_original_timeline_interval(self):
        for mode in ['mute','original']:
            with self.subTest(mode=mode):
                current=copy.deepcopy(self.p)
                current['settings'].update(run_scope='current',selected_segment='s1')
                current['assets']=copy.deepcopy(self.f.project['assets'])
                current['audio']={**self.f.project['audio'],'mode':mode}
                result=self.run_project(current);audio=result['result'][2]
                self.assertEqual(audio['waveform'].shape[-1],round(17/24*audio['sample_rate']))
                if mode=='mute':self.assertEqual(torch.count_nonzero(audio['waveform']),0)
                else:
                    begin=round((.25+22/24)*44100);count=round(17/24*44100)
                    self.assertTrue(torch.equal(audio['waveform'],self.f.samples[...,begin:begin+count]))

    def test_current_standard_export_supports_both_frame_codecs_and_cleans_temporary_storage(self):
        for codec in ['raw','ffv1']:
            with self.subTest(codec=codec):
                current=copy.deepcopy(self.p)
                current['settings'].update(run_scope='current',selected_segment='s1',cache=False,cache_codec=codec)
                result=self.run_project(current)
                self.assertEqual(len(result['result'][1]),17)
                self.assertEqual(result['result'][2]['waveform'].shape[-1],round(17/24*44100))
                root=self.f.root/'output/h3_workbench'/self.p['id']
                self.assertFalse(list((root/'temporary').glob('*')))

    def test_current_low_memory_video_contains_only_selected_segment(self):
        import av
        self.p['settings'].update(run_scope='current',selected_segment='s1',output_mode='video')
        result=self.run_project()
        self.assertEqual(self.report(result)['delivery'],'video')
        self.assertEqual(result['result'][4],17)
        root=self.f.root/'output/h3_workbench'/self.p['id']
        target=next(root.glob('film-*.mp4'))
        with av.open(str(target)) as source:
            self.assertEqual(len(source.streams.audio),1)
            self.assertEqual(len(list(source.decode(video=0))),17)

    def test_no_recovery_cache_cleans_temporary_segments_but_keeps_movie(self):
        self.p['settings'].update(cache=False,output_mode='video')
        result=self.run_project();self.assertTrue(self.report(result)['complete'])
        root=self.f.root/'output/h3_workbench'/self.p['id']
        self.assertTrue(list(root.glob('film-*.mp4')));self.assertFalse(list((root/'temporary').glob('*')))

    def test_standard_output_hands_frames_audio_and_fps_to_official_create_and_save(self):
        import av
        from fractions import Fraction
        from comfy_extras.nodes_video import CreateVideo,SaveVideo
        from h3_workbench_test.workbench.node import H3DirectorWorkbench
        self.p['settings']['cache']=False
        with patch.object(ex,'assemble',side_effect=AssertionError('Standard output must not encode an MP4')):
            result=self.run_project()
        self.assertFalse(H3DirectorWorkbench.OUTPUT_NODE)
        self.assertNotIn('videos',result['ui']);self.assertEqual(self.report(result)['delivery'],'image_audio')
        video,images,audio,fps,count,_=result['result']
        self.assertIsInstance(video,ex.ExecutionBlocker);self.assertEqual(len(images),56);self.assertEqual(count,56);self.assertEqual(fps,24)
        root=self.f.root/'output/h3_workbench'/self.p['id']
        self.assertFalse(list(root.glob('film-*.mp4')));self.assertFalse(list((root/'temporary').glob('*')))
        created=CreateVideo.execute(images=images,fps=fps,audio=audio).args[0]
        components=created.get_components()
        self.assertTrue(torch.equal(components.audio['waveform'],audio['waveform']))
        with patch.object(SaveVideo,'hidden',SimpleNamespace(prompt=None,extra_pnginfo=None)):
            saved=SaveVideo.execute(video=created,filename_prefix='native/H3',format={'format':'mp4','codec':{'codec':'h264','encoding':{'encoding':'auto'}}})
        self.assertIsNotNone(saved.ui)
        target=next((self.f.root/'output/native').glob('*.mp4'))
        with av.open(str(target)) as source:
            self.assertEqual(len(source.streams.audio),1)
            times=[Fraction(f.pts)*f.time_base for f in source.decode(video=0)]
        self.assertEqual(times,[Fraction(i,24) for i in range(56)])

    def test_low_memory_output_does_not_collect_full_frame_batch_or_publish_preview(self):
        self.p['settings']['output_mode']='video'
        with patch.object(ex,'read_frame_batch',side_effect=AssertionError('Low-memory mode must not collect all images')):
            result=self.run_project()
        self.assertNotIn('videos',result['ui']);self.assertEqual(self.report(result)['delivery'],'video')
        self.assertIsInstance(result['result'][1],ex.ExecutionBlocker)

    def test_disk_frame_collection_preserves_order_and_rejects_timeline_mismatches(self):
        import numpy as np
        files=[]
        for i,(n,value) in enumerate([(2,10),(3,30)]):
            folder=self.f.root/f'cached{i}';folder.mkdir();np.save(folder/'frames.npy',np.full((n,2,2,3),value,dtype=np.uint8));files.append(folder/'video.mkv')
        images=ex.read_frame_batch(files,5)
        self.assertTrue(torch.allclose(images[:,0,0,0],torch.tensor([10,10,30,30,30])/255))
        for n in [4,6]:
            with self.assertRaisesRegex(ValueError,'帧数'):ex.read_frame_batch(files,n)

    def test_frame_codecs_are_exclusive_lossless_and_recoverable(self):
        import numpy as np
        self.run_project()
        root=self.f.root/'output/h3_workbench'/self.p['id']/'cache'
        folders=[p.parent for p in root.glob('*/complete.json')]
        self.assertEqual(len(folders),3)
        for folder in folders:
            self.assertTrue((folder/'frames.npy').exists())
            self.assertFalse((folder/'video.mkv').exists())
        self.assertEqual(self.report(self.run_project())['cache_hits'],[1,2,3])
        folder=folders[0]
        frames=torch.rand(35,64,64,3)
        raw=ex.write_frame_cache(folder,frames,'raw')
        expected=np.load(raw)
        ex.write_frame_cache(folder,frames,'ffv1')
        self.assertFalse(raw.exists())
        self.assertTrue(torch.equal((ex.read_frames(folder)*255).round().to(torch.uint8),torch.from_numpy(expected)))
        ex.write_frame_cache(folder,frames,'raw')
        self.assertFalse((folder/'video.mkv').exists())
        self.assertTrue(np.array_equal(np.load(raw),expected))

    def test_cancelled_raw_write_keeps_previous_frames_and_cleans_temporary_file(self):
        import numpy as np
        folder=self.f.root/'frames';folder.mkdir()
        target=ex.write_frame_cache(folder,torch.zeros(20,4,4,3),'raw')
        with patch.object(ex.mm,'throw_exception_if_processing_interrupted',side_effect=ex.mm.InterruptProcessingException):
            with self.assertRaises(ex.mm.InterruptProcessingException):
                ex.write_frame_cache(folder,torch.ones(20,4,4,3),'raw')
        self.assertEqual(np.count_nonzero(np.load(target)),0)
        self.assertEqual([p.name for p in folder.iterdir()],['frames.npy'])

    def test_low_memory_output_uses_only_ffv1_and_reports_stage_timings(self):
        self.p['settings'].update(output_mode='video',cache_codec='raw')
        result=self.run_project();report=self.report(result)
        self.assertEqual(report['effective']['cache_codec'],'ffv1')
        root=self.f.root/'output/h3_workbench'/self.p['id']/'cache'
        self.assertEqual(len(list(root.glob('*/video.mkv'))),3)
        self.assertFalse(list(root.glob('*/frames.npy')))
        self.assertEqual([s['segment'] for s in report['segment_timings']],[1,2,3])
        for segment in report['segment_timings']:
            stages={s['stage']:s for s in segment['stages']}
            self.assertTrue({'encode','decode_video','decode_audio','cache_frames','cache_state'}<=stages.keys())
            self.assertTrue(all(s['seconds']>=0 and s['status']=='complete' for s in stages.values()))

    def test_example_workflows_use_official_output_chain_and_valid_dynamic_save_fields(self):
        from comfy_extras.nodes_video import SaveVideo
        from comfy_api.latest._io import get_finalized_class_inputs,build_nested_inputs
        root=Path(__file__).resolve().parents[1]/'example_workflows'
        for path in root.glob('*.api.json'):
            data=json.loads(path.read_text('utf-8'));self.assertEqual(data['13']['class_type'],'CreateVideo');self.assertEqual(data['14']['class_type'],'SaveVideo')
            self.assertEqual(data['13']['inputs']['images'],['12',1]);self.assertEqual(data['13']['inputs']['audio'],['12',2]);self.assertEqual(data['13']['inputs']['fps'],['12',3])
            project=json.loads(data['12']['inputs']['project_data']);self.assertEqual(project['settings']['output_mode'],'frames')
            values=data['14']['inputs'];fields,_,v3=get_finalized_class_inputs(SaveVideo.INPUT_TYPES(),values)
            self.assertTrue(set(fields['required']).issubset(values));nested=build_nested_inputs(values,v3)
            self.assertEqual(nested['format']['codec']['encoding']['encoding'],'auto')
        for path in root.glob('*.json'):
            if path.name.endswith('.api.json'):continue
            data=json.loads(path.read_text('utf-8'));nodes={n['id']:n for n in data['nodes']}
            for link in data['links']:
                number,source,slot,target,target_slot,kind=link
                self.assertIn(number,nodes[source]['outputs'][slot]['links'])
                self.assertEqual(nodes[target]['inputs'][target_slot]['link'],number)
            self.assertEqual(nodes[13]['type'],'CreateVideo');self.assertEqual(nodes[14]['type'],'SaveVideo')

    def test_autolift_tier_changes_only_invalidate_2d_cache(self):
        self.p['settings'].update(selflift=True,upscaler='tiny.safetensors')
        info={'architecture':'2D','sharpness':True,'revision':'one'}
        with patch.object(ex.folder_paths,'get_filename_list',return_value=['tiny.safetensors']), \
             patch.object(ex.h3_upscaler,'inspect_checkpoint',return_value=info), \
             patch.object(ex.SelfLiftH3Sampler,'sample',side_effect=lambda *a,**k:(a[4],)) as lift:
            first=self.report(self.run_project())
            self.assertEqual(first['effective']['upscaler_architecture'],'2D')
            self.assertEqual(first['recomputed'],[1,2,3])
            self.assertEqual(self.report(self.run_project())['cache_hits'],[1,2,3])
            self.p['settings']['upscaler_sharpness']=5
            self.assertEqual(self.report(self.run_project())['recomputed'],[1,2,3])
            self.assertEqual(lift.call_args.kwargs['sharpness'],5)
            info.update(architecture='3D',sharpness=False,revision='two')
            result=self.report(self.run_project())
            self.assertEqual(result['recomputed'],[1,2,3])
            self.assertNotIn('upscaler_sharpness',result['effective'])
            self.p['settings']['upscaler_sharpness']=2
            self.assertEqual(self.report(self.run_project())['cache_hits'],[1,2,3])
            info.update(revision='three')
            self.assertEqual(self.report(self.run_project())['recomputed'],[1,2,3])

    def test_mask_and_tiling_error_occurs_before_sampler(self):
        self.p['audio']={'mode':'mute'};self.p['settings'].update(selflift=True,highres_tiling=True)
        with self.assertRaisesRegex(ValueError,'遮罩'):self.run_project()
        self.assertEqual(self.calls,0)

    def test_invalid_schedule_is_rejected_before_encoding(self):
        for sigmas in [torch.tensor([[1.,0.]]),torch.tensor([0.,1.]),torch.tensor([1.,float('nan')])]:
            with self.assertRaises(ValueError):self.run_project(sigmas=sigmas)
        self.assertEqual(self.calls,0)

    def test_external_group_and_version_validation(self):
        g={'family':'r2v','version':1,'prompt':'Use <Picture 1>','duration_sec':1,
           'ref_image_size':'max','ref_images':{0:torch.zeros(1,64,64,3)}}
        converted,groups=ex._external_project(self.p,g)
        plan=ex.compile_project(converted,external_counts=[{'image':1,'video':0,'audio':0}])
        self.assertEqual(plan['segments'][0]['frames'],39)
        self.assertEqual(plan['segments'][0]['compiled_prompt'],'Use <Picture 1>')
        with self.assertRaisesRegex(ValueError,'版本'):ex._external_project(self.p,{**g,'version':2})
        with self.assertRaisesRegex(ValueError,'Ref2VA'):ex._external_project(self.p,{**g,'family':'i2v'})

    def test_external_selflift_uses_actual_sigma_steps(self):
        pack={'enabled':True,'split_mode':'highres_steps','highres_steps':4,
              'lowres_scale':.6,'rho':0,'w_min':.5,'w_max':1,
              'h3_latent_model':'h3_upscaler_lms_v0.1.safetensors'}
        base=ex.normalize(self.p)['settings']
        st,_=ex._selflift_settings(base,pack,12)
        self.assertEqual(st['low_steps'],8);self.assertEqual(st['upscaler'],pack['h3_latent_model'])

    def test_av_runtime_soft_audio_replaces_previous_tail_without_repeating_images(self):
        chunks=[torch.arange(n,dtype=torch.float32)+i*1000 for i,n in enumerate([73,56,39])]
        merged=None;images=[]
        for i,(wave,c) in enumerate(zip(chunks,[0,22,5])):
            audio={'waveform':wave.reshape(1,1,-1),'sample_rate':24}
            _,visible,current=ex.unpack(ex.finite.MiniMaxH3FiniteSegmentFinalize.execute(
                {},wave.reshape(-1,1,1,1),i,c,trim_audio_head=False,audio=audio))
            images.append(visible.flatten());merged=ex.append_audio(merged,current,c)
        self.assertTrue(torch.equal(torch.cat(images).float(),torch.cat([chunks[0],chunks[1][22:],chunks[2][5:]])))
        self.assertTrue(torch.equal(merged['waveform'][0,0],torch.cat([chunks[0][:-22],chunks[1][:-5],chunks[2]])))
        self.assertEqual(merged['waveform'].shape[-1],141)

    def test_mux_variable_three_segments_has_no_timestamp_gap(self):
        import av
        from fractions import Fraction
        files=[]
        for i,n in enumerate([294,277,124]):
            path=self.f.root/f'part{i}.mkv';ex.write_frames(path,torch.full((n,64,64,3),.2+i*.2));files.append(path)
        audio={'waveform':torch.zeros(1,1,695*2000),'sample_rate':48000}
        target=self.f.root/'joined.mp4';timing=ex.assemble(files,audio,target,695)
        with av.open(str(target)) as source:
            times=[Fraction(f.pts)*f.time_base for f in source.decode(video=0)]
        self.assertEqual(times,[Fraction(i,24) for i in range(695)])
        self.assertTrue(timing['timestamps_verified']);self.assertEqual(timing['audio_samples'],1390000)

    def test_continuation_refuses_legacy_reencoded_tail(self):
        with self.assertRaisesRegex(ValueError,'旧版裁尾缓存'):
            ex.continuation_source({'tail_padding':12},22,None,None,[])

    def test_native_sampler_and_scheduler_selection_reaches_executor(self):
        self.p['settings'].update(sampler='heun',scheduler='karras')
        with patch.object(ex.KSamplerSelect,'execute',return_value=io.NodeOutput('selected')) as choose, \
             patch.object(ex.BasicScheduler,'execute',return_value=io.NodeOutput(torch.linspace(1,0,13))) as schedule:
            result=ex.execute(object(),VideoVAE(),AudioVAE(),object(),json.dumps(self.p),
                              None,None,None,None,{},'12')
        choose.assert_called_once_with('heun')
        self.assertEqual(schedule.call_args.args[1:3],('karras',12))
        self.assertTrue(self.report(result)['complete'])

    def test_unavailable_internal_choices_fail_but_external_inputs_take_precedence(self):
        self.p['settings'].update(sampler='missing_sampler',scheduler='missing_scheduler')
        with self.assertRaisesRegex(ValueError,'未提供采样器'):
            ex.execute(object(),VideoVAE(),AudioVAE(),object(),json.dumps(self.p),
                       None,None,None,None,{},'12')
        self.assertTrue(self.report(self.run_project())['complete'])

    def test_text_bypass_feeds_encoder_and_optimizes_every_segment_on_every_run(self):
        from h3_workbench_test.workbench import t8_adapter
        from test_workbench_optimizer import FakeBackend,CONFIG,native
        backend=FakeBackend();original=copy.deepcopy(self.p)
        self.p['settings']['prompt_optimization']=True
        with patch.object(t8_adapter,'T8Backend',return_value=backend):
            first=self.report(self.run_project(prompt_optimizer=CONFIG))
            second=self.report(self.run_project(prompt_optimizer=CONFIG))
        self.assertEqual(backend.calls,6)  # Three segments are optimized afresh in each execution.
        self.assertEqual(second['cache_hits'],[1,2,3]);self.assertEqual(second['recomputed'],[])
        self.assertEqual([call.args[1]['compiled_prompt'] for call in ex.media.encode.call_args_list],[native()]*3)
        self.assertEqual([s['prompt'] for s in self.p['segments']],[s['prompt'] for s in original['segments']])
        self.assertEqual(len(first['prompt_optimization']),3);self.assertTrue(backend.closed)

    def test_text_bypass_failure_blocks_encoding_and_disabled_path_never_loads_t8(self):
        from h3_workbench_test.workbench import t8_adapter
        from test_workbench_optimizer import FakeBackend,CONFIG
        with patch.object(t8_adapter,'T8Backend',side_effect=AssertionError('must remain optional')):
            self.run_project()
        self.p['settings']['prompt_optimization']=True
        with patch.object(t8_adapter,'T8Backend',return_value=FakeBackend('')):
            before=self.calls
            with self.assertRaisesRegex(ValueError,'片段 1'):self.run_project(prompt_optimizer=CONFIG)
            self.assertEqual(self.calls,before)

    def test_optimized_current_run_never_calls_a_later_segment_and_output_metadata_is_not_a_cache_input(self):
        from h3_workbench_test.workbench import t8_adapter
        from test_workbench_optimizer import FakeBackend,CONFIG
        backend=FakeBackend();self.p['settings'].update(prompt_optimization=True,run_scope='current',selected_segment='s1')
        self.p['segments'][2]['prompt']='A later scene that must not trigger optimization'
        with patch.object(t8_adapter,'T8Backend',return_value=backend):
            report=self.report(self.run_project(prompt_optimizer=CONFIG))
        self.assertEqual([r['segment_id'] for r in report['prompt_optimization']],['s0','s1'])
        self.assertFalse(report['complete']);self.assertEqual(backend.calls,2)

    def test_retry_after_sampler_cancellation_also_optimizes_every_segment_again(self):
        from h3_workbench_test.workbench import t8_adapter
        from test_workbench_optimizer import FakeBackend,CONFIG
        backend=FakeBackend();self.p['settings']['prompt_optimization']=True;self.fail_at=2
        with patch.object(t8_adapter,'T8Backend',return_value=backend):
            with self.assertRaises(ex.mm.InterruptProcessingException):self.run_project(prompt_optimizer=CONFIG)
            self.fail_at=None;report=self.report(self.run_project(prompt_optimizer=CONFIG))
        self.assertEqual(backend.calls,6);self.assertEqual(report['cache_hits'],[1])
        self.assertTrue(report['complete'])

    def test_all_texts_finish_and_model_releases_before_first_video_encode(self):
        from h3_workbench_test.workbench import t8_adapter
        from test_workbench_optimizer import FakeBackend,CONFIG,native
        events=[];backend=FakeBackend()
        for i,s in enumerate(self.p['segments']):s['prompt']=f'Scene {i}'
        self.p['settings']['prompt_optimization']=True
        def complete(messages):events.append('optimize');return native()
        def release():events.append('release');backend.closed=True
        backend.complete=complete;backend.close=release
        previous_encode=ex.media.encode.side_effect
        def encode(*args):
            events.append('encode')
            self.assertTrue(backend.closed)
            self.assertEqual(events.count('optimize'),3)
            return previous_encode(*args)
        with patch.object(t8_adapter,'T8Backend',return_value=backend),patch.object(ex.media,'encode',side_effect=encode):
            report=self.report(self.run_project(prompt_optimizer=CONFIG))
        self.assertEqual(events[:4],['optimize','optimize','optimize','release'])
        self.assertEqual(events.count('release'),1)
        self.assertTrue(report['optimizer_resources_released'])

    def test_validated_text_is_published_before_a_video_encoding_oom(self):
        from h3_workbench_test.workbench import t8_adapter
        from test_workbench_optimizer import FakeBackend,CONFIG,native
        backend=FakeBackend();self.p['settings']['prompt_optimization']=True
        updates=[]
        def encode(*args):
            self.assertTrue(backend.closed)
            self.assertEqual([d['prompt_optimization'][0]['segment_id'] for d in updates],['s0','s1','s2'])
            raise torch.OutOfMemoryError('encoding fixture')
        def progress(node,message,**data):
            if data.get('prompt_optimization'):updates.append(data)
        with patch.object(t8_adapter,'T8Backend',return_value=backend),patch.object(ex,'progress',side_effect=progress),patch.object(ex.media,'encode',side_effect=encode):
            with self.assertRaises(torch.OutOfMemoryError):self.run_project(prompt_optimizer=CONFIG)
        self.assertTrue(all(d['project_id']==self.p['id'] for d in updates))
        self.assertEqual(updates[0]['prompt_optimization'][0]['text'],native())
        self.assertEqual(self.calls,0)

    def test_later_text_failure_still_releases_without_starting_any_video(self):
        from h3_workbench_test.workbench import t8_adapter
        from test_workbench_optimizer import FakeBackend,CONFIG,native
        backend=FakeBackend();self.p['settings']['prompt_optimization']=True
        self.p['segments'][1]['prompt']='Different scene'
        outputs=iter([native(),''])
        backend.complete=lambda messages:next(outputs)
        with patch.object(t8_adapter,'T8Backend',return_value=backend):
            with self.assertRaisesRegex(ValueError,'片段 2'):self.run_project(prompt_optimizer=CONFIG)
        self.assertEqual(self.calls,0);self.assertTrue(backend.closed)

    def test_resource_release_failure_blocks_all_video_encoding(self):
        from h3_workbench_test.workbench import t8_adapter
        from test_workbench_optimizer import FakeBackend,CONFIG
        backend=FakeBackend();self.p['settings']['prompt_optimization']=True
        backend.close=lambda:(_ for _ in ()).throw(RuntimeError('release failed'))
        with patch.object(t8_adapter,'T8Backend',return_value=backend):
            with self.assertRaises((RuntimeError,ValueError)):self.run_project(prompt_optimizer=CONFIG)
        self.assertEqual(self.calls,0)

    def test_missing_assigned_media_fails_before_any_paid_optimization(self):
        from h3_workbench_test.workbench import t8_adapter
        from test_workbench_optimizer import FakeBackend,CONFIG
        backend=FakeBackend();self.p['settings']['prompt_optimization']=True
        self.p['assets']=[{'id':'missing','kind':'image','file':'not-present.png'}]
        self.p['segments'][0]['assignments']=[{'asset_id':'missing'}]
        with patch.object(t8_adapter,'T8Backend',return_value=backend):
            with self.assertRaises((ValueError,OSError)):self.run_project(prompt_optimizer=CONFIG)
        self.assertEqual(backend.calls,0);self.assertEqual(self.calls,0);self.assertTrue(backend.closed)

if __name__=='__main__':unittest.main()

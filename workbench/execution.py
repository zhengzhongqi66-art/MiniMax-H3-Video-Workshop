"""One AV executor, prepared-model ownership, exact output windows and recovery."""
from __future__ import annotations
import copy
import gc
import json
import secrets
import time
import uuid
import hashlib
import inspect
import shutil
import os
from fractions import Fraction
from pathlib import Path

import numpy as np
import torch
import folder_paths
import comfy.model_management as mm
import comfy.utils
import comfy.samplers
from comfy.nested_tensor import NestedTensor
from comfy_execution.graph import ExecutionBlocker
from comfy_api.latest import InputImpl,Types
from comfy_extras.nodes_custom_sampler import BasicScheduler,KSamplerSelect,RandomNoise,BasicGuider,CFGGuider,SamplerCustomAdvanced
from comfy_extras.nodes_audio import VAEEncodeAudio,vae_decode_audio
from ..vendor.av_runtime import minimax_h3_finite_segments as finite
from ..vendor.av_runtime.selflift_runtime import SelfLiftH3Sampler
from ..vendor.av_runtime.selflift_runtime import h3_upscaler
from .project import compile_project,normalize,digest,align,affected_segments,validate_audio_source
from .cache import SegmentCache,atomic_json
from . import media
from .mux import assemble
from .segment_runtime import SegmentMonitor,evict_dead_h3_models,prepare_preview_model

def _code_signature():
    root=Path(__file__).resolve().parents[1]
    parts=[]
    for folder in ['workbench','vendor/av_runtime']:
        for path in sorted((root/folder).rglob('*.py')):
            stat=path.stat()
            parts.append(f'{path.relative_to(root)}:{stat.st_size}:{stat.st_mtime_ns}')
    return hashlib.sha256('\n'.join(parts).encode()).hexdigest()
CODE_SIGNATURE=_code_signature()

def unpack(result):
    return result.args if hasattr(result,'args') else result

def root_dir(project_id):
    p=Path(folder_paths.get_output_directory()).resolve()/'h3_workbench'/project_id
    p.mkdir(parents=True,exist_ok=True);return p

def progress(node_id,value,**data):
    from server import PromptServer
    if PromptServer.instance:
        PromptServer.instance.send_sync('h3-workbench-progress',{'node':str(node_id),'message':value,**data})

def recipe_signature(prompt,node_id):
    """Only recognized model recipes are eligible for cross-request checkpoint reuse."""
    if not isinstance(prompt,dict) or str(node_id) not in prompt:return {'unknown':uuid.uuid4().hex},False
    known={'UNETLoader','CLIPLoader','VAELoader','LoraLoaderModelOnly','ModelAttentionBackend',
           'BlockSparseAttention','MiniMaxH3SigmaShift','MiniMaxChunkFeedForward','ModelPreviewOverrideKJ',
           'KSamplerSelect','BasicScheduler','GetNode','SetNode','Reroute','MiniMaxH3DirectorSelfLift'}
    visited={};reliable=True
    def walk(key):
        nonlocal reliable
        key=str(key)
        if key in visited:return
        n=prompt.get(key)
        if not isinstance(n,dict):reliable=False;return
        visited[key]=n
        if n.get('class_type') not in known:reliable=False
        for val in n.get('inputs',{}).values():
            if isinstance(val,list) and len(val)==2 and isinstance(val[1],int):walk(val[0])
    inputs=prompt[str(node_id)].get('inputs',{})
    for port in ['model','clip','video_vae','audio_vae','sampler','sigmas','selflift']:
        val=inputs.get(port)
        if isinstance(val,list) and len(val)==2:walk(val[0])
    files=[];code_files={}
    import nodes
    for n in visited.values():
        cls=nodes.NODE_CLASS_MAPPINGS.get(n.get('class_type'))
        source_path=inspect.getsourcefile(cls) if cls is not None else None
        if source_path and Path(source_path).is_file():
            stat=Path(source_path).stat();code_files[source_path]=f'{stat.st_size}:{stat.st_mtime_ns}'
        for name,category in [('unet_name','diffusion_models'),('clip_name','text_encoders'),
                              ('vae_name','vae'),('lora_name','loras')]:
            filename=n.get('inputs',{}).get(name)
            if isinstance(filename,str):
                path=folder_paths.get_full_path(category,filename)
                if path and Path(path).is_file():
                    stat=Path(path).stat();files.append([filename,stat.st_size,stat.st_mtime_ns])
                else:reliable=False
    return {'graph':visited,'files':files,'code_files':code_files,'torch':torch.__version__,
            **({} if reliable else {'unknown':uuid.uuid4().hex})},reliable

def _external_project(project,groups):
    if groups is None:return project,None
    if isinstance(groups,dict):groups=[groups]
    if not isinstance(groups,list) or not groups:raise ValueError('外部素材组为空或格式不支持')
    p=copy.deepcopy(project);p['segments']=[]
    for i,g in enumerate(groups):
        if not isinstance(g,dict) or g.get('family')!='r2v':raise ValueError('视频工坊只接受 Ref2VA 素材组')
        if g.get('version',1)!=1:raise ValueError('外部素材组版本不支持，请先转换为版本 1')
        sizing=g.get('ref_image_size','match')
        if sizing not in ['max','match']:raise ValueError('外接素材组的参考尺寸需使用 max 或 match')
        p['segments'].append({'id':f'external_{i}','prompt':str(g.get('prompt','')),
                              'frames':align(float(g.get('duration_sec',8))*24),'context':0 if i==0 else 22,
                              'sound':'generate','assignments':[]})
    return p,groups

def _selflift_settings(settings,pack,total):
    st=dict(settings);model_hires=None
    if pack is not None:
        if not isinstance(pack,dict) or 'enabled' not in pack:raise ValueError('SelfLift 配置包无效')
        st['selflift']=bool(pack['enabled'])
        if st['selflift']:
            for key in ['lowres_scale','rho','w_min','w_max']:st[key]=pack.get(key,st[key])
            st['low_steps']=int(pack.get('transition_step',6)) if pack.get('split_mode')=='transition_step' else total-int(pack.get('highres_steps',6))
            st['upscaler']=pack.get('h3_latent_model') or 'none'
            st['highres_tiling']=bool(pack.get('enable_tiling',False))
            model_hires=pack.get('sample_model')
            if pack.get('latent_upscale_ref') is not None and not pack.get('h3_latent_model'):
                raise ValueError('该外部放大器不是受支持的 H3 权重，请使用 H3 Latent Upscaler')
    if st['selflift']:
        if not 1<=int(st['low_steps'])<total:raise ValueError('低清步数必须小于实际总步数')
        if not .25<=float(st['lowres_scale'])<=1 or not 0<=float(st['rho'])<=1:raise ValueError('SelfLift 比例或 rho 无效')
        if not 0<=float(st['w_min'])<=float(st['w_max'])<=1:raise ValueError('SelfLift 权重范围无效')
        if st['upscaler']!='none' and st['upscaler'] not in folder_paths.get_filename_list('latent_upscale_models'):
            raise ValueError(f"缺少放大模型：{st['upscaler']}")
    return st,model_hires

def trim_audio(audio,start,frames):
    rate=int(audio['sample_rate']);begin=round(start/24*rate);count=round(frames/24*rate)
    w=audio['waveform'][...,begin:begin+count]
    if w.shape[-1]<count:w=torch.nn.functional.pad(w,(0,count-w.shape[-1]))
    return {'waveform':w.detach().cpu().clone(),'sample_rate':rate}

def append_audio(left,right,replace_tail_frames=0):
    if left is None:return right
    if replace_tail_frames:left=unpack(finite.MiniMaxH3FiniteAudioTrimTail.execute(left,replace_tail_frames))[0]
    return unpack(finite.AudioConcat.execute(audio1=left,audio2=right,direction='after'))[0]

def write_frames(path,frames,codec='ffv1'):
    import av
    # Lossless RGB segment store; decoded float IMAGE follows standard 8-bit video precision.
    with av.open(str(path),'w',format='matroska') as output:
        stream=output.add_stream(codec,rate=24);stream.width=int(frames.shape[2]);stream.height=int(frames.shape[1]);stream.pix_fmt='bgr0'
        for chunk in frames.split(16):
            mm.throw_exception_if_processing_interrupted()
            array=(chunk.detach().cpu().numpy().clip(0,1)*255).round().astype(np.uint8)
            for image in array:
                for packet in stream.encode(av.VideoFrame.from_ndarray(image,format='rgb24')):output.mux(packet)
        for packet in stream.encode():output.mux(packet)

def read_frames(directory):
    path=Path(directory)
    if (path/'frames.npy').is_file():return torch.from_numpy(np.load(path/'frames.npy')).float()/255
    import av
    with av.open(str(path/'video.mkv')) as video:
        frames=np.stack([frame.to_ndarray(format='rgb24') for frame in video.decode(video=0)])
    return torch.from_numpy(frames).float()/255


def write_frame_cache(directory,frames,codec):
    """Publish one frame representation, converting raw pixels in bounded chunks."""
    directory=Path(directory)
    name='frames.npy' if codec=='raw' else 'video.mkv'
    target=directory/name
    temporary=directory/(uuid.uuid4().hex+'.'+name)
    try:
        if codec=='raw':
            pixels=np.lib.format.open_memmap(temporary,mode='w+',dtype=np.uint8,shape=tuple(frames.shape))
            try:
                for start in range(0,len(frames),16):
                    mm.throw_exception_if_processing_interrupted()
                    chunk=frames[start:start+16].detach().cpu().numpy()
                    pixels[start:start+16]=(chunk.clip(0,1)*255).round().astype(np.uint8)
                pixels.flush()
            finally:
                del pixels
        else:
            write_frames(temporary,frames)
        os.replace(temporary,target)
        (directory/('video.mkv' if codec=='raw' else 'frames.npy')).unlink(missing_ok=True)
        return target
    finally:
        temporary.unlink(missing_ok=True)


def read_frame_batch(paths,expected_frames):
    """One destination plus one segment, rather than a full list plus torch.cat."""
    output=None;cursor=0
    for path in paths:
        frames=read_frames(Path(path).parent)
        if frames.ndim!=4:raise ValueError('缓存图像必须是 NHWC 帧序列')
        if output is None:output=frames.new_empty((expected_frames,*frames.shape[1:]))
        if tuple(frames.shape[1:])!=tuple(output.shape[1:]):raise ValueError('各段缓存图像尺寸不一致')
        end=cursor+len(frames)
        if end>expected_frames:raise ValueError('缓存帧数超过全片时间线')
        output[cursor:end].copy_(frames);cursor=end;del frames
    if output is None or cursor!=expected_frames:raise ValueError('缓存帧数与全片时间线不一致')
    return output

def continuation_source(state,context,vae,audio_vae,report):
    if state.get('tail_padding'):raise ValueError('旧版裁尾缓存不能用于 原生 AV 续接，请重新生成')
    return state['latent']

def _release_upscaler():
    # The lifter is loaded and dropped inside one lift call. This only returns
    # the caching allocator; it never keeps that model on a module global.
    mm.soft_empty_cache()

def execute(model,vae,audio_vae,clip,raw,groups,pack,sampler,sigmas,prompt,node_id,prompt_optimizer=None):
    project=normalize(raw)
    optimizer=None
    if project['settings']['prompt_optimization']:
        from .prompt_optimizer import PromptOptimizer
        optimizer=PromptOptimizer(prompt_optimizer,
                                  mm.throw_exception_if_processing_interrupted,
                                  lambda message:progress(node_id,message))
    try:
        result=_execute(model,vae,audio_vae,clip,raw,groups,pack,sampler,sigmas,prompt,node_id,optimizer)
    except BaseException:
        if optimizer is not None:
            try:optimizer.close()
            except Exception:pass  # Preserve the original failure; video sampling never starts after failed release.
        raise
    if optimizer is not None:optimizer.close()
    return result


def _execute(model,vae,audio_vae,clip,raw,groups,pack,sampler,sigmas,prompt,node_id,optimizer):
    project=normalize(raw);project,external=_external_project(project,groups)
    counts=[{'image':len(g.get('ref_images',{})),'video':len(g.get('ref_videos',{})),'audio':len(g.get('ref_audios',{}))} for g in external] if external else None
    plan=compile_project(project,external_counts=counts);project=plan['project'];validate_audio_source(project);base=project['settings'];reports=[]
    if base['cfg']!=1:raise ValueError('首版基线使用 CFG=1；其他 CFG 尚未完成正负条件适配')
    if base['selflift'] and base['denoise']!=1 and sigmas is None:raise ValueError('SelfLift 内置基线降噪必须为 1；自定义路径请提供已验证 SIGMAS')
    source,reliable=recipe_signature(prompt,node_id)
    if sampler is None and base['sampler'] not in comfy.samplers.SAMPLER_NAMES:
        raise ValueError(f"当前 ComfyUI 未提供采样器：{base['sampler']}")
    if sigmas is None and base['scheduler'] not in comfy.samplers.SCHEDULER_NAMES:
        raise ValueError(f"当前 ComfyUI 未提供调度器：{base['scheduler']}")
    sampler=sampler if sampler is not None else unpack(KSamplerSelect.execute(base['sampler']))[0]
    sigmas=sigmas if sigmas is not None else unpack(BasicScheduler.execute(model,base['scheduler'],base['steps'],base['denoise']))[0]
    sigmas=torch.as_tensor(sigmas).detach().float().cpu()
    if sigmas.ndim!=1:raise ValueError('SIGMAS 必须是一维噪声表')
    if sigmas.numel()<2 or not torch.isfinite(sigmas).all() or (sigmas<0).any() or (sigmas[1:]>sigmas[:-1]).any():
        raise ValueError('SIGMAS 必须是非负、有限且不递增的一维噪声表')
    st,hires=_selflift_settings(base,pack,sigmas.numel()-1)
    # Validate the effective model (including external SelfLift overrides) before
    # running T8, encoding references or doing the low-resolution pass.
    lift_info={}
    if st['selflift'] and st['upscaler']=='none' and st['rho']==0:
        raise ValueError("SelfLift：rho=0 时请选择 H3 2D 或 3D 放大模型")
    if st['selflift'] and st['upscaler']!='none' and not (st['rho']==1 and st['w_min']==1):
        lift_info=h3_upscaler.inspect_checkpoint(st['upscaler'])
        progress(node_id,f"SelfLift · {lift_info['architecture']} · {st['upscaler']}")
    directory=root_dir(project['id'])
    cache=SegmentCache(directory/'cache' if base['cache'] else directory/'temporary'/uuid.uuid4().hex)
    try:run=json.loads((directory/'run.json').read_text(encoding='utf-8'))
    except (OSError,ValueError):run={}
    run_token=str(base['new_run'])
    selected=str(base.get('selected_segment',''))
    current=base.get('run_scope')=='current'
    indices=[s['index'] for s in plan['segments'] if s['id']==selected] if current else list(range(len(plan['segments'])))
    if not indices:raise ValueError('当前片段不存在')
    used_assets={r['asset_id'] for s in plan['segments'] for r in s['assignments']}
    if project['audio'].get('master'):used_assets.add(project['audio']['master'])
    signatures={a['id']:media.asset_signature(a) for a in project['assets'] if a['id'] in used_assets}
    prepared={}
    if optimizer is not None:
        from .prompt_optimizer import OptimizationError
        # Complete every required text first; no H3 reference encoding or sampling may interleave.
        for segment in plan['segments']:
            if current and segment['index']>max(indices):break
            try:prepared[segment['index']]=optimizer.optimize(segment,project=project,
                                       external=external[segment['index']] if external else None)
            except OptimizationError as error:
                progress(node_id,f'片段 {segment["index"]+1}：优化失败，原稿保留')
                raise OptimizationError(f'片段 {segment["index"]+1}：{error}') from error
            # Publish the native result before video work, so later encoding failures do not hide it.
            progress(node_id,f'片段 {segment["index"]+1}：提示词优化完成',project_id=project['id'],
                     prompt_optimization=[optimizer.records[-1]])
        progress(node_id,'提示词全部优化完成，正在释放优化模型显存')
        try:optimizer.close()
        except Exception:
            raise OptimizationError('优化模型资源释放未完成，已停止，未开始视频编码与采样。') from None
        gc.collect();mm.soft_empty_cache()
        mm.throw_exception_if_processing_interrupted()
        progress(node_id,'优化模型资源已释放，开始视频生成')
    seed=int(base['seed']) if base['seed_mode']=='fixed' else int(run['seed']) if run.get('token')==run_token else secrets.randbits(63)
    atomic_json(directory/'run.json',{'token':run_token,'seed':str(seed)})
    if external:
        # Tensor-valued external groups cannot rely on filenames alone.
        def signature(value):
            if torch.is_tensor(value):
                x=value.detach()
                numel=int(x.numel())
                step=max(1, numel//64)
                sample=[]
                for linear in range(0, numel, step):
                    if len(sample)>=64:break
                    rest=linear
                    index=[]
                    for size in reversed(x.shape):
                        index.append(int(rest%size));rest//=size
                    sample.append(round(float(x[tuple(reversed(index))]),5))
                return {'shape':list(x.shape),'dtype':str(x.dtype),'numel':numel,'sample':sample}
            if isinstance(value,dict):return {str(k):signature(v) for k,v in value.items()}
            if isinstance(value,(list,tuple)):return [signature(v) for v in value]
            return value
        external_signatures=[signature(g) for g in external]
    else:external_signatures=None
    master_plan=media.make_plan(project,plan['segments'][0],master=True,output_frames=plan['frames'])
    original=None
    if project['audio']['mode']=='original':original=media.original_audio(master_plan)
    effective={k:st[k] for k in ['width','height','ref_image_size','selflift','low_steps','lowres_scale','upscaler','rho','w_min','w_max','highres_tiling','cfg','cache_codec']}
    if lift_info:
        effective['upscaler_architecture']=lift_info['architecture']
        effective['upscaler_revision']=lift_info['revision']
        if lift_info['sharpness']:
            effective['upscaler_sharpness']=st['upscaler_sharpness']
    storage_codec='ffv1' if base['output_mode']=='video' else st['cache_codec']
    effective['cache_codec']=storage_codec
    fn=getattr(sampler,'sampler_function',None)
    sampler_name=f"{getattr(fn,'__module__','')}.{getattr(fn,'__qualname__',type(fn).__name__)}"
    recipe={'version':1,'code':CODE_SIGNATURE,'model':source,'effective':effective,'sigmas':sigmas.tolist(),'seed':str(seed),
            'sampler':sampler_name,'audio':project['audio']}
    if not reliable:reports.append('上游模型配方无法完整追溯，本次不跨任务复用缓存。')
    states=[];keys=[];previous=None;previous_key=None;master_audio=None;files=[]
    segment_timings=[]
    selected_set=set(indices);recomputed=[];hits=[];total=len(plan['segments']);dirty=False
    for index,segment in enumerate(plan['segments']):
        mm.throw_exception_if_processing_interrupted()
        # Current runs deliver exactly the selected segment, even if later caches exist.
        if current and index>max(indices):
            reports.append('本次仅导出选中片段；后续片段未在本次运行中处理。')
            break
        if optimizer is not None:
            segment=prepared[index]
        refs={r['asset_id']:signatures[r['asset_id']] for r in segment['assignments']}
        key=digest({'recipe':recipe,'segment':segment,'refs':refs,'previous':previous_key if segment['context'] else None,
                    'external':external_signatures[index] if external_signatures else None,
                    'master_assets':signatures if project['audio']['mode']=='original' else None})
        monitor=SegmentMonitor(index+1,total,st['selflift'],lambda value:progress(node_id,value))
        evict_dead_h3_models()
        with monitor.stage('cache_read','检查与读取分段缓存'):
            cached=cache.load(key) if base['cache'] else None
        keys.append(key)
        force=(base['force_rerun'] and index in selected_set) or (dirty and bool(segment['context']))
        if cached is not None and not force:
            state,meta=cached;hits.append(index+1)
        else:
            if base['clear_vram_between_segments']:
                with monitor.stage('cleanup','段间资源清理'):
                    gc.collect();mm.soft_empty_cache()
            with monitor.stage('encode','编码参考素材与提示词'):
                positive,target=media.encode(project,segment,clip,vae,audio_vae,external[index] if external else None)
            c=segment['context'];soft=bool(c and project['audio']['mode']=='generate' and segment['sound']=='generate' and previous and previous.get('sound')=='generate')
            segment_model=prepare_preview_model(model,monitor)
            hires_model=prepare_preview_model(hires,monitor) if hires is not None else None
            sampling_model=segment_model
            if c:
                with monitor.stage('continuation','准备音画续接'):
                    source_latent=continuation_source(previous,c,vae,audio_vae,reports)
                    positive,target,_,sampling_model=unpack(finite.MiniMaxH3FiniteLatentContinuation.execute(
                        positive,target,index,c,soft,segment_model,sigmas,previous_latent=source_latent))
            fixed=project['audio']['mode'] in ['original','mute'] or segment['sound']=='mute'
            material_plan=media.make_plan(project,segment)
            if fixed:
                audio=media.original_audio(material_plan) if project['audio']['mode']=='original' else finite._silent_audio_interval(material_plan)
                encoded=unpack(VAEEncodeAudio.execute(audio_vae,audio))[0]
                target=unpack(finite.MiniMaxH3LockAudioLatent.execute(target,encoded))[0]
                locked_anchor=target['samples'].unbind()[1].detach().float().cpu().clone()
            if st['selflift'] and st['highres_tiling'] and target.get('noise_mask') is not None:raise ValueError('带遮罩的原音、静音、Guide 或续接不支持高清空间分块')
            if st['selflift']:
                sampled=SelfLiftH3Sampler().sample(sampling_model,positive,positive,vae,target,sampler,sigmas,
                        seed,st['cfg'],int(st['low_steps']),float(st['lowres_scale']),float(st['rho']),
                        float(st['w_min']),float(st['w_max']),st['upscaler'],model_hires=hires_model,
                        highres_tiling=st['highres_tiling'],sharpness=effective.get('upscaler_sharpness',1),
                        upscaler_revision=lift_info.get('revision'))[0]
                if st['unload_upscaler']:_release_upscaler()
            else:
                guider=unpack(BasicGuider.execute(sampling_model,positive))[0] if st['cfg']==1 else unpack(CFGGuider.execute(sampling_model,positive,positive,st['cfg']))[0]
                noise=unpack(RandomNoise.execute(seed))[0]
                sampled=unpack(SamplerCustomAdvanced.execute(noise,guider,sampler,sigmas,target))[0]
                del guider,noise
            del sampling_model,segment_model,hires_model
            evict_dead_h3_models()
            if base['clear_vram_before_decode']:
                with monitor.stage('decode_cleanup','解码前资源清理'):
                    gc.collect();mm.soft_empty_cache()
            lock_error=None
            if fixed:
                actual=sampled['samples'].unbind()[1].detach().float().cpu()
                if actual.shape!=locked_anchor.shape:raise RuntimeError('采样后原音 Latent 形状发生变化')
                lock_error=float((actual-locked_anchor).abs().max())
                if not torch.isfinite(actual).all():raise RuntimeError('采样后原音 Latent 出现非有限值')
            stream=sampled['samples'].unbind()[0] if getattr(sampled['samples'],'is_nested',False) else sampled['samples']
            with monitor.stage('decode_video','解码视频'):
                decoded=vae.decode(stream).detach().cpu()
            if decoded.ndim==5:decoded=decoded.reshape(-1,*decoded.shape[-3:])
            if decoded.ndim!=4:raise RuntimeError(f'VAE 返回未支持的图像形状：{tuple(decoded.shape)}')
            with monitor.stage('decode_audio','解码音频'):
                decoded_audio=audio if fixed else vae_decode_audio(audio_vae,sampled)
            _,visible,joined_audio=unpack(finite.MiniMaxH3FiniteSegmentFinalize.execute(
                sampled,decoded,index,c,trim_audio_head=not soft,audio=decoded_audio))
            if len(visible)!=segment['visible_frames']:raise RuntimeError(f'片段{index+1}解码帧数错误：{len(visible)}')
            audio_visible=trim_audio(decoded_audio,c,segment['visible_frames'])
            tail_frames=min(56,len(visible))
            state={'latent':{k:v for k,v in sampled.items() if k in ['samples','noise_mask','selflift_low_resolution_carry']},
                   'video_tail':(visible[-tail_frames:].clip(0,1)*255).round().to(torch.uint8),
                   'audio_tail':trim_audio(audio_visible,segment['visible_frames']-tail_frames,tail_frames),
                   'audio_tail_frames':tail_frames,'audio':joined_audio,'soft_frames':c if soft else 0,
                   'frames':segment['visible_frames'],'tail_padding':0,'sound':segment['sound'],
                   'generation':uuid.uuid4().hex,'audio_lock_max_error':lock_error}
            d=cache.directory(key);cache.invalidate(key)
            with monitor.stage('cache_frames','保存 '+storage_codec+' 画面缓存'):
                write_frame_cache(d,visible,storage_codec)
            if base['cache']:
                with monitor.stage('cache_state','保存音画续接与恢复状态'):
                    cache.save(key,state,{'segment_id':segment['id'],'frames':segment['visible_frames'],'seed':str(seed)})
            recomputed.append(index+1)
            del decoded,visible,target,positive,sampled,stream
            gc.collect()
        segment_timings.append({'segment':index+1,'cache_hit':index+1 in hits,'stages':monitor.timings})
        dirty=index+1 in recomputed
        previous=state;previous_key=digest([key,state.get('generation',key)])
        states.append({'frames':state['frames'],'audio_lock_max_error':state.get('audio_lock_max_error')});files.append(cache.directory(key)/('frames.npy' if storage_codec=='raw' else 'video.mkv'))
        master_audio=append_audio(master_audio,state['audio'],state.get('soft_frames',0))
        progress(node_id,f'片段 {index+1}/{total}：完成')
    complete=len(files)==total
    processed_frames=sum(s['frames'] for s in states)
    actual_frames=processed_frames
    output_start=0
    if current:
        actual_frames=states[-1]['frames'];output_start=processed_frames-actual_frames
        files=files[-1:];keys=keys[-1:]
        # Generated soft audio still contains its continuation prefix; frame caches do not.
        master_audio=trim_audio(original,output_start,actual_frames) if original is not None else \
                     trim_audio(previous['audio'],previous.get('soft_frames',0),actual_frames)
    else:
        master_audio=trim_audio(original if original is not None else master_audio,0,actual_frames)
    report={'project_id':project['id'],'seed':str(seed),'complete':complete,'frames':actual_frames,
            'planned_frames':plan['frames'],'fps':24,'recomputed':recomputed,'cache_hits':hits,
            'effective':effective,'sigmas':sigmas.tolist(),'notes':reports,
            'audio_lock_max_errors':[s['audio_lock_max_error'] for s in states],
            'continuity_spec':'native_av_windows','segment_timings':segment_timings,
            'segments':[{'id':s['id'],'visible':s['visible_frames'],'context':s['context'],'sample':s['sample_frames'],'tail':0} for s in plan['segments']]}
    report['output_scope']='current' if current else 'all'
    if current:
        report.update(output_segment=indices[0]+1,output_segment_id=selected,
                      output_start_frame=output_start,processed_frames=processed_frames)
    if optimizer is not None:
        report['prompt_optimization']=optimizer.records
        report['optimizer_resources_released']=optimizer.released
    if project.get('migrated_from')==1:reports.append('旧项目已按 连续采样窗口解释：本段长度包含衔接重复量，全片扣除重复前缀。')
    atomic_json(directory/'latest-report.json',report)
    report_text=json.dumps(report,ensure_ascii=False,indent=2)
    if not complete and not current:
        blocker=ExecutionBlocker(None)
        return {'ui':{'h3_workbench':[report]},'result':(blocker,blocker,master_audio,24.0,actual_frames,report_text)}
    video=ExecutionBlocker(None);images=ExecutionBlocker(None)
    manifest={'version':1,'keys':keys,'output_mode':base['output_mode'],'frames':actual_frames,'seed':str(seed)}
    if current:
        manifest.update(output_scope='current',segment_id=selected,start_frame=output_start)
    if base['output_mode']=='frames':
        progress(node_id,'准备图像与音频输出')
        images=read_frame_batch(files,actual_frames)
        report['delivery']='image_audio'
    else:
        # Compatibility for existing low-memory VIDEO -> SaveVideo workflows.
        final=directory/f'film-{time.time_ns()}.mp4'
        progress(node_id,'装配低内存视频输出')
        report['export_timing']=assemble(files,master_audio,final,actual_frames)
        video=InputImpl.VideoFromFile(str(final));report['delivery']='video'
        manifest['output']=str(final.relative_to(Path(folder_paths.get_output_directory()).resolve()))
    atomic_json(directory/'latest-report.json',report);report_text=json.dumps(report,ensure_ascii=False,indent=2)
    # A segment export must not replace the previous full-film manifest.
    atomic_json(directory/('current-segment-manifest.json' if current else 'manifest.json'),manifest)
    if not base['cache']:
        cleanup=cache.root.resolve();cleanup.relative_to((directory/'temporary').resolve())
        shutil.rmtree(cleanup)
    progress(node_id,'当前片段音画已输出，请在下游保存视频' if current else '生成完成，请在下游保存视频')
    return {'ui':{'h3_workbench':[report]},'result':(video,images,master_audio,24.0,actual_frames,report_text)}

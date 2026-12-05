"""Reference adapters; original-audio intervals remain the bundled AV runtime."""
from __future__ import annotations
import copy
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
import hashlib
from pathlib import Path

import folder_paths
from PIL import Image,ImageOps
from ..vendor.av_runtime import minimax_h3_timeline_director as timeline
from ..vendor.av_runtime import minimax_h3_finite_segments as finite

_fit_mode=ContextVar('h3_workbench_fit',default='crop')
_fit_map=ContextVar('h3_workbench_fit_map',default={})
_image_size_map=ContextVar('h3_workbench_image_size_map',default={})
_original_fit=timeline._fit_image
def _fit(image,size,*,video=False):
    if _fit_mode.get()=='native':
        # Bound video decode using H3's own canvas rule, keeping source content.
        # Grid alignment is a resize only: never add a border or crop a subject.
        w,h=image.size;cw,ch=timeline.h3_nodes.adapt_canvas(w,h)
        if w*h<cw*ch:cw=max(32,round(w/32)*32);ch=max(32,round(h/32)*32)
        method=Image.Resampling.BILINEAR if video else Image.Resampling.LANCZOS
        return image.convert('RGB').resize((cw,ch),method)
    if _fit_mode.get()=='fit':
        method=Image.Resampling.BILINEAR if video else Image.Resampling.LANCZOS
        return ImageOps.pad(image.convert('RGB'),size,method=method,color=(0,0,0),centering=(.5,.5))
    return _original_fit(image,size,video=video)
timeline._fit_image=_fit

def _fit_wrapper(fn):
    def call(path,*args,**kwargs):
        token=_fit_mode.set(_fit_map.get().get(str(Path(path).resolve()),'crop'))
        size=_image_size_map.get().get(str(Path(path).resolve())) if fn.__name__=='_load_image' else None
        if size:args=size;kwargs={}
        try:return fn(path,*args,**kwargs)
        finally:_fit_mode.reset(token)
    return call
for _name in ['_load_image','_decode_video','_decode_frame']:
    setattr(timeline,_name,_fit_wrapper(getattr(timeline,_name)))

@contextmanager
def reference_fit(project,segment):
    assets={a['id']:a for a in project['assets']}
    modes={str(safe_file(assets[r['asset_id']]['file'])):
           r.get('fit','fit') if r.get('reference_width') and r.get('reference_height') else 'native'
           for r in segment['assignments']}
    # Ordinary Picture references keep their source aspect; match/max belongs to
    # the native H3 encoder. Only an explicit canvas may pad/crop the source.
    sizes={str(safe_file(assets[r['asset_id']]['file'])):
           (r['reference_width'],r['reference_height']) if r.get('reference_width') and r.get('reference_height') else (None,None)
           for r in segment['assignments'] if assets[r['asset_id']]['kind']=='image'}
    token=_fit_map.set(modes)
    size_token=_image_size_map.set(sizes)
    try:yield
    finally:_image_size_map.reset(size_token);_fit_map.reset(token)

def safe_file(relative):
    # The input validator resolves and checks containment in ComfyUI input.
    return timeline._safe_input_path(str(relative)).resolve()

@lru_cache(maxsize=1024)
def _hash_file(path,modified_ns,size):
    h=hashlib.sha256()
    with open(path,'rb') as stream:
        while chunk:=stream.read(4*1024*1024):h.update(chunk)
    return h.hexdigest()

def asset_signature(asset):
    path=safe_file(asset['file']);stat=path.stat()
    return _hash_file(str(path),stat.st_mtime_ns,stat.st_size)

def video_clip(asset,ref,start,default_duration):
    source_in=float(ref.get('source_in',0))
    source_end=ref.get('source_out')
    available=max(0,float(asset.get('duration') or default_duration)-source_in)
    duration=(float(source_end)-source_in) if source_end is not None else min(available,default_duration)
    if duration<=0:raise ValueError(f"视频 {asset.get('name',asset['id'])} 裁切后为空")
    return {'id':asset['id'],'file':asset['file'],'start':start+float(ref.get('start_frame',0))/24,
            'trimStart':source_in,'duration':duration,'hasAudio':bool(asset.get('has_audio',False)),
            'referenceMode':ref.get('mode','edit'),'fit':ref.get('fit','fit'),
            'referenceWidth':int(ref.get('reference_width',0)),
            'referenceHeight':int(ref.get('reference_height',0))}

def make_plan(project,segment,*,master=False,output_frames=None):
    settings=project['settings'];assets={a['id']:a for a in project['assets']}
    start=segment['start']/24
    data={'version':1,'images':[],'videoClips':[],'audios':[],
          'selection':{'start':max(0,start),'duration':segment['sample_frames']/24},
          'videoAudioEnabled':False}
    refs=[] if master else segment['assignments']
    for ref in refs:
        asset=assets[ref['asset_id']];record={'id':asset['id'],'file':asset['file'],'fit':ref.get('fit','fit')}
        if asset['kind']=='image':data['images'].append(record)
        elif asset['kind']=='video':data['videoClips'].append(video_clip(asset,ref,segment['start']/24,segment['frames']/24))
        else:
            duration=ref.get('source_out')
            record.update({'trimStart':ref.get('source_in',0),'duration':(duration-ref.get('source_in',0)) if duration is not None else asset.get('duration',0),'audioMode':'reference'})
            data['audios'].append(record)
    data['referenceOrder']=[r['asset_id'] for r in refs if assets[r['asset_id']]['kind']=='video' and r.get('mode','edit')=='edit']
    if project['audio']['mode']=='original':
        master_id=project['audio'].get('master')
        if master_id:
            asset=assets[master_id]
            if asset['kind'] not in ['audio','video']:raise ValueError('原音主轨需要音频或含音轨视频')
            data['audios'].append({'id':asset['id'],'file':asset['file'],'audioMode':'locked',
                                   'trimStart':project['audio']['source_in'],'duration':asset.get('duration',0)})
        else:
            # Timeline rule: edited reference-video soundtracks form one timeline master.
            data['videoAudioEnabled']=True
            data['videoClips']=[]
            for s in project['segments']:
                begin=sum(z['frames']-z['context'] for z in project['segments'][:project['segments'].index(s)])/24-s['context']/24
                for ref in s['assignments']:
                    a=assets[ref['asset_id']]
                    if a['kind']=='video':data['videoClips'].append(video_clip(a,ref,begin,s['frames']/24))
    length=int(output_frames or segment['sample_frames'])
    if master:data['selection']={'start':0,'duration':length/24}
    return {'type':'MINIMAX_H3_TIMELINE_PLAN','version':1,'timeline':data,
            'width':settings['width'],'height':settings['height'],'length':length,
            'generation_seconds':length/24,'prompt_index':None,'segment_count':0}

def original_audio(plan):
    # This is deliberately delegated unchanged, including timeline mix, trims and padding.
    return finite._locked_audio_interval(plan)

def encode(project,segment,clip,vae,audio_vae,external=None):
    st=project['settings']
    if external is not None:
        from comfy_extras.nodes_minimax_h3 import MiniMaxH3ReferenceToVideo
        result=MiniMaxH3ReferenceToVideo.execute(clip=clip,vae=vae,audio_vae=audio_vae,
                prompt=segment['compiled_prompt'],width=st['width'],height=st['height'],length=segment['sample_frames'],
                ref_image_size=external.get('ref_image_size',st['ref_image_size']),
                **{key:external.get(key,{}) for key in ['ref_images','ref_videos','ref_video_audios','ref_audios']})
        return result.args[:2]
    plan=make_plan(project,segment)
    # References use assigned video clips only. Audio master construction is independent.
    if project['audio']['mode']=='original' and not project['audio'].get('master'):
        plan=make_plan({**project,'audio':{'mode':'generate'}},segment)
    with reference_fit(project,segment):
        refs=timeline._build_references(plan['timeline'],st['width'],st['height'],segment['sample_frames'])
        images,videos,paired,audios,guides=refs
        expected_video=len(timeline._video_reference_specs(plan['timeline'],st['width'],st['height']))
        expected_audio=sum(timeline._audio_mode(a)!='locked' for a in plan['timeline']['audios'])
        if len(images)!=len(plan['timeline']['images']) or len(videos)!=expected_video or len(audios)!=expected_audio:
            raise ValueError('参考素材解码不完整；已停止，避免提示词素材编号错位')
        positive,latent=timeline._execute_h3_independent_first(clip,vae,audio_vae,segment['compiled_prompt'],
              st['width'],st['height'],segment['sample_frames'],st['ref_image_size'],images,videos,paired,audios)
        positive=timeline._apply_h3_guides(positive,latent,vae,audio_vae,guides)
    return positive,latent

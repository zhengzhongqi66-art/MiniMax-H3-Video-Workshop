"""Versioned product plan. Pure Python; no GPU imports."""
from __future__ import annotations
import copy
import hashlib
import json
import math
import re
import uuid

VERSION = 2
FPS = 24
CONTEXTS = (0, 5, 22, 39, 56)
DEFAULTS = {
    "width":928,"height":1664,"ref_image_size":"max","steps":12,"scheduler":"beta",
    "sampler":"euler","denoise":1.0,"cfg":1.0,"seed":"344772461596414",
    "seed_mode":"random","new_run":"initial","selflift":True,"low_steps":6,
    "lowres_scale":0.6,"upscaler_sharpness":1,"upscaler":"h3_upscaler_lms_v0.1.safetensors","rho":0.0,
    "w_min":0.5,"w_max":1.0,"highres_tiling":False,"unload_upscaler":True,
    "output_mode":"frames","cache":True,"cache_codec":"raw",
    "clear_vram_between_segments":False,"clear_vram_before_decode":False,
    "run_scope":"all","selected_segment":"","force_rerun":False,"prompt_optimization":False,
}

def default_project():
    return {"schema_version":VERSION,"id":uuid.uuid4().hex,"assets":[],
            "audio":{"mode":"generate","master":"","source_in":0},"settings":dict(DEFAULTS),
            "segments":[{"id":uuid.uuid4().hex,"prompt":"","frames":192,"context":0,
                         "sound":"generate","assignments":[]}]}

def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
                                    separators=(",",":"),allow_nan=False).encode()).hexdigest()

def align(frames):
    n=max(5,int(math.floor(float(frames)+0.5)))
    return 5+17*math.ceil((n-5)/17)

def finite_number(value,name,lo=0,hi=1e9):
    try: number=float(value)
    except (TypeError,ValueError):raise ValueError(f"{name} 必须是数值")
    if not math.isfinite(number) or not lo<=number<=hi:raise ValueError(f"{name} 超出范围 {lo} - {hi}")
    return number

def normalize(raw):
    if isinstance(raw,str):
        try:raw=json.loads(raw)
        except (TypeError,json.JSONDecodeError) as e:raise ValueError("项目数据不是有效 JSON") from e
    if not isinstance(raw,dict):raise ValueError("项目必须是对象")
    if raw.get("schema_version",1) not in (1,VERSION):raise ValueError("项目版本不支持，请使用对应版本迁移")
    out=copy.deepcopy(raw);out["schema_version"]=VERSION;out["id"]=str(out.get("id") or "default")
    if raw.get('schema_version',1)==1:out['migrated_from']=1
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,96}",out["id"]):raise ValueError("项目 ID 无效")
    st=out["settings"]={**DEFAULTS,**out.get("settings",{})}
    if not isinstance(st['prompt_optimization'],bool):raise ValueError('提示词优化开关必须为布尔值')
    for axis in ["width","height"]:
        v=finite_number(st[axis],axis,64,4096)
        if int(v)!=v or int(v)%32:raise ValueError(f"{axis} 必须是 32 的整数倍")
        st[axis]=int(v)
    for key in ['steps','low_steps']:st[key]=int(finite_number(st[key],key,1,200))
    tier=finite_number(st['upscaler_sharpness'],'2D 锐度',1,6)
    if isinstance(st['upscaler_sharpness'],bool) or int(tier)!=tier:raise ValueError('2D 锐度必须为 1–6 的整数')
    st['upscaler_sharpness']=int(tier)
    st['cfg']=finite_number(st['cfg'],'CFG',0,30)
    st['denoise']=finite_number(st['denoise'],'降噪',.01,1)
    st['lowres_scale']=finite_number(st['lowres_scale'],'低清比例',.25,1)
    for key in ['rho','w_min','w_max']:st[key]=finite_number(st[key],key,0,1)
    if st['w_min']>st['w_max']:raise ValueError('最小修正权重不能大于最大值')
    for key,choices in [('output_mode',['video','frames']),('cache_codec',['raw','ffv1']),
                        ('ref_image_size',['match','max']),('seed_mode',['random','fixed'])]:
        if st[key] not in choices:raise ValueError(f'{key} 选项无效')
    seed=str(st['seed'])
    if not seed.isdigit() or not 0<=int(seed)<=2**64-1:raise ValueError('种子必须是 uint64 十进制整数')
    st['seed']=seed
    if not isinstance(out.get('assets',[]),list):raise ValueError('素材表无效')
    ids=set()
    for a in out.setdefault('assets',[]):
        if not isinstance(a,dict) or a.get('kind') not in ['image','video','audio']:raise ValueError('素材类型无效')
        aid=str(a.get('id') or '')
        if not aid or aid in ids:raise ValueError('素材 ID 缺失或重复')
        ids.add(aid)
        if not a.get('file'):raise ValueError(f'素材 {aid} 缺少文件')
    audio=out['audio']={'mode':'generate','master':'','source_in':0,**out.get('audio',{})}
    if audio['mode'] not in ['generate','original','mute']:raise ValueError('声音策略无效')
    audio['source_in']=finite_number(audio['source_in'],'原音源入点',0,86400)
    if audio['master'] and audio['master'] not in ids:raise ValueError('原音主轨素材不存在')
    segs=out.get('segments')
    if not isinstance(segs,list) or not 1<=len(segs)<=256:raise ValueError('需要 1 - 256 个片段')
    seen=set();by_id={a['id']:a for a in out['assets']}
    for index,s in enumerate(segs):
        if not isinstance(s,dict):raise ValueError('片段格式无效')
        s['id']=str(s.get('id') or f'segment_{index}')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,96}',s['id']) or s['id'] in seen:raise ValueError('片段 ID 无效或重复')
        seen.add(s['id'])
        s['frames']=align(finite_number(s.get('frames',192),f'片段{index+1}帧数',5,3592))
        s['context']=0 if index==0 else int(s.get('context',22))
        if s['context'] not in CONTEXTS:raise ValueError('续接帧只支持 0/5/22/39/56')
        if index and s['context'] and s['context']>=min(segs[index-1]['frames'],s['frames']):raise ValueError(f'片段{index+1}续接量超过前段或本段可用长度')
        s['prompt']=str(s.get('prompt',''));s['sound']=str(s.get('sound','generate'))
        if s['sound'] not in ['generate','mute']:raise ValueError('片段声音选项无效')
        assignments=s.setdefault('assignments',[])
        if not isinstance(assignments,list):raise ValueError('素材分配格式无效')
        for ref in assignments:
            if ref.get('asset_id') not in by_id:raise ValueError(f'片段{index+1}引用不存在的素材')
            for key in ['source_in','start_frame']:ref[key]=finite_number(ref.get(key,0),key,0,86400)
            if ref.get('source_out') is not None:ref['source_out']=finite_number(ref['source_out'],'源出点',ref['source_in']+.001,86400)
            a=by_id[ref['asset_id']]
            duration=float(a.get('duration') or 0)
            if a['kind']!='image' and duration>0:
                if ref['source_in']>=duration:raise ValueError(f'片段{index+1}素材源入点超过素材时长')
                if ref.get('source_out') is not None and ref['source_out']>duration+1/24:raise ValueError(f'片段{index+1}素材源出点超过素材时长')
            if ref.get('mode','edit') not in ['edit','guide','boundary']:raise ValueError('视频用途无效')
            if ref.get('fit','fit') not in ['fit','crop']:raise ValueError('画面适配无效')
            if a['kind'] in ['image','video']:
                for key in ['reference_width','reference_height']:
                    value=finite_number(ref.get(key,0),key,0,16384)
                    if int(value)!=value or value%32:raise ValueError('参考宽高必须为0或32的整数倍')
                    ref[key]=int(value)
                if bool(ref['reference_width'])!=bool(ref['reference_height']):raise ValueError('参考宽高需要同时设置；均为0时保留源比例')
        for kind,limit in [('image',9),('video',3),('audio',3)]:
            if sum(by_id[r['asset_id']]['kind']==kind for r in assignments)>limit:raise ValueError(f'片段{index+1}的{kind}素材超过{limit}个')
    return out

def compile_project(raw,require_prompts=True,external_counts=None):
    project=normalize(raw);cursor=0;segments=[];by_id={a['id']:a for a in project['assets']}
    for index,source in enumerate(project['segments']):
        s=copy.deepcopy(source);prompt=s['prompt']
        if require_prompts and not prompt.strip():raise ValueError(f'片段{index+1}还没有描述')
        indexes=dict(external_counts[index]) if external_counts else {'image':0,'video':0,'audio':0}
        reference_map=[]
        for ref in s['assignments']:
            a=by_id[ref['asset_id']]
            if a['kind']=='video' and ref.get('mode','edit')!='edit':continue
            count=1
            if a['kind']=='video':
                duration=s['frames']/FPS;source=ref['source_in']
                available=max(0,float(a.get('duration') or duration)-source)
                clip=ref['source_out']-source if ref.get('source_out') is not None else min(available,duration)
                remaining=min(clip,duration-ref['start_frame']/FPS);count=0
                while remaining>=5/FPS:
                    count+=1;remaining-=min(15,remaining)
            label={'image':'Picture','video':'Video','audio':'Audio'}[a['kind']]
            for part in range(count):
                indexes[a['kind']]+=1
                reference_map.append({'asset_id':a['id'],'kind':a['kind'],'ordinal':indexes[a['kind']],'part':part})
                if part==0:prompt=prompt.replace(f"@[{a['id']}]",f"<{label} {indexes[a['kind']]}>")
        if any(indexes[k]>limit for k,limit in [('image',9),('video',3),('audio',3)]):
            raise ValueError(f'片段{index+1}实际参考数量超限；长参考视频按15秒拆分，请缩短参考区间')
        if re.search(r'@\[[^\]]+\]',prompt):raise ValueError(f'片段{index+1}有未分配的素材引用')
        for label,ordinal in re.findall(r'<(Picture|Video|Audio)\s+(\d+)>',prompt):
            k={'Picture':'image','Video':'video','Audio':'audio'}[label]
            if int(ordinal)<1 or int(ordinal)>indexes[k]:raise ValueError(f'片段{index+1}的 {label} {ordinal} 不存在')
        # AV runtime: every full window is legal 17N+5; overlap is INSIDE that window.
        # Preserve the preceding image interval, drop only the next window's prefix.
        start=cursor-s['context']
        s.update({'index':index,'start':start,'end':start+s['frames'],
                  'sample_frames':s['frames'],'visible_frames':s['frames']-s['context'],
                  'compiled_prompt':prompt,'reference_map':reference_map,'tail_padding':0})
        segments.append(s);cursor=s['end']
    return {'project':project,'segments':segments,'frames':cursor,'fps':FPS}

def validate_audio_source(project):
    """Validate the shared original track without decoding or touching the GPU."""
    if project['audio']['mode']!='original':return
    master=project['audio'].get('master')
    assets={a['id']:a for a in project['assets']}
    if master:
        asset=assets.get(master)
        if not asset or asset['kind']=='image':raise ValueError('锁音频来源需要选择音频或带原声的视频')
        if asset['kind']=='video' and not asset.get('has_audio'):raise ValueError('选中的视频没有原声音轨，请更换锁音频来源')
        return
    if not any(assets[r['asset_id']]['kind']=='video' and assets[r['asset_id']].get('has_audio')
               for s in project['segments'] for r in s['assignments']):
        raise ValueError('请在主操作区的“锁定来源”选择音频；上传到素材库不等于已锁定')

def affected_segments(plan,index):
    result=[index]
    for nxt in range(index+1,len(plan['segments'])):
        if not plan['segments'][nxt]['context']:break
        result.append(nxt)
    return result

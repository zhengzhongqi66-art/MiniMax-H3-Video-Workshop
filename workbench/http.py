"""Namespaced local media, preflight and portable-project endpoints."""
from __future__ import annotations
import asyncio
import io
import json
import mimetypes
import re
import uuid
import zipfile
import shutil
from pathlib import Path,PurePosixPath
from aiohttp import web
import folder_paths
import comfy.samplers
from server import PromptServer
from .project import normalize,compile_project,affected_segments,validate_audio_source

PREFIX='/h3_workbench'
MAX_UPLOAD=512*1024*1024
EXTENSIONS={'.png': 'image','.jpg':'image','.jpeg':'image','.webp':'image','.bmp':'image',
            '.mp4':'video','.mov':'video','.mkv':'video','.webm':'video','.avi':'video',
            '.wav':'audio','.mp3':'audio','.flac':'audio','.m4a':'audio','.aac':'audio','.ogg':'audio','.opus':'audio'}
_registered=False

def _input_root():
    p=Path(folder_paths.get_input_directory()).resolve()/'h3_workbench';p.mkdir(parents=True,exist_ok=True);return p

def cache_root(project_id):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,96}',str(project_id)):raise ValueError('项目 ID 无效')
    parent=Path(folder_paths.get_output_directory()).resolve()/'h3_workbench'
    target=(parent/str(project_id)/'cache').resolve();target.relative_to(parent.resolve())
    return target

def safe_name(value):
    value=Path(str(value).replace('\\','/')).name
    value=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',value).strip(' .')
    return value[:160] or 'asset'

def _info(path,kind):
    from .media import timeline
    data=timeline._media_info(path)
    relative=str(path.relative_to(Path(folder_paths.get_input_directory()).resolve())).replace('\\','/')
    result={'id':uuid.uuid4().hex,'name':path.name,'file':relative,'kind':kind,
            'duration':float(data.get('duration') or 0),'width':int(data.get('width') or 0),
            'height':int(data.get('height') or 0),'has_audio':bool(data.get('has_audio',data.get('hasAudio',kind=='audio')))}
    if kind=='image':
        from PIL import Image
        with Image.open(path) as im:result.update(width=im.width,height=im.height)
    return result

def _archive(project):
    from .media import safe_file
    data=normalize(project);buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=1) as archive:
        for a in data['assets']:
            file=safe_file(a['file']);entry=f"assets/{a['id']}/{safe_name(file.name)}"
            archive.write(file,entry);a['file']=entry
        archive.writestr('project.json',json.dumps(data,ensure_ascii=False,indent=2))
    return buffer.getvalue()

def _import_archive(payload):
    root=_input_root()/('import-'+uuid.uuid4().hex);root.mkdir()
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        infos=archive.infolist()
        if sum(x.file_size for x in infos)>2*1024**3:raise ValueError('项目解压后超过 2GB')
        for info in infos:
            parts=PurePosixPath(info.filename)
            if parts.is_absolute() or '..' in parts.parts or '\\' in info.filename or ':' in info.filename:raise ValueError('项目包包含越界路径')
            if info.file_size>MAX_UPLOAD:raise ValueError('单个素材超过 512MB')
        project=json.loads(archive.read('project.json'));project=normalize(project)
        for a in project['assets']:
            source=a['file']
            if source not in archive.namelist() or not source.startswith('assets/'):raise ValueError('项目素材不完整')
            target=(root/source).resolve()
            target.relative_to(root.resolve());target.parent.mkdir(parents=True,exist_ok=True)
            with archive.open(source) as inp,target.open('wb') as output:
                while chunk:=inp.read(1024*1024):output.write(chunk)
            a['file']=str(target.relative_to(Path(folder_paths.get_input_directory()).resolve())).replace('\\','/')
        project['id']=uuid.uuid4().hex
    return normalize(project)

def upscaler_catalog(names):
    from ..vendor.av_runtime.selflift_runtime.h3_upscaler import inspect_checkpoint
    result={}
    for name in names:
        try:
            info=inspect_checkpoint(name)
            result[name]={k:info[k] for k in ('architecture','sharpness')}
        except (ValueError,OSError):
            result[name]={'architecture':'不兼容','sharpness':False}
    return result

def register_routes():
    global _registered
    if _registered:return
    if PromptServer.instance is None:return
    if 'latent_upscale_models' not in folder_paths.folder_names_and_paths:
        folder_paths.add_model_folder_path('latent_upscale_models',str(Path(folder_paths.models_dir)/'latent_upscale_models'))
    routes=PromptServer.instance.routes

    @routes.post(PREFIX+'/upload')
    async def upload(request):
        path=None
        try:
            multipart=await request.multipart();part=await multipart.next()
            if part is None or not part.filename:raise ValueError('没有文件')
            name=safe_name(part.filename);kind=EXTENSIONS.get(Path(name).suffix.lower())
            if kind is None:raise ValueError('暂不支持此素材格式')
            root=_input_root()/uuid.uuid4().hex;root.mkdir();path=root/name;total=0
            with path.open('wb') as output:
                while chunk:=await part.read_chunk(1024*1024):
                    total+=len(chunk)
                    if total>MAX_UPLOAD:raise ValueError('素材超过 512MB')
                    output.write(chunk)
            asset=await asyncio.to_thread(_info,path,kind)
            return web.json_response(asset)
        except Exception as error:
            if path is not None:path.unlink(missing_ok=True)
            return web.json_response({'error':str(error)},status=400)

    @routes.post(PREFIX+'/preflight')
    async def preflight(request):
        try:
            from .media import safe_file
            plan=compile_project(await request.json())
            validate_audio_source(plan['project'])
            for a in plan['project']['assets']:
                if not safe_file(a['file']).is_file():raise ValueError('缺少素材：'+a.get('name',a['file']))
            st=plan['project']['settings'];selected=next((s['index'] for s in plan['segments'] if s['id']==st['selected_segment']),0)
            return web.json_response({'frames':plan['frames'],'seconds':plan['frames']/24,'segments':plan['segments'],
                                      'affected':[i+1 for i in affected_segments(plan,selected)]})
        except Exception as e:return web.json_response({'error':str(e)},status=400)

    @routes.post(PREFIX+'/project/export')
    async def export_project(request):
        try:
            payload=await asyncio.to_thread(_archive,await request.json())
            return web.Response(body=payload,content_type='application/zip',headers={'Content-Disposition':'attachment; filename="h3-project.zip"'})
        except Exception as e:return web.json_response({'error':str(e)},status=400)

    @routes.post(PREFIX+'/project/import')
    async def import_project(request):
        try:
            multipart=await request.multipart();part=await multipart.next()
            if part is None:raise ValueError('没有项目包')
            payload=bytearray()
            while chunk:=await part.read_chunk(1024*1024):
                payload.extend(chunk)
                if len(payload)>MAX_UPLOAD:raise ValueError('项目包超过 512MB')
            return web.json_response(await asyncio.to_thread(_import_archive,bytes(payload)))
        except Exception as e:return web.json_response({'error':str(e)},status=400)

    @routes.get(PREFIX+'/models')
    async def models(request):
        names=folder_paths.get_filename_list('latent_upscale_models')
        return web.json_response({
            'latent_upscalers':names,
            'upscaler_info':await asyncio.to_thread(upscaler_catalog,names),
            'samplers':list(comfy.samplers.SAMPLER_NAMES),
            'schedulers':list(comfy.samplers.SCHEDULER_NAMES),
        })

    @routes.get(PREFIX+'/cache/info')
    async def cache_info(request):
        try:
            path=cache_root(request.query.get('project_id',''));files=[p for p in path.rglob('*') if p.is_file()] if path.exists() else []
            return web.json_response({'files':len(files),'bytes':sum(p.stat().st_size for p in files),'path':str(path)})
        except Exception as e:return web.json_response({'error':str(e)},status=400)

    @routes.post(PREFIX+'/cache/clear')
    async def cache_clear(request):
        try:
            queue=getattr(PromptServer.instance,'prompt_queue',None)
            if queue is not None and queue.get_current_queue()[0]:return web.json_response({'error':'生成期间不清理缓存，请等待当前任务完成'},status=409)
            path=cache_root((await request.json()).get('project_id',''))
            if path.exists():
                # Resolved absolute target checked by cache_root before recursive deletion.
                await asyncio.to_thread(shutil.rmtree,path)
            return web.json_response({'cleared':True})
        except Exception as e:return web.json_response({'error':str(e)},status=400)
    _registered=True

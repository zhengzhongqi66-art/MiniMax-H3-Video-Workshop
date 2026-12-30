"""Archive helpers and asynchronous RH node metadata. No custom HTTP routes."""
from __future__ import annotations
import asyncio
import hashlib
import io
import logging
import time
import json
import re
import uuid
import zipfile
from pathlib import Path,PurePosixPath
import folder_paths
from .project import normalize

MAX_UPLOAD=512*1024*1024

def _input_root():
    p=Path(folder_paths.get_input_directory()).resolve()/'h3_workbench';p.mkdir(parents=True,exist_ok=True);return p

def safe_name(value):
    value=Path(str(value).replace('\\','/')).name
    value=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',value).strip(' .')
    return value[:160] or 'asset'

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
            info=inspect_checkpoint(name, mounted_only=True)
            result[name]={k:info[k] for k in ('architecture','sharpness')}
        except OSError:
            # A mount may be unavailable until the RH worker is assigned.
            continue
        except ValueError:
            result[name]={'architecture':'不兼容','sharpness':False}
    return result


# Only the native loader supplies selectable names. Expose no extra filenames,
# paths or weights when object_info is shared or the worker has other mounts.
def _scan_lifts():
    names = folder_paths.get_filename_list('latent_upscale_models')
    return {hashlib.sha256(name.replace('\\','/').encode()).hexdigest(): info
            for name, info in upscaler_catalog(names).items()}


_lift_metadata = {}
_lift_task = None
_lift_expiry = 0.0


async def _refresh_lifts():
    from .rh_platform import run_nfs_io
    global _lift_metadata, _lift_expiry
    try:
        _lift_metadata = await run_nfs_io(_scan_lifts, timeout=30)
        _lift_expiry = time.monotonic() + 60
    except Exception as exc:
        # Node registration and workflow execution must not depend on the catalog.
        logging.debug('RH SelfLift catalog unavailable (%s)', type(exc).__name__)
        _lift_metadata = {}
        _lift_expiry = time.monotonic() + 10


def lift_metadata():
    """Never scan model folders synchronously during INPUT_TYPES / validation."""
    global _lift_task
    if time.monotonic() >= _lift_expiry and (_lift_task is None or _lift_task.done()):
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            pass  # A synchronous worker has no web event loop.
        else:
            _lift_task = loop.create_task(_refresh_lifts())
    return {'models': _lift_metadata, 'pending': _lift_task is not None and not _lift_task.done()}

"""Atomic, tensor-only recovery checkpoints. Never unpickle arbitrary objects."""
from __future__ import annotations
import json
import os
import pickle
import shutil
from pathlib import Path
import uuid

MAX_CACHE_DIRS = 48
MAX_CACHE_BYTES = 8 * 1024 ** 3

def atomic_json(path, value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        temp.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
        os.replace(temp,path)
    finally: temp.unlink(missing_ok=True)

def to_storage(value):
    import torch
    if getattr(value,'is_nested',False):
        return {'__h3_nested__':[to_storage(v) for v in value.unbind()]}
    if torch.is_tensor(value):return value.detach().cpu().clone()
    if isinstance(value,dict):return {k:to_storage(v) for k,v in value.items() if isinstance(k,str)}
    if isinstance(value,(tuple,list)):return [to_storage(v) for v in value]
    if value is None or isinstance(value,(str,int,float,bool)):return value
    raise TypeError(f'Unsupported checkpoint value: {type(value).__name__}')

def from_storage(value):
    if isinstance(value,dict):
        if set(value)=={'__h3_nested__'}:
            from comfy.nested_tensor import NestedTensor
            return NestedTensor(tuple(from_storage(v) for v in value['__h3_nested__']))
        return {k:from_storage(v) for k,v in value.items()}
    if isinstance(value,list):return [from_storage(v) for v in value]
    return value

class SegmentCache:
    def __init__(self,root):
        self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True)

    def directory(self,key):
        if len(key)!=64 or any(c not in '0123456789abcdef' for c in key):raise ValueError('Invalid cache key')
        p=self.root/key;p.mkdir(exist_ok=True);return p

    def load(self,key):
        import torch
        directory=self.directory(key)
        try:
            meta=json.loads((directory/'complete.json').read_text(encoding='utf-8'))
            if meta.get('key')!=key or meta.get('version')!=1:return None
            if not any((directory/name).is_file() for name in ['frames.npy','video.mkv']):return None
            state=torch.load(directory/'state.pt',map_location='cpu',weights_only=True)
            return from_storage(state),meta
        except (OSError,ValueError,RuntimeError,EOFError,KeyError,pickle.UnpicklingError):return None

    def save(self,key,state,meta):
        import torch
        directory=self.directory(key);tmp=directory/('state.'+uuid.uuid4().hex+'.tmp')
        try:
            torch.save(to_storage(state),tmp);os.replace(tmp,directory/'state.pt')
            atomic_json(directory/'complete.json',{'version':1,'key':key,**meta})
            self._prune(directory)
        finally:tmp.unlink(missing_ok=True)

    def _prune(self, keep):
        dirs=[p for p in self.root.iterdir() if p.is_dir()]
        def weight(path):
            return sum(item.stat().st_size for item in path.rglob('*') if item.is_file())
        ranked=sorted(dirs, key=lambda path: path.stat().st_mtime_ns)
        total=sum(weight(path) for path in ranked)
        keep=Path(keep).resolve()
        for path in list(ranked):
            if not path.exists():
                continue
            if len(ranked) <= MAX_CACHE_DIRS and total <= MAX_CACHE_BYTES:
                break
            if path.resolve()==keep:
                continue
            total-=weight(path)
            shutil.rmtree(path, ignore_errors=True)
            ranked=[item for item in ranked if item!=path]

    def invalidate(self,key):
        (self.directory(key)/'complete.json').unlink(missing_ok=True)

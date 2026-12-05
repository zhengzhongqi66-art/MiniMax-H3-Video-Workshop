"""New public node; original reference-group IDs and schemas remain untouched."""
import json
import os
import sys
import importlib
from pathlib import Path
from .project import default_project

class H3DirectorWorkbench:
    CATEGORY='MiniMax H3/视频工坊'
    DESCRIPTION='MiniMax H3 视频工坊：管理图片、视频和音频素材，按片段编排并生成长视频。'
    FUNCTION='generate'
    RETURN_TYPES=('VIDEO','IMAGE','AUDIO','FLOAT','INT','STRING')
    RETURN_NAMES=('video','images','audio','fps','frame_count','report')
    OUTPUT_NODE=False

    @classmethod
    def INPUT_TYPES(cls):
        return {'required':{'model':('MODEL',),'video_vae':('VAE',),'audio_vae':('VAE',),'clip':('CLIP',),
                            'project_data':('STRING',{'multiline':True,'default':json.dumps(default_project(),ensure_ascii=False)})},
                'optional':{'r2v_groups':('MMX_DIR_GROUP',),'selflift':('MMX_DIR_SELFLIFT',),
                            'sampler':('SAMPLER',),'sigmas':('SIGMAS',),
                            'prompt_optimizer':('STRING,T8_LLM_PROVIDER_CONFIG',{'lazy':True})},
                'hidden':{'prompt':'PROMPT','unique_id':'UNIQUE_ID','extra_pnginfo':'EXTRA_PNGINFO'}}

    @classmethod
    def IS_CHANGED(cls,**kwargs):return float('nan')

    def check_lazy_status(self,project_data,prompt_optimizer=None,**kwargs):
        from .project import normalize
        if normalize(project_data)['settings']['prompt_optimization'] and prompt_optimizer is None:
            return ['prompt_optimizer']
        return []

    def generate(self,model,video_vae,audio_vae,clip,project_data,r2v_groups=None,selflift=None,
                 sampler=None,sigmas=None,prompt=None,unique_id=None,extra_pnginfo=None,prompt_optimizer=None):
        # Isolated development server only; production defaults to ordinary imports.
        if os.environ.get('H3WB_DEV_RELOAD')=='1':
            for name in ['project','cache','execution']:
                qualified=__package__+'.'+name
                module=sys.modules.get(qualified)
                if module is not None:
                    modified=Path(module.__file__).stat().st_mtime_ns
                    if getattr(module,'_h3_loaded_mtime',0)!=modified:
                        importlib.reload(module);module._h3_loaded_mtime=modified
        from .execution import execute
        return execute(model,video_vae,audio_vae,clip,project_data,r2v_groups,selflift,sampler,sigmas,prompt,unique_id,
                       prompt_optimizer=prompt_optimizer)

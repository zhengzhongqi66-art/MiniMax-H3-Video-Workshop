// The native editor keeps original drafts; optional text optimization happens during execution.
import {updateDOM} from './dom.js';
import {libraryName,segmentName,referenceBadge,referenceSlots,assignAsset,migrateLegacyMentions,hasVideoSoundtrack,audioSourceIssue} from './assets.js';
import {attachDragAndDrop} from './drag.js';
import {attachMentions} from './mentions.js';
import {attachPrompt} from './prompt.js';
import {resolveSize,selectedSize,referenceCanvas,referencePreset} from './resolution.js';
import {timelineZoom,timelineZoomStep,timelineZoomFromStep,rulerMarks} from './timeline.js';
export const FPS=24;
export const align=n=>5+17*Math.ceil((Math.max(5,Math.round(Number(n)))-5)/17);
export function uid(){
  try{
    const c=globalThis.crypto;
    if(c&&typeof c.getRandomValues==='function'){
      const bytes=c.getRandomValues(new Uint8Array(16));
      bytes[6]=(bytes[6]&15)|64;bytes[8]=(bytes[8]&63)|128;
      let hex='';
      for(let i=0;i<bytes.length;i++)hex+=bytes[i].toString(16).padStart(2,'0');
      return hex;
    }
  }catch(e){}
  let hex='';
  for(let i=0;i<32;i++)hex+=((Math.random()*16)|0).toString(16);
  return hex;
}
try{
  if(globalThis.crypto&&typeof globalThis.crypto.randomUUID!=='function')globalThis.crypto.randomUUID=()=>uid();
}catch(e){}
const clone=x=>JSON.parse(JSON.stringify(x));
const escape=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

export function createEditor({root,initial,persist,queue,request,viewURL,resize,connected}){
 const defaults=clone(initial);
 function viewProject(value){
   if(!Array.isArray(value.segments)||!value.segments.length)throw Error('项目没有有效片段');
   const restored={...clone(value),schema_version:2,...(value.schema_version===1?{migrated_from:1}:{}),assets:clone(value.assets||[]),settings:{prompt_optimization:false,upscaler_sharpness:1,...defaults.settings,...value.settings},
           audio:{mode:'generate',master:'',source_in:0,...value.audio},
           segments:value.segments.map((s,i)=>({sound:'generate',prompt:'',context:i?22:0,custom_order:!!s.assignments?.length,assignments:[],...clone(s)}))};
   restored.segments.forEach(s=>migrateLegacyMentions(restored,s));return restored;
 }
 let project=viewProject(initial),selected=project.ui?.selected||0,unit=project.ui?.unit||'seconds',view=project.ui?.view||'tabs';
 let zoom=timelineZoom(project.ui?.timeline_zoom);
 const SAMPLERS=['euler','heun','dpmpp_2m_sde'];
 const SCHEDULERS=['simple','beta','karras','bong_tangent'];
 let samplers=[...SAMPLERS],schedulers=[...SCHEDULERS],upscalers=[],upscalerInfo=Object.create(null),liftTimer=null;
 let status='草稿',error=false,lastReport=null;let detailsOpen=false;
 const optimizedPrompts=new Map(),optimizedOpen=new Set();
 let uploadsInFlight=0;
 let saveTimer=null,disposed=false,dragCleanup=null,mentions=null,promptEditor=null;
 const asset=id=>project.assets.find(a=>a.id===id),seg=()=>project.segments[selected];
 const st=()=>project.settings;
 const label=a=>libraryName(project,a);
 const localLabel=a=>segmentName(project,seg(),a);
 function storeOptimized(report){
   if(report.project_id&&report.project_id!==project.id)return false;
   for(const item of report.prompt_optimization||[]){
     if(typeof item.text==='string'&&item.text.trim()&&project.segments.some(s=>s.id===item.segment_id))optimizedPrompts.set(item.segment_id,item.text);
   }
   return true;
 }
 function flush(){if(saveTimer===null)return;clearTimeout(saveTimer);saveTimer=null;if(!disposed)persist(project);}
 function save(){project.ui={...project.ui,selected,unit,view,timeline_zoom:zoom};project.settings.selected_segment=seg().id;clearTimeout(saveTimer);saveTimer=setTimeout(flush,500);}
 function drawTimeline(previousZoom=zoom){
   const viewport=root.querySelector('[data-timeline-viewport]'),content=root.querySelector('[data-timeline-content]');
   if(!viewport||!content)return;
   const left=viewport.scrollLeft/previousZoom*zoom;
   content.style.width=zoom*100+'%';
   const frames=project.segments.reduce((n,x)=>n+x.frames-x.context,0);
   const viewportWidth=viewport.clientWidth||root.clientWidth||800;
   const width=viewportWidth*zoom;
   const marks=rulerMarks(frames,width,unit);
   updateDOM(root.querySelector('[data-timeline-ruler]'),marks.map((mark,i)=>`<span class="timeline-tick ${mark.major?'major':''} ${i===0?'first':i===marks.length-1?'last':''}" style="left:${mark.frame/frames*100}%">${mark.label?`<span>${mark.label}</span>`:''}</span>`).join(''));
   const scaleLabel=zoom===1?'适应':zoom+'×';
   root.querySelector('[data-timeline-scale]').textContent=scaleLabel;
   root.querySelector('[data-timeline-zoom]').setAttribute('aria-valuetext',scaleLabel);
   viewport.scrollLeft=Math.min(Math.max(0,left),Math.max(0,width-viewportWidth));
 }
 function message(text,bad=false){if(status===text&&error===bad)return;status=text;error=bad;const el=root.querySelector('[data-status]');if(el){el.textContent=text;el.classList.toggle('error',bad);}}
 function displayPrompt(){return seg().prompt;}
 function storePrompt(text){
   seg().prompt=text;save();message('草稿已修改，需重新生成。');
 }
 function input(data,value,type='number',extra=''){
   return `<input data-field="${data}" type="${type}" value="${escape(value)}" ${extra}>`;
 }
 const option=(value,text,active,disabled=false)=>`<option value="${escape(value)}" ${String(value)===String(active)?'selected':''} ${disabled?'disabled':''}>${escape(text)}</option>`;
 function setting(name,text,type='number',extra=''){
   return `<label>${text}${input('settings.'+name,st()[name],type,extra)}</label>`;
 }
 function liftControls(current,external){
   const name=current.upscaler,info=upscalerInfo[name];
   const items=[...new Set([name,...upscalers])].map(x=>{
     const arch=upscalerInfo[x]?.architecture;
     return option(x,arch?'['+arch+'] '+x:x,name,arch==='不兼容');
   }).join('');
   let hint=external?'以外接 SelfLift 权重为准。仅支持锐度的 2D 模型使用档位，3D 忽略。':
      name==='none'?'未使用学习型放大模型。':!info?'运行时按实际权重识别。锐度仅对支持档位的 2D 模型生效。':
      info.architecture==='不兼容'?'该文件不兼容，请选择 H3 Latent 放大模型。':
      info.architecture==='3D'?'已识别 3D · 沿用原工坊放大方式。':
      info.sharpness?'已识别 2D · 1 最贴近原图，6 最锐。':'已识别 2D · 此权重不支持锐度调节。';
   const skip=!external&&current.selflift&&current.rho===1&&current.w_min===1;
   if(skip)hint='当前锚点参数跳过 Latent 放大模型，2D 锐度不生效。';
   const last=lastReport?.effective;
   if(last?.upscaler_architecture)hint+=' 上次执行：'+last.upscaler_architecture+(last.upscaler_sharpness?'，锐度 '+last.upscaler_sharpness:'')+'。';
   const tiers=[1,2,3,4,5,6].map(x=>option(x,x,current.upscaler_sharpness)).join('');
   const showTier=external||(!skip&&name!=='none'&&(info?info.sharpness:!!name));
   const sharp='<label '+(showTier?'':'style="display:none"')+'>2D 锐度<select data-field="settings.upscaler_sharpness" '+(!showTier||(!external&&!current.selflift)?'disabled':'')+'>'+tiers+'</select></label>';
   return '<label class="wide">Latent 放大模型<select data-field="settings.upscaler" '+(external?'disabled':'')+'>'+items+'</select></label>'+sharp+'<span class="hint wide" data-autolift>'+escape(hint)+'</span>';
 }
 function check(name,text){return `<label class="check"><input type="checkbox" data-field="settings.${name}" ${st()[name]?'checked':''}>${text}</label>`;}
 function materialDetails(segment,current){
  return segment.assignments.map((r,i)=>{
   const a=asset(r.asset_id);if(!a)return '';
   const nativeReference=!r.reference_width&&!r.reference_height;
   const visual=a.kind!=='audio',canvas=visual?`<label>${a.kind==='video'?'低分辨率参考':'参考画布'}<select data-reference-preset="${i}">${[['output',a.kind==='image'?'原比例（match/max）':'原比例（H3参考）'],['half','输出半尺寸'],['512','长边≤512'],['768','长边≤768'],['custom','自定义宽高']].map(([v,label])=>option(v,label,referencePreset(r,a,current))).join('')}</select></label>
    <label>参考宽度${input('ref.'+i+'.reference_width',r.reference_width||0,'number','min="0" max="16384" step="32"')}</label>
    <label>参考高度${input('ref.'+i+'.reference_height',r.reference_height||0,'number','min="0" max="16384" step="32"')}</label>
    <label>画面适配<select data-field="ref.${i}.fit" ${nativeReference?'disabled':''}>${option('fit','等比适应',r.fit||'fit')}${option('crop','居中裁切',r.fit||'fit')}</select></label>`:'';
   const timing=a.kind!=='image'?`<label>源入点（秒）${input('ref.'+i+'.source_in',r.source_in??0,'number','min="0" step=".001"')}</label><label>源出点（秒）${input('ref.'+i+'.source_out',r.source_out??a.duration,'number','min="0" step=".001"')}</label>`:'';
   const video=a.kind==='video'?`<label>本段落点（帧）${input('ref.'+i+'.start_frame',r.start_frame??0,'number','min="0" step="1"')}</label><label>用途<select data-field="ref.${i}.mode">${option('edit','可编辑参考',r.mode||'edit')}${option('guide','固定 Guide',r.mode||'edit')}${option('boundary','仅固定边界',r.mode||'edit')}</select></label>`:'';
   return `<details class="assignment-details"><summary>${escape(localLabel(a))} ${escape(referenceBadge(project,segment,a))}</summary><div class="settings-grid">${timing}${video}${canvas}${a.kind==='audio'?`<audio class="wide" controls preload="none" src="${escape(viewURL(a.file))}"></audio><span class="hint wide">本段音频用于参考；锁定主轨在主操作区选择，按全片时间取音。</span>`:`<span class="hint wide">原始 ${escape(a.width||'?')} × ${escape(a.height||'?')}；仅调整参考画面，不改变输出尺寸${a.kind==='video'?'、参考帧数或原音；默认保留源比例，缩小可能损失细节。':'；默认保留原比例，由主区match/max控制；指定画布后才使用适配或裁切。'} 参考宽高填0可恢复原比例；指定画布后才使用适配或裁切。</span>`}</div></details>`;
  }).join('')||'<div class="hint">本段没有素材需要调整。</div>';
 }
 function canClear(items){return items.length>0&&!uploadsInFlight&&!connected('r2v_groups');}
 function clearMaterials(library){
   const current=seg(),audio=project.audio;
   if(!canClear(library?project.assets:current.assignments))return;
   const timelineAudio=audio.mode==='original'&&!audio.master&&current.assignments.some(r=>{
     const a=asset(r.asset_id);return a?.kind==='video'&&a.has_audio;
   });
   if(library){
     const affected=project.segments.filter(s=>s.assignments.length).length;
     const lock=audio.mode==='original'?'\n清空后需重新选择锁定原音来源。':'';
     if(!confirm('确定清空素材库吗？\n将移除全部 '+project.assets.length+' 个素材，解除 '+affected+' 个片段的素材绑定。\n保留片段、提示词和生成参数，不删除原始文件。'+lock))return;
     project.assets=[];
     for(const s of project.segments)s.assignments=[];
     audio.master='';
   }else{
     current.assignments=[];
   }
   const issue=audioSourceIssue(project);
   const note=issue?'请重新选择锁定来源或更改声音方式。':timelineAudio?'请检查全片原音时间线。':'';
   message((library?'素材库已清空。':'本段素材已清空，素材库已保留。')+'提示词未改动，请核对引用。'+note,!!issue);
   save();flush();render();
 }
 function assign(id){
   if(!asset(id)||connected('r2v_groups'))return;
   if(assignAsset(project,seg(),id)){save();message('本段素材已修改，需重新生成。');render();}
 }
 function setSize(ratio,mp){const dimensions=resolveSize(ratio,mp);if(Math.max(dimensions.width,dimensions.height)>4096)throw Error('该比例与像素量超出最大宽高4096，请降低像素量');Object.assign(st(),dimensions);project.ui={...project.ui,ratio,mp:Number(mp)};save();message('全片尺寸已更新，下次生成生效。');render();}
 function validate(){const issue=audioSourceIssue(project)||(st().prompt_optimization&&!connected('prompt_optimizer')?'请连接 T8 LLM Provider Config 到 prompt_optimizer，或关闭提示词优化。':'');if(issue){message(issue,true);throw Error(issue);}return true;}
 function render(){
   const scrollTop=root.scrollTop,scrollLeft=root.scrollLeft;
   const previousPreview=root.querySelector('[data-optimized-result]');
   if(previousPreview?.dataset.optimizedProject===project.id){
     if(previousPreview.open)optimizedOpen.add(previousPreview.dataset.optimizedSegment);
     else optimizedOpen.delete(previousPreview.dataset.optimizedSegment);
   }
   const oldDetails=new Map([...root.querySelectorAll('details')].map(d=>[d.querySelector('summary')?.textContent,d.open]));
   detailsOpen=root.querySelector('[data-advanced]')?.open??detailsOpen;
   selected=Math.min(selected,project.segments.length-1);const s=seg(),current=st(),audio=project.audio;
   const groups=connected('r2v_groups'),lift=connected('selflift'),externalSigmas=connected('sigmas');
   const size=selectedSize(project),soundIssue=audioSourceIssue(project);
   const soundMode=audio.mode==='generate'&&s.sound==='mute'?'segment-muted':audio.mode;
   const sum=project.segments.reduce((n,x)=>n+x.frames-x.context,0),begin=project.segments.slice(0,selected).reduce((n,x)=>n+x.frames-x.context,0)-s.context;
   let position=0;const starts=project.segments.map(x=>{const start=position-x.context;position=start+x.frames;return start;});
   const fmt=n=>unit==='frames'?n+' 帧':(n/24).toFixed(n%24?3:0)+' 秒';
   const mask=audio.mode!=='generate'||project.segments.some((x,i)=>(i&&x.context)||x.sound==='mute'||x.assignments.some(r=>r.mode!=='edit'));
   const tilesDisabled=mask||!current.selflift||lift;
   const optimized=optimizedPrompts.get(s.id);
   updateDOM(root,`<div class="h3wb-content">
    <section class="library-panel" data-upload-zone aria-label="素材上传区"><div class="row spread"><span>素材库 <small class="muted">v0.1.3+RH</small></span><div class="row"><button type="button" class="clear-materials" data-action="clear-library" title="清空全部素材并解除所有片段的绑定，保留原始文件" ${canClear(project.assets)?'':'disabled'}>清空素材库</button><button data-action="upload">＋ 上传素材</button><button data-action="import">导入项目</button><button data-action="export">导出项目</button></div></div>
    <div class="library">${['image','video','audio'].map((kind,i)=>`<section class="bin" data-kind="${kind}"><div class="muted">${['图片','视频','音频'][i]} · ${project.assets.filter(a=>a.kind===kind).length}</div><div class="bin-items">${project.assets.filter(a=>a.kind===kind).map(a=>{
      const url=escape(viewURL(a.file));return `<div class="asset" draggable="${!groups}" data-origin="library" data-asset="${escape(a.id)}"><button data-action="assign" data-id="${escape(a.id)}" ${groups?'disabled':''}>${kind==='image'?`<img src="${url}" alt="${escape(label(a))}" draggable="false" loading="lazy">`:kind==='video'?`<video src="${url}" draggable="false" muted preload="metadata"></video>`:'<span class="audio-mark">♫</span>'}<span class="name">${escape(label(a))}</span><span class="duration">${a.duration?Number(a.duration).toFixed(1)+'s':'图片'}</span></button><button class="remove asset-remove" type="button" draggable="false" aria-label="删除${escape(label(a))}" data-action="delete-asset" data-id="${escape(a.id)}">×</button></div>`;
    }).join('')}</div></section>`).join('')}</div><div class="upload-hint">拖入图片、视频或音频 · 库内拖动排序，拖到本段素材进行分配</div></section>
    <div class="row spread"><div class="row"><button data-action="tabs" aria-pressed="${view==='tabs'}">分段</button><button data-action="timeline" aria-pressed="${view==='timeline'}">时间轴</button></div><div class="row"><label>编辑单位 <select data-unit>${option('seconds','秒',unit)}${option('frames','帧',unit)}</select></label><button data-action="add" ${groups?'disabled':''}>＋ 下一段</button></div></div>
    ${view==='timeline'?`<div class="row spread timeline-tools"><span class="muted">时间轴（${unit==='frames'?'帧':'秒'}）</span><label>缩放 <input data-timeline-zoom type="range" min="-3" max="3" step="1" value="${timelineZoomStep(zoom)}" aria-label="时间轴缩放" title="居中适应，向左缩小，向右放大，各三档"><output data-timeline-scale>适应</output></label></div><div class="timeline-viewport" data-timeline-viewport tabindex="0" aria-label="片段时间轴"><div data-timeline-content style="width:${zoom*100}%"><div class="timeline-ruler" data-timeline-ruler aria-hidden="true"></div>`:''}
    <div class="${view==='tabs'?'segment-tabs':'timeline'}" data-segments>${project.segments.map((x,i)=>`<button data-segment="${i}" data-action="select" aria-pressed="${i===selected}" ${view==='timeline'?`style="left:${starts[i]/sum*100}%;width:${x.frames/sum*100}%;z-index:${i===selected?2:1}"`:''}>片段 ${i+1} <span>${fmt(x.frames)}</span>${view==='timeline'&&!groups?`<span class="resize" data-resize="${i}"></span>`:''}</button>`).join('')}</div>${view==='timeline'?'</div></div>':''}
    <div class="row spread muted"><span>片段 ${selected+1} · ${fmt(begin)} - ${fmt(begin+s.frames)}</span><span>全片 ${fmt(sum)} · ${project.segments.length} 段</span></div>
    <div class="hint">连续分段衔接：本段时长包含 ${s.context} 帧重复前缀，新增 ${s.frames-s.context} 帧；前段画面保留，只去掉本段重复开头。</div>
    ${groups?'<div class="hint">素材组由外接节点提供；本地段落只读，执行时使用外部有效计划。</div>':''}
    <div class="composer" data-segment-materials><div class="row spread"><span class="muted">本段素材</span><div class="row"><button type="button" class="clear-materials" data-action="clear-segment-assets" title="只解除本段的素材绑定，保留素材库和其他片段" ${canClear(s.assignments)?'':'disabled'}>清空本段素材</button><label>参考图尺寸 <select data-field="settings.ref_image_size" ${groups?'disabled':''}>${option('match','match',current.ref_image_size)}${option('max','max',current.ref_image_size)}</select></label><button data-action="remove-segment" ${groups||project.segments.length<2?'disabled':''}>删除本段</button></div></div>
      <div class="assigned" data-drop>${s.assignments.map(r=>asset(r.asset_id)).filter(Boolean).map(a=>`<span class="chip" draggable="${!groups}" data-origin="segment" data-asset="${escape(a.id)}"><button data-action="mention" data-id="${escape(a.id)}">${a.kind==='image'?`<img class="reference-thumb" src="${escape(viewURL(a.file))}" alt="${escape(localLabel(a))}" draggable="false" loading="lazy">`:a.kind==='video'?`<video class="reference-thumb" src="${escape(viewURL(a.file))}" muted draggable="false" preload="metadata"></video>`:'<span class="reference-thumb">♫</span>'}<span>${escape(localLabel(a))}</span><small>${escape(referenceBadge(project,s,a))}</small></button><button class="ref-remove asset-remove" type="button" draggable="false" data-action="unassign" data-id="${escape(a.id)}" ${groups?'disabled':''} aria-label="移除本段素材">×</button></span>`).join('')||'<span class="muted">从素材库拖到这整块区域即可加入本段</span>'}</div>
      <div class="prompt-wrap"><div class="row spread"><span class="muted">本段描述</span>${check('prompt_optimization','提示词优化')}</div>${current.prompt_optimization?`<div class="hint" data-optimizer-status>${connected('prompt_optimizer')?'已连接提示词优化':'请将完整 T8 的增强提示词输出连接到 prompt_optimizer'}</div>`:''}<div data-rich-prompt tabindex="0" class="prompt-editor" contenteditable="${!groups}" role="textbox" aria-label="本段描述" aria-multiline="true" data-placeholder="描述这一段发生什么，输入 @ 选择参考素材"></div><textarea data-prompt hidden tabindex="-1" aria-hidden="true" ${groups?'disabled':''}>${escape(displayPrompt())}</textarea></div>
      ${optimized?`<details class="optimized-result" data-optimized-result data-optimized-project="${escape(project.id)}" data-optimized-segment="${escape(s.id)}" ${optimizedOpen.has(s.id)?'open':''}><summary>查看优化提示词<span class="muted"> · 上次运行</span></summary><pre data-optimized-text tabindex="0">${escape(optimized)}</pre></details>`:''}
      <div class="row spread composer-footer"><div class="row"><span>本段${unit==='frames'?'帧数':'秒数'}</span><input data-duration type="number" min="${unit==='frames'?5:.2}" step="${unit==='frames'?17:.1}" value="${unit==='frames'?s.frames:(s.frames/24).toFixed(3)}" ${groups?'disabled':''}><span class="muted">实际 ${s.frames} 帧 · ${(s.frames/24).toFixed(3)} 秒</span></div><label>比例 <select data-ratio>${option('custom','自定义',size.custom?'custom':size.ratio)}${[['1:1','1:1（方形）'],['2:3','2:3（竖版照片）'],['3:2','3:2（横版照片）'],['3:4','3:4（竖版标准）'],['4:3','4:3（标准）'],['9:16','9:16（竖屏）'],['16:9','16:9（宽屏）'],['21:9','21:9（超宽）']].map(([r,label])=>option(r,label,size.custom?'custom':size.ratio)).join('')}</select></label><label>百万像素 <input data-mp type="number" value="${Number(size.mp.toFixed(4))}" min=".1" max="16" step=".1" autocomplete="off" inputmode="decimal" title="MP×1024²，宽高按32对齐；建议0.4、0.6、0.8、0.9、1.0、1.2"></label><label>声音方式 <select data-field="audio.mode">${option('generate','生成声音',soundMode)}${option('original','锁定原音',soundMode)}${option('mute','静音',soundMode)}${soundMode==='segment-muted'?option('segment-muted','本段静音（旧设置）',soundMode):''}</select></label></div><div class="size-readout muted" data-output-size>全片 ${current.width} × ${current.height}${size.custom?' · 自定义':''} · 24fps</div>
      ${audio.mode==='original'?`<div class="shared-audio" data-shared-audio><div class="row"><span class="badge">全片共用</span><label>锁定来源 <select data-field="audio.master">${option('',hasVideoSoundtrack(project)?'参考视频原声时间线':'请选择锁定来源…',audio.master)}${project.assets.filter(a=>a.kind==='audio'||(a.kind==='video'&&a.has_audio)).map(a=>option(a.id,label(a),audio.master)).join('')}</select></label><label>源入点（秒）${input('audio.source_in',audio.source_in,'number','min="0" step=".001"')}</label></div><div class="hint">各段按全片时间自动取音，新增片段继承；不会逐段从零播放。段内音频素材仍作为普通参考。</div>${soundIssue?`<div class="error" role="alert">${escape(soundIssue)}</div>`:''}</div>`:''}
    </div>
    <div class="row spread"><label>接上段 <select data-field="segment.context" ${!selected||groups?'disabled':''}>${[0,5,22,39,56].map(v=>`<option value="${v}" ${s.context===v?'selected':''} ${selected&&v>project.segments[selected-1].frames?'disabled':''}>${v?v+' 帧':'不续接'}</option>`).join('')}</select></label><span class="muted">${!selected?'首段从这里开始':'使用上段实际可见的尾部衔接'}</span></div>
    <details data-advanced ${detailsOpen?'open':''}><summary>高级设置</summary>
      <details data-assignment-details><summary>本段素材区间与用途</summary>${materialDetails(s,current)}</details>
      ${lift||externalSigmas||connected('sampler')?'<div class="hint">已连接的外部参数优先；下方停用的字段保留本地回退设置。'+(lastReport?'上次执行：'+escape(lastReport.sigmas.length-1)+' 步，低清 '+escape(lastReport.effective.low_steps)+' 步，比例 '+escape(lastReport.effective.lowres_scale)+'。':'首次执行后显示实际生效参数。')+'</div>':'<div hidden></div>'}
      <details open><summary>尺寸、参考与输出</summary><div class="settings-grid">${setting('width','输出宽度','number','step="32" min="64" max="4096"')}${setting('height','输出高度','number','step="32" min="64" max="4096"')}<label>输出模式<select data-field="settings.output_mode">${option('frames','图像＋音频 → 创建视频 → 保存视频',current.output_mode)}${option('video','低内存 VIDEO → 保存视频',current.output_mode)}</select></label><span class="hint wide">24fps；标准收尾连接 images、audio、fps 到“创建视频”，再接“保存视频”。完整帧会占用内存；低内存模式使用 VIDEO 出口。宽高按32对齐。</span></div></details>
      <details open><summary>采样与种子</summary><div class="settings-grid">${setting('steps','总步数','number',externalSigmas?'disabled':'min="1" max="200"')}<label>调度器<select data-field="settings.scheduler" ${externalSigmas?'disabled':''}>${[...new Set([...schedulers,current.scheduler])].map(x=>option(x,x,current.scheduler)).join('')}</select></label><label>采样器<select data-field="settings.sampler" ${connected('sampler')||lift?'disabled':''}>${[...new Set([...samplers,current.sampler])].map(x=>option(x,x,current.sampler,current.selflift&&!lift&&x!=='euler')).join('')}</select></label><label>CFG<input value="1" disabled></label><label>种子策略<select data-field="settings.seed_mode">${option('random','新全片任务随机一次',current.seed_mode)}${option('fixed','固定种子',current.seed_mode)}</select></label>${setting('seed','已保存种子','text',current.seed_mode==='fixed'?'inputmode="numeric"':'disabled')}<span class="hint wide">重跑复用已保存种子。${externalSigmas?'步数与调度由外接 SIGMAS 接管。':'使用内置噪声表。'}${connected('sampler')?'采样器由外接 SAMPLER 接管。':lift?'采样器需与外接 SelfLift 配置兼容。':current.selflift?'SelfLift 仅支持 Euler；关闭后可选择其他采样器。':'采样器与调度器列表来自当前 ComfyUI。'}模型、LoRA、注意力及 SigmaShift 由上游 model 提供。</span></div></details>
      <details open><summary>SelfLift</summary><div class="settings-grid">${check('selflift','启用两阶段采样')}${setting('low_steps','低清步数','number',lift?'disabled':'min="1"')}${setting('lowres_scale','低清尺寸比例','number',lift?'disabled':'min=".25" max="1" step=".05"')}<span class="hint wide">${current.low_steps<current.steps?"低清 "+current.low_steps+" 步＋高清 "+(current.steps-current.low_steps)+" 步＝总计 "+current.steps+" 步":"低清步数必须小于总步数"}</span>${liftControls(current,lift)}${setting('rho','锚点修正 rho','number',lift?'disabled':'min="0" max="1" step=".05"')}${setting('w_min','最小修正权重','number',!current.rho||lift?'disabled':'min="0" max="1" step=".05"')}${setting('w_max','最大修正权重','number',!current.rho||lift?'disabled':'min="0" max="1" step=".05"')}${check('unload_upscaler','放大后卸载放大器')}<label class="check"><input data-field="settings.highres_tiling" type="checkbox" ${current.highres_tiling?'checked':''} ${tilesDisabled?'disabled':''}>高清空间分块（实验）</label><span class="hint wide">${lift?'SelfLift 参数由外接配置包接管。':mask?'当前原音、静音或续接需要遮罩，不支持同时开启高清空间分块。':'SelfLift 使用已验证 Euler 路径。'}</span></div></details>
      <details><summary>缓存与内存</summary><div class="settings-grid">${check('cache','保存可恢复的分段状态')}<label>帧缓存<select data-field="settings.cache_codec">${option('raw','raw（保留原始帧缓存）',current.cache_codec)}${option('ffv1','FFV1（无损压缩帧缓存）',current.cache_codec)}</select></label>${check('clear_vram_between_segments','段间清理可释放显存')}${check('clear_vram_before_decode','解码前清理可释放显存')}<span class="hint wide">修改前段会使依赖段失效；重跑先恢复所需前置状态。完整成片只包含同一有效计划的片段。画面缓存按所选格式保存一份；低内存视频输出使用 FFV1。</span></div></details>
    </details>
    <div class="footer row spread"><span class="status ${error?'error':''}" data-status aria-live="polite">${escape(status)}</span><label>范围 <select data-field="settings.run_scope">${option('all','全部片段',current.run_scope)}${option('current','重跑当前片段',current.run_scope)}</select></label><button class="primary" data-action="generate">生成</button></div>
    </div>`);
   root.querySelectorAll('details:not([data-optimized-result])').forEach(d=>{const key=d.querySelector('summary')?.textContent;if(oldDetails.has(key)&&d.open!==oldDetails.get(key))d.open=oldDetails.get(key);});
   if(lift){root.querySelectorAll('[data-field^="settings."]').forEach(el=>{if(['selflift','low_steps','lowres_scale','upscaler','rho','w_min','w_max','unload_upscaler','highres_tiling'].includes(el.dataset.field.split('.')[1]))el.disabled=true;});}
   if(groups){root.querySelectorAll('[data-assignment-details] input,[data-assignment-details] select').forEach(el=>el.disabled=true);}
   promptEditor?.sync();mentions?.refresh();drawTimeline();
   root.scrollTop=scrollTop;root.scrollLeft=scrollLeft;
   resize();
 }
 const listeners=[];
 function listen(type,fn,capture=false){root.addEventListener(type,fn,capture);listeners.push([type,fn,capture]);}
 listen('input',e=>{if(e.target.matches('[data-timeline-zoom]')){const previous=zoom;zoom=timelineZoomFromStep(e.target.value);save();drawTimeline(previous);}else if(e.target.matches('[data-prompt]'))storePrompt(e.target.value);else if(e.target.matches('input'))e.target._h3Draft=true;});
 listen('focusout',e=>{if(e.target.matches('[data-prompt]'))flush();});
 listen('toggle',e=>{if(e.target.hasAttribute('data-advanced'))detailsOpen=e.target.open;resize();},true);
 listen('change',e=>{
   const el=e.target,s=seg(),current=st(),audio=project.audio;
   el._h3Draft=false;
   if(el.matches('[data-prompt]'))return;
   if(el.matches('[data-timeline-zoom]')){const previous=zoom;zoom=timelineZoomFromStep(el.value);save();drawTimeline(previous);return;}
   if(el.matches('[data-unit]')){unit=el.value;save();render();return;}
   if(el.matches('[data-duration]')){s.frames=align(Number(el.value)*(unit==='frames'?1:24));save();message('段落时长已修改，需重新生成。');render();return;}
   if(el.matches('[data-reference-preset]')){
     if(connected('r2v_groups'))return;
     const ref=s.assignments[Number(el.dataset.referencePreset)];
     if(el.value==='custom'){message('可直接修改下方参考宽高，按32对齐。');return;}
     Object.assign(ref,referenceCanvas(el.value,asset(ref.asset_id),current));save();message('参考画布已更新，下次生成生效。');render();return;
   }
   if(el.matches('[data-field]')){
     const path=el.dataset.field.split('.');let target;
     if(path[0]==='segment')target=s;else if(path[0]==='settings')target=current;else if(path[0]==='audio')target=audio;
     else if(path[0]==='ref')target=s.assignments[Number(path.splice(1,1)[0])];
     else if(path[0]==='asset')target=asset(path.splice(1,1)[0]);
     if(!target)return;
     const key=path[1];target[key]=el.type==='checkbox'?el.checked:el.type==='number'?Number(el.value):el.value;
     if(path[0]==='ref'&&['reference_width','reference_height'].includes(key)){
       const other=key==='reference_width'?'reference_height':'reference_width';
       if(target[key]===0)target[other]=0;else if(!target[other])target[other]=current[other==='reference_width'?'width':'height'];
     }
     if(key==='context'||key==='upscaler_sharpness')target[key]=Number(el.value);
     if(el.dataset.field==='audio.mode'&&el.value==='generate')s.sound='generate';
     if(key==='selflift'&&el.checked)current.sampler='euler';
     if(path[0]==='settings'&&['width','height'].includes(key))project.ui={...project.ui,ratio:'custom',mp:null};
     save();message('设置已修改，下次生成生效。');render();
     return;
   }
   if(el.matches('[data-ratio],[data-mp]')){const ratio=root.querySelector('[data-ratio]').value,mp=Number(root.querySelector('[data-mp]').value);if(ratio==='custom'&&el.matches('[data-ratio]')){project.ui={...project.ui,ratio:'custom',mp:null};save();render();return;}try{setSize(ratio==='custom'?selectedSize(project).ratio:ratio,mp);}catch(err){message(err.message,true);}}
 });
 listen('click',e=>{const el=e.target.closest('[data-action]');if(!el||el.disabled||dnd.suppressClick())return;e.preventDefault();action(el.dataset.action,el.dataset.id,el.dataset.segment);});
 listen('pointerdown',e=>{const el=e.target.closest('[data-resize]');if(!el||connected('r2v_groups'))return;
     e.preventDefault();e.stopPropagation();const i=Number(el.dataset.resize),start=e.clientX,frames=project.segments[i].frames,width=root.querySelector('[data-segments]').getBoundingClientRect().width;
     const total=project.segments.reduce((n,x)=>n+x.frames-x.context,0),pointer=e.pointerId;
     // CSS pixels are scaled by the Comfy canvas; width and clientX share that scale.
     let pending=frames,raf=0;
     const draw=()=>{raf=0;el.parentElement.style.width=pending/total*100+'%';el.parentElement.querySelector('span').textContent=unit==='frames'?pending+' 帧':(pending/24).toFixed(3)+' 秒';};
     const move=ev=>{if(ev.pointerId!==pointer)return;ev.preventDefault();ev.stopPropagation();pending=align(frames+(ev.clientX-start)*total/width);if(!raf)raf=requestAnimationFrame(draw);};
     const cleanup=()=>{cancelAnimationFrame(raf);window.removeEventListener('pointermove',move,true);window.removeEventListener('pointerup',up,true);window.removeEventListener('pointercancel',cancel,true);try{el.releasePointerCapture(pointer);}catch{}dragCleanup=null;};
     const up=ev=>{if(ev.pointerId!==pointer)return;ev.preventDefault();ev.stopPropagation();cleanup();project.segments[i].frames=pending;save();render();};
     const cancel=ev=>{if(ev.pointerId!==pointer)return;cleanup();render();};
     dragCleanup?.();dragCleanup=cleanup;try{el.setPointerCapture(pointer);}catch{}
     window.addEventListener('pointermove',move,true);window.addEventListener('pointerup',up,true);window.addEventListener('pointercancel',cancel,true);
 });
 function mention(id){const a=asset(id),box=root.querySelector('[data-prompt]');if(!a||!box||box.disabled)return;
   const assignment=seg().assignments.find(r=>r.asset_id===id);
   if(a.kind==='video'&&assignment?.mode&&assignment.mode!=='edit'){message('固定引导或边界素材不需要插入视频编号，可直接描述本段动作。');return;}
   const tag=referenceSlots(project,seg()).find(x=>x.asset_id===id)?.tag;if(!tag)return;
   mentions.insert(tag);
 }
 function kindOf(file){
   const name=file.name.toLowerCase();
   if(file.type.startsWith('image/')||/\.(png|jpe?g|webp|bmp)$/.test(name))return 'image';
   if(file.type.startsWith('video/')||/\.(mp4|mov|mkv|webm|avi)$/.test(name))return 'video';
   if(file.type.startsWith('audio/')||/\.(wav|mp3|flac|m4a|aac|ogg|opus)$/.test(name))return 'audio';
   throw Error('暂不支持此素材格式');
 }
 function comboList(info,node,name){
   const spec=info?.[node]?.input?.required?.[name]||info?.[node]?.input?.optional?.[name];
   const values=spec?.[0]==='COMBO'?spec[1]?.options:spec?.[0];
   return Array.isArray(values)?values.filter(x=>typeof x==='string'&&x):[];
 }
 function readView(url,kind){
   const empty={width:0,height:0,duration:0,has_audio:kind==='audio'};
   return new Promise(resolve=>{
     const timer=setTimeout(()=>resolve(empty),1500);
     const finish=value=>{clearTimeout(timer);resolve(value);};
     if(kind==='image'){
       const img=new Image();
       img.onload=()=>finish({width:img.naturalWidth||0,height:img.naturalHeight||0,duration:0,has_audio:false});
       img.onerror=()=>finish(empty);
       img.src=url;
       return;
     }
     const el=document.createElement(kind==='video'?'video':'audio');
     el.preload='metadata';
     el.onloadedmetadata=()=>finish({width:el.videoWidth||0,height:el.videoHeight||0,duration:Number.isFinite(el.duration)?el.duration:0,has_audio:kind==='audio'});
     el.onerror=()=>finish(empty);
     el.src=url;
   });
 }
 async function upload(files){
   uploadsInFlight++;
   try{
     render();
     for(let i=0;i<files.length;i++){
       const file=files[i];const kind=kindOf(file);
       message('上传素材 '+(i+1)+'/'+files.length+'…');
       const data=new FormData();data.append('image',file,file.name);data.append('type','input');data.append('subfolder','h3_workbench/'+project.id);data.append('overwrite','false');
       const saved=await request('/upload/image',{method:'POST',body:data});
       if(disposed)return;
       const filePath=[saved.subfolder,saved.name].filter(Boolean).join('/');
       const asset={id:uid(),name:file.name,file:filePath,kind,duration:0,width:0,height:0,has_audio:kind==='audio'};
       project.assets.push(asset);save();render();
       readView(viewURL(filePath),kind).then(meta=>{if(disposed)return;const item=project.assets.find(a=>a.id===asset.id);if(!item)return;Object.assign(item,meta);save();render();}).catch(()=>{});
     }
     message('素材已进入素材库；点击或拖到片段进行分配。');
   }finally{
     uploadsInFlight--;
     if(!disposed)render();
   }
 }
 async function action(name,id,index){
   try{
     if(name==='tabs'||name==='timeline'){view=name;save();render();}
     if(name==='select'){selected=Number(index);save();render();}
     if(name==='add'){const last=project.segments.at(-1);project.segments.push({id:uid(),prompt:'',frames:192,context:last.frames>22?22:last.frames>5?5:0,sound:'generate',custom_order:!!last.custom_order,assignments:clone(last.assignments)});selected=project.segments.length-1;save();render();}
     if(name==='remove-segment'){project.segments.splice(selected,1);project.segments[0].context=0;selected=Math.max(0,selected-1);save();render();}
     if(name==='assign')assign(id);
     if(name==='mention')mention(id);
     if(name==='clear-library'||name==='clear-segment-assets')clearMaterials(name==='clear-library');
     if(name==='unassign'){seg().assignments=seg().assignments.filter(r=>r.asset_id!==id);save();render();}
     if(name==='delete-asset'){
       const affected=project.segments.flatMap((s,i)=>s.assignments.some(r=>r.asset_id===id)?[i+1]:[]);
       if(affected.length&&!confirm('该素材被片段 '+affected.join('、')+' 使用。删除后需修正提示词引用，仍要删除？'))return;
       project.assets=project.assets.filter(a=>a.id!==id);for(const s of project.segments)s.assignments=s.assignments.filter(r=>r.asset_id!==id);
       if(project.audio.master===id)project.audio.master='';save();render();
     }
     if(name==='upload'||name==='import'){
       const picker=document.createElement('input');picker.type='file';picker.multiple=name==='upload';picker.accept=name==='import'?'application/json,.json':'image/*,video/*,audio/*';
       picker.addEventListener('change',async()=>{try{if(name==='upload')await upload([...picker.files]);else{project=viewProject(JSON.parse(await picker.files[0].text()));lastReport=null;optimizedPrompts.clear();optimizedOpen.clear();selected=0;save();message('项目已导入');render();}}catch(e){message(e.message,true);}});picker.click();
     }
     if(name==='export'){
       const blob=new Blob([JSON.stringify(project,null,2)],{type:'application/json'});const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='h3-project.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
     }
     if(name==='generate'){
       validate();
       save();flush();
       if(st().run_scope==='all')st().new_run=uid();st().force_rerun=st().run_scope==='current';save();flush();await queue();message('已加入 ComfyUI 队列');
     }
   }catch(e){message(e.message,true);}
 }
 const dnd=attachDragAndDrop({root,getProject:()=>project,getSegment:seg,locked:()=>connected('r2v_groups'),
   files:selected=>upload(selected).catch(e=>message(e.message,true)),assign,
   select:index=>{selected=index;save();render();},message,
   changed:kind=>{save();message(kind==='library'?'素材库顺序已更新；已有片段顺序保留。':'本段参考顺序已更新；提示词保持原样。');render();}});
 const mentionItems=()=>referenceSlots(project,seg()).map(slot=>{const a=asset(slot.asset_id);return {...slot,label:localLabel(a),url:viewURL(a.file)};});
 promptEditor=attachPrompt({root,items:mentionItems,changed:storePrompt});
 mentions=attachMentions({root,items:mentionItems,prompt:promptEditor});
 // RH supplies the filename list through the native loader. Architecture is
 // advisory; the worker always checks the actual weights before sampling.
 async function readLiftMetadata(attempt=0){
   if(disposed||!globalThis.crypto?.subtle)return;
   const nodes=await request('/object_info/H3DirectorWorkbench').catch(()=>null);
   if(disposed)return;
   const catalog=nodes?.H3DirectorWorkbench?.input?.required?.project_data?.[1]?.h3_lifts;
   if(!catalog)return;
   if(catalog.pending&&attempt<5){
     liftTimer=setTimeout(()=>readLiftMetadata(attempt+1).catch(()=>{}),250*2**attempt);
   }
   if(!catalog.models||!Object.keys(catalog.models).length)return;
   const encoder=new TextEncoder();
   const info=Object.create(null);
   await Promise.all(upscalers.map(async name=>{
     const data=encoder.encode(name.replaceAll('\\','/'));
     const digest=await globalThis.crypto.subtle.digest('SHA-256',data);
     const key=Array.from(new Uint8Array(digest),v=>v.toString(16).padStart(2,'0')).join('');
     const value=catalog.models[key];
     if(value&&['2D','3D','不兼容'].includes(value.architecture))info[name]=value;
   }));
   if(disposed)return;
   upscalerInfo=info;
   render();
 }
 const modelsReady=Promise.all([
   request('/object_info/KSampler').catch(()=>({})),
   request('/object_info/LatentUpscaleModelLoader').catch(()=>({})),
 ]).then(([ksampler,lifter])=>{
   if(disposed)return;
   const samplerList=comboList(ksampler,'KSampler','sampler_name');
   const schedulerList=comboList(ksampler,'KSampler','scheduler');
   const upscalerList=comboList(lifter,'LatentUpscaleModelLoader','model_name');
   if(samplerList.length)samplers=samplerList;
   if(schedulerList.length)schedulers=schedulerList;
   if(upscalerList.length)upscalers=upscalerList;
   render();
   if(upscalers.length)return readLiftMetadata();
 }).catch(()=>{});
 const timelineObserver=typeof window.ResizeObserver==='function'?new window.ResizeObserver(()=>{if(!disposed)drawTimeline();}):null;
 timelineObserver?.observe(root);
 render();save();flush();
 return {modelsReady,setProject(value){dragCleanup?.();clearTimeout(saveTimer);if(value.id!==project.id){lastReport=null;optimizedPrompts.clear();optimizedOpen.clear();}project=viewProject(value);selected=Math.min(value.ui?.selected||0,value.segments.length-1);unit=value.ui?.unit||unit;view=value.ui?.view||view;zoom=timelineZoom(value.ui?.timeline_zoom);render();save();flush();},
         flush,validate,destroy(){flush();disposed=true;clearTimeout(liftTimer);clearTimeout(saveTimer);timelineObserver?.disconnect();dragCleanup?.();dnd.destroy();mentions.destroy();promptEditor.destroy();for(const [type,fn,capture]of listeners)root.removeEventListener(type,fn,capture);root.querySelectorAll('video,audio').forEach(el=>el.pause());},
         refresh:render,getProject:()=>clone(project),message,
         optimization(report){if(storeOptimized(report))render();},
         result(output){const report=output.h3_workbench?.[0];if(report){if(report.project_id&&report.project_id!==project.id)return;lastReport=report;
           const effective=report.effective;
           if(effective?.upscaler&&effective.upscaler_architecture){
             upscalerInfo[effective.upscaler]={architecture:effective.upscaler_architecture,sharpness:effective.upscaler_sharpness!=null};
           }
           project.settings.seed=report.seed;save();message(report.output_scope==='current'?'当前片段 '+report.output_segment+' 音画已输出 · '+report.frames+' 帧，请在下游保存视频':report.complete?'生成完成 · '+report.frames+' 帧，请在下游保存视频':'当前片段完成；后续需补跑。');}
           if(report)storeOptimized(report);
           render();},
        };
}

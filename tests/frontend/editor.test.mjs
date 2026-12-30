// CPU-only DOM tests: no browser, GPU, ComfyUI server or operating-system UI.
import {test} from 'node:test';import assert from 'node:assert/strict';import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {Window} from 'happy-dom';import {createEditor} from '../../web/workbench/editor.js';
const base=JSON.parse(readFileSync(new URL('../fixtures/workbench-editor.api.json',import.meta.url),'utf8'));
function project(){const p=JSON.parse(base['12'].inputs.project_data);p.id='cpu-ui';p.assets=[{id:'a',kind:'image',name:'原图甲.png',file:'a.png'},{id:'b',kind:'image',name:'原图乙.png',file:'b.png'},{id:'voice',kind:'audio',name:'原声.mp3',file:'voice.mp3',duration:52,has_audio:true}];p.segments[0].prompt='<Picture 1> 是人，<Picture 2> 是商品。';p.segments[0].assignments=[{asset_id:'a'},{asset_id:'b'}];return p;}
async function harness(initial=project(),connected=()=>false,beforeEditor=()=>{},catalog={},loaderNames=Object.keys(catalog)){
 const win=new Window({url:'http://cpu.invalid',settings:{disableJavaScriptFileLoading:true}});
 globalThis.window=win;globalThis.document=win.document;globalThis.FormData=win.FormData;
 globalThis.requestAnimationFrame=win.requestAnimationFrame.bind(win);globalThis.cancelAnimationFrame=win.cancelAnimationFrame.bind(win);
 beforeEditor(win);
 const style=win.document.createElement('style');style.textContent=readFileSync(new URL('../../web/workbench/style.css',import.meta.url),'utf8');win.document.head.append(style);
 const root=win.document.createElement('div');root.className='h3wb';win.document.body.append(root);
 const calls=[],uploadGates=[];let saved=null,queued=0;
 const editor=createEditor({root,initial,persist:p=>saved=structuredClone(p),queue:async()=>queued++,resize:()=>{},connected,
  viewURL:file=>'/media/'+file,request:async(path,opts)=>{
   calls.push({path,opts});
   if(path==='/object_info/LatentUpscaleModelLoader'){
     return {LatentUpscaleModelLoader:{input:{required:{model_name:['COMBO',{options:loaderNames}]}}}};
   }
   if(path==='/object_info/H3DirectorWorkbench'){
     const models=Object.fromEntries(Object.entries(catalog).map(([k,v])=>[createHash('sha256').update(k.replaceAll('\\','/')).digest('hex'),v]));
     return {H3DirectorWorkbench:{input:{required:{project_data:['STRING',{h3_lifts:{models,pending:false}}]}}}};
   }
   if(path==='/upload/image'){if(uploadGates.length)await uploadGates.shift();const f=opts.body.get('image');return {name:f.name,subfolder:'h3_workbench/test',type:'input'};}
   if(path==='/preflight')return {frames:192,affected:[]};return {};
  }});
 await editor.modelsReady;
 const event=(el,type,extra={})=>{const e=new win.Event(type,{bubbles:true,cancelable:true});for(const [k,v]of Object.entries(extra))Object.defineProperty(e,k,{value:v});el.dispatchEvent(e);return e;};
 const change=(selector,value)=>{const el=root.querySelector(selector);assert.ok(el,selector);el.value=value;event(el,'change');};
 const close=async()=>{editor.destroy();await win.happyDOM.close();};
 return {win,root,editor,calls,uploadGates,event,change,close,get saved(){return saved;},get queued(){return queued;}};
}
function transfer(files=[]){const values=new Map();return {files,effectAllowed:'',dropEffect:'',get types(){return [...values.keys(),...(files.length?['Files']:[])];},setData:(k,v)=>values.set(k,v),getData:k=>values.get(k)||'',clearData:()=>values.clear()};}
function drop(h,origin,target,x=1){const dt=transfer();h.event(origin,'dragstart',{dataTransfer:dt});target.getBoundingClientRect=()=>({left:0,width:100,top:0,bottom:72});h.event(target,'dragover',{dataTransfer:dt,clientX:x,clientY:20});h.event(target,'drop',{dataTransfer:dt,clientX:x,clientY:20});return dt;}
test('timeline zoom is view-only and survives scrolling, switching views and restore',async()=>{
 const p=project();p.segments.push({...structuredClone(p.segments[0]),id:'next',context:22});
 const h=await harness(p);try{
  const before=h.editor.getProject();assert.equal(h.root.querySelector('[data-timeline-zoom]'),null);
  h.root.querySelector('[data-action="timeline"]').click();
  const slider=h.root.querySelector('[data-timeline-zoom]'),viewport=h.root.querySelector('[data-timeline-viewport]');
  assert.equal(slider.value,'0');assert.equal(h.root.querySelector('[data-timeline-ruler] .first').textContent,'0');
  const frames=p.segments.reduce((n,s)=>n+s.frames-s.context,0);
  assert.equal(h.root.querySelector('[data-timeline-ruler] .last').textContent,String(Number((frames/24).toFixed(3))));
  slider.value='2';h.event(slider,'input');viewport.scrollLeft=360;
  assert.equal(h.root.querySelector('[data-timeline-content]').style.width,'400%');
  h.root.querySelector('[data-segment="1"]').click();assert.equal(viewport.scrollLeft,360);
  assert.deepEqual(h.editor.getProject().segments,before.segments);
  assert.deepEqual(h.editor.getProject().settings,{...before.settings,selected_segment:'next'});
  h.change('[data-unit]','frames');assert.equal(h.root.querySelector('[data-timeline-ruler] .last').textContent,String(frames));
  h.root.querySelector('[data-action="tabs"]').click();assert.equal(h.root.querySelector('[data-timeline-zoom]'),null);
  h.root.querySelector('[data-action="timeline"]').click();assert.equal(h.root.querySelector('[data-timeline-zoom]').value,'2');
  const saved=h.editor.getProject();h.editor.setProject(saved);assert.equal(h.root.querySelector('[data-timeline-zoom]').value,'2');
  assert.equal(saved.ui.timeline_zoom,4);
 }finally{await h.close();}
});

test('zoomed timeline resizing uses the full track width and cancellation preserves duration',async()=>{
 const h=await harness();try{
  h.root.querySelector('[data-action="timeline"]').click();h.change('[data-timeline-zoom]','2');
  const track=h.root.querySelector('[data-segments]');track.getBoundingClientRect=()=>({width:1600});
  const before=h.editor.getProject().segments[0].frames,handle=h.root.querySelector('[data-resize="0"]');
  h.event(handle,'pointerdown',{pointerId:1,clientX:0});h.event(h.win,'pointermove',{pointerId:1,clientX:400});h.event(h.win,'pointerup',{pointerId:1});
  const expected=5+17*Math.ceil((before*1.25-5)/17);assert.equal(h.editor.getProject().segments[0].frames,expected);
  assert.equal(h.root.querySelector('[data-timeline-ruler] .last').textContent,String(Number((expected/24).toFixed(3))));
  h.event(h.root.querySelector('[data-resize="0"]'),'pointerdown',{pointerId:2,clientX:0});h.event(h.win,'pointermove',{pointerId:2,clientX:400});h.event(h.win,'pointercancel',{pointerId:2});
  assert.equal(h.editor.getProject().segments[0].frames,expected);assert.equal(h.root.querySelector('[data-timeline-zoom]').value,'2');
 }finally{await h.close();}
});

test('timeline slider has three smaller and three larger steps around fit',async()=>{
 const h=await harness();try{
  h.root.querySelector('[data-action="timeline"]').click();
  const slider=h.root.querySelector('[data-timeline-zoom]');
  assert.equal(slider.min,'-3');assert.equal(slider.max,'3');assert.equal(slider.step,'1');
  assert.equal(slider.value,'0');assert.equal(slider.getAttribute('aria-valuetext'),'适应');
  const before=h.editor.getProject();
  const viewport=h.root.querySelector('[data-timeline-viewport]');
  for(const [step,scale] of [[-3,.125],[-2,.25],[-1,.5],[0,1],[1,2],[2,4],[3,8]]){
   h.change('[data-timeline-zoom]',String(step));
   const content=h.root.querySelector('[data-timeline-content]');
   assert.equal(content.style.width,scale*100+'%');
   assert.notEqual(h.win.getComputedStyle(content).minWidth,'100%');
   assert.equal(h.editor.getProject().ui.timeline_zoom,scale);
   assert.equal(slider.getAttribute('aria-valuetext'),scale===1?'适应':scale+'×');
  }
  viewport.scrollLeft=1000;h.change('[data-timeline-zoom]','-1');assert.equal(viewport.scrollLeft,0);
  const saved=h.editor.getProject();h.editor.setProject(saved);
  assert.equal(h.root.querySelector('[data-timeline-zoom]').value,'-1');
  assert.deepEqual(saved.segments,before.segments);assert.deepEqual(saved.settings,before.settings);
 }finally{await h.close();}
});

test('saved timeline scale maps to slider steps and invalid values restore fit',async()=>{
 const p=project();p.ui={view:'timeline',timeline_zoom:4};
 const h=await harness(p);try{
  assert.equal(h.root.querySelector('[data-timeline-zoom]').value,'2');
  assert.equal(h.root.querySelector('[data-timeline-content]').style.width,'400%');
  for(const value of [undefined,null,0,-1,'invalid']){
   h.editor.setProject({...p,ui:{view:'timeline',timeline_zoom:value}});
   assert.equal(h.root.querySelector('[data-timeline-zoom]').value,'0');
   assert.equal(h.root.querySelector('[data-timeline-scale]').textContent,'适应');
  }
 }finally{await h.close();}
});

test('scoped external upload does not intercept node-body drops or duplicate uploads',async()=>{
 const h=await harness();try{
  const dt=transfer([new h.win.File(['pixels'],'test.png')]);
  const outside=h.event(h.root.querySelector('[data-prompt]'),'drop',{dataTransfer:dt});assert.equal(outside.defaultPrevented,false);
  assert.equal(h.calls.filter(x=>x.path==='/upload/image').length,0);
  const inside=h.event(h.root.querySelector('[data-upload-zone]'),'drop',{dataTransfer:dt});assert.equal(inside.defaultPrevented,true);
  await new Promise(r=>setTimeout(r,0));assert.equal(h.calls.filter(x=>x.path==='/upload/image').length,1);
  assert.equal(h.editor.getProject().assets.length,4);
 }finally{await h.close();}
});
test('library drag moves same-kind cards without copying or changing existing segment refs',async()=>{
 const h=await harness();try{
  const dt=drop(h,h.root.querySelector('[data-origin="library"][data-asset="b"]'),h.root.querySelector('[data-origin="library"][data-asset="a"]'));
  assert.equal(dt.dropEffect,'move');assert.deepEqual(h.editor.getProject().assets.map(a=>a.id),['b','a','voice']);
  assert.equal(h.editor.getProject().assets.length,3);assert.deepEqual(h.editor.getProject().segments[0].assignments.map(r=>r.asset_id),['a','b']);
  assert.deepEqual([...h.root.querySelectorAll('[data-origin="library"]')].map(x=>x.dataset.asset),['b','a','voice']);
  assert.equal(h.calls.filter(x=>x.path==='/upload/image').length,0);
 }finally{await h.close();}
});
test('entire composer is a reference target; local reorder updates Pic numbers without editing prompt',async()=>{
 const h=await harness();try{
  const original=h.editor.getProject().segments[0].prompt;
  drop(h,h.root.querySelector('[data-origin="library"][data-asset="voice"]'),h.root.querySelector('[data-prompt]'));
  assert.equal(h.editor.getProject().segments[0].assignments.length,3);
  drop(h,h.root.querySelector('[data-origin="segment"][data-asset="b"]'),h.root.querySelector('[data-origin="segment"][data-asset="a"]'));
  const s=h.editor.getProject().segments[0];assert.deepEqual(s.assignments.map(r=>r.asset_id),['b','a','voice']);assert.equal(s.prompt,original);
  assert.deepEqual([...h.root.querySelectorAll('[data-origin="segment"]')].map(x=>x.dataset.asset),['b','a','voice']);
  assert.match(h.root.querySelector('[data-origin="segment"][data-asset="b"]').textContent,/图片1.*<Picture 1>/s);
  assert.deepEqual(h.editor.getProject().assets.map(a=>a.id),['a','b','voice']);
 }finally{await h.close();}
});
test('pointer drag starts on a thumbnail button and visibly reorders at scaled client coordinates',async()=>{
 const h=await harness();try{
  const source=h.root.querySelector('[data-origin="library"][data-asset="b"] img'),target=h.root.querySelector('[data-origin="library"][data-asset="a"]');
  h.win.document.elementFromPoint=()=>target;target.getBoundingClientRect=()=>({left:200,width:36,top:50,bottom:86});
  h.event(source,'pointerdown',{button:0,pointerId:1,clientX:270,clientY:60});
  h.event(h.win,'pointermove',{pointerId:1,clientX:204,clientY:60});
  assert.ok(target.classList.contains('drop-before'));assert.ok(h.win.document.querySelector('.h3wb-drag-preview'));
  h.event(h.win,'pointerup',{pointerId:1,clientX:204,clientY:60});
  assert.deepEqual([...h.root.querySelectorAll('[data-origin="library"]')].map(x=>x.dataset.asset),['b','a','voice']);
  assert.equal(h.win.document.querySelector('.h3wb-drag-preview'),null);
  assert.equal(h.editor.getProject().segments[0].prompt,project().segments[0].prompt);
  assert.equal(h.calls.filter(x=>x.path==='/upload/image').length,0);
 }finally{await h.close();}
});
test('pointer cancellation leaves local reference order and prompt intact',async()=>{
 const h=await harness();try{
  const source=h.root.querySelector('[data-origin="segment"][data-asset="b"] img'),target=h.root.querySelector('[data-origin="segment"][data-asset="a"]');
  h.win.document.elementFromPoint=()=>target;target.getBoundingClientRect=()=>({left:0,width:100,top:0,bottom:72});
  h.event(source,'pointerdown',{button:0,pointerId:2,clientX:200,clientY:20});h.event(h.win,'pointermove',{pointerId:2,clientX:1,clientY:20});
  h.event(h.win,'pointercancel',{pointerId:2});
  assert.deepEqual(h.editor.getProject().segments[0].assignments.map(r=>r.asset_id),['a','b']);assert.equal(h.editor.getProject().segments[0].prompt,project().segments[0].prompt);
  assert.equal(h.win.document.querySelector('.h3wb-drag-preview'),null);
 }finally{await h.close();}
});
test('external-controlled material assignments and sorting remain read-only',async()=>{
 const h=await harness(project(),name=>name==='r2v_groups');try{
  assert.equal(h.root.querySelector('[data-origin="library"]').getAttribute('draggable'),'false');
  const dt=transfer();assert.equal(h.event(h.root.querySelector('[data-origin="library"]'),'dragstart',{dataTransfer:dt}).defaultPrevented,true);
  assert.equal(h.editor.getProject().segments[0].assignments.length,2);
 }finally{await h.close();}
});
test('library gives images half the width and four columns, with one-and-a-half rows and internal scrolling',async()=>{
 const p=project();for(let i=0;i<30;i++)p.assets.push({id:'extra'+i,kind:'image',name:'very-long-original-'+i+'.png',file:'extra.png'});
 const h=await harness(p);try{
  assert.equal(h.root.querySelector('.library-panel > .row > span').textContent,'素材库');
  const css=h.win.getComputedStyle(h.root.querySelector('.bin-items'));
  assert.equal(css.gridAutoRows,'104px');assert.equal(css.gap,'8px 5px');assert.equal(parseInt(css.height),1.5*parseInt(css.gridAutoRows)+parseInt(css.gap));assert.equal(css.gridTemplateColumns,'repeat(4,72px)');assert.equal(css.overflowY,'scroll');
  assert.equal(h.win.getComputedStyle(h.root.querySelector('.library')).gridTemplateColumns,'2fr 1fr 1fr');
  for(const kind of ['video','audio']){const style=h.win.getComputedStyle(h.root.querySelector(`[data-kind="${kind}"] .bin-items`));assert.equal(style.gridTemplateColumns,'repeat(2,72px)');assert.equal(style.height,'164px');}
  for(const media of h.root.querySelectorAll('.asset img,.asset video,.audio-mark')){const style=h.win.getComputedStyle(media);assert.equal(style.width,'72px');assert.equal(style.height,'72px');}
  assert.equal(h.root.querySelectorAll('[data-origin="library"]').length,33);
  assert.equal(h.root.textContent.includes('very-long-original'),false);assert.equal(h.root.textContent.includes('原图甲'),false);
 }finally{await h.close();}
});
test('input and repeated refresh preserve prompt focus and media DOM',async()=>{
 const h=await harness();try{
  const image=h.root.querySelector('.asset img'),box=h.root.querySelector('[data-prompt]');box.focus();box.value+='最后一个字';h.event(box,'input');
  h.editor.refresh();h.editor.refresh();assert.equal(h.root.querySelector('.asset img'),image);assert.equal(h.root.querySelector('[data-prompt]'),box);
  assert.ok(h.win.document.activeElement===h.root.querySelector('[data-rich-prompt]'));h.editor.flush();assert.ok(h.saved.segments[0].prompt.endsWith('最后一个字'));
 }finally{await h.close();}
});
test('ratio and MP sit next to duration, update actual settings, and retain advanced manual control',async()=>{
 const h=await harness();try{
  assert.equal(h.root.querySelector('.quick-size'),null);
  assert.equal(h.root.querySelectorAll('[data-ratio]').length,1);assert.equal(h.root.querySelectorAll('[data-mp]').length,1);
  const footer=h.root.querySelector('[data-duration]').closest('.composer-footer');assert.ok(footer.contains(h.root.querySelector('[data-ratio]')));assert.ok(footer.contains(h.root.querySelector('[data-mp]')));
  assert.equal(h.root.querySelector('[data-ratio]').textContent.includes('Auto'),false);assert.equal(h.root.querySelector('datalist'),null);
  h.change('[data-ratio]','16:9');h.change('[data-mp]','0.6');
  let p=h.editor.getProject();assert.deepEqual([p.settings.width,p.settings.height],[1056,608]);assert.equal(h.root.querySelector('[data-mp]').value,'0.6');
  h.change('[data-ratio]','9:16');p=h.editor.getProject();assert.deepEqual([p.settings.width,p.settings.height],[608,1056]);
  h.change('[data-field="settings.width"]','1024');h.change('[data-field="settings.height"]','768');
  assert.match(h.root.querySelector('[data-output-size]').textContent,/1024 × 768 · 自定义/);
  assert.equal(h.root.querySelector('[data-ratio]').value,'custom');
  h.change('[data-ratio]','1:1');assert.equal(h.root.querySelector('[data-ratio]').value,'1:1');h.change('[data-mp]','1.2');p=h.editor.getProject();assert.equal(p.settings.width,p.settings.height);assert.equal(p.ui.mp,1.2);
  assert.equal(h.root.querySelector('[data-field="settings.high_steps"]'),null);
 }finally{await h.close();}
});
test('MP typing has no browser suggestion popup and preserves the draft until committed',async()=>{
 const h=await harness();try{
  const box=h.root.querySelector('[data-mp]'),before=h.editor.getProject().settings;
  assert.equal(box.hasAttribute('list'),false);assert.equal(box.autocomplete,'off');assert.equal(h.root.querySelector('datalist'),null);
  box.focus();box.value='0.';h.event(box,'input');
  const draft=box.value;h.editor.refresh();assert.equal(box.value,draft);
  assert.deepEqual(h.editor.getProject().settings,before);assert.equal(h.win.document.activeElement,box);
  assert.equal(h.win.document.querySelector('.h3wb-mention-menu'),null);
  h.change('[data-mp]','0.6');assert.equal(h.editor.getProject().ui.mp,.6);
 }finally{await h.close();}
});
test('ordinary parameter changes keep panel scroll, focus and the native widget viewport',async()=>{
 const h=await harness();try{
  h.root.scrollTop=350;h.root.scrollLeft=0;const box=h.root.querySelector('[data-mp]');box.focus();h.change('[data-mp]','0.8');
  assert.equal(h.root.scrollTop,350);assert.equal(h.root.querySelector('[data-mp]'),box);assert.equal(h.win.document.activeElement,box);
  h.change('[data-field="audio.mode"]','original');assert.equal(h.root.scrollTop,350);
  const style=h.win.getComputedStyle(h.root);assert.equal(style.height,'100%');assert.equal(style.overflow,'auto');assert.equal(style.overflowAnchor,'none');
 }finally{await h.close();}
});
test('shared lock controls are in main composer, validate source, and survive segment creation and restore',async()=>{
 const h=await harness();try{
  h.change('[data-field="audio.mode"]','original');
  const source=h.root.querySelector('[data-field="audio.master"]');assert.ok(source.closest('.composer'));assert.equal(source.closest('[data-advanced]'),null);
  assert.match(h.root.querySelector('[data-shared-audio]').textContent,/全片共用/);assert.throws(()=>h.editor.validate(),/锁定来源/);
  h.root.querySelector('[data-action="generate"]').click();await Promise.resolve();assert.equal(h.queued,0);assert.equal(h.calls.filter(x=>x.path==='/preflight').length,0);
  h.change('[data-field="audio.master"]','voice');h.change('[data-field="audio.source_in"]','0.25');assert.equal(h.editor.validate(),true);
  h.root.querySelector('[data-action="add"]').click();const p=h.editor.getProject();assert.equal(p.segments.length,2);assert.deepEqual(p.audio,{mode:'original',master:'voice',source_in:.25});
  h.editor.setProject(JSON.parse(JSON.stringify(p)));assert.equal(h.root.querySelector('[data-field="audio.master"]').value,'voice');
  h.root.querySelector('[data-action="generate"]').click();await new Promise(r=>setTimeout(r,0));assert.equal(h.queued,1);
 }finally{await h.close();}
});
test('ordinary assigned audio remains a per-segment reference and does not enable locking',async()=>{
 const h=await harness();try{
  h.root.querySelector('[data-origin="library"][data-asset="voice"] [data-action="assign"]').click();const p=h.editor.getProject();
  assert.equal(p.audio.mode,'generate');assert.equal(p.audio.master,'');assert.ok(p.segments[0].assignments.some(r=>r.asset_id==='voice'));
  assert.equal(h.root.querySelector('[data-field="audio.master"]'),null);assert.equal(h.editor.validate(),true);
  assert.match(h.root.querySelector('[data-origin="segment"][data-asset="voice"]').textContent,/<Audio 1>/);
 }finally{await h.close();}
});
test('sound has one main entry; a legacy per-segment mute is explicit and can be cleared',async()=>{
 const p=project();p.segments[0].sound='mute';const h=await harness(p);try{
  assert.equal(h.root.textContent.includes('本段声音补充'),false);
  assert.equal(h.root.querySelector('[data-field="segment.sound"]'),null);
  assert.equal(h.root.querySelector('[data-field="audio.mode"]').value,'segment-muted');
  h.change('[data-field="audio.mode"]','generate');assert.equal(h.editor.getProject().segments[0].sound,'generate');assert.equal(h.editor.getProject().audio.mode,'generate');
  assert.equal(h.root.querySelector('[data-field="audio.mode"]').options.length,3);
 }finally{await h.close();}
});
test('@ picker replaces the query with the actual Picture tag and respects reordering',async()=>{
 const h=await harness();try{
  drop(h,h.root.querySelector('[data-origin="segment"][data-asset="b"]'),h.root.querySelector('[data-origin="segment"][data-asset="a"]'));
  const box=h.root.querySelector('[data-prompt]');box.value='请让 @图片2 走近';box.focus();box.setSelectionRange(7,7);h.event(box,'input');
  const menu=h.win.document.querySelector('.h3wb-mention-menu');assert.ok(menu);assert.match(menu.textContent,/图片2/);assert.equal(menu.querySelector('button').title,'<Picture 2>');
  menu.querySelector('button').click();assert.equal(box.value,'请让 <Picture 2>  走近');assert.equal(h.editor.getProject().segments[0].prompt,box.value);
  assert.equal(h.win.document.querySelector('.h3wb-mention-menu'),null);
  const p=h.editor.getProject();assert.equal(p.segments[0].assignments[1].asset_id,'a');
 }finally{await h.close();}
});
test('@ picker supports keyboard, composition, escaping and no-reference state',async()=>{
 const h=await harness();try{
  const box=h.root.querySelector('[data-prompt]');box.value='@';box.focus();box.setSelectionRange(1,1);h.event(box,'input');
  h.event(box,'keydown',{key:'ArrowDown'});h.event(box,'keydown',{key:'Enter'});assert.equal(box.value,'<Picture 2> ');
  box.value='@';box.setSelectionRange(1,1);h.event(box,'compositionstart');h.event(box,'input',{isComposing:true});assert.equal(h.win.document.querySelector('.h3wb-mention-menu'),null);
  h.event(box,'compositionend');assert.ok(h.win.document.querySelector('.h3wb-mention-menu'));h.event(box,'keydown',{key:'Escape'});assert.equal(box.value,'@');
  const p=h.editor.getProject();p.segments[0].assignments=[];h.editor.setProject(p);const empty=h.root.querySelector('[data-prompt]');empty.value='@';empty.setSelectionRange(1,1);h.event(empty,'input');
  assert.match(h.win.document.querySelector('.h3wb-mention-menu').textContent,/先将素材加入本段/);
 }finally{await h.close();}
});
test('mouse press selects a reference before canvas focus handling, removes @ and renders an atomic chip',async()=>{
 const p=project();p.segments[0].prompt='前文 @ 后文';
 const h=await harness(p,()=>false,win=>win.addEventListener('pointerdown',e=>e.stopPropagation(),true));try{
  const source=h.root.querySelector('[data-prompt]'),rich=h.root.querySelector('[data-rich-prompt]');source.focus();source.setSelectionRange(4,4);h.event(rich,'input');
  const menu=h.win.document.querySelector('.h3wb-mention-menu');assert.ok(menu);const row=menu.querySelectorAll('button')[1];
  h.event(row.querySelector('img'),'pointerdown',{button:0});
  assert.equal(source.value,'前文 <Picture 2>  后文');assert.equal(h.editor.getProject().segments[0].prompt,source.value);
  assert.equal(rich.querySelector('[data-prompt-token]').dataset.tag,'<Picture 2>');assert.match(rich.textContent,/图片2/);assert.ok(!rich.textContent.includes('<Picture'));
  assert.ok(h.win.document.activeElement===rich);assert.equal(h.win.document.querySelector('.h3wb-mention-menu'),null);
 }finally{await h.close();}
});
test('two consecutive @ picks append two independent references and keep official clipboard text',async()=>{
 const p=project();p.segments[0].prompt='';const h=await harness(p);try{
  const source=h.root.querySelector('[data-prompt]'),rich=h.root.querySelector('[data-rich-prompt]');source.focus();
  for(const ordinal of [1,2]){
   const at=source.value.length;rich.append(h.win.document.createTextNode('@'));source.setSelectionRange(at+1,at+1); // select clamps to committed value; set the live range below.
   const range=h.win.document.createRange();range.selectNodeContents(rich);range.collapse(false);h.win.getSelection().removeAllRanges();h.win.getSelection().addRange(range);h.event(rich,'input');
   const menu=h.win.document.querySelector('.h3wb-mention-menu');assert.ok(menu);h.event(menu.querySelectorAll('button')[ordinal-1],'mousedown',{button:0});
  }
  assert.equal(source.value,'<Picture 1> <Picture 2> ');assert.equal(rich.querySelectorAll('[data-prompt-token]').length,2);
  source.setSelectionRange(0,source.value.length);const copied=new Map();h.event(rich,'copy',{clipboardData:{setData:(k,v)=>copied.set(k,v)}});
  assert.equal(copied.get('text/plain'),'<Picture 1> <Picture 2> ');
 }finally{await h.close();}
});
test('token backspace is atomic and undo restores the original H3 reference',async()=>{
 const p=project();p.segments[0].prompt='前<Picture 1>后';const h=await harness(p);try{
  const source=h.root.querySelector('[data-prompt]'),rich=h.root.querySelector('[data-rich-prompt]');source.focus();source.setSelectionRange('前<Picture 1>'.length,'前<Picture 1>'.length);
  h.event(rich,'keydown',{key:'Backspace'});assert.equal(source.value,'前后');
  h.event(rich,'keydown',{key:'z',ctrlKey:true});assert.equal(source.value,'前<Picture 1>后');assert.equal(rich.querySelectorAll('[data-prompt-token]').length,1);
  h.event(rich,'keydown',{key:'y',ctrlKey:true});assert.equal(source.value,'前后');
 }finally{await h.close();}
});
test('plain-text paste preserves multiline H3 syntax and safely displays literal markup',async()=>{
 const p=project();p.segments[0].prompt='';const h=await harness(p);try{
  const source=h.root.querySelector('[data-prompt]'),rich=h.root.querySelector('[data-rich-prompt]');source.focus();source.setSelectionRange(0,0);
  const text='第一行 <Picture 2>\n<d>台词</d>\n<script>alert(1)</script>';
  h.event(rich,'paste',{clipboardData:{getData:()=>text}});assert.equal(source.value,text);assert.equal(h.editor.getProject().segments[0].prompt,text);assert.equal(rich.querySelector('script'),null);assert.equal(rich.querySelectorAll('[data-prompt-token]').length,1);
  h.editor.refresh();assert.equal(source.value,text);assert.ok(h.win.document.activeElement===rich);
 }finally{await h.close();}
});
test('menu highlighting scrolls only the menu and never scrollIntoView or ancestor panels',async()=>{
 const h=await harness();try{
  const source=h.root.querySelector('[data-prompt]'),rich=h.root.querySelector('[data-rich-prompt]');source.value='@';source.focus();source.setSelectionRange(1,1);h.event(rich,'input');
  const menu=h.win.document.querySelector('.h3wb-mention-menu');menu.getBoundingClientRect=()=>({top:20,bottom:70});
  for(const row of menu.querySelectorAll('button')){row.scrollIntoView=()=>{throw Error('must not scroll ancestors');};row.getBoundingClientRect=()=>({top:60,bottom:100});}
  h.root.scrollTop=160;h.event(rich,'keydown',{key:'ArrowDown'});assert.ok(menu.scrollTop>0);assert.equal(h.root.scrollTop,160);
  h.event(menu,'scroll');assert.ok(h.win.document.querySelector('.h3wb-mention-menu'));h.event(h.root,'scroll');assert.equal(h.win.document.querySelector('.h3wb-mention-menu'),null);
 }finally{await h.close();}
});
test('rich prompt IME composition opens @ only after commit and undo treats Chinese input as one operation',async()=>{
 const p=project();p.segments[0].prompt='';const h=await harness(p);try{
  const source=h.root.querySelector('[data-prompt]'),rich=h.root.querySelector('[data-rich-prompt]');source.focus();
  const end=()=>{const r=h.win.document.createRange();r.selectNodeContents(rich);r.collapse(false);h.win.getSelection().removeAllRanges();h.win.getSelection().addRange(r);};
  h.event(rich,'compositionstart');rich.textContent='@';end();h.event(rich,'input',{isComposing:true});assert.equal(h.win.document.querySelector('.h3wb-mention-menu'),null);
  h.event(rich,'compositionend');const menu=h.win.document.querySelector('.h3wb-mention-menu');assert.ok(menu);h.event(menu.querySelectorAll('button')[1],'pointerdown',{button:0});
  h.event(rich,'compositionstart');rich.append(h.win.document.createTextNode('你'));end();h.event(rich,'input',{isComposing:true});
  rich.lastChild.textContent='你好';end();h.event(rich,'compositionend');assert.equal(source.value,'<Picture 2> 你好');assert.equal(rich.querySelectorAll('[data-prompt-token]').length,1);
  h.event(rich,'keydown',{key:'z',ctrlKey:true});assert.equal(source.value,'<Picture 2> ');
 }finally{await h.close();}
});
test('prompt clipboard handling does not intercept copy from a different input',async()=>{
 const h=await harness();try{
  const source=h.root.querySelector('[data-prompt]');source.focus();source.setSelectionRange(0,source.value.length);
  const mp=h.root.querySelector('[data-mp]');mp.focus();let copied=false;const event=h.event(mp,'copy',{clipboardData:{setData:()=>copied=true}});
  assert.equal(copied,false);assert.equal(event.defaultPrevented,false);
 }finally{await h.close();}
});
test('pasting @ opens the picker; inserting a line break closes a nonmatching query without losing text',async()=>{
 const p=project();p.segments[0].prompt='';const h=await harness(p);try{
  const source=h.root.querySelector('[data-prompt]'),rich=h.root.querySelector('[data-rich-prompt]');source.focus();
  h.event(rich,'paste',{clipboardData:{getData:()=>'@'}});assert.ok(h.win.document.querySelector('.h3wb-mention-menu'));
  h.event(rich,'keydown',{key:'Escape'});h.event(rich,'beforeinput',{inputType:'insertParagraph'});
  assert.equal(source.value,'@\n');assert.equal(h.win.document.querySelector('.h3wb-mention-menu'),null);
 }finally{await h.close();}
});
test('undo history stays inside its segment and external material order never rewrites prompt text',async()=>{
 const p=project();p.segments.push({...structuredClone(p.segments[0]),id:'next',context:22,prompt:'第二段 <Picture 2>'});
 const h=await harness(p);try{
  const source=h.root.querySelector('[data-prompt]'),rich=h.root.querySelector('[data-rich-prompt]');source.focus();source.setSelectionRange(source.value.length,source.value.length);
  h.event(rich,'paste',{clipboardData:{getData:()=>'新增'}});h.root.querySelector('[data-segment="1"]').click();
  source.focus();h.event(rich,'keydown',{key:'z',ctrlKey:true});assert.equal(source.value,'第二段 <Picture 2>');
  assert.equal(h.editor.getProject().segments[1].prompt,'第二段 <Picture 2>');
 }finally{await h.close();}
});
test('main match/max control stays unique and advanced materials retain image, video and audio settings',async()=>{
 const p=project();p.assets.push({id:'video',kind:'video',file:'ref.mp4',duration:3});p.segments[0].assignments.push({asset_id:'voice',source_in:1,source_out:2},{asset_id:'video',source_in:0,source_out:2});
 const h=await harness(p);try{
  const controls=h.root.querySelectorAll('[data-field="settings.ref_image_size"]');assert.equal(controls.length,1);assert.ok(controls[0].closest('.composer'));assert.equal(controls[0].closest('[data-advanced]'),null);
  h.change('[data-field="settings.ref_image_size"]','match');assert.equal(h.editor.getProject().settings.ref_image_size,'match');
  assert.equal(h.root.querySelector('[data-mention]'),null);
  const details=h.root.querySelector('[data-assignment-details]');assert.ok(details.closest('[data-advanced]'));assert.match(details.textContent,/图片1/);assert.match(details.textContent,/音频1/);assert.match(details.textContent,/视频1/);
  assert.ok(h.root.querySelector('[data-field="ref.0.fit"]'));assert.ok(h.root.querySelector('[data-field="ref.2.source_in"]'));assert.ok(h.root.querySelector('[data-field="ref.3.mode"]'));assert.ok(h.root.querySelector('[data-field="ref.3.reference_width"]'));
 }finally{await h.close();}
});
test('advanced subheadings and their controls are indented beneath the top-level heading',async()=>{
 const h=await harness();try{
  const advanced=h.root.querySelector('[data-advanced]'),sections=advanced.querySelectorAll(':scope > details');assert.equal(sections.length,5);
  for(const section of sections){assert.equal(h.win.getComputedStyle(section).marginLeft,'16px');assert.ok(section.querySelector('.settings-grid'));}
  assert.notEqual(h.win.getComputedStyle(advanced).marginLeft,'16px');
 }finally{await h.close();}
});
test('both material areas use the same top-right delete X with a red hover rule and correct deletion scope',async()=>{
 const h=await harness();const original=globalThis.confirm;globalThis.confirm=()=>true;try{
  for(const button of h.root.querySelectorAll('[data-action="delete-asset"],[data-action="unassign"]')){assert.ok(button.classList.contains('asset-remove'));assert.equal(button.textContent,'×');assert.equal(h.win.getComputedStyle(button).position,'absolute');assert.equal(h.win.getComputedStyle(button).right,'3px');}
  const css=h.win.document.querySelector('style').textContent;assert.match(css,/asset-remove:hover[^}]*color:#ff6975/);
  h.root.querySelector('[data-origin="segment"][data-asset="a"] .asset-remove').click();assert.equal(h.editor.getProject().assets.length,3);assert.equal(h.editor.getProject().segments[0].assignments.length,1);
  h.root.querySelector('[data-origin="library"][data-asset="b"] .asset-remove').click();assert.equal(h.editor.getProject().assets.length,2);assert.equal(h.editor.getProject().segments[0].assignments.length,0);
 }finally{globalThis.confirm=original;await h.close();}
});
function mixedMaterials(){
 const p=project();
 p.assets.push({id:'clip',kind:'video',file:'clip.mp4',duration:12,has_audio:true});
 p.segments.push({...structuredClone(p.segments[0]),id:'next',context:22,prompt:'<Picture 1>、<Video 1> 与 <Audio 1>',
  assignments:[{asset_id:'b'},{asset_id:'clip',source_in:1},{asset_id:'voice'}]});
 p.audio={mode:'original',master:'voice',source_in:.5};
 p.ui={selected:1,view:'timeline',unit:'frames',timeline_zoom:2};
 return p;
}
test('clear library confirms once, preserves drafts and timing, and invalidates the shared audio source',async()=>{
 const h=await harness(mixedMaterials()),original=globalThis.confirm,dialogs=[];
 globalThis.confirm=text=>{dialogs.push(text);return dialogs.length===2;};
 try{
  const button=h.root.querySelector('[data-action="clear-library"]'),before=h.editor.getProject(),requests=h.calls.length;
  assert.equal(button.textContent,'清空素材库');assert.equal(button.nextElementSibling.dataset.action,'upload');
  button.click();assert.deepEqual(h.editor.getProject(),before);
  assert.match(dialogs[0],/4 个素材/);assert.match(dialogs[0],/2 个片段/);assert.match(dialogs[0],/锁定原音/);
  button.click();assert.equal(dialogs.length,2);
  const expected=structuredClone(before);expected.assets=[];expected.audio.master='';
  for(const s of expected.segments)s.assignments=[];
  assert.deepEqual(h.editor.getProject(),expected);assert.deepEqual(h.saved,expected);
  assert.equal(h.root.querySelectorAll('[data-origin]').length,0);
  assert.equal(h.root.querySelectorAll('.clear-materials:disabled').length,2);
  assert.equal(h.root.querySelectorAll('.prompt-token.missing').length,3);
  assert.match(h.root.querySelector('[data-status]').textContent,/锁定来源/);
  assert.throws(()=>h.editor.validate(),/锁定来源/);assert.equal(h.calls.length,requests);assert.equal(h.queued,0);
  h.editor.setProject(h.saved);assert.deepEqual(h.editor.getProject(),expected);
  h.root.querySelector('[data-segment="0"]').click();assert.equal(h.root.querySelectorAll('.prompt-token.missing').length,2);
 }finally{globalThis.confirm=original;await h.close();}
});
test('clear segment assets is immediate and keeps the library, other segments and explicit audio master',async()=>{
 const h=await harness(mixedMaterials()),original=globalThis.confirm;let dialogs=0;
 globalThis.confirm=()=>{dialogs++;return false;};
 try{
  const button=h.root.querySelector('[data-action="clear-segment-assets"]'),expected=h.editor.getProject(),requests=h.calls.length;
  assert.equal(button.textContent,'清空本段素材');assert.ok(button.nextElementSibling.querySelector('[data-field="settings.ref_image_size"]'));
  button.click();expected.segments[1].assignments=[];
  assert.equal(dialogs,0);assert.deepEqual(h.editor.getProject(),expected);assert.deepEqual(h.saved,expected);
  assert.equal(h.editor.validate(),true);assert.equal(h.calls.length,requests);
  assert.equal(button.disabled,true);assert.equal(h.root.querySelector('[data-action="clear-library"]').disabled,false);
  assert.equal(h.root.querySelectorAll('.prompt-token.missing').length,3);
  h.root.querySelector('[data-action="assign"][data-id="b"]').click();
  assert.equal(button.disabled,false);assert.equal(h.root.querySelectorAll('.prompt-token.missing').length,2);
  assert.equal(h.editor.getProject().segments[1].prompt,expected.segments[1].prompt);
 }finally{globalThis.confirm=original;await h.close();}
});
test('clear segment assets warns if the last reference video providing original audio disappears',async()=>{
 const p=mixedMaterials();p.audio.master='';
 const h=await harness(p);try{
  assert.equal(h.editor.validate(),true);
  h.root.querySelector('[data-action="clear-segment-assets"]').click();
  assert.match(h.root.querySelector('[data-status]').textContent,/锁定来源/);
  assert.throws(()=>h.editor.validate(),/锁定来源/);
 }finally{await h.close();}
});
test('clear actions stay read-only under external control, including a connection change before refresh',async()=>{
 let locked=false;
 const h=await harness(mixedMaterials(),name=>locked&&name==='r2v_groups');try{
  const before=h.editor.getProject();locked=true;
  for(const b of h.root.querySelectorAll('.clear-materials'))b.click();
  h.editor.refresh();assert.equal(h.root.querySelectorAll('.clear-materials:disabled').length,2);
  assert.deepEqual(h.editor.getProject(),before);
  locked=false;h.editor.refresh();assert.deepEqual([...h.root.querySelectorAll('.clear-materials')].map(b=>b.disabled),[false,false]);
 }finally{await h.close();}
});
test('clear actions wait for every concurrent upload and recover after a failed upload',async()=>{
 const h=await harness();try{
  let finish,fail;
  h.uploadGates.push(new Promise(resolve=>finish=resolve),new Promise((_,reject)=>fail=reject));
  for(const name of ['ok.png','fail.png'])h.event(h.root.querySelector('[data-upload-zone]'),'drop',{dataTransfer:transfer([new h.win.File(['data'],name)])});
  assert.equal(h.root.querySelectorAll('.clear-materials:disabled').length,2);
  finish();await new Promise(r=>setTimeout(r,0));assert.equal(h.editor.getProject().assets.length,4);
  assert.equal(h.root.querySelectorAll('.clear-materials:disabled').length,2);
  fail(Error('上传失败'));await new Promise(r=>setTimeout(r,0));
  assert.deepEqual([...h.root.querySelectorAll('.clear-materials')].map(b=>b.disabled),[false,false]);
  assert.match(h.root.querySelector('[data-status]').textContent,/上传失败/);
 }finally{await h.close();}
});
test('RH late metadata after clear cannot bring an uploaded asset back or update a replacement',async t=>{
 const h=await harness(),confirm=globalThis.confirm,Image=globalThis.Image;
 let picker;
 const previews=[];
 globalThis.confirm=()=>true;
 globalThis.Image=class {constructor(){previews.push(this);}};
 t.mock.method(h.win.HTMLInputElement.prototype,'click',function(){picker=this;});
 const upload=async()=>{
  h.root.querySelector('[data-action="upload"]').click();
  Object.defineProperty(picker,'files',{value:[new h.win.File(['pixels'],'sample.png',{type:'image/png'})]});
  h.event(picker,'change');await new Promise(r=>setTimeout(r,0));
 };
 try{
  await upload();
  const first=h.editor.getProject().assets.at(-1),req=h.calls.at(-1);
  assert.equal(req.path,'/upload/image');assert.equal(req.opts.body.get('overwrite'),'false');
  assert.equal(req.opts.body.get('subfolder'),'h3_workbench/cpu-ui');
  assert.equal(previews.length,1);
  h.root.querySelector('[data-action="clear-library"]').click();
  assert.deepEqual(h.editor.getProject().assets,[]);
  await upload();
  const after=h.editor.getProject();
  assert.equal(after.assets.length,1);assert.notEqual(after.assets[0].id,first.id);
  assert.equal(after.assets[0].file,first.file);
  Object.assign(previews[0],{naturalWidth:640,naturalHeight:480}).onload();
  await Promise.resolve();assert.deepEqual(h.editor.getProject(),after);
  Object.assign(previews[1],{naturalWidth:1920,naturalHeight:1080}).onload();
  await Promise.resolve();assert.equal(h.editor.getProject().assets[0].width,1920);
  assert.equal(h.calls.filter(x=>x.path==='/upload/image').length,2);
 }finally{
  if(Image===undefined)delete globalThis.Image;else globalThis.Image=Image;
  if(confirm===undefined)delete globalThis.confirm;else globalThis.confirm=confirm;
  await h.close();
 }
});
test('reference canvas presets affect only assigned reference dimensions and survive serialization',async()=>{
 const p=project();p.assets[0].width=1600;p.assets[0].height=1200;p.assets.push({id:'v',kind:'video',file:'source.mp4',duration:8,width:1920,height:1080,has_audio:true});p.segments[0].assignments.push({asset_id:'v',source_in:1,source_out:3});
 const h=await harness(p);try{
  const width=p.settings.width,height=p.settings.height,text=p.segments[0].prompt;
  h.change('[data-reference-preset="2"]','512');h.change('[data-reference-preset="0"]','512');h.change('[data-field="ref.0.fit"]','crop');
  let result=h.editor.getProject();assert.deepEqual([result.segments[0].assignments[2].reference_width,result.segments[0].assignments[2].reference_height],[512,288]);assert.deepEqual([result.segments[0].assignments[0].reference_width,result.segments[0].assignments[0].reference_height],[512,384]);
  assert.equal(result.settings.width,width);assert.equal(result.settings.height,height);assert.equal(result.segments[0].prompt,text);assert.equal(result.segments[0].assignments[2].source_in,1);
  h.editor.setProject(JSON.parse(JSON.stringify(result)));assert.equal(h.root.querySelector('[data-reference-preset="2"]').value,'512');
  h.change('[data-field="ref.2.reference_width"]','640');result=h.editor.getProject();assert.equal(result.segments[0].assignments[2].reference_height,288);
  h.change('[data-reference-preset="2"]','output');assert.equal(h.editor.getProject().segments[0].assignments[2].reference_width,0);
 }finally{await h.close();}
});
test('prompt reference tokens use the requested blue accent',async()=>{
 const h=await harness();try{const token=h.root.querySelector('[data-prompt-token]');assert.ok(token);assert.match(h.win.getComputedStyle(token).color,/163|a3cfff/);}finally{await h.close();}
});
test('default image and video references keep native aspect without implicit padding',async()=>{
 const p=project();p.assets[0].width=1024;p.assets[0].height=1536;
 p.assets.push({id:'v',kind:'video',file:'source.mp4',duration:3});p.segments[0].assignments.push({asset_id:'v'});
 const h=await harness(p);try{
  assert.match(h.root.querySelector('[data-reference-preset="0"] option[value="output"]').textContent,/原比例/);
  assert.equal(h.root.querySelector('[data-field="ref.0.reference_width"]').value,'0');
  assert.equal(h.root.querySelector('[data-field="ref.0.fit"]').disabled,true);
  assert.equal(h.root.querySelector('[data-field="ref.2.fit"]').disabled,true);
  assert.equal(h.root.querySelector('[data-field="ref.2.reference_width"]').value,'0');
  h.change('[data-reference-preset="0"]','768');
  assert.deepEqual([h.editor.getProject().segments[0].assignments[0].reference_width,h.editor.getProject().segments[0].assignments[0].reference_height],[512,768]);
  assert.equal(h.root.querySelector('[data-field="ref.0.fit"]').disabled,false);
  h.change('[data-reference-preset="0"]','output');
  assert.equal(h.root.querySelector('[data-field="ref.0.fit"]').disabled,true);
  assert.equal(h.editor.getProject().settings.width,p.settings.width);
  assert.equal(h.editor.getProject().segments[0].prompt,p.segments[0].prompt);
 }finally{await h.close();}
});
test('director never mounts a final video player, including legacy videos returned from history',async()=>{
 const h=await harness();try{
  h.editor.result({h3_workbench:[{seed:'42',complete:true,frames:192,delivery:'image_audio'}],videos:[{filename:'legacy.mp4',subfolder:'old'}]});
  assert.equal(h.root.querySelector('[data-preview]'),null);assert.equal(h.root.querySelector('video[controls]'),null);
  assert.match(h.root.querySelector('[data-status]').textContent,/下游保存视频/);
  const mode=h.root.querySelector('[data-field="settings.output_mode"]');assert.match(mode.textContent,/创建视频 → 保存视频/);
 }finally{await h.close();}
});

test('current segment delivery directs saving even when the whole project is incomplete',async()=>{
 const h=await harness();try{
  for(const complete of [false,true]){
   h.editor.result({h3_workbench:[{seed:'42',complete,frames:170,output_scope:'current',output_segment:2}]});
   assert.match(h.root.querySelector('[data-status]').textContent,/当前片段 2 音画已输出.*170 帧.*下游保存视频/);
   assert.doesNotMatch(h.root.querySelector('[data-status]').textContent,/后续需补跑/);
  }
 }finally{await h.close();}
});
test('dropping an already assigned asset on another segment selects it without duplicating or losing its prompt',async()=>{
 const p=project();p.segments.push({...structuredClone(p.segments[0]),id:'second',context:22,prompt:'第二段 <Picture 1>'});
 const h=await harness(p);try{
  drop(h,h.root.querySelector('[data-origin="library"][data-asset="a"]'),h.root.querySelector('[data-segment="1"]'));
  h.editor.flush();assert.equal(h.saved.ui.selected,1);assert.equal(h.root.querySelector('[data-prompt]').value,'第二段 <Picture 1>');
  assert.equal(h.editor.getProject().segments[1].assignments.length,2);
 }finally{await h.close();}
});
test('a drop carrying both internal MIME and Files never uploads a duplicate',async()=>{
 const h=await harness();try{
  const dt=transfer([new h.win.File(['pixels'],'unwanted.png')]);
  h.event(h.root.querySelector('[data-origin="library"][data-asset="a"]'),'dragstart',{dataTransfer:dt});
  h.event(h.root.querySelector('.composer'),'drop',{dataTransfer:dt,clientX:1,clientY:1});await Promise.resolve();
  assert.equal(h.calls.filter(x=>x.path==='/upload/image').length,0);assert.equal(h.editor.getProject().assets.length,3);assert.equal(h.editor.getProject().segments[0].assignments.length,2);
 }finally{await h.close();}
});
test('sampling menus use server options, preserve saved selections and constrain SelfLift',async()=>{
 const p=project();p.settings.selflift=false;p.settings.sampler='dpmpp_2m_sde';p.settings.scheduler='karras';
 const h=await harness(p);try{
  const sampler=()=>h.root.querySelector('[data-field="settings.sampler"]');
  const scheduler=()=>h.root.querySelector('[data-field="settings.scheduler"]');
  assert.deepEqual([...sampler().options].map(o=>o.value),['euler','heun','dpmpp_2m_sde']);
  assert.deepEqual([...scheduler().options].map(o=>o.value),['simple','beta','karras','bong_tangent']);
  assert.equal(sampler().value,'dpmpp_2m_sde');assert.equal(scheduler().value,'karras');
  const toggle=h.root.querySelector('[data-field="settings.selflift"]');toggle.checked=true;h.event(toggle,'change');
  assert.equal(sampler().value,'euler');assert.equal(sampler().options[1].disabled,true);
  assert.equal(scheduler().disabled,false);assert.equal(scheduler().value,'karras');
  const off=h.root.querySelector('[data-field="settings.selflift"]');off.checked=false;h.event(off,'change');
  assert.equal(sampler().options[1].disabled,false);
 }finally{await h.close();}
});
test('external sampler and sigma inputs own their respective sampling controls',async()=>{
 const p=project();p.settings.selflift=false;
 const h=await harness(p,name=>['sampler','sigmas'].includes(name));try{
  assert.equal(h.root.querySelector('[data-field="settings.sampler"]').disabled,true);
  assert.equal(h.root.querySelector('[data-field="settings.scheduler"]').disabled,true);
  assert.equal(h.root.querySelector('[data-field="settings.steps"]').disabled,true);
 }finally{await h.close();}
});
test('dropping multiple external types in the library uploads once each and keeps categories separate',async()=>{
 const h=await harness();try{
  const dt=transfer([new h.win.File(['pixels'],'new.png'),new h.win.File(['audio'],'new.wav')]);h.event(h.root.querySelector('[data-upload-zone]'),'drop',{dataTransfer:dt});
  await new Promise(r=>setTimeout(r,0));assert.equal(h.calls.filter(x=>x.path==='/upload/image').length,2);
  assert.equal(h.root.querySelectorAll('[data-kind="image"] .asset').length,3);assert.equal(h.root.querySelectorAll('[data-kind="audio"] .asset').length,2);
 }finally{await h.close();}
});

test('prompt bypass keeps the same original editor and generation action, defaulting old projects to off',async()=>{
 const h=await harness();try{
  const original=h.editor.getProject().segments[0].prompt,rich=h.root.querySelector('[data-rich-prompt]');
  const toggle=h.root.querySelector('[data-field="settings.prompt_optimization"]');
  assert.equal(toggle.checked,false);assert.equal(h.editor.getProject().settings.prompt_optimization,false);
  assert.equal(h.root.querySelector('[data-optimizer-status]'),null);
  toggle.checked=true;h.event(toggle,'change');
  assert.equal(h.root.querySelector('[data-rich-prompt]'),rich);
  assert.equal(h.editor.getProject().segments[0].prompt,original);
  assert.throws(()=>h.editor.validate(),/T8 LLM Provider Config/);
  assert.equal(h.calls.filter(x=>/optimi/.test(x.path)).length,0);
  h.editor.setProject(h.editor.getProject());assert.equal(h.root.querySelector('[data-field="settings.prompt_optimization"]').checked,true);
 }finally{await h.close();}
});

test('optimized text is safely collapsed for viewing and edits never trigger optimization or expiry',async()=>{
 const p=project();p.settings.prompt_optimization=true;
 const h=await harness(p,name=>name==='prompt_optimizer');try{
  assert.equal(h.editor.validate(),true);
  assert.equal(h.root.querySelector('[data-optimizer-status]').textContent,'已连接提示词优化');
  const s=h.editor.getProject().segments[0],text='detailed_description: <script>not executable</script>';
  const refs=s.assignments.map(r=>[r.asset_id,r.source_in??0,r.source_out??null,r.start_frame??0,r.mode||'edit',r.fit||'fit',r.reference_width??0,r.reference_height??0]);
  const report={project_id:p.id,seed:'42',frames:192,complete:true,prompt_optimization:[{segment_id:s.id,source:s.prompt,text,frames:s.frames,context:s.context,reference_order:refs,audio:h.editor.getProject().audio}]};
  h.editor.result({h3_workbench:[report]});
  assert.equal(h.editor.getProject().segments[0].prompt,s.prompt);
  assert.equal(h.root.querySelector('[data-optimized-text]').textContent,text);
  assert.equal(h.root.querySelector('[data-optimized-text] script'),null);
  assert.equal(h.root.querySelector('[data-optimized-result]').open,false);
  h.root.querySelector('[data-optimized-result]').open=true;h.editor.refresh();
  assert.equal(h.root.querySelector('[data-optimized-result]').open,true);
  const source=h.root.querySelector('[data-prompt]');source.value=s.prompt+' 新动作';h.event(source,'input');
  assert.equal(h.root.textContent.includes('已过期'),false);
  assert.equal(h.calls.filter(x=>/optimi/.test(x.path)).length,0);
  h.editor.result({h3_workbench:[{...report,project_id:'another-project',seed:'999'}]});
  assert.equal(h.editor.getProject().settings.seed,'42');
  const toggle=h.root.querySelector('[data-field="settings.prompt_optimization"]');toggle.checked=false;h.event(toggle,'change');
  assert.equal(h.editor.getProject().segments[0].prompt,s.prompt+' 新动作');
 }finally{await h.close();}
});

test('per-segment previews retain separate expansion and arrive before video completion',async()=>{
 const p=project();p.segments.push({...structuredClone(p.segments[0]),id:'next',context:22});
 const h=await harness(p);try{
  const report=text=>({project_id:p.id,prompt_optimization:[{segment_id:p.segments[0].id,text}]});
  h.editor.optimization(report('First result'));assert.equal(h.root.querySelector('[data-optimized-result]').open,false);
  h.root.querySelector('[data-optimized-result]').open=true;
  h.root.querySelector('[data-segment="1"]').click();assert.equal(h.root.querySelector('[data-optimized-result]'),null);
  h.editor.optimization({project_id:p.id,prompt_optimization:[{segment_id:'next',text:'Second result'}]});
  assert.equal(h.root.querySelector('[data-optimized-text]').textContent,'Second result');assert.equal(h.root.querySelector('[data-optimized-result]').open,false);
  h.root.querySelector('[data-segment="0"]').click();assert.equal(h.root.querySelector('[data-optimized-result]').open,true);
  h.editor.optimization(report('First updated'));assert.equal(h.root.querySelector('[data-optimized-text]').textContent,'First updated');
  h.root.querySelector('[data-segment="1"]').click();assert.equal(h.root.querySelector('[data-optimized-text]').textContent,'Second result');
  h.editor.optimization({project_id:'wrong',prompt_optimization:[{segment_id:'next',text:'Wrong result'}]});
  assert.equal(h.root.querySelector('[data-optimized-text]').textContent,'Second result');
  h.editor.setProject({...h.editor.getProject(),id:'new-project'});assert.equal(h.root.querySelector('[data-optimized-result]'),null);
  assert.equal(h.queued,0);assert.equal(h.calls.filter(x=>/optimi/.test(x.path)).length,0);
 }finally{await h.close();}
});

test('AutoLift uses model metadata, not names, and only shows tiers on supported 2D',async()=>{
 const p=project();p.settings.selflift=true;p.settings.upscaler='says-3d';
 const catalog={'says-3d':{architecture:'2D',sharpness:true},'says-2d':{architecture:'3D',sharpness:false},bad:{architecture:'不兼容'}};
 const h=await harness(p,()=>false,()=>{},catalog);
 const tier='[data-field="settings.upscaler_sharpness"]',model='[data-field="settings.upscaler"]';
 try{
  assert.equal(h.root.querySelector(tier).value,'1');
  assert.match(h.root.querySelector('[data-autolift]').textContent,/已识别 2D/);
  assert.equal(h.root.querySelector(model+' option[value="bad"]').disabled,true);
  h.change(tier,'6');assert.equal(h.editor.getProject().settings.upscaler_sharpness,6);
  h.change(model,'says-2d');assert.equal(h.root.querySelector(tier).disabled,true);
  assert.match(h.root.querySelector('[data-autolift]').textContent,/已识别 3D/);
  h.change(model,'says-3d');assert.equal(h.root.querySelector(tier).value,'6');
 }finally{await h.close();}
});

test('2D tier follows the effective lift path and survives old projects and external SelfLift',async()=>{
 const p=project();Object.assign(p.settings,{selflift:true,upscaler:'two',rho:0,w_min:.5});
 delete p.settings.upscaler_sharpness;
 const catalog={two:{architecture:'2D',sharpness:true},legacy:{architecture:'2D',sharpness:false}};
 let external=false;
 const h=await harness(p,name=>external&&name==='selflift',()=>{},catalog);
 const field=k=>'[data-field="settings.'+k+'"]',tier=()=>h.root.querySelector(field('upscaler_sharpness'));
 try{
  assert.equal(h.editor.getProject().settings.upscaler_sharpness,1);
  h.change(field('upscaler_sharpness'),'4');
  h.change(field('upscaler'),'legacy');assert.equal(tier().disabled,true);
  h.change(field('upscaler'),'two');assert.equal(tier().value,'4');
  h.change(field('rho'),'1');h.change(field('w_min'),'1');
  assert.equal(tier().disabled,true);
  assert.match(h.root.querySelector('[data-autolift]').textContent,/跳过/);
  const saved=h.editor.getProject();external=true;h.editor.setProject(saved);
  assert.equal(h.root.querySelector(field('upscaler')).disabled,true);
  assert.equal(tier().disabled,false);assert.equal(tier().value,'4');
  assert.match(h.root.querySelector('[data-autolift]').textContent,/外接 SelfLift/);
 }finally{await h.close();}
});

test('RH only offers native loader files and keeps tiers for unclassified models',async()=>{
 const p=project();p.settings.selflift=true;p.settings.upscaler='mounted-later';
 const h=await harness(p,()=>false,()=>{},{'private-only':{architecture:'2D',sharpness:true},
   '目录/a':{architecture:'3D',sharpness:false}},['mounted-later','目录\\a']);
 try{
  const choices=h.root.querySelector('[data-field="settings.upscaler"]');
  assert.deepEqual([...choices.options].map(o=>o.textContent),['mounted-later','[3D] 目录\\a']);
  assert.ok(h.calls.every(c=>c.path.startsWith('/object_info/')));
  assert.ok(!JSON.stringify(h.editor.getProject()).includes('h3_lifts'));
  const tier='[data-field="settings.upscaler_sharpness"]';
  assert.equal(h.root.querySelector(tier).disabled,false);
  h.change(tier,'5');
  h.editor.result({h3_workbench:[{complete:true,frames:192,seed:'8',effective:{upscaler:'mounted-later',upscaler_architecture:'3D'}}]});
  assert.equal(h.root.querySelector(tier).disabled,true);
  assert.match(h.root.querySelector('[data-autolift]').textContent,/已识别 3D/);
 }finally{await h.close();}
});

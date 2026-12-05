import {moveWithinKind} from './assets.js';
const MIME='application/x-h3-workbench-asset';

export function attachDragAndDrop({root,getProject,getSegment,locked,files,assign,changed,message,select}){
 let source=null,scrollFrame=0,scrollBox=null,scrollDelta=0,suppressUntil=0,pointer=null,ghost=null;
 const subscriptions=[];
 const listen=(target,type,fn,capture=false)=>{target.addEventListener(type,fn,capture);subscriptions.push([target,type,fn,capture]);};
 const asset=id=>getProject().assets.find(a=>a.id===id);
 function clearMarks(){root.querySelectorAll('.drop-active,.drop-before,.drop-after').forEach(el=>el.classList.remove('drop-active','drop-before','drop-after'));}
 function stopScroll(){cancelAnimationFrame(scrollFrame);scrollFrame=0;scrollBox=null;}
 function clear(){clearMarks();stopScroll();root.querySelectorAll('.dragging').forEach(el=>el.classList.remove('dragging'));ghost?.remove();ghost=null;source=null;}
 function scroll(box,y){
  if(!box||box.scrollHeight<=box.clientHeight){stopScroll();return;}
  const rect=box.getBoundingClientRect();scrollDelta=y<rect.top+24?-8:y>rect.bottom-24?8:0;
  if(!scrollDelta){stopScroll();return;}scrollBox=box;
  if(!scrollFrame){const tick=()=>{if(!scrollBox)return;scrollBox.scrollTop+=scrollDelta;scrollFrame=requestAnimationFrame(tick);};scrollFrame=requestAnimationFrame(tick);}
 }
 function read(event){
  try{return JSON.parse(event.dataTransfer.getData(MIME))||source;}catch{return source;}
 }
 function scope(event){
  if(!root.contains(event.target))return null;
  const types=Array.from(event.dataTransfer?.types||[]);
  if(types.includes('Files')&&!types.includes(MIME)){
   const zone=event.target.closest('[data-upload-zone]');return zone?{kind:'files',zone}:null;
  }
  if(!types.includes(MIME))return null;
  const payload=read(event);if(!payload||payload.project!==getProject().id)return null;
  if(locked())return {kind:'locked',zone:event.target.closest('[data-segment-materials],.library')};
  const a=asset(payload.id);if(!a)return null;
  const bin=event.target.closest('.bin');
  if(bin&&payload.origin==='library'&&bin.dataset.kind===a.kind){
   const card=event.target.closest('[data-origin="library"]');
   const last=[...bin.querySelectorAll('[data-origin="library"]')].at(-1);
   return {kind:'library',payload,zone:bin,card:card||last,after:!card||event.clientX>=card.getBoundingClientRect().left+card.getBoundingClientRect().width/2};
  }
  const material=event.target.closest('[data-segment-materials]'),tab=event.target.closest('[data-segment]');
  if(payload.origin==='library'&&(material||tab))return {kind:'assign',payload,zone:material||tab,tab};
  if(payload.origin==='segment'&&payload.segment===getSegment().id&&material){
   const card=event.target.closest('[data-origin="segment"]');
   const last=[...material.querySelectorAll('[data-origin="segment"]')].filter(el=>asset(el.dataset.asset)?.kind===a.kind).at(-1);
   const target=card||last;
   if(target&&asset(target.dataset.asset)?.kind===a.kind)return {kind:'segment',payload,zone:material,card:target,after:!card||event.clientX>=card.getBoundingClientRect().left+card.getBoundingClientRect().width/2};
  }
  return {kind:'invalid',zone:bin||material||tab};
 }
 listen(root,'dragstart',event=>{
  if(pointer){event.preventDefault();event.stopImmediatePropagation();return;}
  const card=event.target.closest('[data-origin][data-asset]');if(!card)return;
  if(locked()){event.preventDefault();return;}
  source={project:getProject().id,origin:card.dataset.origin,id:card.dataset.asset,segment:getSegment().id};
  event.stopPropagation();event.dataTransfer.clearData();event.dataTransfer.effectAllowed='copyMove';event.dataTransfer.setData(MIME,JSON.stringify(source));card.classList.add('dragging');
 });
 const hover=event=>{
  const target=scope(event);if(!target?.zone)return;
  // Capture only explicit targets, ahead of canvas/document drop handlers.
  event.preventDefault();event.stopPropagation();event.stopImmediatePropagation();clearMarks();
  if(target.kind==='invalid'||target.kind==='locked'){event.dataTransfer.dropEffect='none';stopScroll();return;}
  target.zone.classList.add('drop-active');
  if(target.card)target.card.classList.add(target.after?'drop-after':'drop-before');
  event.dataTransfer.dropEffect=['library','segment'].includes(target.kind)?'move':'copy';
  scroll(target.zone.querySelector('.bin-items')||target.zone.querySelector('.assigned'),event.clientY);
 };
 listen(window,'dragenter',hover,true);listen(window,'dragover',hover,true);
 listen(window,'dragleave',event=>{if(root.contains(event.target)&&!event.target.contains?.(event.relatedTarget)){clearMarks();stopScroll();}},true);
 function drop(event){
  const target=scope(event);if(!target?.zone)return;
  event.preventDefault();event.stopPropagation();event.stopImmediatePropagation();suppressUntil=Date.now()+180;
  const project=getProject(),segment=getSegment();
  if(target.kind==='files'){const selected=[...event.dataTransfer.files];clear();files(selected);return;}
  if(target.kind==='assign'){
   if(target.tab)select(Number(target.tab.dataset.segment));
   const id=target.payload.id;clear();assign(id);return;
  }
  if(target.kind==='library'&&target.card){
   const moved=moveWithinKind(project.assets,target.payload.id,target.card.dataset.asset,target.after,a=>a);
   clear();if(moved)changed('library');return;
  }
  if(target.kind==='segment'&&target.card){
   const moved=moveWithinKind(segment.assignments,target.payload.id,target.card.dataset.asset,target.after,r=>asset(r.asset_id));
   clear();if(moved){segment.custom_order=true;changed('segment');}return;
  }
  clear();if(target.kind==='locked')message('外接素材组控制中，本段素材只读。',true);
 }
 listen(window,'drop',drop,true);
 // Pointer dragging avoids native HTML drag being swallowed by nested buttons
 // or the Comfy canvas. Client coordinates also work at non-100% canvas zoom.
 const transfer=()=>({types:[MIME],getData:()=>JSON.stringify(source),dropEffect:''});
 const pointerEvent=event=>({target:document.elementFromPoint(event.clientX,event.clientY),clientX:event.clientX,clientY:event.clientY,dataTransfer:transfer(),preventDefault(){},stopPropagation(){},stopImmediatePropagation(){}});
 function finishPointer(){
  if(pointer)try{pointer.card.releasePointerCapture?.(pointer.id);}catch{}
  pointer=null;clear();
 }
 listen(window,'pointerdown',event=>{
  if(!root.contains(event.target)||event.button!==0||event.isPrimary===false||locked())return;
  const card=event.target.closest('[data-origin][data-asset]');if(!card)return;
  if(event.target.closest('.remove,.ref-remove,input,select,textarea'))return;
  pointer={id:event.pointerId,x:event.clientX,y:event.clientY,card,moved:false};
  event.stopPropagation();
 },true);
 listen(window,'pointermove',event=>{
  if(!pointer||event.pointerId!==pointer.id)return;
  if(!pointer.moved&&Math.hypot(event.clientX-pointer.x,event.clientY-pointer.y)<6)return;
  event.preventDefault();event.stopPropagation();
  if(!pointer.moved){
   pointer.moved=true;const card=pointer.card;
   source={project:getProject().id,origin:card.dataset.origin,id:card.dataset.asset,segment:getSegment().id};
   try{card.setPointerCapture?.(pointer.id);}catch{}
   ghost=card.cloneNode(true);ghost.className='h3wb-drag-preview';ghost.removeAttribute('data-asset');
   ghost.setAttribute('aria-hidden','true');document.body.append(ghost);card.classList.add('dragging');
  }
  ghost.style.left=event.clientX+14+'px';ghost.style.top=event.clientY+14+'px';
  const e=pointerEvent(event);if(e.target)hover(e);else{clearMarks();stopScroll();}
 },true);
 listen(window,'pointerup',event=>{
  if(!pointer||event.pointerId!==pointer.id)return;
  if(pointer.moved){event.preventDefault();event.stopPropagation();suppressUntil=Date.now()+250;const e=pointerEvent(event);if(e.target)drop(e);}
  finishPointer();
 },true);
 listen(window,'pointercancel',event=>{if(pointer&&event.pointerId===pointer.id){suppressUntil=Date.now()+250;finishPointer();}},true);
 listen(window,'blur',finishPointer);
 listen(window,'dragend',()=>{if(!pointer)clear();},true);
 return {suppressClick:()=>Date.now()<suppressUntil,destroy(){finishPointer();for(const args of subscriptions){const [target,type,fn,capture]=args;target.removeEventListener(type,fn,capture);}}};
}

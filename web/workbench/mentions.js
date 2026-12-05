// The picker stays next to the caret; it never scrolls canvas/page ancestors.
export function mentionPosition({caret,editor,width,height,viewportWidth,viewportHeight}){
 const anchor=caret||{left:editor.left+8,top:editor.top+8,bottom:editor.top+28},pad=8;
 const left=Math.max(pad,Math.min(anchor.left,viewportWidth-width-pad));
 let top=anchor.bottom+4;if(top+height>viewportHeight-pad)top=anchor.top-height-4;
 top=Math.max(pad,Math.min(top,viewportHeight-height-pad));return {left,top};
}
export function attachMentions({root,items,prompt}){
 let menu=null,choices=[],active=0,range=null,composing=false;
 const listeners=[];
 function listen(target,event,fn,capture=false){target.addEventListener(event,fn,capture);listeners.push([target,event,fn,capture]);}
 function close(){menu?.remove();menu=null;range=null;choices=[];prompt.editor()?.setAttribute('aria-expanded','false');}
 function insert(tag){const selection=prompt.selection();const start=range?.start??selection.start,end=range?.end??selection.end;prompt.replace(tag+' ',start,end);close();prompt.focus();}
 function highlight(scroll=false){
  menu?.querySelectorAll('[data-choice]').forEach((el,i)=>{el.classList.toggle('active',i===active);el.setAttribute('aria-selected',String(i===active));
   if(scroll&&i===active){const outer=menu.getBoundingClientRect(),row=el.getBoundingClientRect();if(row.bottom>outer.bottom)menu.scrollTop+=row.bottom-outer.bottom+4;else if(row.top<outer.top)menu.scrollTop-=outer.top-row.top+4;}
  });
 }
 function choose(event){
  const button=event.target.closest?.('[data-choice]');if(!menu||!button||!menu.contains(button))return false;
  const item=choices[Number(button.dataset.choice)];if(!item||!range)return false;
  event.preventDefault();event.stopImmediatePropagation();
  if(prompt.value().slice(range.start,range.end)!==range.query){close();return true;}
  insert(item.tag);return true;
 }
 function update(){
  const box=prompt.editor(),source=prompt.source(),selection=prompt.selection();
  if(!box||source.disabled||composing||selection.start!==selection.end){close();return;}
  const before=prompt.value().slice(0,selection.start),match=before.match(/@([^\s@<>]*)$/);
  if(!match){close();return;}
  const previous=range?.query;range={start:selection.start-match[0].length,end:selection.start,query:match[0]};
  const query=match[1].toLowerCase();choices=items().filter(item=>(item.label+' '+item.tag).toLowerCase().includes(query));
  if(previous!==range.query)active=0;active=Math.min(active,Math.max(0,choices.length-1));
  if(!menu){menu=document.createElement('div');menu.className='h3wb-mention-menu';menu.setAttribute('role','listbox');menu.setAttribute('aria-label','选择参考素材');document.body.append(menu);
   menu.addEventListener('click',choose);
   menu.addEventListener('pointermove',event=>{const row=event.target.closest('[data-choice]');if(row){active=Number(row.dataset.choice);highlight();}});
  }
  menu.replaceChildren();box.setAttribute('aria-expanded','true');box.setAttribute('aria-autocomplete','list');
  if(!choices.length){const empty=document.createElement('div');empty.className='empty';empty.textContent=items().length?'没有匹配的参考素材':'没有可用引用，请先将素材加入本段';menu.append(empty);}
  choices.forEach((item,i)=>{const button=document.createElement('button');button.type='button';button.dataset.choice=i;button.setAttribute('role','option');button.title=item.tag;
   if(item.kind==='image'){const img=document.createElement('img');img.src=item.url;img.alt='';img.loading='lazy';button.append(img);}
   const text=document.createElement('span');text.textContent=item.label;button.append(text);menu.append(button);
  });
  const rect=box.getBoundingClientRect(),width=Math.max(160,Math.min(260,Math.max(210,rect.width),window.innerWidth-16));
  menu.style.width=width+'px';const height=menu.offsetHeight||Math.min(240,choices.length*46+12||50);
  const position=mentionPosition({caret:prompt.caretRect(),editor:rect,width,height,viewportWidth:window.innerWidth,viewportHeight:window.innerHeight});
  menu.style.left=position.left+'px';menu.style.top=position.top+'px';highlight();
 }
 listen(root,'input',e=>{if(prompt.isTarget(e.target)&&!e.isComposing)update();});
 listen(root,'h3-prompt-change',update);
 listen(root,'compositionstart',e=>{if(prompt.isTarget(e.target)){composing=true;close();}});
 listen(root,'compositionend',e=>{if(prompt.isTarget(e.target)){composing=false;update();}});
 listen(root,'click',e=>{if(prompt.isTarget(e.target))update();});
 listen(root,'keyup',e=>{if(prompt.isTarget(e.target)&&['ArrowLeft','ArrowRight','Home','End'].includes(e.key))update();});
 listen(root,'keydown',e=>{
  if(!prompt.isTarget(e.target)||composing||e.isComposing)return;
  if(e.key==='Escape'&&menu){e.preventDefault();close();return;}
  if(!menu||!choices.length)return;
  if(['ArrowDown','ArrowUp'].includes(e.key)){e.preventDefault();active=(active+(e.key==='ArrowDown'?1:-1)+choices.length)%choices.length;highlight(true);}
  if(e.key==='Enter'||e.key==='Tab'){e.preventDefault();insert(choices[active].tag);}
 });
 // Handle selection in window capture, before focus loss or canvas forwarding
 // can remove the menu. Do not wait for a later click on a detached element.
 for(const type of ['pointerdown','mousedown'])listen(window,type,e=>{
  if(!menu)return;if(choose(e))return;
  if(menu.contains(e.target))return;if(!prompt.isTarget(e.target))close();
 },true);
 listen(window,'scroll',e=>{if(!menu?.contains(e.target))close();},true);listen(window,'resize',close);listen(window,'blur',close);
 return {insert,close,refresh(){if(menu)update();},destroy(){close();for(const [target,event,fn,capture]of listeners)target.removeEventListener(event,fn,capture);}};
}

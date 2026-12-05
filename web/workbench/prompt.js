// A visible token editor backed by the exact, plain H3 prompt string.
const TAG=/<(Picture|Video|Audio)\s+(\d+)\s*>/g;
const KIND={Picture:'image',Video:'video',Audio:'audio'},NAME={image:'图片',video:'视频',audio:'音频'};
export function serializePrompt(node){
 let text='';
 function visit(n){
  if(n.nodeType===3){text+=n.textContent||'';return;}
  if(n.nodeType!==1&&n.nodeType!==11)return;
  if(n.hasAttribute?.('data-prompt-token')){text+=n.dataset.tag;return;}
  if(n.tagName==='BR'){text+='\n';return;}
  if(['DIV','P'].includes(n.tagName)&&text&&!text.endsWith('\n'))text+='\n';
  for(const child of n.childNodes)visit(child);
 }
 for(const child of node.childNodes)visit(child);return text;
}
export function attachPrompt({root,items,changed}){
 let source=null,rich=null,composing=false,history=[],historyAt=-1;
 const subscriptions=[];
 const listen=(target,type,fn,capture=false)=>{target.addEventListener(type,fn,capture);subscriptions.push([target,type,fn,capture]);};
 const nativeValue=Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype,'value');
 const nativeRange=window.HTMLTextAreaElement.prototype.setSelectionRange;
 const value=()=>source?nativeValue.get.call(source):'';
 const editor=()=>root.querySelector('[data-rich-prompt]');
 function offsets(){
  const selection=window.getSelection();
  if(rich&&document.activeElement===rich&&selection.rangeCount){const range=selection.getRangeAt(0);if(rich.contains(range.startContainer)&&rich.contains(range.endContainer)){
   const prefix=document.createRange();prefix.selectNodeContents(rich);prefix.setEnd(range.startContainer,range.startOffset);const start=serializePrompt(prefix.cloneContents()).length;
   prefix.setEnd(range.endContainer,range.endOffset);return {start,end:serializePrompt(prefix.cloneContents()).length};
  }}
  return {start:source?.selectionStart||0,end:source?.selectionEnd||0};
 }
 function point(offset){
  let left=offset;
  for(const node of rich.childNodes){
   const length=node.nodeType===3?node.textContent.length:node.dataset?.tag?.length||0;
   if(left<=length){
    if(node.nodeType===3)return [node,left];
    return [rich,[...rich.childNodes].indexOf(node)+(left?1:0)];
   }left-=length;
  }return [rich,rich.childNodes.length];
 }
 function select(start,end=start){
  if(!source||!rich)return;start=Math.max(0,Math.min(value().length,start));end=Math.max(start,Math.min(value().length,end));
  nativeRange.call(source,start,end);
  const range=document.createRange(),a=point(start),b=point(end);range.setStart(...a);range.setEnd(...b);
  const selection=window.getSelection();selection.removeAllRanges();selection.addRange(range);
 }
 function hydrate(text){
  rich.replaceChildren();let at=0;const available=items();
  for(const match of text.matchAll(TAG)){
   if(match.index>at)rich.append(document.createTextNode(text.slice(at,match.index)));
   const kind=KIND[match[1]],ordinal=Number(match[2]),item=available.find(x=>x.kind===kind&&x.ordinal===ordinal);
   const chip=document.createElement('span');chip.contentEditable='false';chip.setAttribute('data-prompt-token','');chip.dataset.tag=match[0];chip.title=match[0];chip.className='prompt-token'+(item?'':' missing');
   if(kind==='image'&&item){const image=document.createElement('img');image.src=item.url;image.alt='';image.draggable=false;chip.append(image);}
   const label=document.createElement('span');label.textContent=item?.label||NAME[kind]+ordinal;chip.append(label);rich.append(chip);at=match.index+match[0].length;
  }
  if(at<text.length)rich.append(document.createTextNode(text.slice(at)));
 }
 function record(){
  const snapshot={text:value(),...offsets()};
  if(historyAt>=0&&history[historyAt].text===snapshot.text){history[historyAt]=snapshot;return;}
  history=history.slice(0,historyAt+1);history.push(snapshot);if(history.length>100)history.shift();historyAt=history.length-1;
 }
 function write(text,selection,{notify=true,remember=true}={}){
  const scroll=rich.scrollTop;nativeValue.set.call(source,text);hydrate(text);select(selection.start,selection.end);rich.scrollTop=scroll;
  if(remember)record();if(notify){changed(text);rich.dispatchEvent(new window.Event('h3-prompt-change',{bubbles:true}));}
 }
 function replace(text,start=offsets().start,end=offsets().end){
  if(!source||source.disabled)return;record();const before=value(),next=before.slice(0,start)+text+before.slice(end),caret=start+text.length;
  write(next,{start:caret,end:caret});focus();
 }
 function focus(){if(!rich)return;const position=offsets();rich.focus({preventScroll:true});select(position.start,position.end);}
 function fromInput(){
  const position=offsets(),text=serializePrompt(rich);nativeValue.set.call(source,text);nativeRange.call(source,position.start,position.end);
  // Turn complete pasted/typed tags into chips without rebuilding normal input
  // or touching the DOM in the middle of an IME composition.
  if(!composing&&[...rich.childNodes].some(n=>n.nodeType===3&&/<(?:Picture|Video|Audio)\s+\d+\s*>/.test(n.textContent))){const scroll=rich.scrollTop;hydrate(text);select(position.start,position.end);rich.scrollTop=scroll;}
  if(!composing)record();changed(text);
 }
 function sync(){
  const nextSource=root.querySelector('[data-prompt]'),nextRich=editor();if(!nextSource||!nextRich)return;
  if(nextSource!==source){
   source=nextSource;rich=nextRich;
   Object.defineProperty(source,'value',{configurable:true,get(){return nativeValue.get.call(this);},set(v){const active=document.activeElement===rich;nativeValue.set.call(this,String(v??''));if(rich){hydrate(value());if(active)select(this.selectionStart,this.selectionEnd);history=[{text:value(),start:this.selectionStart,end:this.selectionEnd}];historyAt=0;}}});
   source.focus=focus;source.setSelectionRange=(start,end)=>select(start,end);
   hydrate(value());history=[{text:value(),start:0,end:0}];historyAt=0;
  }else{
   const position=offsets(),active=document.activeElement===rich,scroll=rich.scrollTop;
   // Refresh positional thumbnails after a reorder without rewriting tags.
   if(!composing){hydrate(value());if(active)select(position.start,position.end);rich.scrollTop=scroll;}
  }
  rich.contentEditable=source.disabled?'false':'true';rich.setAttribute('aria-disabled',String(source.disabled));
 }
 function caretRect(){
  const selection=window.getSelection();if(!rich||!selection.rangeCount)return null;
  const range=selection.getRangeAt(0).cloneRange();if(!rich.contains(range.startContainer))return null;range.collapse(false);
  let rect=range.getBoundingClientRect?.();if(rect?.height)return rect;
  // Container-level caret after a chip may have no rectangle. Probe locally,
  // then restore serialized offsets; never scroll a page ancestor.
  const position=offsets(),marker=document.createElement('span');marker.textContent='\u200b';range.insertNode(marker);rect=marker.getBoundingClientRect();marker.remove();rich.normalize();select(position.start,position.end);
  return rect?.height?rect:null;
 }
 const inEditor=target=>target===rich||rich?.contains(target);
 listen(root,'input',event=>{if(inEditor(event.target))fromInput();else if(event.target===source){hydrate(value());select(source.selectionStart,source.selectionEnd);record();}});
 listen(root,'compositionstart',event=>{if(inEditor(event.target)){record();composing=true;}});
 listen(root,'compositionend',event=>{if(inEditor(event.target)){composing=false;fromInput();}});
 listen(root,'pointerdown',event=>{
  const chip=event.target.closest?.('[data-prompt-token]');if(!chip||!rich?.contains(chip))return;
  event.preventDefault();const range=document.createRange();range.selectNodeContents(rich);range.setEndBefore(chip);const start=serializePrompt(range.cloneContents()).length,rect=chip.getBoundingClientRect();
  select(start+(event.clientX>=rect.left+rect.width/2?chip.dataset.tag.length:0));focus();
 });
 listen(root,'keydown',event=>{
  if(!inEditor(event.target)||composing||event.isComposing||source.disabled)return;
  if((event.ctrlKey||event.metaKey)&&['z','y'].includes(event.key.toLowerCase())){
   event.preventDefault();event.stopPropagation();const redo=event.key.toLowerCase()==='y'||event.shiftKey;record();const next=historyAt+(redo?1:-1);
   if(next>=0&&next<history.length){historyAt=next;const item=history[next];write(item.text,item,{remember:false});}return;
  }
  if(!['Backspace','Delete'].includes(event.key)||event.ctrlKey||event.metaKey)return;
  const {start,end}=offsets();if(start!==end)return;
  for(const match of value().matchAll(TAG))if((event.key==='Backspace'&&match.index+match[0].length===start)||(event.key==='Delete'&&match.index===start)){
   event.preventDefault();replace('',match.index,match.index+match[0].length);return;
  }
 });
 listen(root,'beforeinput',event=>{
  if(!inEditor(event.target)||composing||event.isComposing||source.disabled)return;
  record();
  if(event.inputType?.startsWith('format'))event.preventDefault();
  else if(['insertParagraph','insertLineBreak'].includes(event.inputType)){event.preventDefault();replace('\n');}
  else if(event.inputType==='insertText'&&event.data!=null&&window.getSelection()?.anchorNode?.nodeType!==3){event.preventDefault();replace(event.data);}
 });
 for(const type of ['copy','cut','paste'])listen(window,type,event=>{
  if(!rich&&!source)return;
  if(document.activeElement!==rich&&!rich?.contains(document.activeElement))return;
  if(!event.clipboardData)return;event.preventDefault();event.stopImmediatePropagation();
  if(type==='paste'){replace(event.clipboardData.getData('text/plain'));return;}
  const {start,end}=offsets();event.clipboardData.setData('text/plain',value().slice(start,end));if(type==='cut'&&end>start)replace('',start,end);
 },true);
 return {sync,editor,source:()=>source,value,selection:offsets,select,replace,focus,caretRect,isTarget:target=>target===source||inEditor(target),
  destroy(){for(const [target,type,fn,capture]of subscriptions)target.removeEventListener(type,fn,capture);}};
}

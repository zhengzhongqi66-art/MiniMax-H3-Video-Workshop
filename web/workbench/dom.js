// Keep live controls and media mounted when another part of the editor changes.
const key=node=>node.nodeType===1?(node.dataset.asset?'asset:'+node.dataset.asset:
 node.dataset.field?'field:'+node.dataset.field:node.dataset.segment!==undefined?'segment:'+node.dataset.segment:
 node.dataset.action?'action:'+node.dataset.action+':'+(node.dataset.id||''):
 node.hasAttribute('data-prompt')?'prompt':node.hasAttribute('data-rich-prompt')?'rich-prompt':null):null;
function patch(old,next){
 if(old.nodeType!==next.nodeType||old.nodeName!==next.nodeName){old.replaceWith(next);return next;}
 if(old.nodeType!==1){if(old.nodeValue!==next.nodeValue)old.nodeValue=next.nodeValue;return old;}
 // Form properties can differ after typing even when their HTML is identical.
 if(!['INPUT','TEXTAREA','SELECT'].includes(old.tagName)&&old.isEqualNode(next)){
   if(!old.querySelector('input,textarea,select'))return old;
 }
 for(const a of [...old.attributes])if(!next.hasAttribute(a.name)&&!((old.tagName==='TEXTAREA'||old.hasAttribute('data-rich-prompt'))&&a.name==='style'))old.removeAttribute(a.name);
 for(const a of next.attributes)if(old.getAttribute(a.name)!==a.value)old.setAttribute(a.name,a.value);
 if(old.hasAttribute('data-rich-prompt'))return old; // Children belong to the prompt token editor.
 if(old.tagName==='TEXTAREA'){if(old.value!==next.value)old.value=next.value;old.defaultValue=next.value;return old;}
 // Reconciliation moves option nodes out of the template select. Capture its
 // intended value first; reading it afterwards can reset the live selection.
 const selectValue=old.tagName==='SELECT'?(next.querySelector('option[selected]')?.value??next.options[0]?.value??''):null;
 reconcile(old,next);
 if(old.tagName==='INPUT'){
   // Numeric/seed drafts are committed on change. An unrelated model/status
   // refresh must not replace a focused partial value such as "0.".
   if(!(old._h3Draft&&document.activeElement===old)&&old.value!==next.value)old.value=next.value;
   old.checked=next.checked;
 }
 if(old.tagName==='SELECT'&&old.value!==selectValue)old.value=selectValue;
 return old;
}
function reconcile(parent,next){
 let cursor=parent.firstChild;
 for(const desired of [...next.childNodes]){
   const id=key(desired);let match=cursor;
   if(id&&key(match||{})!==id)match=[...parent.childNodes].find(n=>key(n)===id);
   if(!id&&match&&key(match))match=null;
   if(!match){parent.insertBefore(desired,cursor);continue;}
   if(match!==cursor)parent.insertBefore(match,cursor);
   const result=patch(match,desired);cursor=result.nextSibling;
 }
 while(cursor){const next=cursor.nextSibling;cursor.remove();cursor=next;}
}
export function updateDOM(root,html){const template=document.createElement('template');template.innerHTML=html;reconcile(root,template.content);}

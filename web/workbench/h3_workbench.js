import {app} from '../../scripts/app.js';
import {api} from '../../scripts/api.js';
import {createEditor,uid} from './editor.js';
try{
  if(globalThis.crypto&&typeof globalThis.crypto.randomUUID!=='function')globalThis.crypto.randomUUID=()=>uid();
}catch(e){}
import {attachLayout} from './layout.js';

const TARGET='H3DirectorWorkbench';
let styleLink=null;
let liveNodes=0;
function ensureStyle(){
  if(styleLink)return;
  styleLink=document.createElement('link');
  styleLink.rel='stylesheet';
  styleLink.dataset.h3wbStyle='1';
  styleLink.href=window.findExtCssHashUrl('/extensions/MiniMax-H3-Video-Workshop/style');
  document.head.append(styleLink);
}
function releaseStyle(){
  liveNodes=Math.max(0,liveNodes-1);
  if(liveNodes===0&&styleLink){styleLink.remove();styleLink=null;}
}

app.registerExtension({
 name:'H3.Workbench.V1',
 rh:{type:'nodes',nodes:[TARGET]},
 async beforeRegisterNodeDef(nodeType,nodeData){
  if(nodeData.name!==TARGET)return;
  const created=nodeType.prototype.onNodeCreated;
  nodeType.prototype.onNodeCreated=function(){
   created?.apply(this,arguments);
   const node=this,w=node.widgets.find(x=>x.name==='project_data');if(!w)return;
   w.hidden=true;w.options={...w.options,hidden:true};w.computeSize=()=>[0,0];
   if(w.element)w.element.style.display='none';
   const root=document.createElement('div');root.className='h3wb';
   let initial;try{initial=JSON.parse(w.value);}catch{return;}
   try{if(globalThis.crypto&&typeof globalThis.crypto.randomUUID!=='function')globalThis.crypto.randomUUID=()=>uid();}catch(e){}
   initial.id=uid();
   initial.segments=initial.segments.map(s=>({...s,id:uid()}));
   const panel=node.addDOMWidget('workbench_panel','H3_WORKBENCH',root,{serialize:false,hideOnZoom:false});
   const layout=attachLayout({node,panel,root,dirty:()=>app.graph.setDirtyCanvas(true,false)});
   const resize=layout.resize;
   async function request(path,options,raw=false){const response=await api.fetchApi(path,options);if(!response.ok){let x;try{x=await response.json();}catch{x={error:response.statusText};}throw Error(x.error||response.statusText);}return raw?response:response.json();}
   const viewURL=(file,type='input')=>{const parts=file.replaceAll('\\','/').split('/');const filename=parts.pop();return api.apiURL('/view?'+new URLSearchParams({filename,subfolder:parts.join('/'),type}));};
   const editor=createEditor({root,initial,persist:p=>{const value=JSON.stringify(p);if(w.value!==value)w.value=value;},queue:()=>app.queuePrompt(0,1),request,viewURL,resize,
      connected:name=>node.inputs?.find(x=>x.name===name)?.link!=null});
   // Native workflow save/queue must see the current draft before the debounce fires.
   w.serializeValue=()=>JSON.stringify(editor.getProject());
   const serialize=node.serialize;node.serialize=function(){editor.flush();return serialize.apply(this,arguments);};
   const changed=w.callback;w.callback=function(value){changed?.apply(this,arguments);try{editor.setProject(JSON.parse(value));}catch(e){editor.message('项目加载失败：'+e.message,true);}};
   const beforeQueued=w.beforeQueued;w.beforeQueued=function(){editor.validate();beforeQueued?.apply(this,arguments);const project=editor.getProject();
     project.settings.force_rerun=project.settings.run_scope==='current';
     if(project.settings.run_scope==='all'&&project.settings.seed_mode==='random')project.settings.new_run=uid();
     editor.setProject(project);
   };
   node.h3WorkbenchEditor=editor;
   root.addEventListener('pointerdown',e=>e.stopPropagation());root.addEventListener('keydown',e=>e.stopPropagation());
   root.addEventListener('wheel',e=>e.stopPropagation(),{passive:true});
   const configure=node.onConfigure;node.onConfigure=function(){configure?.apply(this,arguments);try{editor.setProject(JSON.parse(w.value));}catch(e){editor.message('项目恢复失败：'+e.message,true);}};
   const connection=node.onConnectionsChange;node.onConnectionsChange=function(){connection?.apply(this,arguments);editor.refresh();};
   const executed=node.onExecuted;node.onExecuted=function(output){executed?.apply(this,arguments);editor.result(output);};
   const onProgress=e=>{if(String(e.detail?.node)===String(node.id)){if(e.detail.prompt_optimization)editor.optimization(e.detail);editor.message(e.detail.message);}};
   api.addEventListener('h3-workbench-progress',onProgress);
   const removed=node.onRemoved;node.onRemoved=function(){layout.destroy();editor.destroy();api.removeEventListener('h3-workbench-progress',onProgress);removed?.apply(this,arguments);releaseStyle();};
   ensureStyle();liveNodes+=1;
   node.setSize([Math.max(860,node.size?.[0]||0),Math.max(1100,node.size?.[1]||0)]);resize();
  };
 }
});

import {app} from '../../scripts/app.js';
import {api} from '../../scripts/api.js';
import {createEditor} from './editor.js';
import {attachLayout} from './layout.js';
import {syncOptimizerGate,gateOptimizerPrompt} from './optimizer_gate.js';

const styleURL=new URL('./style.css',import.meta.url);styleURL.searchParams.set('v','0.1.0rc17');
let styleLink=document.querySelector('link[data-h3wb-style]');
if(!styleLink){styleLink=document.createElement('link');styleLink.rel='stylesheet';styleLink.dataset.h3wbStyle='1';document.head.append(styleLink);}
if(styleLink.href!==styleURL.href)styleLink.href=styleURL.href;

app.registerExtension({
 name:'H3.Workbench.V1',
 setup(){
   const original=app.graphToPrompt;
   app.graphToPrompt=async function(...args){syncOptimizerGate(app.graph);const result=await original.apply(this,args);gateOptimizerPrompt(result.output);return result;};
 },
 async beforeRegisterNodeDef(nodeType,nodeData){
  if(nodeData.name!=='H3DirectorWorkbench')return;
  const created=nodeType.prototype.onNodeCreated;
  nodeType.prototype.onNodeCreated=function(){
   created?.apply(this,arguments);
   const node=this,w=node.widgets.find(x=>x.name==='project_data');if(!w)return;
   w.hidden=true;w.options={...w.options,hidden:true};w.computeSize=()=>[0,0];
   if(w.element)w.element.style.display='none';
   const root=document.createElement('div');root.className='h3wb';
   let initial;try{initial=JSON.parse(w.value);}catch{return;}
   initial.id=crypto.randomUUID().replaceAll('-','');
   initial.segments=initial.segments.map(s=>({...s,id:crypto.randomUUID().replaceAll('-','')}));
   const panel=node.addDOMWidget('workbench_panel','H3_WORKBENCH',root,{serialize:false,hideOnZoom:false});
   const layout=attachLayout({node,panel,root,dirty:()=>app.graph.setDirtyCanvas(true,false)});
   const resize=layout.resize;
   async function request(path,options,raw=false){const response=await api.fetchApi('/h3_workbench'+path,options);if(!response.ok){let x;try{x=await response.json();}catch{x={error:response.statusText};}throw Error(x.error||response.statusText);}return raw?response:response.json();}
   const viewURL=(file,type='input')=>{const parts=file.replaceAll('\\','/').split('/');const filename=parts.pop();return api.apiURL('/view?'+new URLSearchParams({filename,subfolder:parts.join('/'),type}));};
   const editor=createEditor({root,initial,persist:p=>{const value=JSON.stringify(p);if(w.value!==value)w.value=value;},queue:()=>app.queuePrompt(0,1),request,viewURL,resize,
      connected:name=>node.inputs?.find(x=>x.name===name)?.link!=null});
   let gateFrame=null;
   const scheduleGate=()=>{if(gateFrame===null)gateFrame=requestAnimationFrame(()=>{gateFrame=null;syncOptimizerGate(app.graph);});};
   const onGateChange=e=>{if(e.target.dataset?.field==='settings.prompt_optimization')scheduleGate();};
   root.addEventListener('change',onGateChange);
   // Native workflow save/queue must see the current draft before the debounce fires.
   w.serializeValue=()=>JSON.stringify(editor.getProject());
   const serialize=node.serialize;node.serialize=function(){editor.flush();return serialize.apply(this,arguments);};
   const changed=w.callback;w.callback=function(value){changed?.apply(this,arguments);try{editor.setProject(JSON.parse(value));}catch(e){editor.message('项目加载失败：'+e.message,true);}};
   const beforeQueued=w.beforeQueued;w.beforeQueued=function(){editor.validate();beforeQueued?.apply(this,arguments);const project=editor.getProject();
     project.settings.force_rerun=project.settings.run_scope==='current';
     if(project.settings.run_scope==='all'&&project.settings.seed_mode==='random')project.settings.new_run=crypto.randomUUID().replaceAll('-','');
     editor.setProject(project);
     syncOptimizerGate(node.graph);
   };
   node.h3WorkbenchEditor=editor;
   root.addEventListener('pointerdown',e=>e.stopPropagation());root.addEventListener('keydown',e=>e.stopPropagation());
   root.addEventListener('wheel',e=>e.stopPropagation(),{passive:true});
   const configure=node.onConfigure;node.onConfigure=function(){configure?.apply(this,arguments);try{editor.setProject(JSON.parse(w.value));scheduleGate();}catch(e){editor.message('项目恢复失败：'+e.message,true);}};
   const connection=node.onConnectionsChange;node.onConnectionsChange=function(){connection?.apply(this,arguments);editor.refresh();scheduleGate();};
   const executed=node.onExecuted;node.onExecuted=function(output){executed?.apply(this,arguments);editor.result(output);};
   const onProgress=e=>{if(String(e.detail?.node)===String(node.id)){if(e.detail.prompt_optimization)editor.optimization(e.detail);editor.message(e.detail.message);}};
   api.addEventListener('h3-workbench-progress',onProgress);
   const removed=node.onRemoved;node.onRemoved=function(){if(gateFrame!==null)cancelAnimationFrame(gateFrame);root.removeEventListener('change',onGateChange);layout.destroy();editor.destroy();api.removeEventListener('h3-workbench-progress',onProgress);removed?.apply(this,arguments);scheduleGate();};
   node.setSize([Math.max(860,node.size?.[0]||0),Math.max(1100,node.size?.[1]||0)]);resize();
  };
 }
});

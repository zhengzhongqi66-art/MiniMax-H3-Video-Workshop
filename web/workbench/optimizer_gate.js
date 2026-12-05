// Gate the actual submitted graph as well as the visible provider node.
const OWNER='h3wb_optimizer_gate';
const WORKSHOP='H3DirectorWorkbench',PROVIDER='T8LLMProviderConfig',ENHANCER='MiniMaxH3PromptEnhancerT8';
const link=(graph,id)=>graph.links?.get?.(id)??graph.links?.[id];
const node=(graph,id)=>graph.getNodeById?.(id)??graph._nodes?.find(n=>String(n.id)===String(id));
function active(workshop){
 if(workshop.mode===2||workshop.mode===4)return false;
 try{return workshop.h3WorkbenchEditor?.getProject().settings?.prompt_optimization===true;}
 catch{return false;}
}
function consumers(graph,source,seen=new Set(),throughEnhancer=source.type===PROVIDER){
 if(seen.has(source.id))return [];seen.add(source.id);
 const targets=[];
 for(const output of source.outputs||[])for(const id of output.links||[]){
  const edge=link(graph,id),target=edge&&node(graph,edge.target_id);if(!target)continue;
  if(target.type==='Reroute'||(throughEnhancer&&target.type===ENHANCER&&target.inputs?.[edge.target_slot]?.name==='provider_config'))targets.push(...consumers(graph,target,seen,throughEnhancer));
  else targets.push({target,input:target.inputs?.[edge.target_slot]?.name});
 }
 return targets;
}
export function syncOptimizerGate(graph,visited=new Set()){
 if(!graph||visited.has(graph))return;visited.add(graph);
 let changed=false;
 for(const provider of graph._nodes||[]){
  if(provider.subgraph)syncOptimizerGate(provider.subgraph,visited);
  if(provider.type!==PROVIDER&&provider.type!==ENHANCER)continue;
  const uses=consumers(graph,provider);
  const workshops=uses.filter(x=>x.target.type===WORKSHOP&&x.input==='prompt_optimizer');
  const shared=uses.some(x=>x.target.type!==WORKSHOP||x.input!=='prompt_optimizer');
  const ignored=workshops.length>0&&!shared&&!workshops.some(x=>active(x.target));
  if(ignored){
   provider.properties??={};
   if(!provider.properties[OWNER])provider.properties[OWNER]={mode:provider.mode??0};
   if(provider.mode!==2){provider.mode=2;changed=true;}
  }else if(provider.properties?.[OWNER]){
   provider.mode=provider.properties[OWNER].mode;delete provider.properties[OWNER];changed=true;
  }
 }
 if(changed)graph.setDirtyCanvas?.(true,true);
}
export function gateOptimizerPrompt(output){
 // The snapshot, not current selection or a mutable checkbox, owns each queued task.
 const candidates=new Set();
 for(const entry of Object.values(output||{})){
  if(entry.class_type!==WORKSHOP)continue;
  try{
   const project=JSON.parse(entry.inputs.project_data);
   if(project.settings?.prompt_optimization===true)continue;
   const edge=entry.inputs.prompt_optimizer;
   if(Array.isArray(edge))candidates.add(String(edge[0]));
   delete entry.inputs.prompt_optimizer;
  }catch{/* Keep malformed projects visible to the ordinary backend validator. */}
 }
 // Never remove a provider still used by another active workshop or another consumer.
 for(const id of candidates){
  if(![PROVIDER,ENHANCER].includes(output[id]?.class_type))continue;
  const needed=Object.values(output).some(entry=>Object.values(entry.inputs||{}).some(value=>Array.isArray(value)&&String(value[0])===id));
  if(!needed)delete output[id];
 }
 return output;
}

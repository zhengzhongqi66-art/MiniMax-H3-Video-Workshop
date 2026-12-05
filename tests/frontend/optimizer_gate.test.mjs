import {test} from 'node:test';
import assert from 'node:assert/strict';
import {syncOptimizerGate,gateOptimizerPrompt} from '../../web/workbench/optimizer_gate.js';

function fixture(){
 const graph={_nodes:[],links:new Map(),getNodeById(id){return this._nodes.find(n=>n.id===id);},setDirtyCanvas(){}};
 const provider={id:1,type:'T8LLMProviderConfig',mode:0,properties:{},outputs:[{links:[]}]};
 graph._nodes.push(provider);let edgeId=0;
 function workshop(id,enabled=false){
  const state={enabled};
  const n={id,type:'H3DirectorWorkbench',mode:0,inputs:[{name:'prompt_optimizer'}],h3WorkbenchEditor:{getProject:()=>({settings:{prompt_optimization:state.enabled}})}};
  graph._nodes.push(n);connect(provider,n);return {n,state};
 }
 function connect(source,target,input=0){const id=++edgeId;source.outputs[0].links.push(id);graph.links.set(id,{origin_id:source.id,target_id:target.id,target_slot:input});}
 return {graph,provider,workshop,connect};
}

test('off mutes the connected provider and on restores only the mode owned by this gate',()=>{
 const f=fixture(),w=f.workshop(2);
 syncOptimizerGate(f.graph);assert.equal(f.provider.mode,2);
 assert.equal(f.provider.properties.h3wb_optimizer_gate.mode,0);
 w.state.enabled=true;syncOptimizerGate(f.graph);assert.equal(f.provider.mode,0);
 assert.equal(f.provider.properties.h3wb_optimizer_gate,undefined);
 f.provider.mode=4;w.state.enabled=false;syncOptimizerGate(f.graph);
 w.state.enabled=true;syncOptimizerGate(f.graph);assert.equal(f.provider.mode,4);
});

test('one active workshop or another consumer keeps a shared provider available',()=>{
 const f=fixture(),a=f.workshop(2),b=f.workshop(3,true);
 syncOptimizerGate(f.graph);assert.equal(f.provider.mode,0);
 b.state.enabled=false;syncOptimizerGate(f.graph);assert.equal(f.provider.mode,2);
 const other={id:4,type:'AnotherT8Consumer',inputs:[{name:'provider_config'}]};f.graph._nodes.push(other);f.connect(f.provider,other);
 syncOptimizerGate(f.graph);assert.equal(f.provider.mode,0);
 assert.equal(a.state.enabled,false);
});

test('gate-owned mute survives workflow reload and is restored when a consumer becomes active',()=>{
 const f=fixture(),w=f.workshop(2);syncOptimizerGate(f.graph);
 const saved=JSON.parse(JSON.stringify({mode:f.provider.mode,properties:f.provider.properties}));
 f.provider.mode=saved.mode;f.provider.properties=saved.properties;
 syncOptimizerGate(f.graph);assert.equal(f.provider.mode,2);
 w.state.enabled=true;syncOptimizerGate(f.graph);assert.equal(f.provider.mode,0);
 f.graph._nodes=f.graph._nodes.filter(n=>n.id!==2);syncOptimizerGate(f.graph);assert.equal(f.provider.mode,0);
});

test('reroute connections are gated without touching unrelated providers',()=>{
 const f=fixture(),w=f.workshop(2);f.provider.outputs[0].links=[];f.graph.links.clear();
 const reroute={id:3,type:'Reroute',inputs:[{name:''}],outputs:[{links:[]}]};f.graph._nodes.push(reroute);
 f.connect(f.provider,reroute);f.connect(reroute,w.n);
 const unrelated={id:4,type:'T8LLMProviderConfig',mode:0,properties:{},outputs:[{links:[]}]};f.graph._nodes.push(unrelated);
 syncOptimizerGate(f.graph);assert.equal(f.provider.mode,2);assert.equal(unrelated.mode,0);
});

const entry=enabled=>({class_type:'H3DirectorWorkbench',inputs:{project_data:JSON.stringify({settings:{prompt_optimization:enabled}}),prompt_optimizer:['15',0]}});
test('off export removes both the dependency and an otherwise unused provider from the queued graph',()=>{
 const graph={'12':entry(false),'15':{class_type:'T8LLMProviderConfig',inputs:{provider:'Local Qwen'}}};
 gateOptimizerPrompt(graph);assert.equal(graph['12'].inputs.prompt_optimizer,undefined);assert.equal(graph['15'],undefined);
 const on={'12':entry(true),'15':{class_type:'T8LLMProviderConfig',inputs:{}}};
 gateOptimizerPrompt(on);assert.deepEqual(on['12'].inputs.prompt_optimizer,['15',0]);assert.ok(on['15']);
});

test('export preserves shared providers and supports flattened subgraph node IDs',()=>{
 const graph={'scope:12':entry(false),'13':entry(true),'15':{class_type:'T8LLMProviderConfig',inputs:{}}};
 gateOptimizerPrompt(graph);assert.equal(graph['scope:12'].inputs.prompt_optimizer,undefined);assert.ok(graph['15']);
 graph['13'].inputs.project_data=JSON.stringify({settings:{prompt_optimization:false}});
 graph['20']={class_type:'OtherConsumer',inputs:{config:['15',0]}};
 gateOptimizerPrompt(graph);assert.ok(graph['15']);
});

test('full T8 and its provider follow the existing switch, including shared consumers',()=>{
 const f=fixture(),w=f.workshop(2);
 f.provider.outputs[0].links=[];f.graph.links.clear();
 const t8={id:3,type:'MiniMaxH3PromptEnhancerT8',mode:0,properties:{},inputs:[{name:'provider_config'}],outputs:[{links:[]}]};
 f.graph._nodes.push(t8);f.connect(f.provider,t8);f.connect(t8,w.n);
 syncOptimizerGate(f.graph);assert.equal(t8.mode,2);assert.equal(f.provider.mode,2);
 w.state.enabled=true;syncOptimizerGate(f.graph);assert.equal(t8.mode,0);assert.equal(f.provider.mode,0);
 w.state.enabled=false;
 const other={id:4,type:'PreviewText',inputs:[{name:'text'}]};f.graph._nodes.push(other);f.connect(t8,other);
 syncOptimizerGate(f.graph);assert.equal(t8.mode,0);assert.equal(f.provider.mode,0);
});

test('off export removes an unused full enhancer and preserves other T8 uses',()=>{
 const graph={'12':entry(false),'15':{class_type:'MiniMaxH3PromptEnhancerT8',inputs:{provider_config:['16',0]}},'16':{class_type:'T8LLMProviderConfig',inputs:{}}};
 gateOptimizerPrompt(graph);assert.equal(graph['15'],undefined);assert.equal(graph['12'].inputs.prompt_optimizer,undefined);
 const shared={'12':entry(false),'15':{class_type:'MiniMaxH3PromptEnhancerT8',inputs:{}},'17':{class_type:'Preview',inputs:{text:['15',0]}}};
 gateOptimizerPrompt(shared);assert.ok(shared['15']);
});

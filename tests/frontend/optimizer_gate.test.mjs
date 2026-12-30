import {test} from 'node:test';
import assert from 'node:assert/strict';
import {syncOptimizerGate,gateOptimizerPrompt} from '../../web/workbench/optimizer_gate.js';

test('the gate does not change another node mode',()=>{
  const provider={mode:0,properties:{}};
  syncOptimizerGate({_nodes:[provider]});
  assert.equal(provider.mode,0);
  assert.deepEqual(provider.properties,{});
});

test('queued prompt nodes stay in the graph',()=>{
  const graph={'12':{class_type:'H3DirectorWorkbench',inputs:{prompt_optimizer:['15',0]}},'15':{class_type:'MiniMaxH3PromptEnhancerT8',inputs:{}}};
  const returned=gateOptimizerPrompt(graph);
  assert.equal(returned,graph);
  assert.deepEqual(graph['12'].inputs.prompt_optimizer,['15',0]);
  assert.ok(graph['15']);
});

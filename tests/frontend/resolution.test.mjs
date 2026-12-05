import {test} from 'node:test';import assert from 'node:assert/strict';
import {RATIOS,QUALITY,resolveSize,selectedSize,referenceCanvas,referencePreset} from '../../web/workbench/resolution.js';
test('six quality choices match the local 16:9 MP selector and 32-pixel grid',()=>{
 assert.deepEqual(RATIOS,['16:9','9:16','4:3','3:4','21:9']);
 const expected=[[864,480],[1056,608],[1216,672],[1280,736],[1376,768],[1504,832]];
 QUALITY.forEach((q,i)=>{const size=resolveSize('16:9',q.mp);assert.deepEqual([size.width,size.height],expected[i]);assert.equal(q.label,String(size.height));});
});
test('all aspect choices preserve the MP preset, swap portrait, and stay aligned',()=>{
 for(const q of QUALITY)for(const ratio of [...RATIOS,'1:1']){
  const size=resolveSize(ratio,q.mp);assert.equal(size.width%32,0);assert.equal(size.height%32,0);
  assert.ok(Math.abs(size.width*size.height/(q.mp*1048576)-1)<.07);
 }
 assert.deepEqual(resolveSize('9:16',.4),{width:480,height:864});
});
test('manual dimensions invalidate stale preset metadata without resetting size',()=>{
 const p={settings:{width:1024,height:768},ui:{ratio:'custom',mp:null}};
 assert.equal(selectedSize(p).custom,true);assert.equal(selectedSize(p).ratio,'4:3');
 p.settings={width:864,height:480};p.ui={ratio:'9:16',mp:.8};const match=selectedSize(p);
 assert.equal(match.ratio,'16:9');assert.equal(match.mp,.4);assert.equal(match.custom,false);
});
test('bad saved UI hints are ignored; invalid requested sizes report errors',()=>{
 assert.equal(selectedSize({settings:{width:864,height:480},ui:{ratio:'bad',mp:999}}).mp,.4);
 for(const mp of [0,NaN,Infinity,17])assert.throws(()=>resolveSize('16:9',mp));
});
test('reference presets use source aspect or half-output on the H3 grid without changing output settings',()=>{
 const settings={width:864,height:480},original={...settings};
 assert.deepEqual(referenceCanvas('half',{},settings),{reference_width:448,reference_height:256});
 assert.deepEqual(referenceCanvas('512',{width:1080,height:1920},settings),{reference_width:288,reference_height:512});
 assert.deepEqual(referenceCanvas('768',{width:320,height:192},settings),{reference_width:320,reference_height:192});
 const fallback=referenceCanvas('512',{},settings);
 assert.deepEqual(fallback,{reference_width:512,reference_height:288});
 assert.equal(referencePreset(fallback,{},settings),'512');
 assert.equal(referencePreset({reference_width:640,reference_height:256},{},settings),'custom');
 assert.deepEqual(referenceCanvas('output',{},settings),{reference_width:0,reference_height:0});
 assert.equal(referencePreset({}, {},settings),'output');assert.deepEqual(settings,original);
});

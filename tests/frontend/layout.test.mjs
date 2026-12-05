import {test} from 'node:test';import assert from 'node:assert/strict';
import {attachLayout} from '../../web/workbench/layout.js';
function harness(){
 const pending=new Map();let next=0,height=600,dirty=0;const calls=[];
 globalThis.requestAnimationFrame=fn=>{pending.set(++next,fn);return next;};globalThis.cancelAnimationFrame=id=>pending.delete(id);
 const panel={options:{getHeight:()=>1},computeSize:()=>[860,1]};
 const node={size:[1000,1500],computeSize:()=>{throw Error('Content update must not ask the node to recompute geometry');},setSize:size=>{calls.push(size);node.size=size;}};
 const layout=attachLayout({node,panel,root:{querySelector:()=>({offsetHeight:height})},dirty:()=>dirty++});
 return {node,panel,calls,layout,set height(v){height=v;},get dirty(){return dirty;},tick(){for(const [id,fn]of pending){pending.delete(id);fn();}}};
}
test('parameter changes and large content changes never measure or write node geometry',()=>{
 const h=harness();
 for(const height of [600,300,3200,0,900,3000]){h.height=height;h.layout.resize();h.tick();assert.deepEqual(h.node.size,[1000,1500]);}
 assert.equal(h.calls.length,0);assert.equal(h.panel.computeSize,undefined);assert.equal(h.panel.options.getHeight,undefined);
 assert.deepEqual(h.panel.computeLayoutSize(),{minHeight:480,minWidth:0,maxHeight:undefined});
});
test('native layout and content refresh settle without a width/height feedback loop',()=>{
 const h=harness();h.node.size=[1000,900];
 // Native LiteGraph adds widget/value width to the reported minimum. It must
 // not receive the desired overall node width as the widget content minimum.
 for(let i=0;i<100;i++){
  h.height=i%2?2000:400;h.layout.resize();h.tick();const min=h.panel.computeLayoutSize();
  const native=[Math.max(h.node.size[0],min.minWidth+140),Math.max(h.node.size[1],min.minHeight+180)];
  assert.deepEqual(native,[1000,900]);
 }
 assert.equal(h.calls.length,0);
 h.node.size=[1200,1800];h.layout.resize();h.tick();assert.deepEqual(h.node.size,[1200,1800]);
});
test('refresh coalesces repaints, and removal cancels pending work',()=>{
 const h=harness();h.layout.resize();h.layout.resize();h.tick();assert.equal(h.dirty,1);
 h.layout.resize();h.layout.destroy();h.tick();assert.equal(h.dirty,1);assert.equal(h.calls.length,0);
});
test('DOM widget cached width follows native resize and draw without changing the outer node size',()=>{
 const h=harness();assert.equal(h.panel.width,1000);
 h.node.size=[1250,1700];h.panel.options.afterResize();assert.equal(h.panel.width,1250);
 h.panel.width=860;h.panel.options.onDraw();assert.equal(h.panel.width,1250);
 h.node.size=[950,1700];h.panel.options.afterResize();assert.equal(h.panel.width,950);
 for(let i=0;i<20;i++)h.panel.options.onDraw();
 assert.deepEqual(h.node.size,[950,1700]);assert.equal(h.calls.length,0);
});

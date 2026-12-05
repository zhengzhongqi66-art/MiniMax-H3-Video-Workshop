import {test} from 'node:test';import assert from 'node:assert/strict';
import {libraryName,segmentName,referenceSlots,moveWithinKind,assignAsset,migrateLegacyMentions} from '../../web/workbench/assets.js';
const fixture=()=>({assets:[{id:'a',kind:'image',name:'原文件甲.png'},{id:'sound',kind:'audio'},{id:'b',kind:'image',name:'原文件乙.png'},{id:'video',kind:'video',duration:32}],segments:[]});
test('library reorder changes only default order; segment reorder keeps prompt byte-for-byte',()=>{
 const p=fixture(),s={frames:328,prompt:'<Picture 1> 是人，<Picture 2> 是商品。',assignments:[{asset_id:'a'},{asset_id:'b'}]};p.segments=[s];const original=s.prompt;
 assert.equal(moveWithinKind(p.assets,'b','a',false,x=>x),true);
 assert.deepEqual(s.assignments.map(r=>r.asset_id),['a','b']);assert.equal(libraryName(p,p.assets[0]),'图片1');
 assert.equal(moveWithinKind(s.assignments,'b','a',false,r=>p.assets.find(a=>a.id===r.asset_id)),true);
 assert.deepEqual(referenceSlots(p,s).map(x=>[x.asset_id,x.ordinal]),[['b',1],['a',2]]);assert.equal(s.prompt,original);
 assert.equal(segmentName(p,s,p.assets.find(a=>a.id==='a')),'图片2');
});
test('cross-type moves are rejected and adding same reference is idempotent',()=>{
 const p=fixture(),s={frames:328,prompt:'',assignments:[]};
 assert.equal(moveWithinKind(p.assets,'a','sound',true,x=>x),false);
 assert.equal(assignAsset(p,s,'b'),true);assignAsset(p,s,'a');assert.deepEqual(s.assignments.map(x=>x.asset_id),['a','b']);
 assert.equal(assignAsset(p,s,'a'),false);assert.equal(s.assignments.length,2);
});
test('custom segment order is retained when a later asset is assigned',()=>{
 const p=fixture(),s={frames:328,custom_order:true,assignments:[{asset_id:'b'}]};assignAsset(p,s,'a');
 assert.deepEqual(s.assignments.map(x=>x.asset_id),['b','a']);
});
test('legacy hidden IDs materialize once; native prompt tags are untouched',()=>{
 const p=fixture(),s={frames:328,prompt:'@[b] uses <Picture 1>',assignments:[{asset_id:'a'},{asset_id:'b'}]};
 migrateLegacyMentions(p,s);assert.equal(s.prompt,'<Picture 2> uses <Picture 1>');
});
test('video slots reflect native 15-second windows and exclude guides',()=>{
 const p=fixture(),s={frames:838,assignments:[{asset_id:'video',mode:'edit',source_in:0,start_frame:0}]};
 assert.deepEqual(referenceSlots(p,s).map(x=>x.ordinal),[1,2,3]);
 s.assignments[0].mode='guide';assert.deepEqual(referenceSlots(p,s),[]);
});

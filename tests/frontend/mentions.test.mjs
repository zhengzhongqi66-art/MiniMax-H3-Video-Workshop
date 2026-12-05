import {test} from 'node:test';import assert from 'node:assert/strict';
import {mentionPosition} from '../../web/workbench/mentions.js';
test('mention menu follows the caret client rectangle, flips and clamps inside the viewport',()=>{
 const base={editor:{left:100,top:50,bottom:500},width:240,height:150,viewportWidth:1000,viewportHeight:700};
 assert.deepEqual(mentionPosition({...base,caret:{left:400,top:200,bottom:220}}),{left:400,top:224});
 assert.deepEqual(mentionPosition({...base,caret:{left:950,top:650,bottom:670}}),{left:752,top:496});
 const p=mentionPosition({...base,caret:null});assert.equal(p.left,108);assert.equal(p.top,82);
});

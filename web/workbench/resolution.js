export const RATIOS=['16:9','9:16','4:3','3:4','21:9'];
export const QUALITY=[{mp:.4,label:'480'},{mp:.6,label:'608'},{mp:.8,label:'672'},{mp:.9,label:'736'},{mp:1,label:'768'},{mp:1.2,label:'832'}];
// Per-material reference canvas; output dimensions and source timing stay separate.
export function referenceCanvas(mode,asset,settings){
 if(mode==='output')return {reference_width:0,reference_height:0};
 const width=mode==='half'?settings.width:Number(asset.width)||settings.width;
 const height=mode==='half'?settings.height:Number(asset.height)||settings.height;
 const scale=mode==='half'?.5:Math.min(1,Number(mode)/Math.max(width,height));
 return {reference_width:Math.max(32,Math.round(width*scale/32)*32),reference_height:Math.max(32,Math.round(height*scale/32)*32)};
}
export function referencePreset(ref,asset,settings){
 for(const mode of ['output','half','512','768']){
  const size=referenceCanvas(mode,asset,settings);
  if(size.reference_width===(ref.reference_width||0)&&size.reference_height===(ref.reference_height||0))return mode;
 }return 'custom';
}
const grid=n=>{const q=n/32,b=Math.floor(q);return (Math.abs(q-b-.5)<1e-12?b+b%2:Math.round(q))*32;};
export function resolveSize(ratio,mp){
 const [w,h]=ratio.split(':').map(Number);mp=Number(mp);
 if(!(w>0&&h>0&&Number.isFinite(mp)&&mp>=.1&&mp<=16))throw Error('比例或像素量无效');
 const scale=Math.sqrt(mp*1024*1024/(w*h));
 return {width:Math.max(64,grid(w*scale)),height:Math.max(64,grid(h*scale))};
}
export function selectedSize(project){
 const {width,height}=project.settings;
 // Preset metadata is advisory: actual width/height are the source of truth.
 const ratios=[project.ui?.ratio,...RATIOS,'1:1','2:3','3:2'].filter(r=>typeof r==='string'&&/^\d+(?:\.\d+)?:\d+(?:\.\d+)?$/.test(r));
 const mps=[project.ui?.mp,...QUALITY.map(x=>x.mp)].filter(x=>x!=null&&Number.isFinite(Number(x))&&Number(x)>=.1&&Number(x)<=16);
 if(project.ui?.ratio!=='custom')for(const ratio of new Set(ratios))for(const mp of new Set(mps)){
  const result=resolveSize(ratio,mp);if(result.width===width&&result.height===height)return {ratio,mp:Number(mp),custom:false};
 }
 const standard=[...RATIOS,'1:1','2:3','3:2'].map(r=>({r,error:Math.abs(r.split(':')[0]/r.split(':')[1]/(width/height)-1)})).sort((a,b)=>a.error-b.error)[0];
 return {ratio:standard.error<.025?standard.r:`${width}:${height}`,mp:width*height/1048576,custom:true};
}

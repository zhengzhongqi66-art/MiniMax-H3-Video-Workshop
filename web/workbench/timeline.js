// View-only scale: ruler positions and segment widths share the same frame axis.
export function timelineZoom(value){
 const scale=Number(value);
 if(!Number.isFinite(scale)||scale<=0)return 1;
 return 2**Math.min(3,Math.max(-3,Math.round(Math.log2(scale))));
}
export const timelineZoomStep=value=>Math.log2(timelineZoom(value));
export const timelineZoomFromStep=value=>timelineZoom(2**Number(value));

export function rulerMarks(frames,width,unit='seconds'){
 const total=Math.max(1,frames),pixels=Math.max(120,width);
 const target=total*80/pixels;
 let step;
 if(unit==='frames'){
  const power=10**Math.floor(Math.log10(Math.max(1,target)));
  step=[1,2,5,10].map(n=>n*power).find(n=>n>=target);
 }else{
  const steps=[1,2,3,6,12,24,48,120,240,360,720,1440,2880,7200,14400,43200,86400];
  step=steps.find(n=>n>=target)??86400*Math.ceil(target/86400);
 }
 step=Math.max(1,Math.ceil(step));
 const minor=step%4===0?step/4:step%5===0?step/5:step%2===0?step/2:step;
 const label=n=>unit==='frames'?String(n):String(Number((n/24).toFixed(3)));
 const marks=[];
 for(let frame=0;frame<total;frame+=minor){
  const major=frame%step===0;
  marks.push({frame,major,label:major&&(frame===0||(total-frame)/total*pixels>=64)?label(frame):''});
 }
 marks.push({frame:total,major:true,label:label(total)});
 return marks;
}

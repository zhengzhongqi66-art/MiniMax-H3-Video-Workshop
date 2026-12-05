// UI order is also the model's positional reference order. Never rewrite native prompt tags.
export const KINDS=['image','video','audio'];
export const KIND_NAMES={image:'图片',video:'视频',audio:'音频'};
export const REF_NAMES={image:'Picture',video:'Video',audio:'Audio'};
export function libraryName(project,asset){
 const index=project.assets.filter(a=>a.kind===asset.kind).findIndex(a=>a.id===asset.id);
 return KIND_NAMES[asset.kind]+(index+1);
}
export function referenceSlots(project,segment){
 const assets=new Map(project.assets.map(a=>[a.id,a])),counts={image:0,video:0,audio:0};
 const slots=[];
 for(const ref of segment.assignments){
  const a=assets.get(ref.asset_id);if(!a)continue;
  let length=1;
  if(a.kind==='video'){
   if((ref.mode||'edit')!=='edit')continue;
   const duration=segment.frames/24,source=Number(ref.source_in||0);
   const available=Math.max(0,Number(a.duration||duration)-source);
   const clip=ref.source_out!=null?Number(ref.source_out)-source:Math.min(available,duration);
   let remain=Math.min(clip,duration-Number(ref.start_frame||0)/24);length=0;
   while(remain>=5/24){length++;remain-=Math.min(15,remain);}
  }
  for(let part=0;part<length;part++)slots.push({asset_id:a.id,kind:a.kind,ordinal:++counts[a.kind],part,tag:`<${REF_NAMES[a.kind]} ${counts[a.kind]}>`});
 }
 return slots;
}
export function segmentName(project,segment,asset){
 const refs=segment.assignments.filter(r=>project.assets.find(a=>a.id===r.asset_id)?.kind===asset.kind);
 return KIND_NAMES[asset.kind]+(refs.findIndex(r=>r.asset_id===asset.id)+1);
}
export function referenceBadge(project,segment,asset){
 const slots=referenceSlots(project,segment).filter(x=>x.asset_id===asset.id);
 if(slots.length)return slots.map(x=>x.tag).join(' ');
 const ref=segment.assignments.find(r=>r.asset_id===asset.id);
 return asset.kind==='video'?(ref?.mode==='boundary'?'固定边界':'固定引导'):'';
}
export function moveWithinKind(items,id,target,after,assetFor){
 const from=items.find(x=>assetFor(x)?.id===id),to=items.find(x=>assetFor(x)?.id===target);
 if(!from||!to||id===target||assetFor(from).kind!==assetFor(to).kind)return false;
 const kind=assetFor(from).kind,positions=[];
 items.forEach((x,i)=>{if(assetFor(x)?.kind===kind)positions.push(i);});
 const values=positions.map(i=>items[i]).filter(x=>assetFor(x).id!==id);
 const at=values.findIndex(x=>assetFor(x).id===target);values.splice(at+(after?1:0),0,from);
 positions.forEach((position,i)=>{items[position]=values[i];});return true;
}
export function assignAsset(project,segment,id){
 const a=project.assets.find(a=>a.id===id);if(!a||segment.assignments.some(r=>r.asset_id===id))return false;
 const ref={asset_id:id,source_in:0,start_frame:0,mode:'edit',fit:'fit'};
 if(!segment.custom_order){
  const position=project.assets.findIndex(x=>x.id===id);
  const at=segment.assignments.findIndex(r=>project.assets.findIndex(x=>x.id===r.asset_id)>position);
  if(at>=0){segment.assignments.splice(at,0,ref);return true;}
 }
 segment.assignments.push(ref);return true;
}
export function migrateLegacyMentions(project,segment){
 // Old hidden @id tokens become positional tags once, before the user reorders cards.
 const slots=referenceSlots(project,segment);
 segment.prompt=segment.prompt.replace(/@\[([^\]]+)\]/g,(text,id)=>slots.find(x=>x.asset_id===id)?.tag||text);
}
export function hasVideoSoundtrack(project){
 const ids=new Set(project.segments.flatMap(s=>s.assignments.map(r=>r.asset_id)));
 return project.assets.some(a=>ids.has(a.id)&&a.kind==='video'&&a.has_audio);
}
export function audioSourceIssue(project){
 if(project.audio.mode!=='original')return '';
 const source=project.assets.find(a=>a.id===project.audio.master);
 if(project.audio.master&&!source)return '锁定来源已失效，请重新选择。';
 if(source&&(source.kind==='image'||(source.kind==='video'&&!source.has_audio)))return '锁定来源需要音频或带原声的视频。';
 if(!source&&!hasVideoSoundtrack(project))return '请在“锁定来源”选择音频；素材库中的音频不会自动成为锁定主轨。';
 return '';
}

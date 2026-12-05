// Comfy owns the widget slot. Content never writes back into node geometry.
export function attachLayout({node,panel,root,dirty}){
 let frame=0,disposed=false;
 delete panel.computeSize;panel.options??={};
 // LiteGraph adds its own widget/value width to minWidth. A content width here
 // makes native minimum size larger than the DOM pane and triggers resizing.
 panel.computeLayoutSize=()=>({minHeight:480,minWidth:0,maxHeight:undefined});
 panel.options.getMinHeight=()=>480;
 delete panel.options.getHeight;delete panel.options.getMaxHeight;
 // The native DOM widget caches its own width separately from node.size.
 // Match the reference director: keep that width current on draw and resize.
 const syncWidth=()=>{const width=node.size?.[0];if(width>0&&panel.width!==width)panel.width=width;};
 panel.options.onDraw=syncWidth;
 panel.options.afterResize=syncWidth;
 syncWidth();
 function resize(){
  if(frame||disposed)return;
  frame=requestAnimationFrame(()=>{
   frame=0;if(disposed)return;
   dirty();
  });
 }
 return {resize,destroy(){disposed=true;cancelAnimationFrame(frame);frame=0;}};
}

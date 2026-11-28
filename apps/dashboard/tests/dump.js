const path=require('path');
const scene = require(path.resolve(process.argv[2]||'./out','officeScene.js'));
const T = parseFloat(process.argv[3]||'0');
let seed=12345; const rand=()=>{seed=(seed*1664525+1013904223)%4294967296; return seed/4294967296;};
const s = scene.buildOfficeScene({onSelect(){},onEmployeeSelect(){},getActive:()=>process.argv[4]||'',random:rand});
// advance simulation in small steps so employees may wander
for(let t=0;t<=T;t+=0.1) s.update(t);
const ops=[];
function walk(n,tx,ty,sx,sy,alpha){
  if(!n.visible) return;
  const px=n.pivot.x, py=n.pivot.y;
  const ntx=tx+(n.position.x-px*n.scale.x)*sx, nty=ty+(n.position.y-py*n.scale.y)*sy;
  const nsx=sx*n.scale.x, nsy=sy*n.scale.y, na=alpha*(n.alpha??1);
  if(n.ops){ for(const o of n.ops){ if(!o.shape) continue; ops.push({o,tx:ntx,ty:nty,sx:nsx,sy:nsy,a:na,tint:n.tint}); } }
  if(n.text!==undefined){ ops.push({text:n.text,tx:ntx,ty:nty,a:na}); }
  let kids=n.children;
  if(n.sortableChildren) kids=kids.map((k,i)=>[k,i]).sort((a,b)=>(a[0].zIndex-b[0].zIndex)||(a[1]-b[1])).map(x=>x[0]);
  for(const k of kids) walk(k,ntx,nty,nsx,nsy,na);
}
walk(s.world,0,0,1,1,1);
const out=ops.map(e=>{
  if(e.text!==undefined) return {text:e.text};
  const sh=e.o.shape; let shape;
  if(sh.t==='poly'){ const p=[]; for(let i=0;i<sh.pts.length;i+=2){p.push(e.tx+sh.pts[i]*e.sx, e.ty+sh.pts[i+1]*e.sy);} shape={t:'poly',pts:p}; }
  else shape={t:'ell',x:e.tx+sh.x*e.sx,y:e.ty+sh.y*e.sy,rx:sh.rx*Math.abs(e.sx),ry:sh.ry*Math.abs(e.sy)};
  return {kind:e.o.kind,shape,color:e.o.color,alpha:e.o.alpha*e.a,width:e.o.width};
}).filter(e=>!e.text);
require('fs').writeFileSync(process.argv[5]||'ops.json',JSON.stringify({ops:out,bounds:scene.BOUNDS}));
console.log('ops',out.length);

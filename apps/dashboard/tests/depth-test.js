// Counts frames where a walker is drawn on the WRONG side of a desk, using the standard
// isometric rule for axis-aligned boxes (in front if gx>=x1 or gy>=y1; behind if gx<=x0 or gy<=y0).
const path=require('path');
const scene=require(path.resolve(process.argv[2]||'./out','officeScene.js'));
const {STATIONS,__nav}=scene;
const solids=[...STATIONS.map(d=>({id:d.id,x0:d.x0,y0:d.y0,x1:d.x0+d.wx,y1:d.y0+d.wy,z:null})),...__nav.PROP_BOXES.map((b,i)=>({id:'prop'+i,...b,z:(b.x1+b.y1)*12}))];
const inv=(x,y)=>({gx:(y/12+x/24)/2,gy:(y/12-x/24)/2});
let bad=0,checked=0,examples=[];
for(let seed=1;seed<=12;seed++){
  let st=seed*7919; const rand=()=>{st=(st*1664525+1013904223)%4294967296;return st/4294967296;};
  const s=scene.buildOfficeScene({onSelect(){},onEmployeeSelect(){},getActive:()=>'',random:rand});
  const entities=s.world.children[1];
  for(let t=0;t<=600;t+=0.1){
    s.update(t);
    const stations={}; for(const c of entities.children) if(c.label&&c.label.endsWith('-station')) stations[c.label.replace('-station','')]=c;
    for(const w of entities.children){
      if(!w.label||!w.label.endsWith('-employee'))continue;
      const g=inv(w.position.x,w.position.y);
      for(const d of solids){
        const x1=d.x1,y1=d.y1;
        const E=0.03; const front=(g.gx>=x1-E||g.gy>=y1-E), behind=(g.gx<=d.x0+E||g.gy<=d.y0+E);
        if(front===behind) continue; // ambiguous or inside: no strict requirement
        // only matters if their screen areas can overlap: within ~2 tiles
        if(g.gx<d.x0-2||g.gx>x1+2||g.gy<d.y0-2||g.gy>y1+2) continue;
        checked++;
        const sz=d.z!==null?d.z:stations[d.id].zIndex;
        if(front&&!(w.zIndex>sz)||behind&&!(w.zIndex<sz)){bad++; if(examples.length<3)examples.push({walker:w.label,desk:d.id,gx:+g.gx.toFixed(2),gy:+g.gy.toFixed(2),wz:w.zIndex,deskz:sz,should:front?'front':'behind'});}
      }
    }
  }
}
console.log('depth checks:',checked,' wrong-side:',bad); if(examples.length)console.log(examples);
process.exit(bad?1:0);

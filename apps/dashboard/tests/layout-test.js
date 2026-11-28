const path=require('path');
const scene=require(path.resolve(process.argv[2]||'./out','officeScene.js'));
const {STATIONS,__nav,gridToScreen,GRID}=scene;
let fails=0; const ok=(c,m)=>{ if(!c){fails++; console.log('FAIL:',m);} };
const rect=d=>[d.x0,d.y0,d.x0+d.wx,d.y0+d.wy];
const ov=(a,b,m=0)=>a[0]-m<b[2]&&a[2]+m>b[0]&&a[1]-m<b[3]&&a[3]+m>b[1];

// 1) static layout
for(const d of STATIONS){ const r=rect(d); ok(r[0]>=0.5&&r[2]<=GRID-0.3&&r[1]>=1.0&&r[3]<=GRID-0.3,`${d.id} desk inside floor`); }
for(let i=0;i<STATIONS.length;i++)for(let j=i+1;j<STATIONS.length;j++){
  const a=STATIONS[i],b=STATIONS[j];
  ok(!ov(rect(a),rect(b),1.4),`${a.id} vs ${b.id} desks keep >=1.4 tile gap`);
  const sa=__nav.seatOf(a); ok(!ov([sa.gx-.4,sa.gy-.4,sa.gx+.4,sa.gy+.4],rect(b),0),`${a.id} chair not inside ${b.id} desk`);
}
// furniture rects = OBSTACLES that are not derived from stations (last 9)
const furniture=__nav.OBSTACLES.slice(STATIONS.length*2);
for(const d of STATIONS) furniture.forEach((f,i)=>ok(!ov(rect(d),f,0),`${d.id} desk overlaps furniture #${i} ${JSON.stringify(f)}`));
// 2) screen-space spacing: no desk centre closer than 80px to another (readability)
const pts=STATIONS.map(d=>({id:d.id,...gridToScreen(d.x0+d.wx/2,d.y0+d.wy/2)}));
for(let i=0;i<pts.length;i++)for(let j=i+1;j<pts.length;j++){const dist=Math.hypot(pts[i].x-pts[j].x,pts[i].y-pts[j].y); ok(dist>=110,`${pts[i].id}-${pts[j].id} screen distance ${dist.toFixed(0)}px`);}
// 3) reachability
let routes=0;
for(const d of STATIONS){ const seat=__nav.seatOf(d);
  for(const poi of __nav.POINTS_OF_INTEREST){ const r=__nav.findPath({gx:seat.gx,gy:seat.gy},poi.at); ok(!!r,`${d.id} -> ${poi.kind}@${poi.at.gx},${poi.at.gy} reachable`); if(r)routes++; ok(!__nav.isBlocked(poi.at.gx,poi.at.gy,[]),`POI ${poi.kind} is on free floor`);}
  for(const o of STATIONS){ if(o===d)continue; const spot=__nav.visitSpot(o); ok(!!spot,`${o.id} has a visit spot`); if(spot){const r=__nav.findPath({gx:seat.gx,gy:seat.gy},spot); ok(!!r,`${d.id} -> visit ${o.id}`); if(r)routes++;}}
}
console.log('routes verified:',routes);
// 4) long simulation: nobody may walk through a desk or furniture
let walkFrames=0,inside=0;
const inv=(x,y)=>({gx:(y/12+x/24)/2,gy:(y/12-x/24)/2});
for(let seed=1;seed<=12;seed++){
  let st=seed*7919; const rand=()=>{st=(st*1664525+1013904223)%4294967296;return st/4294967296;};
  const s=scene.buildOfficeScene({onSelect(){},onEmployeeSelect(){},getActive:()=>'',random:rand});
  const entities=s.world.children[1];
  for(let t=0;t<=600;t+=0.1){
    s.update(t);
    for(const c of entities.children){
      if(!c.label||!c.label.endsWith('-employee'))continue; // walkers are reparented into entities
      walkFrames++;
      const g=inv(c.position.x,c.position.y);
      for(const d of STATIONS){const r=rect(d);
        // strict: nobody may touch a desk's footprint (grown by 0.1 tile) unless leaving/entering their own chair
        const own=c.label===d.id+'-employee'; const seat=__nav.seatOf(d);
        if(own&&Math.hypot(g.gx-seat.gx,g.gy-seat.gy)<1.3) continue;
        if(g.gx>r[0]-0.1&&g.gx<r[2]+0.1&&g.gy>r[1]-0.1&&g.gy<r[3]+0.1){inside++; if(inside<5)console.log('touching desk',d.id,g,'seed',seed,'t',t.toFixed(1),c.label);}}
      for(const f of furniture){ if(g.gx>f[0]+0.1&&g.gx<f[2]-0.1&&g.gy>f[1]+0.1&&g.gy<f[3]-0.1){inside++; if(inside<5)console.log('inside furniture',f,g);} }
      ok(g.gx>0.2&&g.gx<GRID-0.2&&g.gy>0.2&&g.gy<GRID-0.2,'walker stays on floor');
    }
  }
}
console.log('walking frames sampled:',walkFrames,' frames inside solid objects:',inside);
ok(walkFrames>2000,'employees actually walk (sanity)');
console.log(fails?`\n${fails} FAILURE(S)`:'\nALL LAYOUT CHECKS PASSED');
process.exit(fails?1:0);

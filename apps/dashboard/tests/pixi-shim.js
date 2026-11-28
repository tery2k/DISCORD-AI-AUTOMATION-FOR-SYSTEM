// Minimal PixiJS v8 stand-in that RECORDS draw calls (for offline preview only)
class Container {
  constructor(){ this.children=[]; this.position={x:0,y:0,set(x,y){this.x=x;this.y=y;}}; this.scale={x:1,y:1,set(x,y){this.x=x;this.y=(y===undefined?x:y);}}; this.pivot={x:0,y:0,set(x,y){this.x=x;this.y=y;}}; this.visible=true; this.alpha=1; this.zIndex=0; this.sortableChildren=false; this._on={}; this.tint=0xffffff; }
  get x(){return this.position.x} set x(v){this.position.x=v}
  get y(){return this.position.y} set y(v){this.position.y=v}
  addChild(...c){ c.forEach(k=>{ if(k.parent) k.parent.removeChild(k); k.parent=this; this.children.push(k);}); return c[0]; }
  addChildAt(c,i){ if(c.parent) c.parent.removeChild(c); c.parent=this; this.children.splice(i,0,c); return c; }
  removeChild(c){ const i=this.children.indexOf(c); if(i>=0) this.children.splice(i,1); c.parent=null; }
  on(ev,fn){ (this._on[ev]||(this._on[ev]=[])).push(fn); return this; }
}
class Graphics extends Container {
  constructor(){ super(); this.ops=[]; this.cur=null; }
  _shape(s){ this.cur=s; return this; }
  poly(pts){ return this._shape({t:'poly',pts:Array.from(pts)}); }
  rect(x,y,w,h){ return this._shape({t:'poly',pts:[x,y,x+w,y,x+w,y+h,x,y+h]}); }
  ellipse(x,y,rx,ry){ return this._shape({t:'ell',x,y,rx,ry}); }
  circle(x,y,r){ return this._shape({t:'ell',x,y,rx:r,ry:r}); }
  fill(s){ const o=typeof s==='number'?{color:s}:s; this.ops.push({kind:'fill',shape:this.cur,color:o.color,alpha:o.alpha??1}); return this; }
  stroke(s){ this.ops.push({kind:'stroke',shape:this.cur,color:s.color,width:s.width||1,alpha:s.alpha??1}); return this; }
  clear(){ this.ops=[]; this.cur=null; return this; }
}
class Text extends Container {
  constructor(o){ super(); this.text=o.text; this.style=o.style||{}; this.anchor={set(){}}; this.width=(o.text.length)*8; }
}
class Polygon { constructor(p){ this.points=p; } }
class Rectangle { constructor(x,y,w,h){ Object.assign(this,{x,y,w,h}); } }
module.exports = { Container, Graphics, Text, Polygon, Rectangle };

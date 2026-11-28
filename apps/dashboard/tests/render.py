import json,sys
from PIL import Image,ImageDraw
src,dst=sys.argv[1],sys.argv[2]
S=int(sys.argv[3]) if len(sys.argv)>3 else 2
d=json.load(open(src)); ops=d['ops']
W,H=700,500; OX,OY=W/2,70   # world origin placement
img=Image.new('RGBA',(W*S,H*S),(0x20,0x26,0x40,255))
dr=ImageDraw.Draw(img)
def col(c,a=1): return ((c>>16)&255,(c>>8)&255,c&255,int(255*a))
def T(x,y): return ((x+OX)*S,(y+OY)*S)
for o in ops:
    sh=o['shape']; a=o['alpha']
    target=dr; layer=None
    if a<0.999:
        layer=Image.new('RGBA',img.size,(0,0,0,0)); target=ImageDraw.Draw(layer)
    if sh['t']=='poly':
        pts=[T(sh['pts'][i],sh['pts'][i+1]) for i in range(0,len(sh['pts']),2)]
        if o['kind']=='fill': target.polygon(pts,fill=col(o['color'],a))
        else:
            target.line(pts+[pts[0]],fill=col(o['color'],a),width=max(1,int(o['width']*S)),joint='curve')
    else:
        x,y=T(sh['x'],sh['y']); rx,ry=sh['rx']*S,sh['ry']*S
        box=[x-rx,y-ry,x+rx,y+ry]
        if o['kind']=='fill': target.ellipse(box,fill=col(o['color'],a))
        else: target.ellipse(box,outline=col(o['color'],a),width=max(1,int(o['width']*S)))
    if layer is not None:
        img=Image.alpha_composite(img,layer); dr=ImageDraw.Draw(img)
img.convert('RGB').save(dst)
print('saved',dst,img.size)

# splits parts by colour, builds the plates with inlaid lettering, writes STL + colour 3MF
import trimesh,numpy as np,re,os,zipfile,shutil,sys
from shapely.geometry import Polygon,box as sbox,MultiPolygon
from shapely.ops import unary_union
from shapely import affinity as AF
from matplotlib.textpath import TextPath
from matplotlib.font_manager import FontProperties
V='build/dock/'; O='build/color/'; shutil.rmtree(O,ignore_errors=True); os.makedirs(O+'stl')
FP=FontProperties(fname='/usr/share/fonts/truetype/google-fonts/Poppins-Bold.ttf')
W,D,BD=3,180,1.6; INL=.6
s=open('cad/scripts/keyglow_dock.py').read(); exec(re.search(r'^BADGES=.*$',s,re.M).group()); exec(re.search(r'^LWIN=.*$',s,re.M).group()); exec(re.search(r'^LMUL=.*$',s,re.M).group())
bl=lambda a,b,op:getattr(trimesh.boolean,op)([a,b],engine='manifold')
def text(t,cap,cx,cy,sp=.06,align='c'):
    x=0; g=[]
    for ch in t:
        if ch=='<' or ch=='>':
            p=Polygon([(0,.5),(.62,1),(.62,0)]); p=p if ch=='<' else AF.scale(p,-1,1,origin=(.31,.5)); g.append(AF.translate(AF.scale(p,cap*.8,cap*.8,origin=(0,0)),x,cap*.1)); x+=cap*.62*.8+cap*sp; continue
        if ch==' ': x+=cap*.45; continue
        tp=TextPath((0,0),ch,size=100,prop=FP); H=TextPath((0,0),'H',size=100,prop=FP).get_extents().height; k=cap/H
        P=Polygon()
        for q in tp.to_polygons(closed_only=True):
            if len(q)>3: P=P.symmetric_difference(Polygon(q).buffer(0))
        if not P.is_empty: g.append(AF.translate(AF.scale(P,k,k,origin=(0,0)),x,0)); x+=P.bounds[2]*k+cap*sp*1.6
        else: x+=cap*.45
    G=unary_union(g); b=G.bounds; return AF.translate(G,cx-(b[0]+b[2])/2 if align=='c' else cx-b[0],cy-cap/2)
def ext(P,z0,z1):
    P=P if isinstance(P,MultiPolygon) else MultiPolygon([P]); m=[trimesh.creation.extrude_polygon(p,z1-z0) for p in P.geoms if p.area>.01]; m=trimesh.util.concatenate(m) if len(m)>1 else m[0]; m.apply_translation((0,0,z0)); return m
def plate(n,sd,a,b,z0,z1,px,pz,fit=.12,win=None):
    """local frame: u along the wall (as read), v up, w = depth from the visible face"""
    mir=(lambda x:x) if sd=='F' else (lambda x:-x)
    u0,u1=sorted((mir(a),mir(b))); c=fit
    # body: top edge bevelled
    pts=[(z0+c,0),(z1-c*1.4,0),(z1-BD-c*1.4,BD-.1),(z0+c,BD-.1)]
    v=np.array([(u,q[0],q[1]) for u in(u0+c,u1-c) for q in pts]); m=trimesh.convex.convex_hull(v)
    add=[]
    for x in px:
        A=np.pi/6; r=2.15; add.append(ext(Polygon([(mir(x)+r*np.cos(A+i*np.pi/3),pz+r*np.sin(A+i*np.pi/3)) for i in range(6)]),BD-.5,BD+(2.7 if n!='computer' else 1.4)))
    for t in((z0+z1-BD)/2-3,(z0+z1-BD)/2+3) if z1-z0>15 else((z0+z1-BD)/2,):                      # crush ribs at both ends
        for e,d in((u0,1),(u1,-1)): add.append(ext(Polygon([(e+d*1.5,t-.5),(e+d*1.5,t+.5),(e-d*.08,t+.25),(e-d*.08,t-.25)]),.6,BD-.1))
    if win:                                                            # frame that plugs into the wall window, with small crush bumps
        a0,a1,b0,b1=win[0]+.12,win[1]-.12,win[2]+.12,win[3]-.12; fr=sbox(a0,b0,a1,b1).difference(sbox(a0+1.2,b0+1.2,a1-1.2,b1-1.2))
        fr=fr.difference(unary_union([sbox(x-1,0,x+1,50) for x in LMUL]))
        add.append(ext(fr,BD-.4,BD+1.4))
        for x in ([31,52,73,92] if a1-a0>40 else [93]):
            for zz,d in((b0,-1),(b1,1)): add.append(ext(Polygon([(x-.7,zz-d*.5),(x+.7,zz-d*.5),(x+.35,zz+d*.24),(x-.35,zz+d*.24)]),BD,BD+1.4))
    m=trimesh.boolean.union([m]+add,engine='manifold')
    return m,(u0,u1)
def world(m,sd):  # local -> dock coordinates
    T=np.array([[1,0,0,0],[0,0,1,-W],[0,1,0,0],[0,0,0,1.]]) if sd=='F' else np.array([[-1,0,0,0],[0,0,-1,D+W],[0,1,0,0],[0,0,0,1.]])
    m=m.copy(); v=trimesh.transform_points(m.vertices,T); f=m.faces if np.linalg.det(T[:3,:3])>0 else m.faces[:,::-1]; return trimesh.Trimesh(v,f)
def bed(m):   # local -> face down on the bed (mirrors u so the face reads correctly from outside)
    v=m.vertices*[-1,1,1]; return trimesh.Trimesh(v,m.faces[:,::-1])
def chk(g):
    print('gap between words',round(g[0].distance(g[1]),1)); assert g[0].distance(g[1])>3; return unary_union(g)
INK={'logo':lambda u0,u1,z0,z1:dict(white=text('KEYGLOW',10.2,u0+9.5,(z0+z1-1)/2,align='l'),red=sbox(u0+3.2,z0+3,u0+6.2,z1-4)),
 'ports':lambda u0,u1,z0,z1:dict(charcoal=chk([text('< PIANO',3.3,u0+2,(z0+z1-.6)/2,align='l'),(lambda g:AF.translate(g,u1-2-g.bounds[2],0))(text('CHARGE >',3.3,0,(z0+z1-.6)/2,align='l'))])),
 'computer':lambda u0,u1,z0,z1:dict(charcoal=text('COMPUTER',4.3,(u0+u1)/2,(z0+z1-.6)/2))}
BASE=dict(logo='charcoal',ports='white',computer='white'); PARTS={}; WORLD={}
for q in BADGES:
    n,sd=q[0],q[1]; m,(u0,u1)=plate(*q,win=LWIN if q[0]=='logo' else None); P={}; dp=BD-.1 if n=='logo' else INL   # logo lettering goes right through so it can glow
    for col,g in INK[n](u0,u1,q[4],q[5]).items():
        print(n,col,'ink bounds',np.round(g.bounds,1),'plate',u0,u1); assert g.bounds[0]>u0+1.5 and g.bounds[2]<u1-1.5
        k=ext(g,-.0,dp); m=bl(m,ext(g,-.5,dp+.0),'difference'); P[col]=k
    print(n,'thin strokes lost at 0.42 mm line: %.1f%%'%max(100*(1-g.buffer(-.21).buffer(.215).area/g.area) for g in INK[n](u0,u1,q[4],q[5]).values()))
    P={BASE[n]:m,**P}; PARTS['plate_'+n]={c:bed(x) for c,x in P.items()}; WORLD[n]={c:world(x,sd) for c,x in P.items()}
def stripe(f):
    m=trimesh.load(V+f+'.stl'); off=0 if 'tub' in f else 36   # deck prints with its underside at z=36
    r=trimesh.creation.box(bounds=[(-50,-50,4.999-off),(400,300,7.8-off)]); p=bl(m,r,'intersection'); p=trimesh.util.concatenate([b for b in p.split(only_watertight=False) if abs(b.volume)>.05]); return dict(charcoal=bl(m,r,'difference'),red=p)
Ld=lambda n:trimesh.load(V+n+'.stl')
def Tub(k):   # back to dock coordinates
    m=Ld('1_tub_left' if k=='L' else '2_tub_right'); m.apply_translation(np.array([-W-7.6 if k=='L' else 190.1,-W,0])-m.bounds[0]); return m
PARTS.update(box_left=stripe('1_tub_left'),box_right=stripe('2_tub_right'),deck_right=dict(charcoal=Ld('5_deck_right')),deck_left=dict(charcoal=Ld('4_deck_left')),clamp_left=dict(red=Ld('6_led_holder_left')),clamp_right=dict(red=Ld('7_led_holder_right')))
for i in range(4): PARTS['key_%d'%(i+1)]=dict(red=Ld('3_key_snug'))
for k,(n,l) in enumerate((('bank_1','short'),('bank_2','short'),('bank_3','short'),('ctl_4','medium'),('ctl_5','medium'),('hub_6','long'),('hub_7','long'))): PARTS['peg_%s_%d'%(l,k+1)]=dict(charcoal=Ld('9_peg_'+n))
# fit test for the plates: slice of the front wall + matching end of the logo plate
wl=bl(Tub('L'),trimesh.creation.box(bounds=[(80,-4,-1),(114,9,40)]),'intersection'); wl=max(wl.split(),key=lambda m:m.volume)
q=('t','F',86,103,11,33,(),21.5); tb,_=plate(*q,win=(88.2,LWIN[1],LWIN[2],LWIN[3])); PARTS['test_plate']=dict(charcoal=bed(tb)); PARTS['test_plate_wall']=dict(charcoal=wl)
for n in('test_controller_bay','test_snap_wall','test_snap_deck','test_hub_clip','test_key_left','test_key_right','test_holder_socket'): PARTS[n]=dict(charcoal=Ld('0_'+n))
for n in('loose','snug','tight'): PARTS['test_key_'+n]=dict(charcoal=Ld('3_key_'+n))
for n,p in PARTS.items():
    for c,m in p.items():
        if not m.is_watertight: print('NOT WATERTIGHT',n,c)
HEX=dict(charcoal='#2B2D31FF',red='#F5607FFF',white='#F2F2F0FF'); CI=dict(charcoal=0,red=1,white=2)
def write3mf(path,items):
    """items: (part name, rot deg, x, y). standard 3MF, one colour per sub-part"""
    res=[];build=[];oid=2; ms=[]
    for n,a,x,y in items:
        R=trimesh.transformations.rotation_matrix(np.radians(a),[0,0,1]); P={c:m.copy() for c,m in PARTS[n].items()}
        for m in P.values(): m.apply_transform(R)
        lo=np.min([m.bounds[0] for m in P.values()],0); [m.apply_translation(-lo+[x,y,0]) for m in P.values()]; ms.append((n,P))
    lo=np.min([m.bounds[0] for _,P in ms for m in P.values()],0);hi=np.max([m.bounds[1] for _,P in ms for m in P.values()],0); sh=[128-(lo[0]+hi[0])/2,128-(lo[1]+hi[1])/2,0]
    [m.apply_translation(sh) for _,P in ms for m in P.values()]
    for i,(n,P) in enumerate(ms):
        for n2,P2 in ms[:i]:
            A=trimesh.util.concatenate(list(P.values())).bounds;B=trimesh.util.concatenate(list(P2.values())).bounds; g=np.maximum(A[0]-B[1],B[0]-A[1])[:2].max()
            if g<4: print('  close',os.path.basename(path),n,n2,round(g,1))
        ids=[]
        for c,m in P.items():
            m.merge_vertices()
            v=''.join('<vertex x="%.5f" y="%.5f" z="%.5f"/>'%tuple(q) for q in m.vertices); t=''.join('<triangle v1="%d" v2="%d" v3="%d"/>'%tuple(q) for q in m.faces)
            res.append('<object id="%d" type="model" name="%s" pid="1" pindex="%d"><mesh><vertices>%s</vertices><triangles>%s</triangles></mesh></object>'%(oid,n+' '+{'red':'PINK'}.get(c,c.upper()),CI[c],v,t)); ids.append(oid); oid+=1
        if len(ids)>1: res.append('<object id="%d" type="model" name="%s"><components>%s</components></object>'%(oid,n,''.join('<component objectid="%d"/>'%k for k in ids))); build.append(oid); oid+=1
        else: build+=ids
    X='<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:m="http://schemas.microsoft.com/3dmanufacturing/material/2015/02"><metadata name="Title">KeyGlow dock</metadata><resources><m:colorgroup id="1">'+''.join('<m:color color="%s"/>'%HEX[c] for c in CI)+'</m:colorgroup>'+''.join(res)+'</resources><build>'+''.join('<item objectid="%d"/>'%i for i in build)+'</build></model>'
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr('_rels/.rels','<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        z.writestr('3D/3dmodel.model',X)
    print(os.path.basename(path),(hi-lo).round(1)); return ms
PL={'0_fit_tests':[('test_controller_bay',0,0,0),('test_snap_wall',0,95,0),('test_snap_deck',0,95,20),('test_hub_clip',0,95,45),('test_key_left',0,0,134),('test_key_right',0,27,134),('test_key_loose',90,54,134),('test_key_snug',90,79,134),('test_key_tight',90,104,134),('test_holder_socket',90,95,75),('test_plate_wall',0,150,0),('test_plate',0,150,24)],
'1_box_left':[('box_left',0,0,0)],'2_box_right':[('box_right',0,0,0)],'3_deck_right':[('deck_right',0,0,0)],
'4_deck_left_and_pegs':[('deck_left',0,0,0)]+[(n,0,140+(k%3)*23,k//3*23) for k,n in enumerate(p for p in PARTS if p.startswith('peg'))],
'5_red_parts':[('clamp_right',90,0,0),('clamp_left',90,55,0),('key_1',0,0,95),('key_2',0,33,95),('key_3',0,66,95),('key_4',0,99,95)],
'6_logo_and_labels':[('plate_logo',0,0,0),('plate_ports',0,0,32),('plate_computer',0,60,32)]}
for n,it in PL.items(): write3mf(O+n+'.3mf',it)
for n,p in PARTS.items():
    for c,m in p.items(): m.export(O+'stl/%s__%s.stl'%(n,c))
for n,p in WORLD.items():
    for c,m in p.items(): m.export('build/label_%s__%s.stl'%(n,c))
# plates against the box
TL,TR=Tub('L'),Tub('R')
for n,p in WORLD.items():
    m=trimesh.util.concatenate(list(p.values())); base=p[BASE[n]]
    for k,t in(('left',TL),('right',TR)):
        i=bl(base,t,'intersection'); print(n,'overlap with box',k,round(i.volume,2),'mm3 (press fit)', 'bounds',np.round(m.bounds,1).tolist() if k=='left' else '')
print('changed colour volumes', {k:{c:round(m.volume/1000,1) for c,m in p.items()} for k,p in PARTS.items() if len(p)>1})

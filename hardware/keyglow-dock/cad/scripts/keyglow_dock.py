"""KeyGlow keyboard dock v3 (snap-together, screws optional). Blender 5.x: open in the Scripting tab, or: python keyglow_dock_v3.py
mm. Origin = inside front-left corner. +X = player's right, +Y = rear, +Z = up. Edit COMPONENTS / CASE and re-run."""
import bpy, bmesh, math, os, sys
from mathutils import Vector
OUT = os.environ.get("DOCK_OUT", os.path.join("build","dock"))
os.makedirs(OUT, exist_ok=True)
# ---------------- COMPONENTS (owner's measurements unless noted) ----------------
KB_L, KB_D, KB_HF, KB_HR = 317, 178, 34.3, 44   # published plan size; body height front (flat to y=86) / rear, from Akai's side photos
FOOT_D, FEET = 18, [(17.8,20.5),(21.7,161.2),(301.2,20.5),(297.3,161.2)]   # holes for the 12 mm rubber feet (square-on photos, +-1.5)
BANK_L, BANK_W, BANK_T, BANK_BTN = 142.3, 72.7, 28.3, 15   # measured at the widest points; edges are curved
CTL_W, CTL_LEN, CTL_H, CTL_TAB = 75, 75, 18, 9
CTL_DC = 60.5                            # DC jack centre from the mic end (photo)
NECK_D, HEAD_D, NECK_EDGE, TAB_T = 3.4, 7.0, 2.9, 2   # hook for the open 4 mm slot in the tab; slide-in travel 7 mm
HUB_L, HUB_W, HUB_H = 100, 30, 10
STRIP_WL, STRIP_HL = 12.0, 3.7            # flexible LED strip along the keys (measured)
STRIP_WR, STRIP_HR, STRIP_BL = 14.2, 5.7, 11.3   # bump at the wire end, right side (measured)
STRIP_C = 94.3                           # strip centre line: fills the gap between the keys (end y=85.6) and the pads (start y=102.5)
STRIP_Y = 88
# ---------------- CASE ----------------
L, D, W, FL = 319, 180, 3, 4
LEDGE_Z, LEDGE, DECK, RIM = 36, 6, 4, 6
TOP = LEDGE_Z+DECK+RIM
SEAM, DSEAM = 190, 125
BX, BY = 6, 5.5; BPL, BPW = BANK_L+1.3, BANK_W+.9
HX, HY = 140, D-HUB_L-.5
CX, CY = 203, 19
AX, AY0, AY1, AW = CX+CTL_W+1, 16, 66, 2.4
KB_SCREWS = [(26.2,88),(116,88),(207.1,88),(302.4,88),(207.2,49.8),(302.6,49.8)]; KB_HOLE = 7
BOLT = 5.5
# ---------------- helpers ----------------
for o in list(bpy.data.objects): bpy.data.objects.remove(o, do_unlink=True)
sc = bpy.context.scene
sc.unit_settings.system='METRIC'; sc.unit_settings.scale_length=0.001; sc.unit_settings.length_unit='MILLIMETERS'
def coll(n):
    c = bpy.data.collections.new(n); sc.collection.children.link(c); return c
C_PRINT, C_REF, C_TMP = coll("Printed parts"), coll("Reference components"), coll("tmp")
def mesh(name, verts, faces, c=None):
    me = bpy.data.meshes.new(name); me.from_pydata(verts, [], faces)
    bm = bmesh.new(); bm.from_mesh(me); bmesh.ops.recalc_face_normals(bm, faces=bm.faces); bm.to_mesh(me); bm.free()
    o = bpy.data.objects.new(name, me); (c or C_TMP).objects.link(o); return o
def prism(pts, a, b, axis='z', name='p', c=None):
    """extrude 2-D polygon between a and b. axis z:(x,y) y:(x,z) x:(y,z)"""
    f = {'z':lambda p,h:(p[0],p[1],h),'y':lambda p,h:(p[0],h,p[1]),'x':lambda p,h:(h,p[0],p[1])}[axis]
    n=len(pts); v=[f(p,a) for p in pts]+[f(p,b) for p in pts]
    return mesh(name, v, [tuple(range(n)),tuple(range(2*n-1,n-1,-1))]+[(i,(i+1)%n,n+(i+1)%n,n+i) for i in range(n)], c)
def rr(x0,y0,x1,y1,r,n=8):
    r=min(r,(x1-x0)/2-1e-4,(y1-y0)/2-1e-4); P=[]
    for cx,cy,s in((x1-r,y1-r,0),(x0+r,y1-r,90),(x0+r,y0+r,180),(x1-r,y0+r,270)):
        P+=[(cx+r*math.cos(math.radians(s+90*i/n)),cy+r*math.sin(math.radians(s+90*i/n))) for i in range(n+1)]
    return P
def box(x0,y0,z0,x1,y1,z1,r=0,name='b',c=None,axis='z'):
    if axis=='z': q=(x0,y0,x1,y1); h=(z0,z1)
    elif axis=='y': q=(x0,z0,x1,z1); h=(y0,y1)
    else: q=(y0,z0,y1,z1); h=(x0,x1)
    P = rr(*q,r) if r else [(q[0],q[1]),(q[2],q[1]),(q[2],q[3]),(q[0],q[3])]
    return prism(P,*h,axis,name,c)
def cyl(a,b,h0,h1,d,axis='z',n=40,name='c',c=None,ph=0):
    return prism([(a+d/2*math.cos(2*math.pi*i/n+ph),b+d/2*math.sin(2*math.pi*i/n+ph)) for i in range(n)],h0,h1,axis,name,c)
def cone(a,b,h0,h1,d0,d1,axis='z',n=40):
    f={'z':lambda x,y,h:(x,y,h),'y':lambda x,y,h:(x,h,y),'x':lambda x,y,h:(h,x,y)}[axis]
    v=[f(a+d/2*math.cos(2*math.pi*i/n),b+d/2*math.sin(2*math.pi*i/n),h) for d,h in((d0,h0),(d1,h1)) for i in range(n)]
    return mesh('k',v,[tuple(range(n)),tuple(range(2*n-1,n-1,-1))]+[(i,(i+1)%n,n+(i+1)%n,n+i) for i in range(n)])
def hexn(a,b,h0,h1,axis='z',ph=0): return cyl(a,b,h0,h1,5.8/math.cos(math.pi/6),axis,6,ph=ph)
def boolean(o, others, op):
    for t in others:
        m=o.modifiers.new('b','BOOLEAN'); m.operation=op; m.solver='MANIFOLD'; m.object=t
        dg=bpy.context.evaluated_depsgraph_get(); me=bpy.data.meshes.new_from_object(o.evaluated_get(dg))
        o.modifiers.clear(); old=o.data; o.data=me; bpy.data.meshes.remove(old)
        bpy.data.objects.remove(t,do_unlink=True)
    return o
add=lambda o,*t: boolean(o,t,'UNION'); cut=lambda o,*t: boolean(o,t,'DIFFERENCE'); keep=lambda o,*t: boolean(o,t,'INTERSECT')
def dup(o,name):
    n=o.copy(); n.data=o.data.copy(); n.name=name; C_TMP.objects.link(n); return n
def csk(x,y,z_face,depth,axis='z',into=1):
    """countersunk M3 clearance hole starting on an outer face"""
    e=0.02
    r=[cone(x,y,z_face-into*e,z_face+into*1.8,6.6,3.4,axis) if into>0 else cone(x,y,z_face-1.8,z_face+e,3.4,6.6,axis)]
    a,b=sorted((z_face-into*0.5,z_face+into*depth)); r.append(cyl(x,y,a,b,3.4,axis)); return r


def loft(sec,name='l'):
    """sec = [(z, polygon), ...] equal point counts"""
    n=len(sec[0][1]); v=[(x,y,z) for z,P in sec for x,y in P]; k=len(sec)
    f=[tuple(range(n)),tuple(range(k*n-1,(k-1)*n-1,-1))]+[(j*n+i,j*n+(i+1)%n,(j+1)*n+(i+1)%n,(j+1)*n+i) for j in range(k-1) for i in range(n)]
    return mesh(name,v,f)
def cham(x0,y0,x1,y1,z1,r,b=2.5,t=1):
    P=lambda d:rr(x0+d,y0+d,x1-d,y1-d,max(r-d,.6))
    return loft([(0,P(b)),(b,P(0)),(z1-t,P(0)),(z1,P(t))])
# ---------------- TUB ----------------
tub=cham(-W,-W,L+W,D+W,TOP,6); tub.name='tub'
# sockets for the removable LED holders
HU, HT = 7.6, 4.4                        # socket thickness, holder plate thickness
HWS = (27.6, 38.0)                       # holder width left / right
CABLE_W, CABLE_Z = 20, 18                # right-side cable opening: width, sill height
CY0, CY1 = STRIP_Y-CABLE_W/2, STRIP_Y+CABLE_W/2
SKT_TOP=LEDGE_Z
for sx in(0,1):
    HW=HWS[sx]; sk=3 if sx==0 else 2.4
    x0,x1=(-W-HU,-W+.01) if sx==0 else (L+W-.01,L+W+HU)
    k=cham(x0 if sx==0 else x0-4, STRIP_Y-HW/2-sk, x1+4 if sx==0 else x1, STRIP_Y+HW/2+sk, SKT_TOP, 3)
    add(tub,k)
cut(tub, box(0,0,FL,L,D,TOP+1,3))
e=.5
def side(axis,flip,lim,a,b):
    P=[((lim-u if flip else u),z) for u,z in [(-e,LEDGE_Z-1.5-LEDGE-e),(-e,LEDGE_Z),(LEDGE,LEDGE_Z),(LEDGE,LEDGE_Z-1.5)]]
    return prism(P,a,b,axis)
add(tub,side('x',False,D,-e,L+e),side('x',True,D,-e,L+e),side('y',False,L,-e,D+e),side('y',True,L,-e,D+e))
cut(tub, box(HX-.6,D-LEDGE-1,20,HX+HUB_W+.6,D,LEDGE_Z+1))      # gap in the ledge so the hub drops straight in
for sx in(0,1):
    HW=HWS[sx]; q=9.5 if sx==0 else 15.9
    a,b=(-W-HT-.4,-W) if sx==0 else (L+W,L+W+HT+.4)
    if sx==0: cut(tub, box(a,STRIP_Y-HW/2-.2,3,b,STRIP_Y+HW/2+.2,TOP+9))
    else: cut(tub, box(a,STRIP_Y-HW/2-.2,3,b,CY0-2.4,TOP+9), box(a,CY1+2.4,3,b,STRIP_Y+HW/2+.2,TOP+9))
    zz=6.0
    while zz<SKT_TOP-2.5:                                               # saw-tooth grooves, 1.5 mm steps: slides down, catches going up
        for sg in(-1,1):
            y=STRIP_Y+sg*(HW/2+.2); cut(tub, prism([(y-sg*.3,zz),(y,zz),(y+sg*.9,zz+1.0),(y+sg*.9,zz+1.3),(y-sg*.3,zz+1.3)],a,b,'x'))
        zz+=1.5
    c0,c1=(-W-HU-1,-W-HT) if sx==0 else (L+W+HT,L+W+HU+1)
    cut(tub, cyl(STRIP_Y-q,20,c0,c1,2.6,'x'), cyl(STRIP_Y+q,20,c0,c1,2.6,'x'))      # optional M3 lock screws
# mic recess, right side
cut(tub, box(AX+AW,AY0,FL,L+W+1,AY1,TOP+1))
add(tub, box(AX,AY0-AW,FL-1,AX+AW,AY1+AW,LEDGE_Z), box(AX,AY0-AW,FL-1,L+1,AY0,LEDGE_Z), box(AX,AY1,FL-1,L+1,AY1+AW,LEDGE_Z))
cut(tub, box(AX-1,CY+3,FL+1.5,AX+AW+1,CY+29,FL+CTL_H-1,4,axis='x'), box(AX-1,CY+31.4,FL+1.5,AX+AW+1,AY1-3,FL+CTL_H-1,4,axis='x'))
# rear openings
cut(tub, box(170,D-.01,LEDGE_Z+DECK,L-12,D+W+1,TOP+1))
cut(tub, box(HX+4,D-1,FL+1,HX+HUB_W-4,D+W+1,FL+14,3,axis='y'))
REAR=[(278,302),(204,220)]           # keyboard USB cable (3 cm from the right end) / charger lead
for x0,x1 in REAR: cut(tub, box(x0,D-LEDGE-1,17,x1,D+W+1,TOP+1), cyl((x0+x1)/2,17,D-LEDGE-1,D+W+1,x1-x0,'y'))
cut(tub, box(L-LEDGE-1,CY0,CABLE_Z,L+W+HU+1,CY1,TOP+9,4,axis='x'))   # LED + spare cables, right side
bx=BX+.7+BANK_L-17                        # button centre 12 mm from the port end, finger room behind it
cut(tub, box(bx-17,-W-1,9.5,bx+17,1,27,8,axis='y'))
# vents: floor slots only where nothing sits on them; wall slots front/rear
for i in range(8): cut(tub, box(18+i*10,116,-1,22+i*10,166,FL+1,1.9))
for i in range(6): cut(tub, box(244+i*8,142 if i<5 else 152,-1,248+i*8,168,FL+1,1.9))
for i in range(12): cut(tub, box(205+i*8,-W-1,10,208+i*8,1,24,1.45,axis='y')) if 205+i*8<AX-6 else None
for i in range(7): cut(tub, box(22+i*8,D-1,10,25+i*8,D+W+1,24,1.45,axis='y'))
for i in range(5): cut(tub, box(230+i*8,D-1,10,233+i*8,D+W+1,24,1.45,axis='y'))
# power bank stops (4 mm thick, gusseted)
gx=lambda y0,y1: prism([(BX+BPL,FL-1),(BX+BPL+4+6,FL-1),(BX+BPL+4+5,FL),(BX+BPL+4,FL+6),(BX+BPL+4,FL+10),(BX+BPL,FL+10)],y0,y1,'y')
gy=lambda x0,x1: prism([(BY+BPW,FL-1),(BY+BPW+4+7,FL-1),(BY+BPW+4+6,FL),(BY+BPW+4,FL+7),(BY+BPW+4,FL+12),(BY+BPW,FL+12)],x0,x1,'x')
rib=lambda b,ax,a0,a1: prism([(-.5,13.7),(0,14.2),(b,14.2+b),(b,LEDGE_Z-6),(-.5,LEDGE_Z-6)],a0,a1,ax)     # high ribs: LED strip runs underneath
add(tub, rib(BX,'y',20,26), rib(BX,'y',56,62), rib(BY,'x',7.5,12.5), rib(BY,'x',106.5,112),
    gx(BY-1,BY+6), gy(46,58), gy(92,104), box(BX+BPL,69.5,FL-1,BX+BPL+4,78,FL+10))
# hub: snap arms + front stop
add(tub, box(BX+BPL+5.5,HY-3,FL-1,HX+HUB_W-3,HY-.4,FL+7))
for sg,y0,y1 in((0,80,88),(0,169.5,178),(1,111,123),(1,152,164)):      # port side: arms only at the two ends, clear of all four ports
    for _ in(0,):
        f=(lambda u:HX-.3-u) if sg==0 else (lambda u:HX+HUB_W+.3+u)
        z=FL+HUB_H+.4
        add(tub, prism([(f(0),FL-1),(f(1.4),FL-1),(f(1.2),z+2.2),(f(0.5),z+2.2),(f(-.8),z+.8),(f(-.8),z+.5),(f(0),z-.3)],y0,y1,'y'))
# controller: drop in 7 mm to the rear, slide forward: the tab slot runs under the hook, two floor springs click up behind the body
g=.5
for sx in(0,1):
    x=CX-g if sx==0 else CX+CTL_W+g; dx=1-2*sx; y=CY-g
    X=sorted((x-dx*2.4,x+dx*8)); add(tub, box(X[0],y-2.4,FL-1,X[1],y,FL+7))
add(tub, box(CX-g-2.4,CY-g-2.4,FL-1,CX-g,CY+5,FL+7), box(CX-g-2.4,CY+CTL_LEN-6,FL-1,CX-g,CY+CTL_LEN+6,FL+7))
SX_,SY_=CX+CTL_W/2,CY-CTL_TAB+NECK_EDGE; zt=FL+TAB_T+.3
ci=lambda d:[(SX_+d/2*math.cos(t*math.pi/16),SY_+d/2*math.sin(t*math.pi/16)-(1.6 if t>16 else 0)) for t in range(32)]   # stretched along the slot for strength
add(tub,loft([(FL-1,ci(NECK_D)),(zt,ci(NECK_D)),(zt+(HEAD_D-NECK_D)/2,ci(HEAD_D)),(zt+(HEAD_D-NECK_D)/2+.8,ci(HEAD_D)),(zt+(HEAD_D-NECK_D)/2+1.6,ci(HEAD_D-1.6))]))
RY=CY+CTL_LEN                                                          # rear face of the controller body
for x in(CX+7,CX+CTL_W-8):
    cut(tub, box(x-5,RY-1,2,x+5,RY+29,FL+1), box(x-6.5,RY-2.5,-1,x-5,RY+29,FL+1), box(x+5,RY-2.5,-1,x+6.5,RY+29,FL+1), box(x-6.5,RY-2.5,-1,x+6.5,RY-1,FL+1))
    add(tub, prism([(RY+.4,1.5),(RY+.4,FL+2.2),(RY+3.4,FL+2.2),(RY+8,1.5)],x-4,x+4,'x'))
# deck posts: optional M3x12 countersunk screws from below
POSTS=[(34,106),(120,117.5),(130,117.5),(215,130),(300,142),(160,6),(290,7)]
add(tub, box(114.5,112,FL-1,135.5,123,LEDGE_Z,5), *[cyl(x,y,FL-1,LEDGE_Z,11) for x,y in POSTS[:1]+POSTS[3:]])
SEAT=LEDGE_Z+DECK-12
for x,y in POSTS: cut(tub, cyl(x,y,-1,SEAT+.01,6.8), cone(x,y,SEAT,SEAT+1.8,6.8,3.4), cyl(x,y,SEAT,LEDGE_Z+1,3.4))
# groove for a 12 x 3.7 mm LED strip standing on edge behind the see-through stripe (front, left, right)
GW,GZ=4.2,1.5
cut(tub, box(0,0,GZ,L,GW,FL+10.4), box(0,0,GZ,GW,D-8,FL+10.4), box(L-GW,AY1+AW+.6,GZ,L,D-8,FL+10.4))
# optional splice-bracket screws
SY=(29,90,151); SZ=17
for s in(-1,1):
    for y in SY: cut(tub,*csk(SEAM+s*BOLT,y,0,6,'z',1))
    cut(tub,*csk(SEAM+s*BOLT,SZ,-W,6,'y',1)); cut(tub,*csk(SEAM+s*BOLT,SZ,D+W,6,'y',-1))
# shallow pockets for the press-in logo plate (front) and port labels (rear): 1.6 mm deep, top edge at 45 deg so it prints without support
BADGES=[('logo','F',14,103,11,33,(),21.5),('ports','B',223,275,28.4,37.4,(229,269),32.6),('computer','B',134,176,20.2,29.2,(139,171),24.4)]
BD,PIN=1.6,4.05
LWIN=(15.4,101.6,13.4,29.0)
LMUL=(21.9,41.1,63.7,83.0)          # thin uprights in the gaps between letters, so the window top prints without sagging
for n_,sd_,a_,b_,z0_,z1_,px_,pz_ in BADGES:
    q_=[(-W-1,z0_),(-W+BD,z0_),(-W+BD,z1_-BD),(-W,z1_),(-W-1,z1_+1)]
    if sd_=='B': q_=[(D-y,z) for y,z in q_]
    cut(tub,prism(q_,a_,b_,'x'))
    if n_=='logo': cut(tub,box(LWIN[0],-W-1,LWIN[2],LWIN[1],1,LWIN[3]))       # window: light reaches the letters
    if n_=='logo': add(tub,*[box(x-.7,-W+BD,LWIN[2]-.5,x+.7,0,LWIN[3]+.5) for x in LMUL])
    for x in px_: cut(tub,cyl(x,pz_,*((-W+BD-.5,1) if sd_=='F' else (D-4,D+W-BD+.5)),PIN,'y'))
# bow-tie keys join the halves without screws
KEYY=(12,58,122,168)
def bow(y,c,z0,z1,name='k'): return prism([(SEAM-11-c,y-7-c),(SEAM,y-3.2-c),(SEAM+11+c,y-7-c),(SEAM+11+c,y+7+c),(SEAM,y+3.2+c),(SEAM-11-c,y+7+c)],z0,z1,name=name)
for y in KEYY: cut(tub,bow(y,.12,FL-3,FL+1))
# rubber foot recesses (1/2 inch bumpers)
for x,y in((14,12),(14,168),(306,30),(306,168),(125,100),(165,22),(165,168),(230,118)): cut(tub, cyl(x,y,-1,.8,13.2))
# snap pockets in the walls + spring fingers in the deck  (side, start, end-with-nub)
SNAPS=[('F',40,62),('F',114,92),('B',45,67),('L',88,110),('F',187,167),('F',213,235),('F',248,270),('B',140,162),('R',118,140)]
def loc(sd,s,d,z): return {'F':(s,d,z),'B':(s,D-d,z),'L':(d,s,z),'R':(L-d,s,z)}[sd]
def sbox(sd,s0,s1,d0,d1,z0,z1):
    a,b=loc(sd,s0,d0,z0),loc(sd,s1,d1,z1); q=[sorted(t) for t in zip(a,b)]; return box(q[0][0],q[1][0],q[2][0],q[0][1],q[1][1],q[2][1])
for sd,a,b in SNAPS:
    dr=1 if b>a else -1; n0,n1=b-dr*7.6,b+dr*.6
    cut(tub, sbox(sd,n0,n1,-2,.2,LEDGE_Z-.4,LEDGE_Z+DECK+.3))
left=dup(tub,'1_tub_left'); keep(left, box(-50,-50,-5,SEAM-.1,D+50,99))
right=tub; right.name='2_tub_right'; keep(right, box(SEAM+.1,-50,-5,L+50,D+50,99))
keys=[bow(y,.06,FL-2.9,FL-.1,'3_key_%d'%(i+1)) for i,y in enumerate(KEYY)]
extra=[]
for nm,c_,k_ in(('loose',0,1),('snug',.06,2),('tight',.12,3)):                       # three fits; dots tell them apart
    o=bow(0,c_,0,2.8,'3_key_'+nm)
    for q_ in range(k_): cut(o,cyl(SEAM+7,(q_-(k_-1)/2)*3,1.6,9,1.6))
    extra.append(o)
for i,o in enumerate(keys): cut(o,*[cyl(SEAM+7,KEYY[i]+q_,FL-1.3,FL+9,1.6) for q_ in(-1.5,1.5)])
# ---------------- OPTIONAL SPLICE BRACKET ----------------
g=.25; T=5; h=26
br=prism([(g,FL),(D-g,FL),(D-g,h),(D-g-T,h),(D-g-T,FL+T),(g+T,FL+T),(g+T,h),(g,h)],SEAM-10,SEAM+10,'x','8_optional_bracket')
for s in(-1,1):
    x=SEAM+s*BOLT
    for y in SY: cut(br,cyl(x,y,FL-1,FL+T+1,3.4),hexn(x,y,FL+T-2.8,FL+T+1))
    cut(br,cyl(x,SZ,-1,g+T+1,3.4,'y'),hexn(x,SZ,g+T-2.8,g+T+1,'y'),cyl(x,SZ,D-g-T-1,D+1,3.4,'y'),hexn(x,SZ,D-g-T-1,D-g-T+2.8,'y'))
# ---------------- DECK ----------------
c=.4; Z0,Z1=LEDGE_Z,LEDGE_Z+DECK
deck=box(c,c,Z0,L-c,D-c,Z1,2.8,'deck')
add(deck, box(L-10,AY0+.4,Z0,L+W,AY1-.4,Z1), box(L,AY0+.4,Z0,L+W,AY1-.4,TOP),                # lintel over the mic recess
    box(L-10,CY0+.4,Z0,L+W,CY1-.4,Z1), box(L,CY0+.4,Z0,L+W,CY1-.4,TOP))
for (x0,x1),t in zip(REAR,(Z1,Z1)): 
    add(deck, box(x0+.4,D-10,Z0,x1-.4,D+W,Z1))
    if t>Z1: add(deck, box(x0+.4,D,Z0,x1-.4,D+W,t))
for x,y in POSTS: cut(deck,cyl(x,y,0,99,3.4),hexn(x,y,Z1-2.7,99))
for x,y in KB_SCREWS: cut(deck,cyl(x,y,0,99,KB_HOLE))
for x,y in FEET: cut(deck,cyl(x,y,0,99,FOOT_D))
for x,y in((70,135),(250,130)): cut(deck,cyl(x,y,0,99,22))
for sd,a,b in SNAPS:
    dr=1 if b>a else -1
    cut(deck, sbox(sd,a,b+dr*2,c+3,c+5,0,99), sbox(sd,b,b+dr*2,-1,c+5,0,99))
    P=[(c+.6,Z0),(c,Z0),(c-1.6,Z0+1.6),(c-1.6,Z1),(c+.6,Z1)]
    n0,n1=sorted((b-dr*7,b))
    if sd in'FB': nb=prism([((d if sd=='F' else D-d),z) for d,z in P],n0,n1,'x')
    else: nb=prism([((d if sd=='L' else L-d),z) for d,z in P],n0,n1,'y')
    add(deck,nb)
# spring tongues press the parts down through push-in pegs. 2.4 mm thick, 1.6 mm travel below the keyboard
SPR=[(60,35,'x',1,'bank'),(86,60,'x',1,'bank'),(30,60,'x',1,'bank'),(232,72,'x',1,'ctl'),(248,33,'x',-1,'ctl'),(155,97,'y',1,'hub'),(155,163,'y',-1,'hub')]
TL,TW=30,16
for x,y,ax,dr,k in SPR:
    def bb(a0,a1,b0,b1,z0,z1):
        q=sorted((a0*dr,a1*dr)); return box(x+q[0],y+b0,z0,x+q[1],y+b1,z1) if ax=='x' else box(x+b0,y+q[0],z0,x+b1,y+q[1],z1)
    h=TW/2
    cut(deck, bb(-9.5,TL,-h-1.5,h+1.5,Z0+2.4,99), bb(-9.5,TL,-h-1.5,-h,0,99), bb(-9.5,TL,h,h+1.5,0,99), bb(-9.5,-8,-h-1.5,h+1.5,0,99), cyl(x,y,0,99,6.1))
da=dup(deck,'4_deck_left'); keep(da,box(-19,-19,0,DSEAM-.15,D+19,99))
db=deck; db.name='5_deck_right'; keep(db,box(DSEAM+.15,-19,0,L+19,D+19,99))
PRE=1.2                                                         # spring preload
TOPZ=dict(bank=FL+BANK_T,ctl=FL+CTL_H,hub=FL+HUB_H)
pegs=[]
for i,(x,y,ax,dr,k) in enumerate(SPR):
    p=cyl(x,y,TOPZ[k]-PRE,Z0,11,name='9_peg_%s_%d'%(k,i+1)); add(p,cyl(x,y,Z0-.5,Z0+2.2,6.35,n=6)); pegs.append(p)
# ---------------- REMOVABLE LED HOLDERS (fork that drops over the strip) ----------------
KZ=Z1; SURF=KZ+35                        # panel height under the strip line
def holder(name,sgn,sh):
    HW=HWS[0 if sgn<0 else 1]
    X=(lambda u:-W-u) if sgn<0 else (lambda u:L+W+u)
    B=lambda u0,u1,y0,y1,z0,z1,**k: box(min(X(u0),X(u1)),y0,z0,max(X(u0),X(u1)),y1,z1,**k)
    PX_=lambda u0,u1:sorted((X(u0),X(u1)))
    y0,y1=STRIP_Y-HW/2,STRIP_Y+HW/2; sw=STRIP_WL if sgn<0 else STRIP_WR; w0,w1=STRIP_C-sw/2-.7,STRIP_C+sw/2+.7; yr=112
    f0,f1=(STRIP_Y-5.7,STRIP_Y+5.7) if sgn<0 else (STRIP_Y-12.7,w1)
    zt=SURF+sh+6.5
    p=B(.2,.2+HT,y0,y1,14,zt,r=3,axis='x',name=name)
    add(p,B(.2,.2+HT,y0+5,yr,SURF-16,zt,r=3,axis='x'),B(-14,1,y0+3,yr,KZ+33,zt))
    cut(p,B(-1,HT+2,f0,f1,-1,SURF-1))
    top=lambda y:KZ+34.2+max(0,y-88.4)*(1.9/12.6)                       # keyboard surface
    win=[(w0,KZ+20),(w0,top(w0)+sh+1),(w1,top(w1)+sh+1),(w1,KZ+20)]    # room for the strip; the feet beside it press on the keyboard, never on the strip
    cut(p,prism(win,*PX_(-15,0.15 if sgn<0 else HT+2),'x'))
    cut(p,prism([(50,KZ-9),(50,KZ+34.2),(88.4,KZ+34.2),(101,KZ+36.1),(140,KZ+40.7),(140,KZ-9)],*PX_(-15,.15),'x'))      # soles follow the keyboard's sloped top
    for s_,yy in((-1,y0),(1,y1)):
        for zz in(15.0,18.0):                                             # teeth: sloped below, flat on top
            add(p,prism([(yy-s_*.6,zz),(yy,zz),(yy+s_*.8,zz+.8),(yy+s_*.8,zz+1.05),(yy-s_*.6,zz+1.05)],*sorted((X(.2),X(.2+HT))),'x'))
    return p
c1=holder('6_led_holder_left',-1,STRIP_HL); c2=holder('7_led_holder_right',1,STRIP_HR)
PARTS=[left,right,da,db,c1,c2,br]+keys+pegs
# ---------------- AKAI MPK mini play mk3, traced from the maker's square-on photos (mm; x from left, y from front, z above flat underside) ----------------
def build_akai(ox=0,oy=0,oz=0,coll=None):
    N0=set(bpy.data.objects); out=[]
    PROF=[(3.1,0),(169.3,0),(176.9,8.8),(178,10.5),(175.2,40.8),(174.9,41.9),(173.9,43.1),(172.6,43.7),(170.8,43.8),(100,36.0),(87.4,34.1),(4.2,33.9),(1.7,32.9),(.6,31.9),(.2,30.9),(0,3.1),(.7,1.3),(1.8,.4)]
    top=lambda y: .9+(33.3 if y<87.4 else 33.3+(y-87.4)*1.9/12.6 if y<100 else 35.2+(y-100)*7.7/71.6)
    PX=4.177; X=lambda p,k=1:158.5+((p-106)/PX-158.5)*k; Y=lambda p,k=1:89+((733-p)/730*178-89)*k   # k corrects the photo's perspective: .98 panel, .96 knob tops
    def emit(o,name,k):
        o.name='REF kb '+name; o['akai']=k; out.append(o); return o
    def bevel(o):
        import numpy as np
        for sx in(0,1):
            f=lambda x:x if sx==0 else 317-x
            p=[Vector((f(0),96,0)),Vector((f(0),173,8.3)),Vector((f(12.5),169.5,0))]; n=(p[1]-p[0]).cross(p[2]-p[0]).normalized()
            if n.z>0:n=-n
            a=p[0]-(p[1]-p[0])*1.0; u=(p[1]-p[0]).normalized(); v=n.cross(u)
            q=[p[0]+u*s+v*t for s,t in((-90,-90),(160,-90),(160,90),(-90,90))]
            cut(o,mesh('w',[tuple(c) for c in q]+[tuple(c+n*60) for c in q],[(0,1,2,3),(7,6,5,4),(0,4,5,1),(1,5,6,2),(2,6,7,3),(3,7,4,0)]))
        return o
    # red end cheeks with the ribbed panel, and the red base
    RIB=[(8.6,6.3),(87,6.3),(171.5,15.8),(169.8,36.9),(86,27.3),(8.6,27.3)]
    for sx in(0,1):
        a,b=(0,2.4) if sx==0 else (314.6,317)
        o=prism(PROF,a,b,'x'); e0,e1=(-1,.5) if sx==0 else (316.5,318); cut(o,prism(RIB,e0,e1,'x'))
        for i in range(17):
            t=.8+i*1.17; r=[(9.6,6.6+t),(87,6.6+t),(170.2,16.1+t),(170.2,16.6+t),(87,7.1+t),(9.6,7.1+t)]
            add(o,prism(r,*((.25,.6) if sx==0 else (316.4,316.75)),'x'))
        emit(bevel(o),'cheek','red')
    base=prism([(3.1,0),(169.3,0),(176.9,8.8),(177.6,11.4),(87,9.5),(2.2,7.5),(1.6,3),(2,1)],2.4,314.6,'x')
    for sx,sy in((36,684),(437,681),(827,681),(1231,682)): pass
    U=lambda px,py:((1414-px)/4.39,(806-py)/773*178)                       # underside photo -> model
    SCR=[(25.2,87),(115,87),(206.1,87),(301.4,87),(25.1,48.9),(115,48.9),(206.2,48.8),(301.6,48.8),(9.7,6.6),(109.1,6.4),(207,6.2),(307,6.2)]
    FT=[(16.8,19.5),(20.7,160.2),(300.2,19.5),(296.3,160.2)]
    HOLES=[(595,89),(885,89),(1193,147),(578,360),(1212,360),(55,367),(1370,365)]
    for x,y in SCR: cut(base,cyl(x,y,-1,1.6,5.6))
    for h in HOLES:
        x,y=U(*h); cut(base,box(x-3.1,y-4.6,-1,x+3.1,y+4.6,7,3))
    d0,d1=U(1190,350),U(608,166); cut(base,box(d0[0],d0[1],-1,d1[0],d1[1],.7,1.5)); add(base,box(d0[0]+.5,d0[1]+.5,.1,d1[0]-13,d1[1]-.5,2,1.2))
    emit(bevel(base),'base','red')
    for x,y in SCR:
        s=cyl(x,y,.9,1.7,4.6); cut(s,box(x-1.5,y-.35,0,x+1.5,y+.35,1.3),box(x-.35,y-1.5,0,x+.35,y+1.5,1.3)); emit(s,'screw','metal')
    for x,y in FT:
        c1=[(x+6*math.cos(t*math.pi/20),y+6*math.sin(t*math.pi/20)) for t in range(40)]; c2=[(x+5.5*math.cos(t*math.pi/20),y+5.5*math.sin(t*math.pi/20)) for t in range(40)]
        emit(mesh('f',[(a,b,-2.5) for a,b in c2]+[(a,b,.3) for a,b in c1],[tuple(range(40)),tuple(range(79,39,-1))]+[(i,(i+1)%40,40+(i+1)%40,40+i) for i in range(40)]),'foot','rubber')
    # black top shell
    B=[(2.2,7.5),(87,9.5),(177.6,11.4),(174.9,40.3),(174.3,41.4),(173.2,42.5),(171.6,42.9),(100,35.2),(87.4,33.3),(4,33.1),(2.4,32.2),(1.9,31)]
    sh=prism(B,2.4,314.6,'x'); kx0,kx1=X(151),X(1384)
    cut(sh,box(kx0,-5,13.5,kx1,Y(380),60))
    # rear sockets
    R=lambda px:(1527-px)/4.817; Z=lambda py:(516-py)/4.817
    hr=lambda px,py,w,h,dp,rad: cut(sh,box(R(px)-w/2,178-dp,Z(py)-h/2,R(px)+w/2,190,Z(py)+h/2,rad,axis='y'))
    hr(83,376,11.6,9.4,4.6,4.6); hr(164,387,12.1,10.9,9,.6); hr(241,393,6.8,6.8,8,3.39); hr(385,393,9.4,9.4,8,4.69)
    # speaker grille
    sx_,sy_=X(1309,.98),Y(234,.98); th=math.atan((43.8-34.1)/83.4)
    emit(sh,'shell','black')
    emit(cyl(R(83)-1.2,Z(376),172,177.6,5,'y'),'switch','metal'); emit(box(R(164)-4,170,Z(387)-3.2,R(164)+4,175.5,Z(387)+2.6,.4,axis='y'),'usb core','dark')
    def disc(x,y,r,z0,z1,n,k,nseg=48,r2=None):
        r2=r2 or r; c=[(math.cos(2*math.pi*i/nseg),math.sin(2*math.pi*i/nseg)) for i in range(nseg)]; zt=lambda yy:top(yy)-.9
        v=[(x+r*a,y+r*b,zt(y+r*b)+z0) for a,b in c]+[(x+r2*a,y+r2*b,(zt(y)+z1) if r2!=r or z1>3 else zt(y+r*b)+z1) for a,b in c]
        return emit(mesh('d',v,[tuple(range(nseg)),tuple(range(2*nseg-1,nseg-1,-1))]+[(i,(i+1)%nseg,nseg+(i+1)%nseg,nseg+i) for i in range(nseg)]),n,k)
    def tile(px0,py0,px1,py1,h,n,k,z0=-1):
        x0,x1,y0,y1=X(px0,.98),X(px1,.98),Y(py1,.98),Y(py0,.98); zt=lambda yy:top(yy)-.9; P=rr(x0,y0,x1,y1,.9,3); m=len(P)
        return emit(mesh('t',[(a,b,zt(b)+z0) for a,b in P]+[(a,b,zt(b)+h) for a,b in P],[tuple(range(m)),tuple(range(2*m-1,m-1,-1))]+[(i,(i+1)%m,m+(i+1)%m,m+i) for i in range(m)]),n,k)
    disc(sx_,sy_,20.2,-.5,.8,'speaker ring','black'); disc(sx_,sy_,17.4,.1,1.0,'speaker','dark')
    for i in range(-7,8):
        for j in range(-8,9):
            hx=2.35*(j+.5*(i%2)); hy=2.03*i
            if hx*hx+hy*hy<15.6**2: disc(sx_+hx,sy_+hy,.75,.9,1.06,'grille','hole',8)
    # keys: 15 white, 10 black
    wb=[158,236,318,401,482,563,645,727,808,889,972,1054,1134,1215,1297,1376]; bk=[231,324,473,564,656,800,895,1040,1132,1225]
    for i in range(15):
        k=box(X(wb[i])+.25,1.5,14.2,X(wb[i+1])-.25,Y(386),28.3,.8)
        for c in bk: 
            if X(wb[i])-6<X(c)<X(wb[i+1])+6: cut(k,box(X(c)-5.6,Y(596),10,X(c)+5.6,99,60))
        emit(k,f'key w{i}','white')
    for i,c in enumerate(bk):
        c=X(c); y0,y1=Y(594),Y(388); p=[(y0,20),(y0+.6,30.6),(y0+4.5,32.9),(y1,32.9),(y1,20)]
        emit(prism(p,c-4.6,c+4.6,'x'),f'key b{i}','key')
    for j,(a,b) in enumerate(((121,207),(227,314))):
        for i,(c,e) in enumerate(((333,450),(477,594),(622,739),(766,883))): tile(c,a,e,b,1.6,f'pad{j}{i}','pad'); tile(c-1.5,a-1.5,e+1.5,b+1.5,.35,'pad rim','redline' if (i+j)%2 else 'grey')
    for a,b in((166,199),(219,252),(271,304)):
        for c,e in((151,204),(227,280),(936,990),(1010,1065)): tile(c,a,e,b,1.5,'button','key')
    tile(924,47,1077,113,.3,'screen','dark'); tile(946,63,1055,98,.4,'screen lcd','lcd')
    for px,py,kn in((389,60,'k'),(537,60,'k'),(681,60,'k'),(827,60,'k'),(1161,79,'e'),(1330,81,'k')):
        r=8.9; disc(X(px,.96),Y(py,.96),r,0,2.2,'knob skirt','key'); disc(X(px,.96),Y(py,.96),r-.6,2.0,10.9,'knob','key',24,7.6)
        if kn=='k': 
            x,y=X(px,.96),Y(py,.96); emit(box(x-.55,y+.5,top(y)+9.6,x+.55,y+7.4,top(y)+10.3),'knob mark','white')
    jx,jy=X(213,.96),Y(88,.96); disc(jx,jy,11,-.2,1.0,'stick base','key'); disc(jx,jy,3.4,.5,7,'stick post','red',32,4.4); disc(jx,jy,7,5.6,9.3,'stick','red',48,8.8); 
    for o in out:
        o.location=(0,0,0)
        for v in o.data.vertices: v.co.x+=ox; v.co.y+=oy; v.co.z+=oz
        if coll:
            for c in list(o.users_collection): c.objects.unlink(o)
            coll.objects.link(o)
    return out
AKAI_COL=dict(red=((.62,.012,.006),.42),black=((.012,.012,.014),.5),key=((.008,.008,.01),.35),pad=((.02,.02,.022),.7),white=((.82,.82,.8),.3),dark=((.004,.004,.005),.3),hole=((0,0,0),1),metal=((.2,.2,.21),.35),rubber=((.01,.01,.01),.9),grey=((.18,.18,.19),.5),redline=((.45,.01,.01),.5),lcd=((.01,.06,.12),.2))
def paint_akai(objs):
    M={}
    for k,(c,r) in AKAI_COL.items():
        m=bpy.data.materials.get('akai '+k) or bpy.data.materials.new('akai '+k); m.use_nodes=True; b=m.node_tree.nodes['Principled BSDF']; b.inputs['Base Color'].default_value=(*c,1); b.inputs['Roughness'].default_value=r; m.diffuse_color=(*c,1); M[k]=m
    for o in objs: o.data.materials.clear(); o.data.materials.append(M[o['akai']])

# ---------------- REFERENCE COMPONENTS ----------------
R=lambda *a,**k: box(*a,c=C_REF,**k)
KBO=build_akai(1,1,KZ,C_REF); refs=[]
def sR(x0,x1,h,n,sw): 
    t=lambda y:KZ+34.4+max(0,y-88.4)*(1.9/12.6); a,b=STRIP_C-sw/2,STRIP_C+sw/2; q=min(h*.45,3)
    return prism([(a,t(a)),(b,t(b)),(b,t(b)+h-q),(b-q,t(b)+h),(a+q,t(a)+h),(a,t(a)+h-q)],x0,x1,'x',n,C_REF)
strip=sR(-2,305.5,STRIP_HL,'REF LED strip',STRIP_WL)                          # light starts at the last key, cut end sits under the left clamp
refs.append(sR(305.5,305.5+STRIP_BL,STRIP_HR,'REF strip cable end',STRIP_WR))
bank=R(BX+.7,BY+.6,FL,BX+.7+BANK_L,BY+.6+BANK_W,FL+BANK_T,r=4,name='REF power bank')
ctl=R(CX,CY,FL,CX+CTL_W,CY+CTL_LEN,FL+CTL_H,r=4,name='REF controller')
ears=prism([(SX_-17.5,CY),(SX_-7.5,CY-9),(SX_+7.5,CY-9),(SX_+17.5,CY),(SX_+17.5,CY+CTL_LEN),(SX_+7.5,CY+CTL_LEN+9),(SX_-7.5,CY+CTL_LEN+9),(SX_-17.5,CY+CTL_LEN)],FL,FL+TAB_T,'z','REF controller tabs',C_REF)
for ya,yb,yc in((CY-11,CY-6,CY-6),(CY+CTL_LEN+6,CY+CTL_LEN+11,CY+CTL_LEN+6)): cut(ears,box(SX_-2,ya,0,SX_+2,yb,30),cyl(SX_,yc,0,30,4))
hub=R(HX,HY,FL,HX+HUB_W,HY+HUB_L,FL+HUB_H,r=3,name='REF hub')
dcy=CY+CTL_DC
plugs=[cyl(dcy,FL+9,CX+CTL_W,CX+CTL_W+22,11,'x',name='REF plug DC',c=C_REF), cyl(dcy,FL+9,CX+CTL_W+22,CX+CTL_W+34,6,'x',name='REF plug DC relief',c=C_REF),
 R(CX+CTL_W/2-6,CY+CTL_LEN,FL+6,CX+CTL_W/2+6,CY+CTL_LEN+28,FL+14,name='REF plug controller USB-C')]
for k in(.51,.77,.23): plugs.append(R(BX+.7+BANK_L,BY+.6+BANK_W*k-6,FL+8,BX+.7+BANK_L+32,BY+.6+BANK_W*k+6,FL+17,name='REF plug bank'))
for k in(17.5,57,76): plugs.append(R(HX-36,HY+k-8,FL+1,HX,HY+k+8,FL+9,name='REF plug hub'))
refs+=[strip,bank,ctl,ears,hub]+plugs
for x,y in KB_SCREWS: refs.append(cyl(x,y,LEDGE_Z-3.2,LEDGE_Z-.01,12,name='REF screw+washer',c=C_REF))
refs.append(cyl(CY+8,FL+9,CX+CTL_W-.2,CX+CTL_W+.3,3,'x',name='REF mic',c=C_REF))

# ---------------- materials, placement, save, export ----------------
def mat(n,rgb,rough=.55):
    m=bpy.data.materials.new(n); m.use_nodes=True; b=m.node_tree.nodes['Principled BSDF']
    b.inputs['Base Color'].default_value=(*rgb,1); b.inputs['Roughness'].default_value=rough; m.diffuse_color=(*rgb,1); return m
M={k:mat(k,v) for k,v in dict(shell=(.035,.037,.042),deck=(.09,.095,.105),accent=(.55,.02,.02),accent2=(.055,.057,.062),white=(.8,.8,.78),black=(.012,.012,.014),plug=(.03,.03,.035),red=(.6,.015,.015)).items()}
g=mat('glow',(.2,.6,1)); b=g.node_tree.nodes['Principled BSDF']; b.inputs['Emission Color'].default_value=(.1,.45,1,1); b.inputs['Emission Strength'].default_value=2.5
for o in PARTS:
    C_TMP.objects.unlink(o); C_PRINT.objects.link(o); o.data.materials.clear()
    o.data.materials.append(M['deck' if 'deck' in o.name else 'shell' if 'tub' in o.name else 'accent2'])
for o in refs:
    n=o.name; k='white' if('key w' in n or 'hub' in n and 'plug' not in n or 'controller' in n and 'plug' not in n) else 'red' if 'REF keyboard'==n or 'stick' in n or 'mic' in n else 'plug' if 'plug' in n else 'black'
    o.data.materials.append(g if 'LED strip' in n or 'strip cable' in n else M[k])
paint_akai(KBO)
sc.collection.children.unlink(C_TMP); bpy.data.collections.remove(C_TMP)
def tri(o,flip=None):
    bm=bmesh.new(); bm.from_mesh(o.data); bmesh.ops.triangulate(bm,faces=bm.faces)
    v=[x.co.copy() for x in bm.verts]
    if flip: v=[Vector(flip(p)) for p in v]
    lo=Vector([min(p[i] for p in v) for i in range(3)]); bm.verts.index_update()
    r=[tuple(p-lo) for p in v],[tuple(x.index for x in f.verts) for f in bm.faces]; bm.free(); return r
def stl(path,V,F):
    import struct
    with open(path,'wb') as f:
        f.write(b'\0'*80+struct.pack('<I',len(F)))
        for t in F:
            a,b,c=[Vector(V[i]) for i in t]; n=(b-a).cross(c-a); n=n.normalized() if n.length else n
            f.write(struct.pack('<12fH',*n,*a,*b,*c,0))
# print orientation: (all are proper rotations)
ORI={'6_led_holder_left':lambda p:(p.y,p.z,p.x),'7_led_holder_right':lambda p:(p.z,p.y,-p.x)}
for o in PARTS+extra: stl(os.path.join(OUT,o.name+'.stl'),*tri(o,ORI.get(o.name)))
for o in extra: bpy.data.objects.remove(o,do_unlink=True)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT,'keyglow_dock_v3.blend'))
print('done')

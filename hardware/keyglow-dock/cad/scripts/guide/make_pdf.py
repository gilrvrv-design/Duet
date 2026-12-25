import json,math
from reportlab.pdfgen import canvas
from reportlab.lib.colors import black,white,HexColor
from PIL import Image
import numpy as np,cv2
from reportlab.lib.utils import ImageReader
W,H=612,792; I='build/guide/'; G=HexColor('#d6d6d6')
OUT='build/assembly_guide.pdf'
c=canvas.Canvas(OUT,pagesize=(W,H)); c.setTitle('KeyGlow dock picture assembly guide'); pg=[0]
B='Helvetica-Bold'
def end():
    pg[0]+=1
    c.setFillColor(black)
    if pg[0]>1: c.setFont(B,10); c.drawCentredString(W/2,24,str(pg[0]))
    c.showPage()
def T(x,y,s,z=12,f=B): c.setFillColor(black); c.setFont(f,z); c.drawCentredString(x,y,s)
def pic(n,x,y,w,frame=False,clip=None):
    j=json.load(open(I+n+'.json')); im=Image.open(I+n+'.png'); a,b=im.size; im=im.crop((3,3,a-3,b-3)); h=w*b/a
    c.saveState()
    if frame:
        p=c.beginPath(); p.roundRect(x,y,w,h,10); c.clipPath(p,stroke=0,fill=0)
    f=im.size[0]/(w*4.2); g=np.array(im.convert('L'))
    if f>1.25: k=max(2,int(round(f))); g=cv2.erode(g,np.ones((k,k))); g=cv2.resize(g,None,fx=1/f,fy=1/f,interpolation=cv2.INTER_AREA)
    if frame: c.setFillColor(white); c.rect(x,y,w,h,0,1)
    A=np.zeros((*g.shape,4),np.uint8); A[:,:,3]=255-g; c.drawImage(ImageReader(Image.fromarray(A,'RGBA')),x,y,w,h,mask='auto'); c.restoreState()
    if frame: c.setLineWidth(1.6); c.setStrokeColor(black); c.roundRect(x,y,w,h,10)
    P=lambda k:(x+j['m'][k][0]*w,y+j['m'][k][1]*h); P.h=h; return P
def arrow(p,q,w=9):
    (x0,y0),(x1,y1)=p,q; L=math.hypot(x1-x0,y1-y0); u=((x1-x0)/L,(y1-y0)/L); n=(-u[1],u[0]); hl=min(w*1.5,L*.6); hw=w*1.15; s=w/2
    at=lambda t,k:(x0+u[0]*t+n[0]*k,y0+u[1]*t+n[1]*k); pp=c.beginPath(); pts=[at(0,s),at(L-hl,s),at(L-hl,hw),at(L,0),at(L-hl,-hw),at(L-hl,-s),at(0,-s)]
    pp.moveTo(*pts[0]); [pp.lineTo(*a) for a in pts[1:]]; pp.close(); c.setFillColor(black); c.setStrokeColor(white); c.setLineWidth(1.2); c.setLineJoin(1); c.drawPath(pp,1,1); c.setStrokeColor(black)
def click(x,y,s='CLICK!',r=24):
    pp=c.beginPath(); n=14
    for i in range(2*n):
        a=math.pi*i/n; k=r*(1.12 if i%2==0 else .84); q=(x+k*1.35*math.cos(a),y+k*.8*math.sin(a)); (pp.moveTo if i==0 else pp.lineTo)(*q)
    pp.close(); c.setFillColor(white); c.setLineWidth(1.5); c.drawPath(pp,1,1); T(x,y-3.6,s,10)
def tag(x,y,s,r=9.5): c.setFillColor(white); c.setStrokeColor(black); c.setLineWidth(1.4); c.circle(x,y,r,1,1); T(x,y-r*.42,s,r*1.2)
def step(n,y=H-78): c.setFillColor(black); c.setFont(B,46); c.drawString(40,y,str(n))
def qty(x,y,s): T(x,y,s,17)
def warn(x,y,s=30):
    pp=c.beginPath(); pp.moveTo(x-s/2,y); pp.lineTo(x+s/2,y); pp.lineTo(x,y+s*.88); pp.close(); c.setFillColor(white); c.setLineWidth(2.4); c.setLineJoin(1); c.drawPath(pp,1,1); T(x,y+s*.13,'!',s*.6)
def cross(x,y,r): c.setLineWidth(4); c.line(x-r,y-r,x+r,y+r); c.line(x-r,y+r,x+r,y-r)
def check(x,y,s=14): c.setLineWidth(4); c.setLineCap(1); c.setLineJoin(1); p=c.beginPath(); p.moveTo(x-s,y); p.lineTo(x-s*.3,y-s*.7); p.lineTo(x+s,y+s*.8); c.drawPath(p); c.setLineCap(0)
def fold(x,y): # turn-around symbol
    c.setLineWidth(2.4); c.arc(x-16,y-9,x+16,y+9,20,250); pp=c.beginPath(); pp.moveTo(x+19,y-2); pp.lineTo(x+6,y+3); pp.lineTo(x+17,y+12); pp.close(); c.setFillColor(black); c.drawPath(pp,0,1); T(x,y-24,'180°',11)
def dim(p,q,s,off=(0,0),z=12):
    c.setLineWidth(1.1); c.line(*p,*q)
    a=math.atan2(q[1]-p[1],q[0]-p[0])
    for e,k in((p,0),(q,math.pi)):
        for d in(.45,-.45): c.line(e[0],e[1],e[0]+7*math.cos(a+k+d),e[1]+7*math.sin(a+k+d))
    T((p[0]+q[0])/2+off[0],(p[1]+q[1])/2+off[1],s,z)
# icons
def screwdriver(x,y):
    c.saveState(); c.translate(x,y); c.rotate(45); c.setLineWidth(1.8); c.setFillColor(white); c.roundRect(-34,-7,30,14,5,1,1); c.rect(-4,-2.5,30,5,1,1); c.restoreState()
def glue(x,y):
    c.setLineWidth(1.8); c.setFillColor(white); c.roundRect(x-11,y-24,22,34,4,1,1); p=c.beginPath(); p.moveTo(x-7,y+10); p.lineTo(x-2,y+25); p.lineTo(x+2,y+25); p.lineTo(x+7,y+10); p.close(); c.drawPath(p,1,1); T(x,y-11,'GLUE',6.5)
def laptop(x,y): c.setFillColor(white); c.setLineWidth(1.6); c.roundRect(x-13,y,26,18,2,1,1); c.roundRect(x-18,y-4,36,4,1.5,1,1)
def charger(x,y): c.setFillColor(white); c.setLineWidth(1.6); c.roundRect(x-9,y-4,18,18,3,1,1); c.line(x-4,y+14,x-4,y+21); c.line(x+4,y+14,x+4,y+21)
def bulb(x,y,on=True):
    c.setFillColor(white); c.setLineWidth(1.8); c.circle(x,y,10,1,1); c.rect(x-5,y-16,10,7,1,1)
    if on:
        for i in range(7): a=math.radians(-20+i*220/6); c.line(x+14*math.cos(a),y+14*math.sin(a),x+20*math.cos(a),y+20*math.sin(a))
# ---- cover
T(W/2,640,'KEYGLOW',64); T(W/2,612,'MPK mini play dock',15,'Helvetica'); pic('10',36,190,540); end()
# ---- before
T(W/2,H-60,'1:1 mm',10,'Helvetica') if 0 else None
y=640
def hexkey(x,y):
    c.setLineCap(1); c.setLineJoin(1); c.setStrokeColor(black); c.setLineWidth(7); p=c.beginPath(); p.moveTo(x-16,y+24); p.lineTo(x-16,y-14); p.lineTo(x+16,y-14); c.drawPath(p); c.setStrokeColor(white); c.setLineWidth(3.6); c.drawPath(p); c.setStrokeColor(black); c.setLineCap(0)
def vs(x,y,L,r,hr,hh,flat=False):
    c.setStrokeColor(black); c.setLineWidth(1.3); c.setLineJoin(1); c.setFillColor(G); p=c.beginPath()
    p.moveTo(x-hr,y); p.lineTo(x+hr,y); p.lineTo(x+(r if flat else hr),y+hh); p.lineTo(x-(r if flat else hr),y+hh); p.close(); c.drawPath(p,1,1)
    c.setFillColor(white); c.rect(x-r,y+hh,2*r,L-hh,1,1); n=int((L-hh)/5)
    for i in range(n): c.setLineWidth(.9); c.line(x-r-(0 if flat else 1.6),y+hh+3+i*5-1,x+r+(0 if flat else 1.6),y+hh+3+i*5+1)
def washer(x,y,a):
    c.setStrokeColor(black); c.setLineWidth(1.3); c.setFillColor(G); c.ellipse(x-a,y-a*.5,x+a,y+a*.5,1,1); c.setFillColor(white); c.ellipse(x-a*.36,y-a*.18,x+a*.36,y+a*.18,1,1)
def box(x,w=96): c.setStrokeColor(black); c.setLineWidth(1.6); c.roundRect(x-w/2,y-42,w,96,10)
box(100); screwdriver(100,y+16); T(100,y-32,'PH1',12); box(210); hexkey(210,y+12); T(210,y-32,'2 mm',12); box(320); glue(320,y+4); cross(320,y+5,30)
box(470,170); pic('p_key',392,y-14,70); click(503,y+10)
P=pic('p_bank',120,392,250); h=P.h; j=json.load(open(I+'p_bank.json'))
# box corners from picture proportions
dim((124,392+h*.50),(330,392+h*.02),'142 mm',(-26,-18)); dim((338,392+h*.02),(372,392+h*.50),'25 / 71',(0,0)) if 0 else None
dim((336,392+h*.03),(374,392+h*.45),'73 mm',(32,-8)); dim((112,392+h*.42),(112,392+h*.66),'28 mm',(-26,-4))
P=pic('p_strip',415,480,150); c.setLineWidth(1.4); c.setStrokeColor(black); c.setFillColor(G); c.roundRect(460,442,60,16,3,1,1); dim((460,432),(520,432),'12 mm',(0,-15))
c.setLineWidth(1); c.line(40,366,W-40,366)
step('0',312); P=pic('0',110,44,440); 
for a,b in(('a','b'),('c','d')): arrow(P(a),P(b),11)
check(545,320,16); end()
# ---- parts
c.setLineWidth(1.4)
cells=[('p_box_left','1x'),('p_box_right','1x'),('p_deck_left','1x'),('p_deck_right','1x'),('p_clamp_left','1x'),('p_clamp_right','1x'),('p_key','4x')]
def cell(n,q,x,y,w,h,s=.78):
    im=Image.open(I+n+'.png'); r=im.size[1]/im.size[0]; k=min(w*s,(h-30)*.95/r); pic(n,x+(w-k)/2,y+26+((h-30)-k*r)/2,k); qty(x+w/2,y+9,q)
x0,ww=40,(W-80)/3; hh=138
for i,(n,q) in enumerate(cells[:6]): cell(n,q,x0+(i%3)*ww,H-36-hh*(i//3+1),ww,hh)
cell('p_key','4x',x0,H-36-hh*3,ww,hh,.5)
for k,(n,q) in enumerate((('pegS','3x'),('pegM','2x'),('pegL','2x'))):
    xx=x0+ww+14+k*112; pic(n,xx,H-36-hh*3+24,84); qty(xx+42,H-36-hh*3+9,q); tag(xx+80,H-36-hh*3+100,n[-1])
yb=H-36-hh*3-80
for k,(n,q,w_) in enumerate((('p_bs','7x',20),('p_nut','7x',44),('p_ps','6x',13),('p_wa','6x',50))):
    X=76+k*136; {0:lambda:vs(X,yb-74,42,5,10,6,True),1:lambda:pic(n,X-w_/2,yb-66,w_),2:lambda:vs(X,yb-76,48,3.6,7,6),3:lambda:washer(X,yb-50,19)}[k](); qty(X+46,yb-50,q); T(X+46,yb-66,('M3 x 12','M3','M2.5 x 14','9 mm')[k],9)
yb-=88
for n,X,w_ in(('p_logo',50,170),('p_ports',250,140),('p_computer',430,120)): P=pic(n,X,yb+114,w_); qty(X+w_/2,yb+97,'1x')
c.setLineWidth(1.6); c.line(40,yb,W-40,yb)
for i,n in enumerate(('p_piano','p_strip','p_bank','p_hub','p_ctl')):
    X=[40,240,410,90,320][i]; Y=[yb-84,yb-84,yb-84,yb-162,yb-162][i]; cell(n,'1x',X,Y,[190,160,160,170,200][i],80,[.8,.9,.6,.45,.45][i])
end()
# ---- 1
step(1); P=pic('1a',96,430,440); arrow(P('a'),P('b'),12)
step(2,H-430); P=pic('1b',96,56,460)
for i in range(4): arrow((P('k%d'%i)[0]-0,P('k%d'%i)[1]-10),(P('e%d'%i)[0],P('e%d'%i)[1]+2),6)
T(80,300,'4x',22); end()
step(3); P=pic('wf',90,450,440,True); arrow(P('a'),P('b'),12); fold(60,300); P=pic('wr',90,90,440,True); arrow(P('a'),P('b'),12); arrow(P('c'),P('d'),12); end()
# ---- 4 hub
step(4); P=pic('2a',60,390,500); a=P('a'); arrow((a[0]-2,a[1]+10),(a[0]-26,a[1]+38),9); 
P=pic('2b',150,56,370,True); arrow((P('b')[0],P('b')[1]+62),(P('b')[0],P('b')[1]+20),11); arrow((P('a')[0],P('a')[1]+62),(P('a')[0],P('a')[1]+20),11); click(P('k')[0]+52,P('k')[1]+14); end()
# ---- 4 esp
step(5); fold(80,H-122); P=pic('3a',150,430,390); arrow((P('a')[0]-78,P('a')[1]-52),(P('a')[0]-78,P('a')[1]-98),13)
c.setLineWidth(1); m=P('mic')
P=pic('3b',36,150,262,True); arrow((P('a')[0],P('a')[1]),(P('b')[0],P('b')[1]),13); tag(54,150+P.h-18,'a')
P=pic('3c',314,150,262,True); click(P('s1')[0]+8,P('s1')[1]-30,r=20); click(P('s2')[0]-0,P('s2')[1]-34,r=20); tag(332,150+P.h-18,'b'); check(540,120,16); end()
# ---- 5 battery, 6 cables
step(6); P=pic('4',120,440,420); arrow((P('a')[0],P('a')[1]+0),(P('b')[0],P('b')[1]-6),13)
step(7,H-388); P=pic('5',70,76,480); 
for k,s,f in(('pc','A',laptop),('ch','B',charger)): x,y_=P(k); f(x,y_+4); 
x,y_=P('kb'); j=Image.open(I+'p_piano.png'); pic('p_piano',x-26,y_+2,62)
x,y_=P('le'); pic('p_strip',x-6,y_+14,52); end()
# ---- 7 test, 8 pegs
step(8); c.setLineWidth(1.6)
for k,(on,t) in enumerate(((True,'9'),(False,'7'))):
    X=120+k*225; c.setFillColor(white); c.setLineWidth(1.6); c.roundRect(X,H-190,200,120,12); bulb(X+42,H-126,on)
    if on: check(X+88,H-132,13)
    else: cross(X+88,H-130,11)
    arrow((X+112,H-131),(X+150,H-131),10); T(X+174,H-141,t,30)
step(9,H-280); P=pic('6',70,120,470)
for n,k in(('9_peg_bank_1','S'),('9_peg_bank_2','S'),('9_peg_bank_3','S'),('9_peg_ctl_4','M'),('9_peg_ctl_5','M'),('9_peg_hub_6','L'),('9_peg_hub_7','L')):
    q=P(n); u=P(n+'t'); arrow((q[0],q[1]+17),(u[0],u[1]-4),5); r={'S':(-20,-14),'M':(19,-8),'L':(18,-8)}[k]; tag(q[0]+r[0],q[1]+r[1],k,8)
for k,(n,q) in enumerate((('pegS','3x'),('pegM','2x'),('pegL','2x'))): pic(n,190+k*85,48,50); tag(248+k*85,95,n[-1],8); T(250+k*85,66,q,12)
end()
# ---- 10 nuts, 11 piano on lid
step(10); P=pic('n1',60,370,490)
for i in range(7): arrow((P('k%d'%i)[0],P('k%d'%i)[1]-5),(P('e%d'%i)[0],P('e%d'%i)[1]+3),5)
pic('p_nut',80,190,80); T(120,150,'7x',26); P=pic('i10',220,70,340,True); arrow(P('a'),P('b'),14); arrow(P('c'),P('d'),14); end()
step(11); P=pic('n2',60,250,490); arrow(P('a'),P('b'),12); arrow(P('c'),P('d'),12); end()
# ---- 12 piano screws
step(12); fold(80,H-122); T(80,H-168,'TOWEL',10); P=pic('n3',60,330,500)
for i in range(6): arrow((P('k%d'%i)[0],P('k%d'%i)[1]+4),(P('e%d'%i)[0],P('e%d'%i)[1]-3),6)
P=pic('i12',40,80,220,True); arrow(P('a'),P('b'),12); T(66,276,'6x',18)
c.setLineWidth(1.6); c.roundRect(285,90,285,190,10); T(427,252,'1 x 1',18)
for k in range(2):
    X=295+k*145; vs(X+37,122,72 if k else 44,5,9,9); T(X+37,222,'NEW' if k else 'OLD',12)
    if k: arrow((X+76,122),(X+76,172),11)
    else: arrow((X+76,172),(X+76,122),11)
arrow((394,150),(426,150),11); end()
# ---- 13 lid + piano on box
step(13); P=pic('n4',70,350,480); arrow(P('a'),P('b'),13); arrow(P('c'),P('d'),13); click(96,372,r=26); click(520,400,r=26)
fold(80,280); P=pic('8b',300,60,270,True); arrow((300+.56*270,60+.46*P.h),(300+.465*270,60+.555*P.h),10); warn(80,150,34)
c.setLineWidth(1.6); c.roundRect(110,110,160,96,10); c.setFillColor(G); c.rect(122,136,136,8,1,1); c.setFillColor(white); c.rect(122,170,136,8,1,1); c.setFillColor(G); c.circle(190,157,12,1,1); cross(190,157,21); end()
# ---- 14 box screws
step(14); fold(80,H-122); T(80,H-168,'TOWEL',10); P=pic('n5',50,310,520)
for i in range(7): arrow((P('k%d'%i)[0],P('k%d'%i)[1]),(P('e%d'%i)[0],P('e%d'%i)[1]-3),6)
P=pic('i14',40,70,240,True); arrow(P('a'),P('b'),12); arrow(P('c'),P('d'),12); T(66,270,'7x',18)
c.setLineWidth(1.6); c.roundRect(305,90,265,170,10)
vs(455,182,54,6.5,13,8,True); hexkey(365,196); T(365,164,'2 mm',13); T(455,164,'M3 x 12',13); warn(350,108,30); T(450,116,'SNUG = STOP',13); arrow((500,186),(500,232),11); end()
# ---- 11,12
step(15); P=pic('9a',110,440,450); arrow(P('a'),P('b'),11); arrow(P('c'),P('d'),11)
c.setLineWidth(1.6); c.setFillColor(white); c.roundRect(440,H-104,140,64,10,1,1); c.setFillColor(G); c.rect(452,H-62,66,9,1,1); c.setFillColor(white); c.rect(522,H-62,30,9,1,1); c.rect(446,H-64,8,13,1,1); dim((454,H-74),(520,H-74),'30 cm',(0,-15))
for q in(-1,1): c.setLineWidth(1.6); c.line(520+q*5,H-47,520-q*3,H-68); c.circle(520+q*6.5,H-44.5,3,1,0)
step(16,H-400); P=pic('9b',30,96,400); arrow((P('a')[0],P('a')[1]+18),(P('b')[0],P('b')[1]+18),11); arrow((P('c')[0]+16,P('c')[1]+14),(P('d')[0]+16,P('d')[1]+14),11)
P=pic('9c',440,46,140,True); click(512,46+P.h+2,r=20); end()
# ---- done / remove
P=pic('10',60,400,490); check(W/2,392,22)
c.setLineWidth(1); c.line(40,350,W-40,350); P=pic('11',210,56,240,True); l,r,u=P('l'),P('r'),P('u'); arrow((l[0]-48,l[1]),(l[0]-6,l[1]),12); arrow((r[0]+50,r[1]),(r[0]+8,r[1]),12); arrow((u[0],u[1]-4),(u[0],u[1]+40),13); end()
c.save()

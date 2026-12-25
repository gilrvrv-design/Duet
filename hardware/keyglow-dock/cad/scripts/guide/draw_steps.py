exec(open('cad/scripts/guide/line_art.py').read())

KB=sel('REF kb'); BOX=sel('1_','2_'); KEYS=['3_key_1','3_key_2','3_key_3','3_key_4']; PEG=sel('9_'); DECK=['4_deck_left','5_deck_right']; HUB=['REF hub']; CTL=['REF controller','REF controller tabs','REF mic']; BK=['REF power bank']
print([ (n,[round(q,1) for q in (A[n].matrix_world@Vector(A[n].bound_box[0]))],[round(q,1) for q in (A[n].matrix_world@Vector(A[n].bound_box[6]))]) for n in A if 'usb' in n.lower() or 'plug' in n or 'mic' in n or 'peg' in n])
for i,y in enumerate((22,42,60)): bx('port%d'%i,(146.6,y-(6 if i!=1 else 4.5),13),(147.3,y+(6 if i!=1 else 4.5),18)); BK.append('port%d'%i)
import trimesh
for s in('left','right'):
    m=trimesh.load(f'build/dock/0_screw_template_{s}.stl'); d=A['4_deck_left' if s=='left' else '5_deck_right']; v=[d.matrix_world@q.co for q in d.data.vertices]; v=[q for q in v if 8<=q.y<=95 and q.z<37]
    X0=min(q.x for q in v) if s=='left' else max(q.x for q in v)-m.extents[0]
    m.apply_translation([X0+(1 if s=='right' else 0)-m.bounds[0][0],8-m.bounds[0][1],36-m.bounds[0][2]]); m.merge_vertices()
    me=bpy.data.meshes.new('t'); me.from_pydata(m.vertices.tolist(),[],m.faces.tolist()); o=bpy.data.objects.new('tpl_'+s,me); sc.collection.objects.link(o); A['tpl_'+s]=o; HOME['tpl_'+s]=o.location.copy()
z=lambda p,h:[(x,y,k) for (x,y),k in zip(p,h if isinstance(h,list) else [h]*len(p))]
tube('c_kb',z([(178,22),(189,30),(187,80),(196,128),(240,150),(285,155),(290,172),(290,200)],[14,14,13,14,14,14,20,22]))
tube('c_ch',z([(178,42),(192,50),(193,112),(205,152),(212,170),(212,200)],[17,18,19,20,22,24]))
tube('c_es',z([(178,60),(196,64),(199,112),(228,124),(280,118),(303,104),(309,90),(311,79)],[23,24,25,26,24,20,16,13]))
tube('c_us',z([(240,118),(236,140),(205,143),(172,150),(130,158),(98,152),(92,138),(106,137)],[13,20,30,31,30,20,10,9]))
tube('c_pc',z([(155,179),(155,190),(155,200)],10))
tube('c_le',z([(330,88),(312,92),(270,103),(225,105),(199,98),(196,80),(203,68)],[24,26,29,29,27,18,13]))
CAB=sel('c_'); PL=['REF plug DC','REF plug DC relief','REF plug controller USB-C','REF plug bank','REF plug bank.001','REF plug bank.002','REF plug hub.001'] 
CC=(159,90,20); I=-28
SK=(155,55,68)
for w in('logo','ports','computer'):
    vs=[];fs=[]
    import glob
    for f in sorted(glob.glob('build/label_%s__*.stl'%w)):
        m=trimesh.load(f); me=bpy.data.meshes.new('w'); me.from_pydata(m.vertices.tolist(),[],m.faces.tolist()); n='W_%s_%s'%(w,'base' if len(m.faces)==max(len(trimesh.load(g).faces) for g in glob.glob('build/label_%s__*.stl'%w)) and 0 else f[:-4].split('__')[1]); o=bpy.data.objects.new(n,me); sc.collection.objects.link(o); A[n]=o; HOME[n]=o.location.copy()
WP=sel('W_')
# 1
shot('1a',[(['1_tub_left'],(0,0,0)),(['2_tub_right'],(60,0,0))],I,48,(185,90,20),450,300,hl=(),marks=dict(a=(330,-30,0),b=(270,-30,0),m=(219,-3,30)))
shot('1b',[(BOX,(0,0,0)),(KEYS,(0,0,45))],I,48,(159,90,25),400,300,hl=KEYS,marks={**{f'k{i}':(190,y,42) for i,y in enumerate((12,58,122,168))},**{f'e{i}':(190,y,8) for i,y in enumerate((12,58,122,168))}})
shot('wf',[(BOX+KEYS,(0,0,0)),(sel('W_logo'),(0,-34,0))],-24,24,(100,30,20),260,150,marks=dict(a=(58,-34,21),b=(58,-6,21)))
shot('wr',[(BOX+KEYS,(0,0,0)),(sel('W_ports','W_comp'),(0,34,0))],156,24,(200,150,24),240,150,marks=dict(a=(249,217,33),b=(249,188,33),c=(155,217,25),d=(155,188,25)))
BOX=BOX+WP
# 2
tube('hc',[(155,144,69),(155,163,70),(155,173,45),(155,172,12),(155,186,10),(155,225,10),(150,262,10)],2.6)
IN=BOX+KEYS
shot('2a',[(IN,(0,0,0)),(HUB,(0,-35,60)),(['hc'],(0,0,0))],I,48,(159,95,30),410,300,hl=('REF hub','hc'),marks=dict(a=(151,250,16),c=(155,172,30)))
tube('hc2',[(155,179,9),(155,200,9),(155,230,9),(150,262,9)],2.6)
shot('2b',[(IN+HUB+['hc2'],(0,0,0))],I,48,(155,130,10),190,150,hl=('REF hub','hc2'),marks=dict(a=(155,150,14),b=(155,105,14),k=(172,158,16)))
IN+=HUB+['hc2']
# 3  seen from the back
R=205
shot('3a',[(IN,(0,0,0)),(CTL,(0,7,55))],R,50,(220,75,25),270,230,hl=('REF contr','REF mic'),marks=dict(a=(240,63,56),b=(240,63,8),mic=(277,45,68)))
shot('3b',[(IN,(0,0,0)),(CTL,(0,7,0))],R,50,(240,58,10),170,145,hl=('REF contr','REF mic'),marks=dict(a=(240,80,24),b=(240,40,24),h=(240,12,8)))
shot('3c',[(IN+CTL,(0,0,0))],R,50,(240,58,10),170,145,hl=('REF contr','REF mic'),marks=dict(s1=(210,97,6),s2=(270,97,6),h=(240,12,8)))
IN+=CTL
# 4
shot('4',[(IN,(0,0,0)),(BK,(0,0,62))],28,48,(159,90,35),400,320,hl=('REF power','port'),marks=dict(a=(76,30,62),b=(76,30,31),p=(148,42,78)))
IN+=BK
# 5
IN5=[n for n in IN if n!='hc2']
shot('5',[(IN5+CAB+PL,(0,0,0))],0,90,(163,92,0),350,222,hl=('c_','REF plug'),top=True,marks=dict(kb=(290,200,0),ch=(212,200,0),pc=(155,200,0),le=(330,88,0)))
F=IN5+CAB+PL
# 6
shot('6',[(DECK,(0,0,0)),(PEG,(0,0,-34))],28,-42,(159,90,20),400,290,hl=('9_',),marks={n:((A[n].bound_box[0][0]+A[n].bound_box[6][0])/2,(A[n].bound_box[0][1]+A[n].bound_box[6][1])/2,0) for n in PEG}|{n+'t':((A[n].bound_box[0][0]+A[n].bound_box[6][0])/2,(A[n].bound_box[0][1]+A[n].bound_box[6][1])/2,34) for n in PEG})
for n,k in(('9_peg_bank_1','S'),('9_peg_ctl_4','M'),('9_peg_hub_6','L')):
    b=A[n].bound_box; c=[(b[0][q]+b[6][q])/2 for q in(0,1)]; shot('peg'+k,[([n],(0,0,0))],0,20,(*c,b[6][2]-13),30,34,W=400,hl=('9_',))
# 7
shot('7',[(F,(0,0,0)),(['4_deck_left']+PEG[:3],(-12,0,55)),(['5_deck_right']+PEG[3:],(12,0,75))],I,40,(159,90,45),430,350,hl=DECK,marks=dict(a=(50,60,90),b=(230,60,112),l=(-20,20,95),r=(340,20,115)))
# 8
FC=BOX+DECK
shot('8a',[(FC+['c_kb'],(0,0,0)),(KB,(0,0,75))],I,38,(159,90,70),430,370,hl=(),marks=dict(a=(-25,90,100),b=(-25,90,55),c=(345,60,100),d=(345,60,55)))
usb=[n for n in KB if 'usb' in n.lower()]
bx('uplug',(278,184,60),(290,204,72)); tube('uc',[(290,190,22),(291,214,24),(296,238,40),(290,236,66),(284,204,66)],2.4)
shot('8b',[(FC+KB+['uplug','uc'],(0,0,0))],155,28,(262,180,45),150,125,hl=('uplug','uc'),marks=dict(a=(262,232,66),b=(262,204,66),n=(290,190,22)))
# 9
ST=['REF LED strip','REF strip cable end']; CL=['6_led_holder_left','7_led_holder_right']; tube('lc',[(328,94,84),(340,94,82),(345,90,52),(338,88,26),(322,88,24)],2.4)
shot('9a',[(FC+KB,(0,0,0)),(ST,(0,0,42))],20,36,(159,90,55),410,300,hl=('REF LED','REF strip'),marks=dict(a=(60,88,112),b=(60,88,84),c=(240,88,112),d=(240,88,84)))
shot('9b',[(FC+KB+ST+['lc'],(0,0,0)),(CL,(0,0,62))],20,36,(159,90,65),410,330,hl=CL,marks=dict(a=(-24,88,125),b=(-24,88,80),c=(347,88,125),d=(347,88,80)))
shot('9c',[(FC+KB+ST+CL+['lc'],(0,0,0))],35,30,(318,88,50),120,120,hl=CL,marks=dict(k=(330,75,30),a=(330,65,95),b=(330,65,60)))
# done
shot('10',[(FC+KB+ST+CL+['lc'],(0,0,0))],28,32,(159,90,40),420,290,hl=('REF LED','REF strip'))
shot('11',[(FC+KB+ST+['lc'],(0,0,0)),(CL,(0,0,9))],62,24,(322,88,52),120,130,hl=CL,marks=dict(l=(326,72,62),r=(326,104,62),u=(326,88,95)))
# template under the piano
shot('0',[(KB,(0,0,0)),(sel('tpl'),(0,0,-45))],28,-42,(159,90,35),400,300,hl=('tpl',),marks=dict(a=(80,50,-6),b=(80,50,28),c=(240,50,-6),d=(240,50,28)))
# parts
def part(k,names,az,el,pad=1.08,W=900):
    pts=[A[n].matrix_world@Vector(c) for n in names for c in A[n].bound_box]; c=sum(pts,Vector())/len(pts); a,e=math.radians(az),math.radians(el); r=Vector((math.cos(a),math.sin(a),0)); d=Vector((math.sin(a)*math.cos(e),-math.cos(a)*math.cos(e),math.sin(e))); u=d.cross(r)
    X=[(p-c).dot(r) for p in pts];Y=[(p-c).dot(u) for p in pts]; c=c+r*(max(X)+min(X))/2+u*(max(Y)+min(Y))/2; shot('p_'+k,[(names,(0,0,0))],az,el,c,(max(X)-min(X))*pad+3,(max(Y)-min(Y))*pad+3,W=W)
for k,n in(('box_left',['1_tub_left']),('box_right',['2_tub_right']),('deck_left',['4_deck_left']),('deck_right',['5_deck_right']),('clamp_left',['6_led_holder_left']),('clamp_right',['7_led_holder_right']),('key',['3_key_2']),('S',['9_peg_bank_1']),('M',['9_peg_ctl_4']),('L',['9_peg_hub_6'])): part(k,n,I if 'clamp_r' not in k else 35,42 if k[0] not in 'SML' else 20,W=900 if len(k)>3 else 400)
part('logo',sel('W_logo'),-24,20); part('ports',sel('W_ports'),156,20,W=600); part('computer',sel('W_comp'),156,20,W=600); part('piano',KB,I,42); part('bank',BK,28,42); part('ctl',CTL,28,42); part('hub',HUB,I,42); part('strip',ST,20,40)

# ---- screws
from mathutils import Matrix
def lathe(name,prof,x,y,z,n=24,hexn=False,dn=1):
    k=6 if hexn else n; v=[];f=[]
    for r,h in prof:
        for i in range(k): a=2*math.pi*i/k; v.append((x+r*math.cos(a),y+r*math.sin(a),z+h))
    m=len(prof)
    for j in range(m):
        for i in range(k): q=(j+1)%m; f.append((j*k+i,j*k+(i+1)%k,q*k+(i+1)%k,q*k+i))
    me=bpy.data.meshes.new(name); me.from_pydata(v,[],f); o=bpy.data.objects.new(name,me); sc.collection.objects.link(o); A[name]=o; HOME[name]=o.location.copy()
PO=[(34,106),(120,117.5),(130,117.5),(215,130),(300,142),(160,6),(290,7)]; KS=[(26.2,88),(116,88),(207.1,88),(302.4,88),(207.2,49.8),(302.6,49.8)]
for i,(x,y) in enumerate(PO):
    lathe('nut%d'%i,[(1.5,0),(3.17,0),(3.17,2.4),(1.5,2.4)],x,y,37.4,hexn=True)
    lathe('bs%d'%i,[(.01,0),(3,0),(3,.2),(1.5,1.7),(1.5,12),(.01,12)],x,y,28)
for i,(x,y) in enumerate(KS):
    lathe('wa%d'%i,[(1.6,0),(4.5,0),(4.5,.8),(1.6,.8)],x,y,35.2)
    lathe('ps%d'%i,[(.01,0),(2.2,0),(2.2,1.8),(1.25,1.8),(1.25,15.2),(.4,15.8),(.01,15.8)],x,y,33.4)
NU=sel('nut'); BS=sel('bs'); WA=sel('wa'); PS=sel('ps')
shot('n1',[(DECK,(0,0,0)),(NU,(0,0,24))],I,46,(159,90,45),400,290,hl=('nut',),marks={**{f'k{i}':(x,y,60) for i,(x,y) in enumerate(PO)},**{f'e{i}':(x,y,43) for i,(x,y) in enumerate(PO)}})
shot('n2',[(DECK+NU+PEG,(0,0,0)),(KB,(0,0,70))],I,38,(159,90,70),430,340,hl=DECK,marks=dict(a=(-25,90,100),b=(-25,90,55),c=(345,60,100),d=(345,60,55)))
shot('n3',[(DECK+NU+PEG+KB,(0,0,0)),(WA,(0,0,-22)),(PS,(0,0,-42))],28,-42,(159,90,24),400,310,hl=('wa','ps'),marks={**{f'k{i}':(x,y,-22) for i,(x,y) in enumerate(KS)},**{f'e{i}':(x,y,30) for i,(x,y) in enumerate(KS)}})
shot('n4',[(F,(0,0,0)),(DECK+PEG+KB+NU+WA+PS,(0,0,75))],I,38,(159,90,60),430,370,hl=DECK,marks=dict(a=(-25,90,105),b=(-25,90,55),c=(345,60,105),d=(345,60,55)))
shot('n5',[(FC+KB,(0,0,0)),(BS,(0,0,-55))],28,-42,(159,90,10),410,310,hl=('bs',),marks={f'k{i}':(x,y,-26) for i,(x,y) in enumerate(PO)}|{f'e{i}':(x,y,0) for i,(x,y) in enumerate(PO)})
shot('i10',[(DECK,(0,0,0)),(NU,(0,0,14))],I,40,(125,117,45),62,46,W=900,hl=('nut',),marks=dict(a=(120,117.5,50),b=(120,117.5,41),c=(130,117.5,50),d=(130,117.5,41)))
shot('i12',[(DECK+NU+PEG+KB,(0,0,0)),(['wa2'],(0,0,-9)),(['ps2'],(0,0,-13))],28,-28,(207,88,25),46,46,W=900,hl=('wa','ps'),marks=dict(a=(214,88,14),b=(214,88,30)))
shot('i14',[(FC+KB,(0,0,0)),(BS,(0,0,-46))],28,-36,(125,115,-12),64,60,W=900,hl=('bs',),marks=dict(a=(120,117.5,-20),b=(120,117.5,-4),c=(130,117.5,-20),d=(130,117.5,-4)))
part('nut',['nut0'],20,35,W=400); part('bs',['bs0'],0,-14,W=300); part('wa',['wa0'],20,35,W=400); part('ps',['ps0'],0,8,W=300)
print('BND',[(n,[round(v,1) for v in A[n].bound_box[0]],[round(v,1) for v in A[n].bound_box[6]]) for n in ST+CL])
print('OK')

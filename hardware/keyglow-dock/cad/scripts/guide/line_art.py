import bpy,math,numpy as np,cv2,json,os
from mathutils import Vector,Euler
bpy.ops.wm.open_mainfile(filepath='build/dock/keyglow_dock_v3.blend')
sc=bpy.context.scene; sc.render.engine='CYCLES'; sc.cycles.samples=1; sc.cycles.use_denoising=False; sc.cycles.max_bounces=0; sc.cycles.pixel_filter_type='BOX'; sc.cycles.filter_width=.01
sc.view_settings.view_transform='Raw'; sc.render.image_settings.file_format='PNG'; sc.render.image_settings.color_mode='RGB'; sc.render.image_settings.color_depth='16'; sc.render.film_transparent=False; sc.render.use_persistent_data=True
for o in list(sc.objects):
    if o.type in('LIGHT','CAMERA'): bpy.data.objects.remove(o,do_unlink=True)
w=bpy.data.worlds.new('w'); w.use_nodes=True; w.node_tree.nodes['Background'].inputs[0].default_value=(0,0,0,1); sc.world=w
def mat(n,kind):
    m=bpy.data.materials.new(n); m.use_nodes=True; t=m.node_tree; t.nodes.clear(); N=t.nodes.new; L=t.links.new
    e=N('ShaderNodeEmission'); o=N('ShaderNodeOutputMaterial'); L(e.outputs[0],o.inputs[0])
    if kind=='n':
        g=N('ShaderNodeNewGeometry'); a=N('ShaderNodeVectorMath'); a.operation='MULTIPLY_ADD'; a.inputs[1].default_value=(.5,)*3; a.inputs[2].default_value=(.5,)*3; L(g.outputs['True Normal'],a.inputs[0]); L(a.outputs[0],e.inputs[0])
    else:
        c=N('ShaderNodeCameraData'); d=N('ShaderNodeMath'); d.operation='DIVIDE'; d.inputs[1].default_value=2000; i=N('ShaderNodeObjectInfo'); s=N('ShaderNodeSeparateColor'); k=N('ShaderNodeCombineColor')
        L(c.outputs['View Z Depth'],d.inputs[0]); L(i.outputs['Color'],s.inputs[0]); L(d.outputs[0],k.inputs[0]); L(s.outputs[1],k.inputs[1]); L(s.outputs[2],k.inputs[2]); L(k.outputs[0],e.inputs[0])
    return m
MN,MI=mat('N','n'),mat('I','i')
cam=bpy.data.objects.new('cam',bpy.data.cameras.new('cam')); sc.collection.objects.link(cam); sc.camera=cam; cam.data.type='ORTHO'; cam.data.clip_end=5000
A={o.name:o for o in sc.objects if o.type=='MESH'}; HOME={n:o.location.copy() for n,o in A.items()}
def tube(name,pts,r=2.2):
    c=bpy.data.curves.new(name,'CURVE'); c.dimensions='3D'; c.bevel_depth=r; c.bevel_resolution=12; c.use_fill_caps=True; c.resolution_u=16
    s=c.splines.new('NURBS'); s.points.add(len(pts)-1); s.use_endpoint_u=True; s.order_u=4
    for p,q in zip(s.points,pts): p.co=(*q,1)
    ob=bpy.data.objects.new(name,c); sc.collection.objects.link(ob); bpy.context.view_layer.update()
    me=bpy.data.meshes.new_from_object(ob.evaluated_get(bpy.context.evaluated_depsgraph_get())); bpy.data.objects.remove(ob,do_unlink=True)
    o=bpy.data.objects.new(name,me); sc.collection.objects.link(o); A[name]=o; HOME[name]=o.location.copy(); return o
def bx(name,a,b):
    v=[(x,y,z) for x in(a[0],b[0]) for y in(a[1],b[1]) for z in(a[2],b[2])]; me=bpy.data.meshes.new(name); me.from_pydata(v,[],[(0,1,3,2),(4,6,7,5),(0,4,5,1),(2,3,7,6),(0,2,6,4),(1,5,7,3)]); o=bpy.data.objects.new(name,me); sc.collection.objects.link(o); A[name]=o; HOME[name]=o.location.copy()
def sel(*p): return [n for n in A if n.startswith(tuple(p))]
OUT='build/guide/'; os.makedirs(OUT,exist_ok=True)
def shot(name,items,az,el,c,wmm,hmm,hl=(),W=1500,ss=2,top=False,marks={}):
    """items: list of (names, offset). az: camera azimuth deg (0=from front), el: elevation"""
    for o in A.values(): o.hide_render=True; o.hide_viewport=False
    k=0; ids=[]
    for names,off in items:
        for n in names:
            o=A[n]; o.hide_render=False; o.location=HOME[n]+Vector(off); k+=1; h=any(n.startswith(x) for x in hl); ids.append(n); o.color=(0,(k%400+20)/500,.8 if h else .1 if n.startswith('REF kb cheek') else .3,1)
    a,e=math.radians(az),math.radians(el); d=Vector((math.sin(a)*math.cos(e),-math.cos(a)*math.cos(e),math.sin(e)))
    cam.rotation_euler=(-d).to_track_quat('-Z','Y').to_euler() if not top else Euler((0,0,0)); 
    if top: d=Vector((0,0,1))
    cam.location=Vector(c)+d*1000; cam.data.ortho_scale=max(wmm,hmm); sc.render.resolution_x=W*ss; sc.render.resolution_y=int(W*ss*hmm/wmm); sc.render.resolution_percentage=100
    R=[]
    for m in(MN,MI):
        bpy.context.view_layer.material_override=m; f=OUT+'_t.png'; sc.render.filepath=f; bpy.ops.render.render(write_still=True); R.append(cv2.imread(f,-1)[:,:,::-1].astype(np.float32)/65535)
    n,i=R; dep=i[:,:,0]*2000; idm=i[:,:,1]; bg=idm<.01; nn=n*2-1; nn[bg]=0; dep=np.where(bg,1500,dep)
    E=np.zeros(bg.shape,bool); O=np.zeros(bg.shape,bool)
    for ax in(0,1):
        s=lambda a,q:np.roll(a,-q,ax)
        dn=(nn*s(nn,1)).sum(2); E|=(dn<math.cos(math.radians(24)))&~bg
        E|=np.abs(idm-s(idm,1))>.0008
        l=np.abs(2*dep-s(dep,1)-s(dep,-1)); E|=l>1.2
        O|=(np.abs(dep-s(dep,1))>8)
    E&=~((i[:,:,2]<.2)&~bg&~(np.abs(idm-np.roll(idm,-1,0))>.0008)&~(np.abs(idm-np.roll(idm,-1,1))>.0008)); g=np.full(bg.shape,255,np.uint8); g[(i[:,:,2]>.6)&~bg]=214
    # soft single tone on faces turned away, very light
    E=cv2.dilate(E.astype(np.uint8),np.ones((2,2)));O=cv2.dilate(O.astype(np.uint8),cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(5,5)))
    g[(E|O)>0]=0
    g[:2]=255;g[-2:]=255;g[:,:2]=255;g[:,-2:]=255
    im=cv2.resize(g,None,fx=1/ss,fy=1/ss,interpolation=cv2.INTER_AREA); cv2.imwrite(OUT+name+'.png',im)
    M=cam.rotation_euler.to_matrix(); r,u=M@Vector((1,0,0)),M@Vector((0,1,0)); C=Vector(c)
    P={}
    for kk,p in marks.items(): q=Vector(p)-C; P[kk]=(q.dot(r)/wmm+.5,q.dot(u)/hmm+.5)
    json.dump(dict(w=wmm,h=hmm,m=P),open(OUT+name+'.json','w'))

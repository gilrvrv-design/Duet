import trimesh,bpy,numpy as np
bpy.ops.wm.open_mainfile(filepath='build/dock/keyglow_dock_v3.blend')
def tm(o):
    o.data.calc_loop_triangles(); m=trimesh.Trimesh([v.co for v in o.data.vertices],[t.vertices[:] for t in o.data.loop_triangles]); m.merge_vertices(); return m
O={o.name:tm(o) for o in bpy.data.objects if o.type=='MESH'}
I=lambda a,b:trimesh.boolean.intersection([a,b],engine='manifold')
def path(n,others,vec,steps):
    for s in steps:
        m=O[n].copy(); m.apply_translation(np.array(vec)*s)
        for k in others:
            i=I(m,O[k])
            if i.volume>.5: print(' ',n,'moved',s,'hits',k,round(i.volume,1),'thickest', i.split().__len__(),'pieces',i.bounds.round(1).tolist())
print('deck lift (only spring nubs, <=1.2 deep, should touch)')
for d in('4_deck_left','5_deck_right'): path(d,['1_tub_left','2_tub_right'],(0,0,1),(2,5,9))
T=['1_tub_left','2_tub_right']
for n in('REF power bank','REF hub'): print(n); path(n,T,(0,0,1),(5,15,30))
for n in('REF controller','REF controller tabs'):
    print(n,'slide back 0..7 then lift')
    for dy,dz in((0,0),(1,0),(3,0),(5,0),(7,0),(7,2.5),(7,12),(7,30),(0,1)):
        m=O[n].copy(); m.apply_translation((0,dy,dz)); i=I(m,O['2_tub_right']); print('  dy',dy,'dz',dz,'overlap',round(i.volume,1), i.bounds.round(1).tolist() if i.volume>.5 else '')
print('keyboard lift'); [path(k,['1_tub_left','2_tub_right','4_deck_left','5_deck_right','6_led_holder_left','7_led_holder_right'],(0,0,1),(0,5)) for k in O if k.startswith(('REF kb base','REF kb cheek','REF kb shell','REF kb foot'))]
print('holders lift'); path('6_led_holder_left',['REF kb shell','REF kb cheek','REF LED strip']+T,(0,0,1),(5,20)); path('7_led_holder_right',['REF kb shell','REF kb cheek.001','REF strip cable end','REF LED strip']+T,(0,0,1),(5,20))
# strengths, PETG E 1800 MPa
t,L,d,b=3,22,1.2,4
print('snap strain %.3f force N %.1f'%(1.5*t*d/L**2,3*1800*b*t**3/12*d/L**3))
print('hub arm strain %.3f'%(1.5*2.0*.7/11**2))
print('lip 30 N over 20 mm: %.1f MPa'%(30*6/(20*9/6)))
# plates + fit tests
o='build/dock/'; Ld=lambda n:trimesh.load(o+n+'.stl'); box=lambda *q:trimesh.creation.box(bounds=[q[:3],q[3:]])
def save(m,n): m=m.copy(); m.apply_translation(-m.bounds[0]); m.export(o+n+'.stl'); print(n,m.extents.round(1),m.is_watertight,m.body_count)
tr=O['2_tub_right'];tl=O['1_tub_left'];dr=O['5_deck_right']
save(trimesh.boolean.difference([I(tr,box(199.5,5,-1,283,127,14)),box(221,24,-2,259,91,3.95+9)],engine='manifold'),'0_test_controller_bay')
save(I(tr,box(209,-4,28,239,9,50)),'0_test_snap_wall'); save(I(dr,box(209.5,-3,30,239,12,50)),'0_test_snap_deck')
save(I(tl,box(134,107,2,176,127,30)),'0_test_hub_clip')
save(I(tl,box(174,111,0,189.95,133,4)),'0_test_key_left'); save(I(tr,box(190.05,111,0,206,133,4)),'0_test_key_right')
save(I(tl,box(-11,69,2.2,-.5,107,36)),'0_test_holder_socket')
for a,b in(('4_deck_left','left'),('5_deck_right','right')): save(max(I(O[a],box(-5,8,30,330,95,36.8)).split(),key=lambda m:m.volume),'0_screw_template_'+b)
R=lambda m,a:m.apply_transform(trimesh.transformations.rotation_matrix(np.radians(a),[0,0,1]))
import glob
pg=[n for n in sorted(O) if n.startswith('9_peg')]
P={'plate_0a_fit_tests':[('0_test_controller_bay',0,0,0),('0_test_snap_wall',0,95,0),('0_test_snap_deck',0,95,20),('0_test_hub_clip',0,95,45),('0_test_key_left',0,0,134),('0_test_key_right',0,27,134),('3_key_loose',90,54,134),('3_key_snug',90,79,134),('3_key_tight',90,104,134),('0_test_holder_socket',0,150,0),('6_led_holder_left',0,150,50),(pg[0],0,150,135),(pg[4],0,170,135)],
'plate_0b_screw_template':[('0_screw_template_left',0,0,0),('0_screw_template_right',0,0,97)],
'plate_1_left_half':[('1_tub_left',0,0,0),('8_optional_bracket',90,0,197)],
'plate_2_right_half':[('2_tub_right',0,0,0),('7_led_holder_right',90,150,0),('6_led_holder_left',90,150,99)],
'plate_3_deck_right':[('5_deck_right',0,0,0)],
'plate_4_deck_left_small_parts':[('4_deck_left',0,0,0)]+[(n,0,140+(k%3)*23,k//3*23) for k,n in enumerate(pg)]+[('3_key_%d'%(k+1),0,140+(k%2)*33,80+k//2*25) for k in range(4)]}
for p,its in P.items():
    ms=[]
    for n,a,x,y in its:
        m=Ld(n); R(m,a); m.apply_translation(-m.bounds[0]+[x,y,0]); ms.append((n,m))
    lo=np.min([m.bounds[0] for _,m in ms],0);hi=np.max([m.bounds[1] for _,m in ms],0); sc=trimesh.Scene()
    for i,(n,m) in enumerate(ms):
        for n2,m2 in ms[:i]:
            g=np.maximum(m.bounds[0]-m2.bounds[1],m2.bounds[0]-m.bounds[1])[:2].max()
            if g<9: print('  tight',p,n,n2,round(g,1))
    for n,m in ms:
        m.apply_translation([128-(lo[0]+hi[0])/2,128-(lo[1]+hi[1])/2,0]); sc.add_geometry(m,node_name=n,geom_name=n)
    sc.export(o+p+'.3mf'); print(p,(hi-lo).round(1))

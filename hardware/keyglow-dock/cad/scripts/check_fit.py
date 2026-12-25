import bpy,trimesh,numpy as np,glob,os,itertools
bpy.ops.wm.open_mainfile(filepath='build/dock/keyglow_dock_v3.blend')
def tm(o):
    o.data.calc_loop_triangles()
    m=trimesh.Trimesh([o.matrix_world@v.co for v in o.data.vertices],[t.vertices[:] for t in o.data.loop_triangles]);m.merge_vertices();return m
P={o.name:tm(o) for o in bpy.data.collections['Printed parts'].objects}
R={o.name:tm(o) for o in bpy.data.collections['Reference components'].objects if not any(k in o.name for k in('key','pad','knob','kb ','stick','screen','speaker','mic')) or o.name.startswith(('REF kb base','REF kb cheek','REF kb shell','REF kb foot','REF kb key w0','REF kb key w9'))}
print('collisions >1mm3:')
for (a,A),(b,B) in itertools.chain(itertools.product(P.items(),R.items()),itertools.combinations(P.items(),2),itertools.combinations(R.items(),2)):
    v=trimesh.boolean.intersection([A,B],engine='manifold').volume
    if v>1 and not(a.startswith('REF kb') and b.startswith('REF kb')): 
        i=trimesh.boolean.intersection([A,B],engine='manifold'); print(' ',a,'x',b,round(v,1),i.bounds.round(1).tolist())
for f in sorted(glob.glob('build/dock/*.stl')):
    m=trimesh.load(f); n=m.face_normals; z=m.triangles_center[:,2]
    ov=(n[:,2]<-0.72)&(z>.3)
    print(os.path.basename(f),'watertight',m.is_watertight,'bodies',m.body_count,'size',m.extents.round(1),'cm3',round(m.volume/1000,1),'unsupported-flat mm2',round(m.area_faces[ov].sum()))
    if ov.any():
        for zz in np.unique(z[ov].round(1)): print('     z',zz,round(m.area_faces[ov&(z.round(1)==zz)].sum(),1))

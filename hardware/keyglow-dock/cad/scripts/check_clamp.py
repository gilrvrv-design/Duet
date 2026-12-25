import bpy,trimesh,numpy as np
bpy.ops.wm.open_mainfile(filepath='build/dock/keyglow_dock_v3.blend')
def tm(n):
    o=bpy.data.objects[n]; o.data.calc_loop_triangles(); m=trimesh.Trimesh([v.co for v in o.data.vertices],[t.vertices[:] for t in o.data.loop_triangles]); m.merge_vertices(); return m
for h,t in(('6_led_holder_left','1_tub_left'),('7_led_holder_right','2_tub_right')):
    H,T=tm(h),tm(t)
    print(h,[ (dz,round(trimesh.boolean.intersection([H.copy().apply_translation((0,0,dz)),T],engine='manifold').volume,1)) for dz in(-6,-1.5,-.75,0,.2,.6,1.5,4.5)])
E=1800
f=lambda b,t,L,d:(3*E*b*t**3/12*d/L**3,1.5*t*d/L**2)
for n,a in dict(deck_snap=(4,3,22,1.2),tongue=(16,2.4,30,1.2),tongue_max=(16,2.4,30,1.6),hub_arm=(12,1.65,11.5,.5),left_prong=(4.4,8.1,58,.6),right_prong=(4.4,6.3,58,.6)).items():
    F,e=f(*a); print(n,'force %.1f N strain %.4f stress %.0f MPa'%(F,e,E*e))

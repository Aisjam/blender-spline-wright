"""Run: blender -b --factory-startup --python-exit-code 1 --python splinewright/tests/smoke_test.py"""
import bpy, sys, math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import splinewright as sw

sw.register()
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()

def cube(name,dims):
    bpy.ops.mesh.primitive_cube_add(size=1)
    obj=bpy.context.object
    obj.name=name
    for v in obj.data.vertices:
        for i,d in enumerate(dims):v.co[i]*=d
    return obj

def path(name,coords):
    c=bpy.data.curves.new(name,"CURVE"); c.dimensions="3D"
    s=c.splines.new("POLY"); s.points.add(len(coords)-1)
    for p,co in zip(s.points,coords):p.co=(*co,1)
    obj=bpy.data.objects.new(name,c)
    bpy.context.collection.objects.link(obj)
    return obj,s

def configure(obj,mod,**kwargs):
    for s in mod.node_group.interface.items_tree:
        if s.item_type!="SOCKET" or s.in_out!="INPUT":continue
        key=s.name.replace(" ","_")
        if key not in kwargs:continue
        val=kwargs[key]
        if s.socket_type=="NodeSocketMenu":
            menu=next(n for n in mod.node_group.nodes if n.bl_idname=="GeometryNodeMenuSwitch" and n.label==s.name)
            val=int(menu.inputs[val].identifier.split("_")[-1])
        mod[s.identifier]=val
    obj.update_tag()
    bpy.context.view_layer.update()

def points(obj):
    bpy.context.view_layer.update()
    e=obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh=e.to_mesh()
    result=[v.co.copy() for v in mesh.vertices] if mesh else []
    e.to_mesh_clear()
    return result

def count(obj,expected,tag):
    pts=points(obj)
    assert len(pts)==expected,(tag,len(pts),expected)
    print("PASS",tag,len(pts))
    return pts

def bounds(pts,axis,lo,hi):
    assert abs(min(p[axis] for p in pts)-lo)<.001
    assert abs(max(p[axis] for p in pts)-hi)<.001

default=cube("Panel",(1.5,.2,1))
cap=cube("Cap",(.5,.3,1.1))
filler=cube("Filler",(.8,.2,.7))
alt=cube("Alternate",(1,.2,.7))
ob,s=path("Straight",[(0,0,0),(7.3,0,0)])
mo=sw.make_modifier(ob,"Linear")
configure(ob,mo,Default=default,Start=cap,End=cap,Filler=filler,Alternate=alt,Realize=True,Alignment="Follow Curve")
for fit,expected in [("Fixed",48),("Stretch",48),("Distribute",48),("Fill",56)]:
    configure(ob,mo,Fit=fit,Pattern="Default")
    bounds(count(ob,expected,fit),0,0,7.3)
configure(ob,mo,Fit="Crop")
assert len(points(ob))>48
bounds(points(ob),0,0,7.3)
print("PASS Crop")
configure(ob,mo,Fit="Stretch",Pattern="Alternate",Alignment="Deform Along Curve")
pts=count(ob,48,"Deformation + alternation")
assert any(abs(p.z-.35)<.001 for p in pts)
configure(ob,mo,Alignment="Follow Curve",Pattern="Random",Seed=17)
pts=count(ob,48,"Random")
assert any(abs(p.z-.35)<.001 for p in pts)
assert any(abs(p.z-.5)<.001 for p in pts)
assert [tuple(v) for v in pts]==[tuple(v) for v in points(ob)]
s2=ob.data.splines.new("POLY");s2.points.add(1)
s2.points[0].co=(0,2,0,1);s2.points[1].co=(4,2,0,1)
configure(ob,mo,Pattern="Default")
count(ob,80,"Multiple splines")
ob.data.splines.clear();s=ob.data.splines.new("POLY");s.points.add(2)
for p,xyz in zip(s.points,[(0,0,0),(3,0,0),(3,3,0)]):p.co=(*xyz,1)
configure(ob,mo,Start=None,End=None,Corner=cap,Evenly=cap,Evenly_Spacing=2)
count(ob,64,"Corner and evenly overlays")
configure(ob,mo,Corner=None,Evenly=None,Start=cap,End=cap)
s.use_cyclic_u=True;ob.data.update_tag()
count(ob,56,"Closed spline (no caps)")
configure(ob,mo,Default=None)
count(ob,0,"No source")
grid=cube("Grid",(1,1,1))
mg=sw.make_modifier(grid,"Grid")
configure(grid,mg,Default=default,Alternate=alt,Corner=cap,Alternate_Pattern=True,
          Realize=True,Width=7.3,Height=3.1)
pts=count(grid,120,"Grid")
bounds(pts,0,0,7.3);bounds(pts,2,0,3.1)
configure(grid,mg,Horizontal=True)
pts=count(grid,120,"Horizontal grid")
bounds(pts,1,0,3.1)
configure(grid,mg,Width=.1,Height=.1)
count(grid,8,"One-cell grid")
configure(grid,mg,Default=None)
count(grid,0,"Empty grid")
# Uneven section sizes deliberately do not line up with the default module width.
ob2,s2=path("Corner-aware L",[(0,0,0),(4.1,0,0),(4.1,2.6,0)])
m2=sw.make_modifier(ob2,"Linear")
configure(ob2,m2,Default=default,Corner=cap,Alignment="Corner Aware",
          Corner_Angle=90.,Corner_Orientation="Incoming",Realize=True)
pts=count(ob2,48,"90-degree independent section fitting")
def chunks(pts):
    return [pts[i:i+8] for i in range(0,len(pts),8)]
def ranges(part):
    return tuple((min(v[i] for v in part),max(v[i] for v in part)) for i in range(3))
def eq(a,b):return abs(a-b)<.002
parts=[ranges(c) for c in chunks(pts)]
# Three horizontal segments meet incoming corner half-width .25;
# two vertical segments start at outgoing half-depth .15.
horizontal=[b for b in parts if eq(b[1][0],-.1) and eq(b[1][1],.1)]
vertical=[b for b in parts if eq(b[0][0],4.) and eq(b[0][1],4.2)]
assert len(horizontal)==3 and len(vertical)==2
assert eq(min(b[0][0] for b in horizontal),0)
assert eq(max(b[0][1] for b in horizontal),3.85)
assert eq(min(b[1][0] for b in vertical),.15)
assert eq(max(b[1][1] for b in vertical),2.6)
configure(ob2,m2,Corner_Orientation="Outgoing")
pts=count(ob2,48,"Outgoing corner orientation")
parts=[ranges(c) for c in chunks(pts)]
assert any(eq(b[0][0],3.95) and eq(b[0][1],4.25) and eq(b[1][0],-.25) and eq(b[1][1],.25) for b in parts)
configure(ob2,m2,Corner_Orientation="Incoming",Corner_Clearance=.4)
pts=count(ob2,32,"Manual corner clearance")
parts=[ranges(c) for c in chunks(pts)]
assert eq(max(b[0][1] for b in parts if eq(b[1][0],-.1) and eq(b[1][1],.1)),3.7)
configure(ob2,m2,Corner=None,Corner_Clearance=0.)
count(ob2,40,"Corner fitting without a corner mesh")
configure(ob2,m2,Corner=cap,Start=cap,End=cap)
# Caps only at the real endpoints; the internal corner is not a cap.
pts=points(ob2)
assert len([part for part in chunks(pts) if eq(max(v.z for v in part),.55)])==3
print("PASS Endpoint-only caps")
ob3,s3=path("Corner-aware loop",[(0,0,0),(4,0,0),(4,3,0),(0,3,0)])
s3.use_cyclic_u=True
m3=sw.make_modifier(ob3,"Linear")
configure(ob3,m3,Default=default,Corner=cap,Start=cap,End=cap,Realize=True)
count(ob3,96,"Cyclic corner-aware layout")
ob4,s4=path("Snap test",[(0,0,0),(3,.4,0)])
m4=sw.make_modifier(ob4,"Linear")
configure(ob4,m4,Default=default,Alignment="Follow Curve",Realize=True,Snap_90=True)
pts=count(ob4,16,"90-degree snapping")
assert all(eq(max(v.y for v in c)-min(v.y for v in c),.2) for c in chunks(pts))
configure(ob4,m4,Snap_90=False)
assert any(max(v.y for v in c)-min(v.y for v in c)>.3 for c in chunks(points(ob4)))
print("PASS Unsnapped rotation")
sw.unregister()
print("ALL TESTS PASSED")

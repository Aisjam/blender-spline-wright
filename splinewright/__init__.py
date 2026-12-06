"""Splinewright – native Geometry Nodes modular assembly tools."""
bl_info = {
    "name": "Splinewright", "author": "Aisjam", "version": (0, 2, 0),
    "blender": (4, 3, 0), "location": "Modifier Properties > Splinewright",
    "description": "Rule-based spline and facade modular geometry generators",
    "category": "Object",
}

import bpy
from collections import defaultdict
from math import pi

EPS = 0.00001
PREFIX = "Splinewright • "


class Graph:
    def __init__(self, name, modifier=False):
        self.tree = bpy.data.node_groups.new(PREFIX + name, "GeometryNodeTree")
        self.tree.is_modifier = modifier
        self.tree.description = "Splinewright | " + name
        self.ins = self.node("NodeGroupInput")
        self.out = self.node("NodeGroupOutput")

    def node(self, typ, label=None, **props):
        n = self.tree.nodes.new(typ)
        if label:
            n.label = label
        for k, v in props.items():
            setattr(n, k, v)
        n.width = 175
        return n

    def socket(self, name, typ, default=None, description="", minimum=None, maximum=None, out=False):
        s = self.tree.interface.new_socket(name=name, in_out="OUTPUT" if out else "INPUT",
                                           socket_type="NodeSocket" + typ)
        s.description = description
        if default is not None:
            s.default_value = default
        if minimum is not None:
            s.min_value = minimum
        if maximum is not None:
            s.max_value = maximum
        return self.out.inputs[name] if out else self.ins.outputs[name]

    def connect(self, dst, value):
        if isinstance(value, bpy.types.NodeSocket):
            self.tree.links.new(value, dst)
        elif value is not None:
            dst.default_value = value

    def set(self, n, **kwargs):
        for k, v in kwargs.items():
            self.connect(n.inputs[k.replace("_", " ")], v)
        return n

    def math(self, op, a, b=None, label=None):
        n = self.node("ShaderNodeMath", label, operation=op)
        self.connect(n.inputs[0], a)
        self.connect(n.inputs[1], b)
        return n.outputs[0]

    def vec(self, x=0, y=0, z=0):
        return self.set(self.node("ShaderNodeCombineXYZ"), X=x, Y=y, Z=z).outputs[0]

    def xyz(self, v):
        return self.set(self.node("ShaderNodeSeparateXYZ"), Vector=v).outputs

    def vector(self, op, a, b=None):
        n = self.node("ShaderNodeVectorMath", operation=op)
        self.connect(n.inputs[0], a)
        self.connect(n.inputs["Scale"] if op=="SCALE" else n.inputs[1], b)
        return n.outputs["Value" if op in ("DOT_PRODUCT", "DISTANCE", "LENGTH") else "Vector"]

    def switch(self, typ, cond, no=None, yes=None):
        return self._switch(typ, cond, no, yes)

    def _switch(self, typ, cond, no, yes):
        n = self.node("GeometryNodeSwitch", input_type=typ)
        self.connect(n.inputs["Switch"], cond)
        self.connect(n.inputs["False"], no)
        self.connect(n.inputs["True"], yes)
        return n.outputs[0]

    def logic(self, op, a, b=None):
        n = self.node("FunctionNodeBooleanMath", operation=op)
        self.connect(n.inputs[0], a)
        if b is not None:
            self.connect(n.inputs[1], b)
        return n.outputs[0]

    def group(self, tree, **kwargs):
        n = self.node("GeometryNodeGroup")
        n.node_tree = tree
        return self.set(n, **kwargs).outputs

    def join(self, *items):
        n = self.node("GeometryNodeJoinGeometry", "Assemble")
        for v in items:
            self.connect(n.inputs[0], v)
        return n.outputs[0]

    def transform(self, geo, translation=None, scale=None):
        return self.set(self.node("GeometryNodeTransform"), Geometry=geo,
                        Translation=translation, Scale=scale).outputs[0]

    def sample(self, curve, distance):
        return self.set(self.node("GeometryNodeSampleCurve", mode="LENGTH"), Curves=curve,
                        Length=distance).outputs

    def position(self, geo, pos):
        return self.set(self.node("GeometryNodeSetPosition"), Geometry=geo, Position=pos).outputs[0]

    def instance(self, points, geo, scale=None, rotation=None, selection=True):
        return self.set(self.node("GeometryNodeInstanceOnPoints"), Points=points, Instance=geo,
                        Scale=scale, Rotation=rotation, Selection=selection).outputs[0]

    def realize(self, geo):
        return self.set(self.node("GeometryNodeRealizeInstances"), Geometry=geo).outputs[0]

    def line(self, count):
        return self.set(self.node("GeometryNodeMeshLine"), Count=self.math("MAXIMUM", count, 1),
                        Offset=(1,0,0)).outputs[0]

    def index(self):
        return self.node("GeometryNodeInputIndex").outputs[0]

    def frame(self, tangent):
        # World-Z up, falling back to world-Y for near-vertical tangents.
        vertical = self.math("GREATER_THAN", self.math("ABSOLUTE", self.xyz(tangent)["Z"]), .999)
        ref = self.switch("VECTOR", vertical, (0,0,1), (0,1,0))
        side = self.vector("NORMALIZE", self.vector("CROSS_PRODUCT", ref, tangent))
        up = self.vector("NORMALIZE", self.vector("CROSS_PRODUCT", tangent, side))
        return side, up

    def snap_direction(self, tangent, snap):
        # Quantise local XY heading while preserving slope and vertical direction.
        xyz=self.xyz(tangent)
        heading=self.math("ARCTAN2",xyz["Y"],xyz["X"])
        angle=self.math("MULTIPLY",self.math("ROUND",self.math("DIVIDE",heading,pi/2)),pi/2)
        horizontal=self.math("SQRT",self.math("ADD",self.math("MULTIPLY",xyz["X"],xyz["X"]),self.math("MULTIPLY",xyz["Y"],xyz["Y"])))
        snapped=self.vec(self.math("MULTIPLY",horizontal,self.math("COSINE",angle)),self.math("MULTIPLY",horizontal,self.math("SINE",angle)),xyz["Z"])
        return self.switch("VECTOR",snap,tangent,snapped)

    def rotation(self, tangent):
        _, up = self.frame(tangent)
        n = self.node("FunctionNodeAxesToRotation", primary_axis="X", secondary_axis="Z")
        return self.set(n, Primary_Axis=tangent, Secondary_Axis=up).outputs[0]

    def finish(self, geometry=None):
        if geometry is not None:
            self.connect(self.out.inputs["Geometry"], geometry)
        # Lay out actual node dependencies in columns. Repeat-zone feedback is
        # ignored by the layout traversal (Blender owns its evaluation order).
        depths = {}
        visiting = set()
        def depth(n):
            if n.name in depths:
                return depths[n.name]
            if n.name in visiting:
                return 0
            visiting.add(n.name)
            prev = [l.from_node for s in n.inputs for l in s.links]
            d = max([depth(p)+1 for p in prev] or [0])
            visiting.remove(n.name)
            depths[n.name] = d
            return d
        rows = defaultdict(int)
        for n in self.tree.nodes:
            d = depth(n)
            n.location = (d*240, -rows[d]*220)
            rows[d] += 1
        return self.tree


def source_group():
    g = Graph("Segment bounds")
    obj = g.socket("Object","Object",description="Source mesh, local +X forward, +Z up.")
    center_z = g.socket("Center Z","Bool",False)
    for name,typ in [("Geometry","Geometry"),("Width","Float"),("Height","Float"),("Min","Vector"),("Max","Vector")]:
        g.socket(name,typ,out=True)
    raw = g.set(g.node("GeometryNodeObjectInfo", transform_space="ORIGINAL"), Object=obj).outputs["Geometry"]
    raw = g.realize(raw)
    bounds = g.set(g.node("GeometryNodeBoundBox"), Geometry=raw).outputs
    mn,mx = g.xyz(bounds["Min"]),g.xyz(bounds["Max"])
    width=g.math("SUBTRACT",mx["X"],mn["X"])
    height=g.math("SUBTRACT",mx["Z"],mn["Z"])
    cx=g.math("MULTIPLY",g.math("ADD",mn["X"],mx["X"]),-.5)
    cz=g.switch("FLOAT",center_z,0,g.math("MULTIPLY",g.math("ADD",mn["Z"],mx["Z"]),-.5))
    geom=g.transform(raw,g.vec(cx,0,cz))
    for k,v in [("Geometry",geom),("Width",width),("Height",height),("Min",bounds["Min"]),("Max",bounds["Max"])]:
        g.connect(g.out.inputs[k],v)
    return g.finish()


def placement_group():
    g=Graph("Place on path")
    curve=g.socket("Curve","Geometry")
    points=g.socket("Points","Geometry")
    source=g.socket("Segment","Geometry")
    distance=g.socket("Distance","Float")
    scale=g.socket("Scale X","Float",1)
    select=g.socket("Selection","Bool",True)
    deform=g.socket("Deform","Bool",False)
    snap=g.socket("Snap 90","Bool",False)
    g.socket("Geometry","Geometry",out=True)
    sample=g.sample(curve,distance)
    # Differentiate sampled positions. Curve tangents can interpolate across
    # polyline corners, causing rigid modules near corners to yaw off the segment.
    before=g.sample(curve,g.math("SUBTRACT",distance,.001))["Position"]
    after=g.sample(curve,g.math("ADD",distance,.001))["Position"]
    direction=g.vector("NORMALIZE",g.vector("SUBTRACT",after,before))
    rigid=g.instance(g.position(points,sample["Position"]),source,
                     g.vec(scale,1,1),g.rotation(g.snap_direction(direction,snap)),select)
    straight=g.instance(g.position(points,g.vec(distance,0,0)),source,g.vec(scale,1,1),selection=select)
    straight=g.realize(straight)
    pos=g.xyz(g.node("GeometryNodeInputPosition").outputs[0])
    sample2=g.sample(curve,pos["X"])
    side,up=g.frame(sample2["Tangent"])
    final=g.vector("ADD",sample2["Position"],
                   g.vector("ADD",g.vector("SCALE",side,pos["Y"]),g.vector("SCALE",up,pos["Z"])))
    bent=g.position(straight,final)
    return g.finish(g.switch("GEOMETRY",deform,rigid,bent))


def linear_sockets(g, output=True, menus=False, section=False):
    a={}
    a["Geometry"]=g.socket("Geometry","Geometry")
    for n,d in [("Default","Main repeating module"),("Alternate","Optional second module, scaled to the default slot"),
                ("Start","Optional start cap"),("End","Optional end cap"),("Corner","Optional overlay at sharp control points"),
                ("Evenly","Optional regularly spaced overlay"),("Filler","Optional final-space module")]:
        a[n]=g.socket(n,"Object",description=d)
    a["Fit"]=g.socket("Fit","Menu" if menus else "Int",None if menus else 1,"Fit modules to available spline length",None if menus else 0,None if menus else 4)
    a["Spacing"]=g.socket("Spacing","Float",0,"Gap between default modules, in local units",0)
    a["Pattern"]=g.socket("Pattern","Menu" if menus else "Int",None if menus else 0,"Choose how the alternate module is placed",None if menus else 0,None if menus else 2)
    a["Seed"]=g.socket("Seed","Int",0,"Random pattern seed",0,2147483647)
    a["Evenly Spacing"]=g.socket("Evenly Spacing","Float",2,"Distance between optional overlay modules",.01)
    a["Corner Angle"]=g.socket("Corner Angle","Float",45,"Minimum direction change in degrees",0,180)
    if menus:
        a["Alignment"]=g.socket("Alignment","Menu",description="Follow Curve, Corner Aware or Deform Along Curve")
    else:
        a["Deform"]=g.socket("Deform","Bool",False,"Bend module vertices along path; use subdivided meshes")
    a["Snap 90"]=g.socket("Snap 90","Bool",False,"Snap rigid module headings to 90-degree increments in the host local XY plane")
    a["Corner Orientation"]=g.socket("Corner Orientation","Menu" if menus else "Int",None if menus else 0,"Corner mesh forward axis: incoming, outgoing, or angle bisector",None if menus else 0,None if menus else 2)
    a["Corner Clearance"]=g.socket("Corner Clearance","Float",0,"Corner Aware: distance reserved on each side of a corner; zero uses automatic projected bounds",0)
    if section:
        a["Section Offset"]=g.socket("Section Offset","Float",0)
        a["Section Length"]=g.socket("Section Length","Float",-1)
        a["Allow Start"]=g.socket("Allow Start","Bool",True)
        a["Allow End"]=g.socket("Allow End","Bool",True)
        a["Place Corners"]=g.socket("Place Corners","Bool",True)
    a["Realize"]=g.socket("Realize","Bool",False,"Convert instances to editable mesh geometry")
    a["Max Segments"]=g.socket("Max Segments","Int",1000,"Safety cap per fitted range (per section in Corner Aware mode)",1,100000)
    if output:g.socket("Geometry","Geometry",out=True)
    return a


def linear_single(src, place):
    g=Graph("Single spline layout")
    a=linear_sockets(g,section=True)
    curve=a["Geometry"]
    m=g.math
    seg={k:g.group(src,Object=a[k]) for k in ("Default","Alternate","Start","End","Corner","Evenly","Filler")}
    w={k:seg[k]["Width"] for k in seg}
    total_length=g.set(g.node("GeometryNodeCurveLength"),Curve=curve).outputs[0]
    length=g.switch("FLOAT",m("LESS_THAN",a["Section Length"],0),a["Section Length"],total_length)
    cyclic_node=g.node("GeometryNodeInputSplineCyclic")
    su=g.node("GeometryNodeSampleIndex",data_type="BOOLEAN",domain="CURVE")
    g.set(su,Geometry=curve,Value=cyclic_node.outputs[0],Index=0)
    cyc=su.outputs[0]
    startwidth=g.switch("FLOAT",a["Allow Start"],0,w["Start"])
    endwidth=g.switch("FLOAT",a["Allow End"],0,w["End"])
    caps=m("ADD",startwidth,endwidth)
    capscale=m("MINIMUM",1,m("DIVIDE",length,m("MAXIMUM",caps,EPS)))
    capscale=g.switch("FLOAT",cyc,capscale,0)
    start=m("MULTIPLY",startwidth,capscale)
    end=m("MULTIPLY",endwidth,capscale)
    available=m("MAXIMUM",0,m("SUBTRACT",length,m("ADD",start,end)))
    step=m("MAXIMUM",EPS,m("ADD",w["Default"],a["Spacing"]))
    raw=m("DIVIDE",m("ADD",available,a["Spacing"]),step)
    fixed=m("FLOOR",raw)
    stretch=m("MAXIMUM",1,m("ROUND",raw))
    isstretch=m("COMPARE",a["Fit"],1)
    distribute=m("COMPARE",a["Fit"],2)
    count=g.switch("FLOAT",isstretch,fixed,stretch)
    count=m("MINIMUM",count,a["Max Segments"])
    valid=g.logic("AND",m("GREATER_THAN",w["Default"],EPS),m("GREATER_THAN",available,EPS))
    count=g.switch("FLOAT",valid,0,count)
    # Clamp stretch gap for tiny paths / huge spacing.
    gaps=m("MAXIMUM",0,m("SUBTRACT",count,1))
    gap=m("MINIMUM",a["Spacing"],m("DIVIDE",available,m("MAXIMUM",count,1)))
    stretched=m("DIVIDE",m("MAXIMUM",0,m("SUBTRACT",available,m("MULTIPLY",gaps,gap))),m("MAXIMUM",count,1))
    width=g.switch("FLOAT",isstretch,w["Default"],stretched)
    gap=g.switch("FLOAT",isstretch,a["Spacing"],gap)
    excess=m("MAXIMUM",0,m("SUBTRACT",available,m("ADD",m("MULTIPLY",count,width),m("MULTIPLY",gaps,gap))))
    gap=g.switch("FLOAT",g.logic("AND",distribute,m("GREATER_THAN",count,1)),
                 gap,m("ADD",gap,m("DIVIDE",excess,m("MAXIMUM",gaps,1))))
    shift=g.switch("FLOAT",g.logic("AND",distribute,m("COMPARE",count,1)),0,m("MULTIPLY",excess,.5))
    idx=g.index()
    distance=m("ADD",m("ADD",start,shift),m("ADD",m("MULTIPLY",idx,m("ADD",width,gap)),m("MULTIPLY",width,.5)))
    pts=g.line(count)
    use=g.logic("AND",m("LESS_THAN",idx,count),m("GREATER_THAN",width,EPS))
    alt_valid=m("GREATER_THAN",w["Alternate"],EPS)
    alt_repeat=m("GREATER_THAN",m("MODULO",idx,2),.5)
    rand=g.node("FunctionNodeRandomValue",data_type="BOOLEAN")
    g.set(rand,Probability=.5,ID=idx,Seed=a["Seed"])
    alt=g.switch("BOOLEAN",m("COMPARE",a["Pattern"],2),alt_repeat,next(s for s in rand.outputs if s.enabled))
    alt=g.logic("AND",alt,g.logic("AND",alt_valid,m("GREATER_THAN",a["Pattern"],0)))
    def instance(k,p,d,scale,sel=True,deform=None,geo=None):
        return g.group(place,Curve=curve,Points=p,Segment=seg[k]["Geometry"] if geo is None else geo,
                       Distance=m("ADD",d,a["Section Offset"]),Scale_X=scale,Selection=sel,Deform=a["Deform"] if deform is None else deform,Snap_90=a["Snap 90"])["Geometry"]
    def ratio(size,key):
        return m("DIVIDE",size,m("MAXIMUM",EPS,w[key]))
    base=instance("Default",pts,distance,ratio(width,"Default"),g.logic("AND",use,g.logic("NOT",alt)))
    variation=instance("Alternate",pts,distance,ratio(width,"Alternate"),g.logic("AND",use,alt))
    one=g.line(1)
    first=instance("Start",one,m("MULTIPLY",start,.5),capscale,m("GREATER_THAN",start,EPS))
    last=instance("End",one,m("SUBTRACT",length,m("MULTIPLY",end,.5)),capscale,m("GREATER_THAN",end,EPS))
    # Filler/crop occupy the residual space after the last full segment and a gap.
    occupied=m("ADD",m("MULTIPLY",count,width),m("MULTIPLY",gaps,gap))
    before=m("ADD",occupied,g.switch("FLOAT",m("GREATER_THAN",count,0),0,a["Spacing"]))
    remain=m("MAXIMUM",0,m("SUBTRACT",available,before))
    taildist=m("ADD",m("ADD",start,before),m("MULTIPLY",remain,.5))
    fill=instance("Filler",one,taildist,ratio(remain,"Filler"),
                  g.logic("AND",m("COMPARE",a["Fit"],3),g.logic("AND",m("GREATER_THAN",remain,EPS),m("GREATER_THAN",w["Filler"],EPS))))
    # Intersect the normalized default mesh with a local clipping box.
    cutwidth=m("MINIMUM",remain,w["Default"])
    mn,mx=g.xyz(seg["Default"]["Min"]),g.xyz(seg["Default"]["Max"])
    box=g.set(g.node("GeometryNodeMeshCube"),Size=g.vec(m("MAXIMUM",cutwidth,EPS),
               m("ADD",m("SUBTRACT",mx["Y"],mn["Y"]),.02),
               m("ADD",m("SUBTRACT",mx["Z"],mn["Z"]),.02))).outputs["Mesh"]
    box=g.transform(box,g.vec(m("MULTIPLY",m("SUBTRACT",cutwidth,w["Default"]),.5),
                               m("MULTIPLY",m("ADD",mx["Y"],mn["Y"]),.5),
                               m("MULTIPLY",m("ADD",mx["Z"],mn["Z"]),.5)))
    boolean=g.node("GeometryNodeMeshBoolean",operation="INTERSECT")
    g.connect(boolean.inputs["Mesh 2"],seg["Default"]["Geometry"])
    g.connect(boolean.inputs["Mesh 2"],box)
    cropped=g.transform(boolean.outputs["Mesh"],g.vec(m("MULTIPLY",m("SUBTRACT",w["Default"],cutwidth),.5),0,0))
    crop=instance("Default",one,m("ADD",m("ADD",start,before),m("MULTIPLY",cutwidth,.5)),1,
                  g.logic("AND",m("COMPARE",a["Fit"],4),m("GREATER_THAN",cutwidth,EPS)),geo=cropped)
    crop=g.switch("GEOMETRY",m("COMPARE",a["Fit"],4),None,crop)
    # Evenly overlay, centered on each interval, within the cap boundaries.
    evenstep=m("MAXIMUM",a["Evenly Spacing"],.01)
    evenn=m("MINIMUM",a["Max Segments"],m("FLOOR",m("DIVIDE",available,evenstep)))
    ep=g.line(evenn)
    overlay=instance("Evenly",ep,m("ADD",start,m("MULTIPLY",m("ADD",idx,.5),evenstep)),1,
                     g.logic("AND",m("LESS_THAN",idx,evenn),m("GREATER_THAN",w["Evenly"],EPS)),False)
    # Same corner detection/orientation is shared by both placement modes.
    sharp, incoming, outgoing=corner_fields(g,a["Corner Angle"])
    direction=corner_direction(g,incoming,outgoing,a["Corner Orientation"],a["Snap 90"])
    cornerselect=g.logic("AND",a["Place Corners"],g.logic("AND",sharp,m("GREATER_THAN",w["Corner"],EPS)))
    corners=g.instance(curve,seg["Corner"]["Geometry"],rotation=g.rotation(direction),selection=cornerselect)
    result=g.join(base,variation,first,last,fill,crop,overlay,corners)
    return g.finish(g.switch("GEOMETRY",a["Realize"],result,g.realize(result)))


def corner_fields(g,angle):
    pos=g.node("GeometryNodeInputPosition").outputs[0]
    idx=g.index()
    def neighbor(offset):
        off=g.set(g.node("GeometryNodeOffsetPointInCurve"),Point_Index=idx,Offset=offset).outputs
        p=g.set(g.node("GeometryNodeFieldAtIndex",data_type="FLOAT_VECTOR",domain="POINT"),
                Index=off["Point Index"],Value=pos).outputs[0]
        return off["Is Valid Offset"],p
    pvalid,prev=neighbor(-1)
    nvalid,nxt=neighbor(1)
    dv1=g.vector("SUBTRACT",pos,prev)
    dv2=g.vector("SUBTRACT",nxt,pos)
    incoming=g.vector("NORMALIZE",dv1)
    outgoing=g.vector("NORMALIZE",dv2)
    dot=g.vector("DOT_PRODUCT",incoming,outgoing)
    threshold=g.math("COSINE",g.math("MULTIPLY",angle,pi/180))
    valid=g.logic("AND",g.logic("AND",pvalid,nvalid),g.logic("AND",g.math("GREATER_THAN",g.vector("LENGTH",dv1),EPS),g.math("GREATER_THAN",g.vector("LENGTH",dv2),EPS)))
    return g.logic("AND",valid,g.logic("AND",g.math("LESS_THAN",dot,1-EPS),g.math("LESS_THAN",dot,g.math("ADD",threshold,EPS)))),incoming,outgoing


def corner_direction(g,incoming,outgoing,orientation,snap):
    bisector=g.vector("NORMALIZE",g.vector("ADD",incoming,outgoing))
    bisector=g.switch("VECTOR",g.math("LESS_THAN",g.vector("LENGTH",bisector),EPS),bisector,incoming)
    d=g.switch("VECTOR",g.math("COMPARE",orientation,1),incoming,outgoing)
    d=g.switch("VECTOR",g.math("COMPARE",orientation,2),d,bisector)
    return g.snap_direction(d,snap)


def sample_index(g,geometry,field,index,typ="FLOAT",domain="POINT"):
    n=g.node("GeometryNodeSampleIndex",data_type=typ,domain=domain)
    g.set(n,Geometry=geometry,Value=field,Index=index)
    return n.outputs[0]


def corner_aware_group(src,inner):
    g=Graph("Corner-aware section layout")
    a=linear_sockets(g)
    curve=a["Geometry"];m=g.math
    length=g.set(g.node("GeometryNodeCurveLength"),Curve=curve).outputs[0]
    point_count=g.set(g.node("GeometryNodeAttributeDomainSize",component="CURVE"),Geometry=curve).outputs["Point Count"]
    cyc=sample_index(g,curve,g.node("GeometryNodeInputSplineCyclic").outputs[0],0,"BOOLEAN","CURVE")
    sharp,incoming,outgoing=corner_fields(g,a["Corner Angle"])
    direction=corner_direction(g,incoming,outgoing,a["Corner Orientation"],a["Snap 90"])
    source=g.group(src,Object=a["Corner"])
    has_corner=m("GREATER_THAN",source["Width"],EPS)
    # Project the corner bounding box onto each adjoining tangent. This gives
    # directional clearance for aligned boxes and L-shaped corner modules.
    mn,mx=g.xyz(source["Min"]),g.xyz(source["Max"])
    halfx=m("MULTIPLY",source["Width"],.5)
    yextent=m("MAXIMUM",m("ABSOLUTE",mn["Y"]),m("ABSOLUTE",mx["Y"]))
    side,up=g.frame(direction)
    # Include Z projection for sloping paths. Local Z origin remains unchanged.
    zextent=m("MAXIMUM",m("ABSOLUTE",mn["Z"]),m("ABSOLUTE",mx["Z"]))
    def extent(tangent):
        def term(axis,h):return m("MULTIPLY",m("ABSOLUTE",g.vector("DOT_PRODUCT",tangent,axis)),h)
        projected=m("ADD",m("ADD",term(direction,halfx),term(side,yextent)),term(up,zextent))
        requested=g.switch("FLOAT",m("GREATER_THAN",a["Corner Clearance"],EPS),projected,a["Corner Clearance"])
        return g.switch("FLOAT",g.logic("AND",sharp,has_corner),0,requested)
    in_clear=extent(incoming)
    out_clear=extent(outgoing)
    corners=g.instance(curve,source["Geometry"],rotation=g.rotation(direction),selection=g.logic("AND",sharp,has_corner))
    # Walk control points in spline order. Each sharp point or final endpoint
    # closes one independent fitting range. Cyclic paths get a final seam.
    ri=g.node("GeometryNodeRepeatInput","Walk control points")
    ro=g.node("GeometryNodeRepeatOutput","Accumulate fitted sections")
    ro.repeat_items.new("FLOAT","Previous Distance")
    ro.repeat_items.new("FLOAT","Previous Clearance")
    ri.pair_with_output(ro)
    g.connect(ri.inputs["Iterations"],m("MAXIMUM",0,m("SUBTRACT",point_count,g.switch("INT",cyc,1,0))))
    g.connect(ri.inputs["Previous Distance"],0)
    g.connect(ri.inputs["Previous Clearance"],g.switch("FLOAT",cyc,0,sample_index(g,curve,out_clear,0)))
    index=m("ADD",ri.outputs["Iteration"],1)
    seam=m("GREATER_THAN",index,m("SUBTRACT",point_count,.5))
    safe_index=g.switch("INT",seam,index,0)
    last=g.logic("OR",seam,g.logic("AND",g.logic("NOT",cyc),m("COMPARE",index,m("SUBTRACT",point_count,1))))
    issharp=sample_index(g,curve,sharp,safe_index,"BOOLEAN")
    boundary=g.logic("OR",last,issharp)
    param=g.node("GeometryNodeSplineParameter").outputs["Length"]
    dist=g.switch("FLOAT",last,sample_index(g,curve,param,safe_index),length)
    prev=ri.outputs["Previous Distance"]
    raw_len=m("MAXIMUM",0,m("SUBTRACT",dist,prev))
    start_gap=m("MINIMUM",ri.outputs["Previous Clearance"],m("MULTIPLY",raw_len,.499))
    finish_gap=m("MINIMUM",sample_index(g,curve,in_clear,safe_index),m("MULTIPLY",raw_len,.499))
    start=m("ADD",prev,start_gap)
    span=m("MAXIMUM",0,m("SUBTRACT",raw_len,m("ADD",start_gap,finish_gap)))
    first=g.logic("AND",g.logic("NOT",cyc),m("LESS_THAN",prev,EPS))
    end=g.logic("AND",g.logic("NOT",cyc),last)
    n=g.node("GeometryNodeGroup","Fit this section")
    n.node_tree=inner
    for k,v in a.items():
        g.connect(n.inputs[k],False if k=="Deform" else v)
    for k,v in [("Section Offset",start),("Section Length",span),("Allow Start",first),("Allow End",end),("Place Corners",False),("Realize",False)]:
        g.connect(n.inputs[k],v)
    section=g.switch("GEOMETRY",g.logic("AND",boundary,m("GREATER_THAN",span,EPS)),None,n.outputs[0])
    g.connect(ro.inputs["Geometry"],g.join(ri.outputs["Geometry"],section))
    g.connect(ro.inputs["Previous Distance"],g.switch("FLOAT",boundary,prev,dist))
    g.connect(ro.inputs["Previous Clearance"],g.switch("FLOAT",boundary,ri.outputs["Previous Clearance"],sample_index(g,curve,out_clear,safe_index)))
    result=g.join(ro.outputs["Geometry"],corners)
    return g.finish(g.switch("GEOMETRY",a["Realize"],result,g.realize(result)))


def linear_group(src,place):
    inner=linear_single(src,place)
    aware=corner_aware_group(src,inner)
    g=Graph("Linear",True)
    a=linear_sockets(g,menus=True)
    def menu_value(name, choices, default):
        n=g.node("GeometryNodeMenuSwitch",name,data_type="INT")
        n.enum_items.clear()
        for i,choice in enumerate(choices):
            n.enum_items.new(choice)
            n.inputs[choice].default_value=i
        g.connect(n.inputs["Menu"],a[name])
        next(s for s in g.tree.interface.items_tree if s.name==name and s.in_out=="INPUT").default_value=default
        return n.outputs[0]
    a["Fit"]=menu_value("Fit",["Fixed","Stretch","Distribute","Fill","Crop"],"Stretch")
    a["Pattern"]=menu_value("Pattern",["Default","Alternate","Random"],"Default")
    alignment=menu_value("Alignment",["Follow Curve","Corner Aware","Deform Along Curve"],"Corner Aware")
    del a["Alignment"]
    a["Deform"]=g.math("COMPARE",alignment,2)
    a["Corner Orientation"]=menu_value("Corner Orientation",["Incoming","Outgoing","Bisector"],"Incoming")
    size=g.set(g.node("GeometryNodeAttributeDomainSize",component="CURVE"),Geometry=a["Geometry"]).outputs["Spline Count"]
    ri=g.node("GeometryNodeRepeatInput","Each spline")
    ro=g.node("GeometryNodeRepeatOutput","Collect spline outputs")
    ri.pair_with_output(ro)
    g.connect(ri.inputs["Iterations"],size)
    sep=g.set(g.node("GeometryNodeSeparateGeometry",domain="CURVE"),Geometry=a["Geometry"],
              Selection=g.math("COMPARE",g.index(),ri.outputs["Iteration"])).outputs["Selection"]
    inner_node=g.node("GeometryNodeGroup","Generate one spline")
    inner_node.node_tree=inner
    for k,v in a.items():g.connect(inner_node.inputs[k],sep if k=="Geometry" else v)
    aware_node=g.node("GeometryNodeGroup","Fit straight sections separately")
    aware_node.node_tree=aware
    for k,v in a.items():g.connect(aware_node.inputs[k],sep if k=="Geometry" else v)
    result=g.switch("GEOMETRY",g.math("COMPARE",alignment,1),inner_node.outputs[0],aware_node.outputs[0])
    combined=g.join(ri.outputs["Geometry"],result)
    g.connect(ro.inputs["Geometry"],combined)
    return g.finish(ro.outputs["Geometry"])


def grid_group(src):
    g=Graph("Grid",True)
    g.socket("Geometry","Geometry")
    role={}
    for name in ["Default","Alternate","Left","Right","Bottom","Top","Corner"]:
        role[name]=g.socket(name,"Object",description="Optional border replacement" if name not in ("Default","Alternate") else "Source module (+X width, +Z height)")
    width=g.socket("Width","Float",8,"Total width",.001)
    height=g.socket("Height","Float",4,"Total height",.001)
    gapx=g.socket("Gap X","Float",0,"Horizontal gap",0)
    gapz=g.socket("Gap Z","Float",0,"Vertical gap",0)
    stretch=g.socket("Stretch to Fit","Bool",True)
    flat=g.socket("Horizontal","Bool",False,"Rotate assembled XZ grid onto XY plane")
    altmode=g.socket("Alternate Pattern","Bool",False,"Checkerboard alternate module")
    real=g.socket("Realize","Bool",False)
    maxaxis=g.socket("Max per Axis","Int",100,"Safety limit per grid axis",1,500)
    g.socket("Geometry","Geometry",out=True)
    m=g.math
    seg={k:g.group(src,Object=v,Center_Z=True) for k,v in role.items()}
    def axis(total,size,gap):
        raw=m("DIVIDE",m("ADD",total,gap),m("MAXIMUM",EPS,m("ADD",size,gap)))
        n=g.switch("FLOAT",stretch,m("FLOOR",raw),m("MAXIMUM",1,m("ROUND",raw)))
        n=m("MINIMUM",maxaxis,n)
        gap=g.switch("FLOAT",stretch,gap,m("MINIMUM",gap,m("DIVIDE",total,m("MAXIMUM",n,1))))
        fitted=m("DIVIDE",m("SUBTRACT",total,m("MULTIPLY",m("MAXIMUM",0,m("SUBTRACT",n,1)),gap)),m("MAXIMUM",1,n))
        return n,g.switch("FLOAT",stretch,size,fitted),gap
    nx,sx,gapx=axis(width,seg["Default"]["Width"],gapx)
    nz,sz,gapz=axis(height,seg["Default"]["Height"],gapz)
    total=m("MULTIPLY",nx,nz)
    idx=g.index()
    ix=m("MODULO",idx,m("MAXIMUM",nx,1))
    iz=m("FLOOR",m("DIVIDE",idx,m("MAXIMUM",nx,1)))
    x=m("ADD",m("MULTIPLY",ix,m("ADD",sx,gapx)),m("MULTIPLY",sx,.5))
    z=m("ADD",m("MULTIPLY",iz,m("ADD",sz,gapz)),m("MULTIPLY",sz,.5))
    points=g.position(g.line(total),g.vec(x,0,z))
    valid=g.logic("AND",m("LESS_THAN",idx,total),
                  g.logic("AND",m("GREATER_THAN",seg["Default"]["Width"],EPS),m("GREATER_THAN",seg["Default"]["Height"],EPS)))
    left=m("COMPARE",ix,0); right=m("COMPARE",ix,m("SUBTRACT",nx,1))
    bottom=m("COMPARE",iz,0); top=m("COMPARE",iz,m("SUBTRACT",nz,1))
    corner=g.logic("AND",g.logic("OR",left,right),g.logic("OR",bottom,top))
    checker=g.logic("AND",altmode,m("GREATER_THAN",m("MODULO",m("ADD",ix,iz),2),.5))
    taken=None
    pieces=[]
    for k,cond in [("Corner",corner),("Top",top),("Bottom",bottom),("Left",left),("Right",right),("Alternate",checker),("Default",True)]:
        eligible=g.logic("AND",cond,g.logic("AND",m("GREATER_THAN",seg[k]["Width"],EPS),m("GREATER_THAN",seg[k]["Height"],EPS)))
        sel=g.logic("AND",valid,eligible)
        if taken is not None:sel=g.logic("AND",sel,g.logic("NOT",taken))
        taken=eligible if taken is None else g.logic("OR",taken,eligible)
        scale=g.vec(m("DIVIDE",sx,m("MAXIMUM",EPS,seg[k]["Width"])),1,
                    m("DIVIDE",sz,m("MAXIMUM",EPS,seg[k]["Height"])))
        pieces.append(g.instance(points,seg[k]["Geometry"],scale=scale,selection=sel))
    result=g.join(*pieces)
    rotated=g.set(g.node("GeometryNodeTransform"),Geometry=result,Rotation=(-pi/2,0,0)).outputs[0]
    result=g.switch("GEOMETRY",flat,result,rotated)
    return g.finish(g.switch("GEOMETRY",real,result,g.realize(result)))


def modifier_tree(kind):
    name=PREFIX+kind
    tree=next((t for t in bpy.data.node_groups if t.name.startswith(name) and t.get("splinewright_version")=="0.2.0"),None)
    if tree is None:
        src=source_group()
        tree=linear_group(src,placement_group()) if kind=="Linear" else grid_group(src)
        tree["splinewright_version"]="0.2.0"
    return tree


def make_modifier(obj, kind):
    tree=modifier_tree(kind)
    mod=obj.modifiers.new(PREFIX+kind,"NODES")
    mod.node_group=tree
    # Initialise socket values explicitly; native defaults otherwise apply.
    for s in tree.interface.items_tree:
        if s.item_type=="SOCKET" and s.in_out=="INPUT" and s.socket_type not in ("NodeSocketGeometry","NodeSocketObject","NodeSocketMenu"):
            mod[s.identifier]=s.default_value
    obj.update_tag()
    return mod


def menu_identifier(tree,name,choice):
    node=next(n for n in tree.nodes if n.bl_idname=="GeometryNodeMenuSwitch" and n.label==name)
    return int(node.inputs[choice].identifier.split("_")[-1])


def upgrade_linear_modifier(obj,mod):
    """Explicit migration of a 0.1 linear modifier, preserving its inputs and stack position."""
    old=mod.node_group
    if old is None or not old.name.startswith(PREFIX+"Linear") or old.get("splinewright_version")!="0.1.0":
        raise ValueError("Not a Splinewright 0.1 linear modifier")
    values={}
    for sock in old.interface.items_tree:
        if sock.item_type!="SOCKET" or sock.in_out!="INPUT" or sock.socket_type=="NodeSocketGeometry":
            continue
        val=mod.get(sock.identifier,getattr(sock,"default_value",None))
        if sock.socket_type=="NodeSocketMenu":
            n=next(n for n in old.nodes if n.bl_idname=="GeometryNodeMenuSwitch" and n.label==sock.name)
            val=next((i.name for i in n.inputs if i.identifier==f"Item_{val}"),sock.default_value)
        values[sock.name]=val
    values["Alignment"]="Deform Along Curve" if values.pop("Deform",False) else "Corner Aware"
    # Preserve old geometry groups; only switch the chosen modifier.
    old.use_fake_user=True
    tree=modifier_tree("Linear")
    mod.node_group=tree
    for sock in tree.interface.items_tree:
        if sock.item_type!="SOCKET" or sock.in_out!="INPUT" or sock.socket_type=="NodeSocketGeometry":continue
        val=values.get(sock.name,getattr(sock,"default_value",None))
        if sock.socket_type=="NodeSocketMenu":val=menu_identifier(tree,sock.name,val)
        # A group replacement can reuse overlapping socket identifiers; explicitly
        # initialise all new defaults instead of inheriting stale ID properties.
        if val is not None:mod[sock.identifier]=val
        elif sock.socket_type=="NodeSocketObject":mod[sock.identifier]=None
    obj.update_tag()
    return mod


class SPLINEWRIGHT_OT_upgrade(bpy.types.Operator):
    bl_idname="object.splinewright_upgrade_linear"
    bl_label="Upgrade 0.1 Linear"
    bl_description="Switch existing Splinewright 0.1 linear modifiers on the active object to 0.2; preserve their input settings. Custom old graph edits are not transferred"
    bl_options={"REGISTER","UNDO"}
    @classmethod
    def poll(cls,context):
        return context.object is not None and any(m.type=="NODES" and m.node_group and m.node_group.name.startswith(PREFIX+"Linear") and m.node_group.get("splinewright_version")=="0.1.0" for m in context.object.modifiers)
    def execute(self,context):
        obj=context.object
        count=0
        for m in obj.modifiers:
            if m.type=="NODES" and m.node_group and m.node_group.name.startswith(PREFIX+"Linear") and m.node_group.get("splinewright_version")=="0.1.0":
                upgrade_linear_modifier(obj,m)
                count+=1
        self.report({"INFO"},f"Upgraded {count} linear modifier(s)")
        return {"FINISHED"}


class SPLINEWRIGHT_OT_linear(bpy.types.Operator):
    bl_idname="object.splinewright_linear"
    bl_label="Splinewright – Linear"
    bl_description="Add a live spline-driven modular generator"
    bl_options={"REGISTER","UNDO"}
    @classmethod
    def poll(cls,context):return context.object is not None and context.object.type=="CURVE"
    def execute(self,context):
        make_modifier(context.object,"Linear")
        return {"FINISHED"}


class SPLINEWRIGHT_OT_grid(bpy.types.Operator):
    bl_idname="object.splinewright_grid"
    bl_label="Splinewright – Grid"
    bl_description="Add a live two-axis modular generator to the selected mesh"
    bl_options={"REGISTER","UNDO"}
    @classmethod
    def poll(cls,context):return context.object is not None and context.object.type=="MESH"
    def execute(self,context):
        make_modifier(context.object,"Grid")
        return {"FINISHED"}


class SPLINEWRIGHT_PT_tools(bpy.types.Panel):
    bl_label="Splinewright"
    bl_idname="SPLINEWRIGHT_PT_tools"
    bl_space_type="PROPERTIES"
    bl_region_type="WINDOW"
    bl_context="modifier"
    def draw(self,context):
        col=self.layout.column(align=True)
        col.operator("object.splinewright_linear",icon="CURVE_DATA")
        col.operator("object.splinewright_grid",icon="MESH_GRID")
        if SPLINEWRIGHT_OT_upgrade.poll(context):
            col.operator("object.splinewright_upgrade_linear",icon="FILE_REFRESH")
        col.label(text="Linear: select a curve.")
        col.label(text="Grid: select a mesh.")


classes=(SPLINEWRIGHT_OT_linear,SPLINEWRIGHT_OT_grid,SPLINEWRIGHT_OT_upgrade,SPLINEWRIGHT_PT_tools)


def register():
    for cls in classes:bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):bpy.utils.unregister_class(cls)


if __name__=="__main__":
    register()

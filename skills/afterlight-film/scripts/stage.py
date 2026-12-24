"""Blender 4.3+ local scene builder. All positions are metres, Z is up, camera looks toward +Y."""
import bpy
from math import radians, sin, cos, pi, isfinite, tan
from mathutils import Vector


def vec(data, n=3):
    if len(data) != n or not all(isinstance(x, (int, float)) and isfinite(x) and abs(x) < 100000 for x in data):
        raise ValueError(f"Expected {n} finite coordinates.")
    return tuple(data)


def linear(color):
    if isinstance(color, str):
        color = bytes.fromhex(color.lstrip("#"))
    if len(color) != 3 or any(v < 0 or v > 255 for v in color):
        raise ValueError("Expected an RGB triplet or #RRGGBB.")
    return tuple(((v/255+.055)/1.055)**2.4 if v > 10 else v/3294.6 for v in color)


def material(key, spec):
    mat = bpy.data.materials.new(key)
    mat.use_nodes = True
    nd, ln = mat.node_tree.nodes, mat.node_tree.links
    bs = nd.get('Principled BSDF')
    bs.inputs['Base Color'].default_value = (*linear(spec.get("color", "#eeeeea")), 1)
    for prop, slot, d in (("rough", "Roughness", .55), ("metal", "Metallic", 0),
                          ("specular", "Specular IOR Level", .35), ("coat", "Coat Weight", 0),
                          ("sheen", "Sheen Weight", 0), ("transmission", "Transmission Weight", 0),
                          ("sss", "Subsurface Weight", 0)):
        x = spec.get(prop, d)
        if not 0 <= x <= 1:
            raise ValueError(f"{key}/{prop} must be 0..1.")
        bs.inputs[slot].default_value = x
    if spec.get("emission"):
        bs.inputs["Emission Color"].default_value = (*linear(spec["color"]), 1)
        bs.inputs["Emission Strength"].default_value = spec["emission"]
    if spec.get("grain"):
        # Object coordinates after scale application. Grain is a distance in metres.
        length = spec["grain"]
        if not .00001 <= length <= 20:
            raise ValueError("Unreasonable texture scale")
        tc = nd.new("ShaderNodeTexCoord")
        noise = nd.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 1/length
        noise.inputs["Detail"].default_value = 3.5
        noise.inputs["Roughness"].default_value = .56
        ln.new(tc.outputs["Object"], noise.inputs["Vector"])
        bump = nd.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = .21
        bump.inputs["Distance"].default_value = min(.003, length*.09)
        ln.new(noise.outputs["Fac"], bump.inputs["Height"])
        ln.new(bump.outputs["Normal"], bs.inputs["Normal"])
        tc.location, noise.location, bump.location = (-930, 0), (-700, 0), (-390, 0)
    return mat


def aim(o, target):
    direction = Vector(vec(target))-o.location
    if direction.length < .001:
        raise ValueError("Target coincides with lens or light")
    o.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()
    return direction.length


def light(spec):
    data = bpy.data.lights.new(spec["name"], "AREA")
    data.shape, data.size = 'DISK', float(spec["size"])
    data.energy = float(spec["watts"])
    data.color = linear(spec.get("color", "#fff0db"))
    obj = bpy.data.objects.new(spec["name"], data)
    bpy.context.collection.objects.link(obj)
    obj.location = vec(spec["at"])
    aim(obj, spec["look"])
    return obj


def create_node(n, materials, length):
    op = bpy.ops.mesh
    shape = n["shape"]
    if shape == "group":
        obj = bpy.data.objects.new(n["name"], None)
        bpy.context.collection.objects.link(obj)
        obj.empty_display_size = .02
    else:
        if shape == "box":
            op.primitive_cube_add(size=1)
        elif shape == "ellipsoid":
            op.primitive_uv_sphere_add(segments=48, ring_count=24, radius=.5)
        elif shape == "cylinder":
            op.primitive_cylinder_add(vertices=64, radius=.5, depth=1)
        elif shape == "cone":
            op.primitive_cone_add(vertices=48, radius1=.5, radius2=.5*n.get("taper", .3), depth=1)
        elif shape == "ring":
            op.primitive_torus_add(major_segments=64, minor_segments=16, major_radius=.45,
                                   minor_radius=n.get("tube", .05))
        else:
            raise ValueError("Unknown shape "+shape)
        obj = bpy.context.object
        obj.name = n["name"]
        size = vec(n["size"])
        if min(size) <= 0:
            raise ValueError("Geometry needs positive dimensions.")
        obj.dimensions = size
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        for poly in obj.data.polygons:
            poly.use_smooth = shape in ("ellipsoid", "ring") or (shape in ("cone", "cylinder") and len(poly.vertices) == 4)
        radius = n.get("bevel", 0)
        if radius > 0:
            bevel = obj.modifiers.new("Edge roll", 'BEVEL')
            bevel.width = min(radius, .45*min(size))
            bevel.segments, bevel.harden_normals = 4, True
            obj.modifiers.new("Face normals", 'WEIGHTED_NORMAL')
        obj.data.materials.append(materials[n["mat"]])
    obj.location = vec(n["at"])
    obj.rotation_euler = [radians(v) for v in vec(n.get("rot", (0, 0, 0)))]
    if "end" in n:
        for key in ("location", "rotation_euler"):
            obj.keyframe_insert(key, frame=1)
        obj.location = vec(n["end"].get("at", obj.location))
        if "rot" in n["end"]:
            obj.rotation_euler = [radians(v) for v in vec(n["end"]["rot"])]
        for key in ("location", "rotation_euler"):
            obj.keyframe_insert(key, frame=length)
    return obj


def photo_set(path, row):
    """An archival interlude. The photo is printed on a mesh, never used as a deforming actor."""
    image = bpy.data.images.load(str(path))
    image.pack()
    ratio = image.size[0]/image.size[1]
    x = min(.375, .195*ratio)
    z = x/ratio
    center = z/2+.032
    surface = material("Silk photographic paper", dict(color="#ffffff", rough=.62, specular=.18))
    nodes, links = surface.node_tree.nodes, surface.node_tree.links
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = image
    tex.location = (-520, 90)
    bs = nodes.get("Principled BSDF")
    links.new(tex.outputs["Color"], bs.inputs["Base Color"])
    links.new(tex.outputs["Color"], bs.inputs["Emission Color"])
    bs.inputs["Emission Strength"].default_value = .14
    bpy.ops.mesh.primitive_plane_add(size=1, location=(0, -.0132, center), rotation=(pi/2, 0, 0))
    ob = bpy.context.object
    ob.name, ob.scale = "Archival print", (x, z, 1)
    ob.data.materials.append(surface)
    base = row["rgb"]
    warm = base[0] > base[2]+8
    mats = dict(wall=dict(color=[round(26+.34*c) for c in base], rough=.87, grain=.008),
                wood=dict(color="#694536" if warm else "#45342a", rough=.49, grain=.002),
                mount=dict(color="#e4decf", rough=.8, grain=.0007),
                edge=dict(color="#97714c", rough=.33, metal=.74, grain=.0006),
                shade=dict(color="#283333", rough=.66, grain=.005))
    boxes = [
        ("Wall", "wall", (0, .39, .4), (3, .04, 2), .004),
        ("Oak", "wood", (0, 0, -.021), (2.4, .95, .042), .006),
        ("Back", "wood", (0, 0, center), (x+.048, .022, z+.048), .002),
        ("Mount", "mount", (0, -.012, center), (x+.039, .0022, z+.039), .0004),
        ("Foot", "edge", (0, .005, .004), (x*.88, .045, .008), .0015),
    ]
    for s in (-1, 1):
        boxes.extend([(f"Edge X {s}", "edge", (s*(x/2+.022), -.014, center), (.005, .009, z+.044), .0007),
                      (f"Edge Z {s}", "edge", (0, -.014, center+s*(z/2+.022)), (x+.049, .009, .005), .0007)])
    for i in range(7):
        boxes.append((f"Wall batten {i}", "wood", (-.51+i*.058, .335, .44), (.025, .03, .88), .002))
    nodespec = [dict(name=k, shape="box", mat=m, at=p, size=d, bevel=b) for k,m,p,d,b in boxes]
    for i in range(3):
        nodespec.append(dict(shape="cylinder", name=f"Still life {i}", mat="shade" if i != 1 else "edge",
                             size=(.094-.012*i,.094-.012*i,.064), at=(x/2+.11, .1, .032+i*.064), bevel=.002))
    return dict(materials=mats, nodes=nodespec, look=[0,-.012,center],
                distance=max(x+.09, (z+.084)*16/9)*row["lens"]/36,
                world="#9ba6b8", world_strength=.18, focus=3.5,
                lights=[dict(name="Window", at=(-.55,-.26,.55), look=(0,0,.1), watts=6, size=.37, color="#ffe1ba"),
                        dict(name="Softbox", at=(.42,-.55,.38), look=(0,0,.1), watts=3.2, size=.62, color="#dbeaff"),
                        dict(name="Sun patch", at=(.3,.18,.32), look=(-.1,.38,.19), watts=3.2, size=.18, color="#ffcc91")])


def camera(row, scene, design):
    data = bpy.data.cameras.new("Lens")
    obj = bpy.data.objects.new("Camera", data)
    scene.collection.objects.link(obj)
    scene.camera = obj
    data.lens = row["lens"]
    data.sensor_width, data.clip_start, data.clip_end = 36, .005, 4000
    data.dof.use_dof = True
    data.dof.aperture_fstop = design.get("focus", 5.6)
    data.dof.aperture_blades = 9
    target = Vector(vec(design["look"]))
    dist = design["distance"]
    if not .02 < dist < 3900:
        raise ValueError("Set the camera distance in metres.")
    a, b = {"still": ((0,1,.04),(0,1,.04)), "approach": ((-.085,1.12,.08),(.015,1,.04)),
            "reveal": ((0,1,.025),(.116,1.15,.07)), "rise": ((-.045,1,.012),(-.03,1.02,.17)),
            "slide-left": ((.14,1.04,.05),(-.09,1.02,.05)), "slide-right": ((-.14,1.04,.05),(.09,1.02,.05))}[row["camera"]]
    for frame, name, offset in ((1, "from", a), (scene.frame_end, "to", b)):
        x,d,z = offset
        pos = design.get(name, target+Vector((x,-d,z))*dist)
        obj.location = vec(pos)
        length = aim(obj, design.get("look_end",target) if name == "to" else target)
        data.dof.focus_distance = length
        obj.keyframe_insert("location", frame=frame)
        obj.keyframe_insert("rotation_euler", frame=frame)
        data.dof.keyframe_insert("focus_distance", frame=frame)
    return obj


def build(job):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    row = job["shot"]
    scene.name = row["id"]
    scene.unit_settings.system = 'METRIC'
    scene.frame_start, scene.frame_end = 1, row["end"]-row["start"]
    scene.render.fps = row["fps"]
    scene.render.resolution_x, scene.render.resolution_y = 1920,1080
    scene.render.resolution_percentage = 100
    scene.render.engine = 'CYCLES'
    scene.view_settings.view_transform = 'AgX'
    if row["kind"] == "album":
        design = photo_set(job["image"], row)
    elif row["kind"] == "cg" and row.get("design", {}).get("nodes"):
        design = row["design"]
    else:
        raise ValueError("This beat needs an authored CG design or a separately built .blend scene.")
    scene.world = bpy.data.worlds.new("Ambient")
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (*linear(design.get("world","#b6ccda")),1)
    bg.inputs["Strength"].default_value = design.get("world_strength", .27)
    if not 0 < len(design["nodes"]) <= 600 or not 0 < len(design["lights"]) <= 16:
        raise ValueError("Use a nonempty light list and a modest procedural scene.")
    mats = {name:material(name, spec) for name, spec in design["materials"].items()}
    forms = {}
    for n in design["nodes"]:
        key = n["name"]
        if key in forms:
            raise ValueError("Duplicate mesh name "+key)
        obj = create_node(n, mats, scene.frame_end)
        if "parent" in n:
            obj.parent = forms[n["parent"]]
        forms[key] = obj
    for item in design["lights"]:
        light(item)
    camera(row, scene, design)
    if design.get("acting"):
        from performance import apply
        apply(scene, design["acting"])
    scene.frame_set(1)
    scene["shot_signature"] = row["take"]
    scene["source_id"] = row["photo"]
    scene.render.filepath = "//preview/"
    scene.cycles.samples = 8
    scene.render.threads_mode, scene.render.threads = 'FIXED', 3
    if bpy.ops.wm.save_as_mainfile(filepath=job["output"], compress=True) != {'FINISHED'}:
        raise RuntimeError("Blender did not save the scene.")

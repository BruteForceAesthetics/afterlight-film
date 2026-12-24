"""Measure marked contact points and limb direction on the evaluated rig."""
import math
import bpy
from mathutils import Vector
from common import save


def surface_check(scene, tests):
    """Sample actual shader inputs and identical transformed meshes, not just names."""
    import hashlib
    flags, reports = [], []
    for item in tests:
        name = item["object"]
        for frame in item.get("frames", [1,scene.frame_end]):
            if not 1 <= frame <= scene.frame_end:
                raise ValueError("Surface frame outside local shot.")
            scene.frame_set(frame)
            graph = bpy.context.evaluated_depsgraph_get()
            ob = scene.objects[name].evaluated_get(graph)
            if ob.type != 'MESH':
                raise ValueError("Surface tests require mesh objects.")
            mat = ob.material_slots[item.get("slot",0)].material
            if not mat or not mat.node_tree:
                raise ValueError("Surface needs a node material.")
            bs = [n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED']
            status = []
            values = {}
            if len(bs) != 1:
                status.append("inspect layered shader")
            else:
                for label, bounds in item.get("ranges",{}).items():
                    socket = bs[0].inputs[label]
                    if socket.is_linked:
                        status.append(label+" linked, inspect lighting in render")
                        continue
                    v = float(socket.default_value)
                    values[label] = round(v,5)
                    if not bounds[0] <= v <= bounds[1]:
                        status.append(label+" outside approved range")
            def fingerprint(o):
                h = hashlib.sha256()
                for v in o.data.vertices:
                    h.update(("%.6f %.6f %.6f\n" % tuple(o.matrix_world @ v.co)).encode("ascii"))
                return h.digest()
            ref = fingerprint(ob)
            for other in scene.objects:
                if other.name == name or other.type != "MESH" or other.hide_render:
                    continue
                alt = other.evaluated_get(graph)
                if len(alt.data.vertices)==len(ob.data.vertices) and fingerprint(alt)==ref:
                    status.append("coincident geometry "+other.name)
            report = dict(name=name, frame=frame, material=mat.name, values=values)
            reports.append(report)
            if status:
                flags.append(dict(**report, reasons=status))
    return flags,reports


def inspect(scene, job):
    spec = job["rules"]
    tests = spec.get("surfaces",[]) if isinstance(spec,dict) else []
    rules = spec.get("contacts",[]) if isinstance(spec,dict) else spec
    if not isinstance(rules,list) or not (rules or tests):
        raise ValueError("Supply contact rules or surface tests.")
    flags, surfaces = surface_check(scene,tests)
    results = []
    names = set()
    for r in rules:
        if r["name"] in names or not scene.frame_start <= r["first"] <= r["last"] <= scene.frame_end:
            raise ValueError("Use unique rule names and inclusive local frame bounds.")
        names.add(r["name"])
        count = {"contact":2, "still":1, "motion":1, "bend":3, "span":2}.get(r["type"])
        if len(r["points"]) != count:
            raise ValueError("Check rule type and number of markers.")
    initial, previous = {}, {}
    scale = scene.unit_settings.scale_length*1000
    fps = scene.render.fps/scene.render.fps_base
    for frame in range(scene.frame_start, scene.frame_end+1):
        scene.frame_set(frame)
        graph = bpy.context.evaluated_depsgraph_get()
        memo = {}

        def position(name):
            if name in memo:
                return memo[name]
            obj, sep, bone = name.partition("::")
            evaluated = scene.objects[obj].evaluated_get(graph)
            world = evaluated.matrix_world
            if sep:
                world = world @ evaluated.pose.bones[bone].matrix
            memo[name] = world.translation.copy()
            return memo[name]

        for r in rules:
            if not r["first"] <= frame <= r["last"]:
                continue
            key, kind = r["name"], r["type"]
            p = [position(n) for n in r["points"]]
            issues, data = [], {}
            if kind in ("contact","span","still"):
                b = initial.setdefault(key,p[0]) if kind == "still" else p[1]
                mm = (p[0]-b).length*scale
                data["mm"] = round(mm,4)
                if not r.get("min_mm",0) <= mm <= r["max_mm"]:
                    issues.append("distance")
            elif kind == "motion":
                if key in previous:
                    speed = (p[0]-previous[key]).length*scale*fps
                    data["mm_s"] = round(speed,3)
                    if speed > r["max_mm_s"]:
                        issues.append("jump")
                previous[key] = p[0]
            elif kind == "bend":
                a, pivot, c = p
                forward = Vector(r["forward"])
                if "space" in r:
                    obj = scene.objects[r["space"]].evaluated_get(graph)
                    forward = obj.matrix_world.to_quaternion() @ forward
                if min(forward.length, (a-pivot).length, (c-pivot).length) < .000001:
                    raise ValueError("Degenerate joint or direction")
                angle = math.degrees((a-pivot).angle(c-pivot))
                projection = (pivot-a).dot(forward.normalized())*scale
                data.update(angle=round(angle,3), forward_mm=round(projection,3))
                if not r.get("min_angle",0) <= angle <= r.get("max_angle",180):
                    issues.append("angle")
                if projection < r["min_forward_mm"]:
                    issues.append("direction")
            sample = dict(frame=frame, name=key, **data)
            results.append(sample)
            if issues:
                flags.append(dict(**sample, reasons=issues))
    save(job["output"], dict(frames=scene.frame_end, flags=flags, samples=results, surfaces=surfaces))

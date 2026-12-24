"""Key a local artist's rig without distributing any actor, mesh, preset or character data."""
import math


def elbow(a, c, upper, forearm, direction):
    """A and C are shoulder/wrist points. Direction is the desired bend, in the same space."""
    def dot(x, y):
        return sum(u*v for u,v in zip(x,y))
    def unit(x):
        norm = math.sqrt(dot(x,x))
        if norm < 1e-7:
            raise ValueError("Use a non-zero bend direction away from the shoulder-wrist axis.")
        return [u/norm for u in x]
    base = [y-x for x,y in zip(a,c)]
    dist = math.sqrt(dot(base,base))
    if upper <= 0 or forearm <= 0 or not abs(upper-forearm) < dist < upper+forearm:
        raise ValueError("Wrist out of reach. Move the target or shoulder. Do not stretch the bones.")
    axis = unit(base)
    ref = dot(axis,direction)
    normal = unit([v-u*ref for u,v in zip(axis,direction)])
    along = (upper**2-forearm**2+dist**2)/(2*dist)
    off = math.sqrt(max(0, upper**2-along**2))
    return [p+along*u+off*v for p,u,v in zip(a,axis,normal)]


def knots(keys, total, width):
    if not keys:
        raise ValueError("Motion needs keys.")
    previous = 0
    for k in keys:
        if (len(k) != width+1 or type(k[0]) is not int or not previous < k[0] <= total or
                not all(isinstance(v,(int,float)) and math.isfinite(v) for v in k[1:])):
            raise ValueError("Use increasing local frame numbers and finite channel values.")
        previous = k[0]
    # Smoothstep between poses. Bake one sample per frame so passing a held pose cannot overshoot.
    for a,b in zip(keys,keys[1:]):
        for frame in range(a[0],b[0]):
            u = (frame-a[0])/(b[0]-a[0])
            u = u*u*(3-2*u)
            yield frame, tuple(x+(y-x)*u for x,y in zip(a[1:],b[1:]))
    yield keys[-1][0], tuple(keys[-1][1:])


def apply(scene, rules):
    from mathutils import Euler, Vector
    from bpy import context
    end = scene.frame_end
    for spec in rules.get("tracks",[]):
        obj = scene.objects[spec["object"]]
        channel = spec["channel"]
        bone = obj.pose.bones[spec["bone"]] if "bone" in spec else obj
        if channel == "shape":
            key = obj.data.shape_keys.key_blocks[spec["key"]]
            for f, (v,) in knots(spec["keys"],end,1):
                if not key.slider_min <= v <= key.slider_max:
                    raise ValueError("Shape value out of range for "+key.name)
                key.value = v
                key.keyframe_insert("value", frame=f)
        elif channel == "local_location":
            for f, v in knots(spec["keys"],end,3):
                bone.location = v
                bone.keyframe_insert("location",frame=f)
        elif channel == "local_degrees":
            bone.rotation_mode = "QUATERNION"
            last = None
            for f, v in knots(spec["keys"],end,3):
                q = Euler(tuple(math.radians(a) for a in v),"XYZ").to_quaternion()
                if last is not None and last.dot(q)<0:
                    q.negate()
                bone.rotation_quaternion = q
                bone.keyframe_insert("rotation_quaternion",frame=f)
                last = q
        else:
            raise ValueError("Unknown motion channel "+channel)
    for solved in rules.get("reaches",[]):
        # Controls are unparented world-space empties. The artist connects them to the rig's IK.
        pole = scene.objects[solved["pole"]]
        if pole.parent or pole.type != "EMPTY" or pole.constraints:
            raise ValueError("Use an unparented pole empty with no constraints.")
        if not 1 <= solved["first"] <= solved["last"] <= end:
            raise ValueError("Invalid solve interval.")
        last_direction = None
        for frame in range(solved["first"],solved["last"]+1):
            scene.frame_set(frame)
            graph = context.evaluated_depsgraph_get()
            p, q = [scene.objects[solved[n]].evaluated_get(graph).matrix_world.translation.copy()
                    for n in ("shoulder","wrist")]
            bend = Vector(solved["direction"])
            if solved.get("space"):
                base = scene.objects[solved["space"]].evaluated_get(graph)
                bend = base.matrix_world.to_quaternion() @ bend
            joint = Vector(elbow(p, q, solved["upper"], solved["forearm"], bend))
            axis = (q-p).normalized()
            direction = (joint-p-(joint-p).dot(axis)*axis).normalized()
            if last_direction is not None and last_direction.dot(direction) < .25:
                raise ValueError(f"Pole flips at frame {frame}. Adjust the control arc.")
            last_direction = direction
            pole.location = joint+direction*solved.get("offset",.15)
            pole.keyframe_insert("location",frame=frame)
    scene.frame_set(1)

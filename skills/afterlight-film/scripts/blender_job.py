"""Single-job worker, run under Blender with factory defaults and auto-run disabled."""
import json
import os
from pathlib import Path
import sys
import time
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import read, save
from stage import build


def options(scene, job):
    cfg = job["config"]
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    if cfg["backend"] == "CUDA":
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = "CUDA"
        devices = prefs.get_devices_for_type("CUDA")
        if sum(d.type == 'CUDA' for d in devices) != 1:
            raise ValueError("A single Cycles CUDA device was not available. Re-test with --cap proof.")
        for d in devices:
            d.use = d.type == 'CUDA'
        scene.cycles.device = 'GPU'
    scene.cycles.samples = cfg["samples"]
    scene.cycles.use_denoising = True
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.max_bounces = 6
    r = scene.render
    r.use_sequencer, r.use_compositing = False, False
    r.use_border, r.use_multiview = False, False
    r.threads_mode, r.threads = 'FIXED', cfg["threads"]
    r.use_persistent_data = False
    r.resolution_x, r.resolution_y, r.resolution_percentage = cfg["width"], cfg["width"]*9//16, 100
    r.pixel_aspect_x = r.pixel_aspect_y = 1
    r.image_settings.file_format = 'PNG'
    r.image_settings.color_mode, r.image_settings.color_depth = 'RGB', '16'
    r.film_transparent = False
    r.use_file_extension = True
    return r


def open_shot(job):
    if bpy.ops.wm.open_mainfile(filepath=job["blend"], load_ui=False, use_scripts=False) != {'FINISHED'}:
        raise ValueError("Cannot open project")
    sc = bpy.context.scene
    row = job["shot"]
    if (not sc.camera or sc.frame_start != 1 or sc.frame_end != row["end"]-row["start"] or
            sc.render.fps/sc.render.fps_base != row["fps"]):
        raise ValueError("Scene needs a camera and matching local frames 1..N and fps.")
    if sc.get("shot_signature") and sc["shot_signature"] != row["take"]:
        raise ValueError("Scene belongs to another shot revision.")
    missing = [i.name for i in bpy.data.images if i.source == "FILE" and not i.packed_file
               and not Path(bpy.path.abspath(i.filepath, library=i.library)).is_file()]
    if missing:
        raise ValueError("Missing images: "+str(missing[:10]))
    return sc


def render(job):
    scene = open_shot(job)
    r = options(scene, job)
    folder = Path(job["folder"])
    for number in job["frames"]:
        if time.time() > job["stop"]:
            raise TimeoutError("Render time budget reached.")
        start = time.monotonic()
        scene.frame_set(number)
        path = folder/f"{number:06d}.png"
        tmp = path.with_suffix(".part.png")
        r.filepath = str(tmp)
        if bpy.ops.render.render(write_still=True) != {'FINISHED'} or not tmp.is_file():
            raise RuntimeError(f"Render failed at {number}")
        os.replace(tmp, path)
        dt = round(time.monotonic()-start, 4)
        print("AF_FRAME", number, dt, flush=True)
        save(path.with_suffix(".json"), {"seconds":dt, "frame":number, "bytes":path.stat().st_size})


def edit(job):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    cut = job["cut"]
    s.name = "Edit_" + cut["revision"]
    s.render.fps = cut["fps"]
    s.render.resolution_x, s.render.resolution_y = job["width"],job["width"]*9//16
    s.render.resolution_percentage = 100
    s.frame_start, s.frame_end = 1, cut["frames"]
    s.render.use_sequencer = True
    s.view_settings.view_transform = 'Standard'
    s.sequencer_colorspace_settings.name = 'sRGB'
    editor = s.sequence_editor_create()
    tracks = editor.strips if hasattr(editor, "strips") else editor.sequences
    for info in job["clips"]:
        a, b, name = info["start"]+1, info["end"]+1, info["id"]
        mv = tracks.new_movie(name, str(info["path"]), 2, a)
        if mv.frame_final_start != a or mv.frame_final_end != b:
            raise ValueError(f"VSE frame mismatch for {name}.")
        s.timeline_markers.new(name, frame=a)
    if job.get("sound"):
        audio = tracks.new_sound("Supplied audio", job["sound"], 1, 1)
        if audio.frame_final_end > s.frame_end+1:
            audio.frame_final_end = s.frame_end+1
    s.frame_set(1)
    s.render.filepath = "//output/"
    if bpy.ops.wm.save_as_mainfile(filepath=job["output"], relative_remap=True, compress=True) != {'FINISHED'}:
        raise RuntimeError("Could not save the edit.")
    bpy.ops.wm.open_mainfile(filepath=job["output"], load_ui=False, use_scripts=False)
    s = bpy.context.scene
    e = s.sequence_editor
    strips = e.strips if hasattr(e,"strips") else e.sequences
    got = sorted((o.frame_final_start-1, o.frame_final_end-1) for o in strips if o.type=="MOVIE")
    if got != [(r["start"],r["end"]) for r in cut["shots"]]:
        raise ValueError("Reopened edit differs from timeline.")
    for item in strips:
        path = item.filepath if item.type == 'MOVIE' else item.sound.filepath
        if not Path(bpy.path.abspath(path)).is_file():
            raise ValueError("Unlinked VSE strip")


def main():
    job = read(sys.argv[sys.argv.index("--")+1])
    if bpy.app.version < (4,3,0):
        raise ValueError("Use Blender 4.3 or newer.")
    if job["op"] == "build":
        build(job)
    elif job["op"] == "perform":
        from performance import apply
        s = open_shot(job)
        apply(s,job["acting"])
        s["shot_signature"] = job["shot"]["take"]
        if bpy.ops.wm.save_as_mainfile(filepath=job["output"], compress=True, relative_remap=True) != {'FINISHED'}:
            raise ValueError("Cannot write the new animated shot.")
    elif job["op"] == "render":
        render(job)
    elif job["op"] == "edit":
        edit(job)
    elif job["op"] == "continuity":
        from continuity import inspect
        inspect(open_shot(job), job)
    else:
        raise ValueError("Unknown operation")


if __name__ == "__main__":
    main()

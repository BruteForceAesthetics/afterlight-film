"""One local Blender process at a time. Recheck power, time and memory during rendering."""
import contextlib
import math
from pathlib import Path
import shutil
import subprocess
import time
import uuid

from common import (save, read, sha, signature, inside, frames_of, shot_for,
                    shot_folder, photo, load_plan)
from capacity import tool, choose, allowance, snapshot, ram_power, gpus, GIB
from album import image_tools

HERE = Path(__file__).resolve().parent


@contextlib.contextmanager
def project_lock(root):
    lock = inside(root, ".blender-busy")
    try:
        lock.mkdir()
    except FileExistsError as exc:
        raise ValueError("Another job owns this work folder. Check for running Blender jobs before clearing a stale .blender-busy directory.") from exc
    try:
        yield
    finally:
        lock.rmdir()


def watch(root, stop, gpu, confirmed_ac):
    if time.monotonic() > stop:
        return "Render time budget reached"
    _, available, ac, _ = ram_power()
    if ac is False or (ac is None and not confirmed_ac):
        return "Power removed or unconfirmed"
    if available < 2.5:
        return "Less than 2.5 GiB RAM available"
    if shutil.disk_usage(root).free < 3*GIB:
        return "Less than 3 GiB disk space left"
    if gpu:
        devices = gpus()
        if len(devices) != 1 or devices[0]["free"] < 1.25:
            return "Insufficient or unknown GPU headroom"
    return None


def worker(root, job, budget, ac, gpu=False):
    with project_lock(root):
        folder = inside(root, "jobs")
        folder.mkdir(exist_ok=True)
        tag = job["op"]+"-"+uuid.uuid4().hex[:12]
        jobfile = folder/(tag+".json")
        log = folder/(tag+".log")
        save(jobfile, job | {"stop":time.time()+budget})
        cmd = [tool("blender"), "--background", "--factory-startup", "--disable-autoexec",
               "--threads", str(job.get("config", {}).get("threads", 2)),
               "--python-exit-code", "17", "--python", str(HERE/"blender_job.py"), "--", str(jobfile)]
        finish = time.monotonic()+budget
        reason = watch(root, finish, gpu, ac)
        if reason:
            raise ValueError(reason)
        with log.open("wb") as out:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
            try:
                while proc.poll() is None:
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        reason = watch(root, finish, gpu, ac)
                        if reason:
                            raise ValueError(reason + ". Completed frames kept. Check " + str(log))
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=6)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
        if proc.returncode:
            raise ValueError("Blender failed. See "+str(log)+"\n"+log.read_text(encoding="utf8", errors="replace")[-1300:])
        return str(log)


def settings(root, args):
    now = snapshot(root, args.ac_confirmed)
    cfg = choose(now, args.cap)
    if cfg["level"] == "boards":
        raise ValueError("No Blender job started. " + " ".join(cfg["warnings"]))
    return now, cfg


def scene(root, args):
    _, cfg = settings(root, args)
    row = shot_for(load_plan(root), args.shot)
    folder = shot_folder(root, row)
    folder.mkdir(exist_ok=True, parents=True)
    target = folder/"scene.blend"
    if target.exists():
        raise ValueError("scene.blend exists. Keep it or revise the shot in story.json before rebuilding.")
    job = dict(op="build", shot=row, image=str(photo(root, row["photo"])), output=str(target), config=cfg)
    if row["kind"]=="photo":
        raise ValueError("Use a cg or album shot for a Blender scene.")
    if args.command == "perform":
        base = inside(folder,"base.blend")
        if not base.exists():
            raise ValueError("Save a self-contained rig with local controls in "+str(base))
        job.update(op="perform", blend=str(base), acting=read(inside(folder,"acting.json")))
    log = worker(root, job, 120, args.ac_confirmed)
    if not target.is_file():
        raise ValueError("No saved scene.")
    return dict(file=str(target), log=log)


def actual_scene(root, row):
    file = inside(shot_folder(root, row), "scene.blend")
    if not file.is_file():
        raise ValueError("Build a scene, or save your own self-contained shot at "+str(file))
    return file


def check_png(path, cfg, strict=False):
    try:
        meta = read(path.with_suffix(".json"))
        if meta["bytes"] != path.stat().st_size or meta["frame"] != int(path.stem):
            return False
        Image, _, _ = image_tools()
        with Image.open(path) as im:
            if im.format != "PNG" or im.size != (cfg["width"],cfg["width"]*9//16):
                return False
            if strict:
                im.verify()
        return True
    except (OSError, ValueError, KeyError, SyntaxError):
        return False


def request(root, row, hw, cfg):
    file = actual_scene(root, row)
    # Pack textures and bake caches in authored scenes. File changes invalidate earlier tests.
    engine = {f:sha(HERE/f) for f in ("blender_job.py", "stage.py", "rendering.py")}
    key = signature([row["take"],sha(file),cfg,hw["system"],hw["cpu"],hw["tools"]["blender"],
                     [d["name"] for d in hw["gpus"]],engine])
    folder = inside(shot_folder(root,row), "renders", key)
    folder.mkdir(exist_ok=True, parents=True)
    job = dict(op="render", config=cfg, shot=row, blend=str(file), folder=str(folder))
    return key, folder, job


def produce(root, args):
    cut = load_plan(root)
    row = shot_for(cut, args.shot)
    if row["kind"] == "photo":
        raise ValueError("This is an archive photo, use preview or cut.")
    hw, cfg = settings(root, args)
    key, folder, job = request(root,row,hw,cfg)
    total = frames_of(row)
    full = list(range(1, total+1))
    frames = [n for n in full if not check_png(folder/f"{n:06d}.png", cfg, True)]
    sample = folder/"benchmark.json"
    measured = args.command == "test"
    if measured:
        # Representative frames are retained as finished frames of this exact take.
        picks = sorted(set([1, max(1, (total+1)//2), total] + (args.stress or [])))
        if any(n not in full for n in picks) or len(picks) > 6:
            raise ValueError("Stress frames must lie in this shot. At most six sample frames total.")
        frames = [n for n in picks if n in frames]
        seconds = min(args.minutes*60, 600)
        predicted = None
    else:
        if not sample.is_file() or read(sample).get("key") != key:
            raise ValueError("No matching measured pilot. Run test with the same quality cap and scene first.")
        report = read(sample)
        if time.time()-report["measured"] > 86400 or time.time()<report["measured"]:
            raise ValueError("Measurement has expired. Re-run test on this shot.")
        if args.batch is not None:
            if args.batch < 1:
                raise ValueError("Choose a positive batch size.")
            frames = frames[:args.batch]
        predicted = allowance(hw, cfg, len(frames), report["worst"], args.minutes) if frames else 0
        seconds = args.minutes*60
    if measured and sample.is_file() and time.time()-read(sample)["measured"] > 86400:
        frames = picks
    if not math.isfinite(seconds) or not 0 < seconds <= 86400:
        raise ValueError("Invalid time budget.")
    if frames:
        worker(root, job | dict(frames=frames), seconds, args.ac_confirmed, cfg["backend"] == "CUDA")
    if measured:
        costs = []
        for i in picks:
            path = folder/f"{i:06d}.png"
            if not check_png(path, cfg, True):
                raise ValueError("Sample frame missing or invalid.")
            costs.append(read(path.with_suffix(".json"))["seconds"])
        worst = max(costs)
        if frames or not sample.exists():
            save(sample, dict(key=key, measured=time.time(), worst=worst, frames=picks))
        predicted = round(total*worst*1.45+12, 1)
    complete = all(check_png(folder/f"{n:06d}.png",cfg) for n in full)
    if complete:
        take = dict(key=key, config=cfg, shot=row["take"], blend=sha(job["blend"]),
                    hashes=[sha(folder/f"{n:06d}.png") for n in full])
        save(shot_folder(root,row)/"ready.json", take)
    return dict(level=cfg["level"], folder=str(folder), frames_written=len(frames), total=total,
                estimate_seconds=predicted, estimate_applies_to="entire shot" if measured else "requested batch",
                complete=complete, review="Inspect framing, action, lighting and contact before extending or accepting.")


def ready(root,row):
    base = shot_folder(root,row)
    tag = base/"ready.json"
    if not tag.is_file():
        raise ValueError(row["id"]+" is incomplete. Use preview to review a placeholder or finish this shot.")
    meta = read(tag)
    if meta["shot"] != row["take"] or sha(actual_scene(root,row)) != meta["blend"]:
        raise ValueError("Scene changed since rendering "+row["id"])
    folder = inside(base, "renders", meta["key"])
    if len(meta["hashes"]) != frames_of(row):
        raise ValueError("Wrong frame count")
    for n, expected in enumerate(meta["hashes"], 1):
        if sha(inside(folder,f"{n:06d}.png")) != expected:
            raise ValueError(f"Frame mismatch at {row['id']} / {n}")
    return folder, meta


def continuity(root,args):
    _, cfg = settings(root, args)
    row = shot_for(load_plan(root), args.shot)
    folder = shot_folder(root, row)
    rules = read(folder/"contacts.json")
    output = folder/"continuity.json"
    worker(root, dict(op="continuity", shot=row, blend=str(actual_scene(root,row)), rules=rules,
                      output=str(output), config=cfg), 180, args.ac_confirmed)
    result = read(output)
    return dict(report=str(output), frames=result["frames"], flags=len(result["flags"]))

#!/usr/bin/env python3
"""Afterlight Film. Use --help on a subcommand for its options."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from capacity import snapshot, choose, LEVELS
from common import load_plan, save, shot_folder


def cli():
    app = argparse.ArgumentParser(description=__doc__)
    commands = app.add_subparsers(dest="command", required=True)
    for name, intro in [
        ("doctor", "Read local hardware and software, no render"),
        ("scan", "Build a private photo catalog and contact sheets"),
        ("plan", "Write screenplay, board, CSV and frame-locked timeline"),
        ("preview", "Low-load timing proof using the supplied photos"),
        ("scene", "Build the selected shot's procedural Blender scene"),
        ("perform", "Animate an approved rig from base.blend and acting.json"),
        ("test", "Measure the first, middle and last frame, plus optional stress frames"),
        ("render", "Resume a measured, approved shot under a time limit"),
        ("continuity", "Evaluate Blender rig markers against contacts.json"),
        ("cut", "Conform finished CG renders and photographic beats to MP4"),
        ("vse", "Make a linked, editable Blender timeline from a conform"),
        ("audit", "Decode, check timing and generate a human review queue"),
    ]:
        cmd = commands.add_parser(name, help=intro, description=intro)
        cmd.add_argument("-w", "--work", type=Path, required=True, help="Private work folder, separate from inputs")
        cmd.add_argument("--ac-confirmed", action="store_true", help="AC physically verified when OS gives unknown status")
        if name == "scan":
            cmd.add_argument("source", type=Path)
        if name == "plan":
            cmd.add_argument("--fps", type=int, choices=(24,25,30), default=24)
            cmd.add_argument("--seconds", type=float, help="Fit shot weights to this duration")
        if name in ("scene","perform","test","render","continuity"):
            cmd.add_argument("shot", help="e.g. S001")
        if name in ("doctor","scene","perform","test","render","continuity","vse"):
            cmd.add_argument("--cap", choices=list(LEVELS), default=None if name=="doctor" else "proof",
                             help="Can only reduce the measured hardware ceiling. Blender defaults to proof.")
        if name in ("test","render"):
            cmd.add_argument("--minutes", type=float, required=name=="render", default=3,
                             help="Wall-time budget for this invocation")
        if name=="test":
            cmd.add_argument("--stress", type=int, nargs="+", help="Additional one-based local frames")
        if name=="render":
            cmd.add_argument("--batch", type=int, help="Max new frames to write this run")
        if name in ("preview","cut"):
            cmd.add_argument("--audio", type=Path, help="Optional user-supplied local audio file at time zero")
            cmd.add_argument("--width", type=int, choices=(640,960,1280,1920), default=None)
        if name in ("vse","audit"):
            cmd.add_argument("--version", help="Delivery folder ID printed by preview or cut")
    return app


def run(args):
    root = args.work.expanduser().resolve()
    if root == Path(root.anchor) or root == Path.home() or root.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("Pick a separate work folder outside the skill.")
    if args.command=="scan":
        source = args.source.expanduser().resolve(strict=True)
        if not source.is_dir() or root.is_relative_to(source) or source.is_relative_to(root):
            raise ValueError("Use a private work folder separate from your photo directory.")
    if args.command not in ("doctor","scan") and not (root/"catalog.json").is_file():
        raise ValueError("Run scan on the supplied photos first.")
    if root.is_dir() and not (root/".afterlight-work").is_file() and any(root.iterdir()):
        raise ValueError("Start with an empty or new work folder. Original files must stay separate.")
    root.mkdir(parents=True, exist_ok=True)
    marker = root/".afterlight-work"
    if not marker.exists():
        marker.write_text("Private local project\n", encoding="utf8")
    if args.command=="doctor":
        hw = snapshot(root,args.ac_confirmed)
        report = dict(hardware=hw, ceiling=choose(hw,args.cap), units="GiB", default="proof")
        save(root/"capacity.json",report)
        return report
    if args.command=="scan":
        from album import scan
        hw = snapshot(root, args.ac_confirmed)
        if hw["disk"] < 1:
            raise ValueError("Less than 1 GiB free, select a different work volume.")
        save(root/"capacity.json",dict(hardware=hw, ceiling=choose(hw), units="GiB", default="proof"))
        return scan(root,args.source,1920 if choose(hw)["level"]=="boards" else 2560)
    if args.command=="plan":
        from story import plan
        report = plan(root,args.fps,args.seconds)
        report["stages"] = {r["id"]:str(shot_folder(root,r)) for r in load_plan(root)["shots"] if r["kind"]!="photo"}
        return report
    if args.command in ("scene","perform","test","render","continuity"):
        from rendering import scene,produce,continuity
        return {"scene":scene, "perform":scene, "continuity":continuity}.get(args.command,produce)(root,args)
    from edit import assemble, make_vse, audit
    return {"audit":audit, "vse":make_vse}.get(args.command,assemble)(root,args)


if __name__ == "__main__":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(json.dumps(run(cli().parse_args()), ensure_ascii=False, indent=2))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print("Afterlight stopped:", str(exc), file=sys.stderr)
        sys.exit(2)

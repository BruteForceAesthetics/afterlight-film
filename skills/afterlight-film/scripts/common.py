"""Local-only project data. The photo folder is never an output directory."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile


def read(path):
    with Path(path).open(encoding="utf-8-sig") as f:
        return json.load(f)


def write(path, text):
    path = Path(path)
    path.parent.mkdir(exist_ok=True, parents=True)
    fd, name = tempfile.mkstemp(prefix=".part-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def save(path, obj):
    write(path, json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def signature(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False).encode()).hexdigest()[:20]


def inside(root, *parts):
    path = Path(root).joinpath(*parts).resolve()
    if not path.is_relative_to(Path(root).resolve()):
        raise ValueError("A project file points outside the work folder.")
    return path


def photo(root, ident):
    if not re.fullmatch("P[0-9a-f]{12}", ident):
        raise ValueError("Invalid photo ID")
    return inside(root, "photos", ident + ".jpg")


def editorial_state(root):
    return signature([read(root/f) for f in ("catalog.json", "story.json")])


def load_plan(root):
    plan = read(root/"timeline.json")
    if plan["inputs"] != editorial_state(root):
        raise ValueError("Photos or decisions changed. Run plan again before continuing.")
    if signature({k: v for k, v in plan.items() if k != "revision"}) != plan["revision"]:
        raise ValueError("Edit story.json and run plan again. Manual changes to the timeline detected.")
    cursor = 0
    for row in plan["shots"]:
        if row["start"] != cursor or row["end"] <= cursor:
            raise ValueError("Gap, overlap or reversed shot.")
        cursor = row["end"]
        for rec in [row]+row.get("companions",[]):
            if sha(photo(root, rec["photo"])) != rec["source_sha256"]:
                raise ValueError("A proxy changed. Re-scan the source folder.")
    if not cursor or cursor != plan["frames"]:
        raise ValueError("Invalid timeline length.")
    return plan


def shot_for(plan, name):
    for shot in plan["shots"]:
        if shot["id"] == name:
            return shot
    raise ValueError("Use a shot ID from edit.csv, such as S001.")


def frame_text(n, fps):
    s, f = divmod(n, fps)
    m, s = divmod(s, 60)
    return f"{m//60:02d}:{m%60:02d}:{s:02d}:{f:02d}"


def frames_of(row):
    return row["end"] - row["start"]


def shot_folder(root, row):
    return inside(root, "shots", row["id"] + "-" + row["take"])

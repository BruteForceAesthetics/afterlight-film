"""Convert visible evidence and editorial decisions into one integer-frame cut."""
import csv
from datetime import date
import html
import io
import math
from common import read, save, signature, write, frame_text, editorial_state, frames_of

KINDS = {"photo", "album", "cg"}
MOVES = {"still", "approach", "reveal", "slide-left", "slide-right", "rise"}
ANGLES = {"wide": 33, "medium": 48, "detail": 85, "portrait": 72}
LIGHT = {"low": "暗部保留轮廓", "soft": "柔和中间调", "bright": "控制高光"}
SIDE = {"left": "左侧", "right": "右侧", "center": "中央"}


def number(v, label, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise ValueError(f"{label} must be between {lo} and {hi}")
    return float(v)


def automatic(items, notes):
    """A visual rough pass, intentionally separate from authored scene beats."""
    result = []
    for i, info in enumerate(items):
        n = notes[info["id"]]
        w, h = info["size"]
        wide = w/h > 1.42
        framing = "wide" if wide else "portrait" if w < h else "medium"
        label = {"wide": "横向空间", "portrait": "竖幅主体", "medium": "中景构图"}[framing]
        side = info["contrast_side"]
        visible = n["visible"] or f"{label}，{SIDE[side]}明暗对比明显，{LIGHT[info['light']]}"
        prev = notes[items[i-1]["id"]] if i else {}
        echo = n["motif"] and prev.get("motif") == n["motif"]
        if len(items) == 1:
            role, link = "凝视", "留出视线停留的时间"
        elif i == 0:
            role, link = "进入", "用这张照片最容易辨认的轮廓开场"
        elif i == len(items)-1:
            role, link = "停住", "用最后一个可辨细节收住"
        elif echo:
            role, link = "呼应", f"在相同的{n['motif']}上切入"
        elif info["date"] and info["date"] != items[i-1]["date"]:
            role, link = "换日", "留出一个完整的视觉停顿"
        elif abs(info["brightness"]-items[i-1]["brightness"]) > 72:
            role, link = "转场", "按亮度反差切换，核对是否刺眼"
        else:
            role, link = "展开", "沿主体方向接下一张"
        move = {"right": "slide-right", "left": "slide-left", "center": "approach"}[side]
        if i == len(items)-1:
            move = "reveal"
        result.append(dict(photo=info["id"], kind="photo", role=role, action=n["action"] or visible,
                           framing=framing, camera=move, transition=link, check=n["check"] or "主体完整、日期有据",
                           seconds=round(2.75+.35*wide+.65*(role in ("进入", "停住", "凝视"))+.35*bool(n["action"]), 2)))
    return result


def distribute(weights, fps, total, pins):
    """Pin shot starts or end to absolute times. Never move a pin to hide a bad cut."""
    if not isinstance(pins, dict):
        raise ValueError("pins must map shot IDs to start times in seconds")
    indexes = {f"S{i+1:03d}": i for i in range(len(weights))}
    marks = {0: 0}
    for ident, t in pins.items():
        if ident not in indexes:
            raise ValueError(f"Unknown pin {ident}")
        idx = indexes[ident]
        pos = round(number(t, "pin", 0, 86400)*fps)
        if idx == 0 and pos != 0:
            raise ValueError("First shot must start at 0")
        marks[idx] = pos
    last = max(marks)
    marks[len(weights)] = (round(number(total, "seconds", .1, 86400)*fps) if total is not None
                           else marks[last]+round(sum(weights[last:])*fps))
    edges = [0]
    anchors = sorted(marks.items())
    for (a, start), (b, end) in zip(anchors, anchors[1:]):
        duration = end-start
        if duration < b-a:
            raise ValueError("Pins overlap or there are too few frames. Shorten the shot list.")
        w = weights[a:b]
        running = 0
        denom = sum(w)
        for i, v in enumerate(w):
            running += v
            target = start + round(duration*running/denom)
            edges.append(min(end-(b-a-i-1), max(edges[-1]+1, target)))
    return edges


def plan(root, fps=24, seconds=None):
    data, script = read(root/"catalog.json"), read(root/"story.json")
    notes = script["notes"]
    use = {}
    for r in data["items"]:
        n = notes[r["id"]]
        if n.get("exclude"):
            continue
        if n.get("date"):
            r["date"] = date.fromisoformat(n["date"]).isoformat()
        use[r["id"]] = r
    items = sorted(use.values(), key=lambda r: (not bool(r["date"]), r["date"] or ""))
    if not items:
        raise ValueError("No included pictures.")
    beats = script["beats"] or automatic(items, notes)
    weights = [number(b.get("seconds", 3), "duration", .05, 1800) for b in beats]
    edges = distribute(weights, fps, seconds, script.get("pins", {}))
    rows, warnings = [], []
    for i, b in enumerate(beats):
        sid = f"S{i+1:03d}"
        key = b["photo"]
        if key not in use:
            raise ValueError(f"{sid} refers to a missing or excluded photo. Re-read the new contact sheets.")
        ref, note = use[key], notes[key]
        kind, frame, move = b.get("kind", "photo"), b.get("framing", "medium"), b.get("camera", "still")
        if kind not in KINDS or frame not in ANGLES or move not in MOVES:
            raise ValueError(f"{sid} has an unsupported kind, framing or camera.")
        lens = number(b.get("lens", ANGLES[frame]), "lens", 16, 200)
        if kind == "cg" and (not note["visible"] or not b.get("action") or not b.get("check")):
            raise ValueError(f"{sid} needs visible evidence, a directed action and a review note.")
        if edges[i+1]-edges[i] < fps*.75:
            warnings.append(sid+" short reading time")
        if not note["visible"]:
            warnings.append(sid+" visual reading pending")
        row = dict(id=sid, photo=key, date=ref["date"], source_sha256=ref["source_sha256"],
                   start=edges[i], end=edges[i+1], fps=fps, role=b.get("role", "观察"), kind=kind,
                   visible=note["visible"], motif=note.get("motif", ""), location=note.get("location", ""),
                   light=b.get("light") or note.get("light") or LIGHT[ref["light"]], rgb=ref["rgb"],
                   action=b.get("action") or note.get("action") or note["visible"], camera=move, lens=lens,
                   framing=frame, transition=b.get("transition", "切入"), check=b.get("check") or note.get("check") or "核对主体",
                   design=b.get("design", {}))
        if b.get("with"):
            additional = b["with"]
            if (kind!="photo" or not isinstance(additional,list) or not 1<=len(additional)<=2 or
                len(set([key]+additional))!=len(additional)+1 or any(x not in use for x in additional)):
                raise ValueError(f"{sid} can pair two or three distinct, included archive photos.")
            row["companions"] = [dict(photo=x,source_sha256=use[x]["source_sha256"],visible=notes[x]["visible"])
                                 for x in additional]
            if any(not notes[x]["visible"] for x in additional):
                warnings.append(sid+" companion visual reading pending")
        row["take"] = signature({k: v for k, v in row.items() if k not in ("start", "end")} | {"length": frames_of(row)})
        rows.append(row)
    unused = sorted(set(use)-{x for b in beats for x in [b["photo"]]+b.get("with",[])})
    cut = dict(schema=1, title=script["title"] or " · ".join(dict.fromkeys(
        notes[r["id"]].get("motif") for r in items if notes[r["id"]].get("motif")))[:60] or f"{len(items)} 张照片",
               premise=script["premise"], inputs=editorial_state(root), fps=fps, frames=edges[-1],
               shots=rows, mode="directed" if script["beats"] else "rough",
               warnings=warnings, unused=unused, unreadable=data["skipped"])
    cut["revision"] = signature(cut)
    save(root/"timeline.json", cut)
    export(root, cut)
    return dict(revision=cut["revision"], mode=cut["mode"], frames=cut["frames"], seconds=cut["frames"]/fps,
                shots=len(rows), warnings=warnings, unused=unused, unreadable=data["skipped"])


def export(root, cut):
    esc = lambda s: html.escape(str(s), quote=True)
    lines = ["# "+cut["title"], "", cut["premise"], "",
             f"{cut['mode']} · {cut['frames']} f · {cut['fps']} fps · {cut['frames']/cut['fps']:.2f} s", ""]
    page = ['<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src \'self\' file:">',
            '<title>'+esc(cut["title"])+'</title>',
            '<style>body{max-width:1000px;margin:5% auto;padding:0 4%;background:#101719;color:#f8f3e9;font:16px/1.7 system-ui}b{color:#ffca88}article{display:grid;grid-template-columns:45% 1fr;border-top:1px solid #415158;gap:24px;padding:26px 0}img{width:100%;max-height:340px;object-fit:contain;background:#0a0f10}small{color:#b8d7d2}h2{margin:4px 0}p{margin:6px 0}@media(max-width:600px){article{display:block}}</style>',
            '<h1>'+esc(cut["title"])+'</h1><p>'+esc(cut["premise"])+'</p>', '<p>'+esc(lines[4])+'</p>']
    csvbuf = io.StringIO()
    out = csv.writer(csvbuf)
    cols = ("id", "start", "end", "fps", "photo", "date", "kind", "framing", "lens", "camera", "action", "light", "transition", "check","also")
    out.writerow(cols)
    for r in cut["shots"]:
        fmt = f"{r['id']} · {frame_text(r['start'], cut['fps'])} · {frames_of(r)} f · {r['kind']}"
        desc = f"{r['role']} / {r['framing']} · {r['lens']:g} mm · {r['camera']}"
        credit = f"{r['photo']} · {r['date'] or '未定日期'} · {r['visible'] or '待阅图'}"
        body = [r['action'], r['light'], r['transition'], "复核 "+r['check']]
        lines.extend(["## "+fmt, "", desc, "", credit, "", *("- "+v for v in body), ""])
        more = [c["photo"] for c in r.get("companions",[])]
        if more:
            lines.extend(["同页 / "+", ".join(more), ""])
        pics = "".join(f'<img loading="lazy" src="photos/{esc(k)}.jpg" alt="{esc(k)}" style="width:{100/(1+len(more)):.2f}%">' for k in [r["photo"]]+more)
        page.append(f'<article><div>{pics}</div><div><b>{esc(fmt)}</b><h2>{esc(desc)}</h2><small>{esc(credit)}</small>'
                    + "".join("<p>"+esc(t)+"</p>" for t in body) + '</div></article>')
        # Prevent spreadsheet software treating imported text as a formula.
        vals = [r[c] if r[c] is not None else "" for c in cols[:-1]] + [",".join(more)]
        out.writerow(["'"+x if isinstance(x, str) and x.lstrip().startswith(("=", "+", "-", "@")) else x for x in vals])
    write(root/"edit.csv", "\ufeff"+csvbuf.getvalue())
    write(root/"screenplay.md", "\n".join(lines)+"\n")
    write(root/"board.html", "\n".join(page)+"\n</html>\n")

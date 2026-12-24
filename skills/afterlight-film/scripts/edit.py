"""Frame-exact conform, linked VSE project, full decode and review cues."""
from fractions import Fraction
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
from capacity import GIB, snapshot, choose, tool
from common import (read, save, sha, write, signature, photo, load_plan, frames_of,
                    frame_text, inside)
from rendering import ready, settings, worker
from album import image_tools


def ff(argv, directory=None):
    cmd = [tool("ffmpeg"), "-hide_banner", "-nostdin", "-v", "error", "-xerror", "-y",
           "-filter_threads", "2", "-threads", "2"] + list(map(str, argv))
    subprocess.run(cmd, check=True, cwd=directory, stdin=subprocess.DEVNULL)


def probe(file, frames=False):
    fields = "stream=codec_type,codec_name,width,height,avg_frame_rate,nb_frames,duration,time_base,start_time,sample_rate"
    cmd = [tool("ffprobe"), "-v", "error", "-protocol_whitelist", "file,pipe"]
    if frames:
        cmd += ["-select_streams", "v:0", "-show_frames"]
        fields += ":frame=best_effort_timestamp"
    return json.loads(subprocess.check_output(cmd+["-show_entries", fields, "-of", "json", str(file)]))


def verify(file, count, fps, width, audible):
    streams = probe(file)["streams"]
    if [s["codec_type"] for s in streams] != (["video","audio"] if audible else ["video"]):
        raise ValueError("Unexpected stream layout")
    video = streams[0]
    if (int(video["nb_frames"]) != count or Fraction(video["avg_frame_rate"]) != fps or
        (video["width"],video["height"]) != (width,width*9//16) or
        abs(float(video.get("start_time",0))) > .0001 or abs(float(video["duration"])-count/fps) > .001):
        raise ValueError("Encoded clip timing, dimensions or count changed")
    if audible:
        sound = streams[1]
        if abs(float(sound["duration"])-count/fps) > .045 or abs(float(sound["start_time"])) > .025:
            raise ValueError("Audio duration or origin differs from picture.")
    return streams


def audio_file(root, arg, duration):
    if not arg:
        return None
    path = arg.expanduser().resolve(strict=True)
    if not path.is_file() or path.suffix.lower() not in (".wav",".mp3",".m4a",".flac",".aac",".ogg",".aiff",".mp4",".mov"):
        raise ValueError("Choose a local supplied audio file or movie.")
    stream = next((s for s in probe(path)["streams"] if s["codec_type"]=="audio"),None)
    if not stream or float(stream.get("duration",0)) + .001 < duration:
        raise ValueError("Audio is missing or shorter than this edit. Agree on a silent tail or supply an authorized finished mix.")
    return path


def layout(paths, w, h, gap):
    """Choose a crop-free grid by occupied area, with a floor on the smallest picture."""
    Image,_,_ = image_tools()
    ratios = []
    for file in paths:
        with Image.open(file) as im:
            ratios.append(im.width/im.height)
    count = len(paths)
    choices = []
    even = lambda x: 2*int(x/2)
    for k in range(26,76,2):
        x,y = even(w*k/100), even(h*k/100)
        if count==2:
            choices.extend([[(0,0,x,h),(x,0,w-x,h)],[(0,0,w,y),(0,y,w,h-y)]])
        else:
            mid, half = even(w/2), even(h/2)
            choices.extend([[(0,0,x,h),(x,0,w-x,half),(x,half,w-x,h-half)],
                            [(0,0,w,y),(0,y,mid,h-y),(mid,y,w-mid,h-y)]])
    if count==3:
        t = even(w/3)
        choices.append([(0,0,t,h),(t,0,t,h),(2*t,0,w-2*t,h)])

    def score(boxes):
        areas = [min((width-gap*2)/ar, height-gap*2)**2 * ar
                 for (_,_,width,height),ar in zip(boxes,ratios)]
        return sum(areas)+min(areas)*1.8
    return max(choices,key=score)


def assemble(root, args):
    cut = load_plan(root)
    draft = args.command == "preview"
    hw = snapshot(root, args.ac_confirmed, False)
    conf = choose(hw)
    ceiling = conf["width"]
    width = args.width or (min(960, ceiling) if draft else ceiling)
    if width > ceiling:
        raise ValueError("Requested resolution exceeds today's capacity ceiling. Use a smaller width.")
    if not draft and (cut["mode"] != "directed" or any("visual reading" in w for w in cut["warnings"])):
        raise ValueError("Only preview is available until each used photo has a visual reading and a directed beat.")
    if hw["disk"] < .65 + cut["frames"]*width*(width*9//16)*.65/GIB:
        raise ValueError("Insufficient space for intermediate and delivered movies.")
    fps = cut["fps"]
    audio = audio_file(root, args.audio, cut["frames"]/fps)
    sound_hash = sha(audio) if audio else None
    inputs, stamps = [], []
    for r in cut["shots"]:
        if r["kind"] == "photo" or draft:
            inputs.append(photo(root,r["photo"]))
            stamps.append(r["source_sha256"])
        else:
            folder, meta = ready(root, r)
            if width > meta["config"]["width"]:
                raise ValueError(f"Refusing to upscale {r['id']}. Select a smaller cut or re-render this shot.")
            inputs.append(folder)
            stamps.append(signature(meta))
    recipe = [cut["revision"], args.command, width, stamps, sound_hash, sha(__file__)]
    ident = args.command+"-"+signature(recipe)
    output = inside(root,"deliveries",ident)
    output.mkdir(exist_ok=True, parents=True)
    file = output/(args.command+".mp4")
    if file.exists() and not (output/"delivery.json").is_file():
        raise ValueError("An untracked delivery exists. Preserve it before rebuilding.")
    if file.exists() and (output/"delivery.json").is_file():
        record = read(output/"delivery.json")
        if (sha(file) == record["sha256"] and
            (not audio or sha(inside(output,"supplied.wav"))==record["audio_sha256"]) and
            all(inside(output,c["name"]).is_file() and sha(inside(output,c["name"]))==c["sha256"] for c in record["clips"])):
            save(root/(args.command+"-latest.json"),dict(version=ident))
            return dict(version=ident, file=str(file), cached=True)
        raise ValueError("An existing delivery was edited. Move it aside before regenerating.")
    ht = width*9//16
    rows = []
    palette = "101719"
    for r, src in zip(cut["shots"], inputs):
        is_photo = draft or r["kind"] == "photo"
        tmp, dest = output/"working.mp4", output/(r["id"]+".mp4")
        n = frames_of(r)
        options = (["-loop","1","-framerate",fps,"-i",src] if is_photo else
                   ["-framerate",fps,"-start_number",1,"-i",src/"%06d.png"])
        scale = (f"scale={width}:{ht}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,"
                 f"pad={width}:{ht}:(ow-iw)/2:(oh-ih)/2:color=0x{palette},setsar=1,format=yuv420p")
        filters = ["-vf",scale]
        if r.get("companions"):
            paths = [src]+[photo(root,item["photo"]) for item in r["companions"]]
            options = []
            expressions = []
            gap = max(4,width//120)
            boxes = layout(paths,width,ht,gap)
            for idx,(item,(_,_,cw,ch)) in enumerate(zip(paths,boxes)):
                options += ["-loop",1,"-framerate",fps,"-i",item]
                expressions.append(f"[{idx}:v]scale={cw-gap*2}:{ch-gap*2}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                                   f"pad={cw}:{ch}:(ow-iw)/2:(oh-ih)/2:color=0x{palette},setsar=1,format=yuv420p[v{idx}]")
            names = "".join(f"[v{k}]" for k in range(len(paths)))
            offsets = "|".join(f"{x}_{y}" for x,y,_,_ in boxes)
            expressions.append(f"{names}xstack=inputs={len(paths)}:layout={offsets}:fill=0x{palette}[page]")
            filters = ["-filter_complex_threads",1,"-filter_complex",";".join(expressions),"-map","[page]"]
        ff([*options, *filters, "-frames:v",n, "-r",fps, "-fps_mode","cfr","-an","-map_metadata","-1",
            "-c:v","libx264","-crf",20 if draft else 15,"-preset","veryfast" if draft else "medium",
            "-threads",max(1,min(4,conf["threads"])),"-bf",0,"-g",fps*2,
            "-video_track_timescale",fps*1000,"-movflags","+faststart",tmp])
        verify(tmp,n,fps,width,False)
        os.replace(tmp,dest)
        rows.append(dict(id=r["id"], start=r["start"], end=r["end"], name=dest.name, sha256=sha(dest),
                         origin="placeholder" if draft and r["kind"]!="photo" else r["kind"]))
    # Concat only generated safe basenames. No paths, user captions or URLs enter the demuxer file.
    write(output/"join.txt", "".join("file '"+c["name"]+"'\nduration "+format((c["end"]-c["start"])/fps,".9f")+"\n" for c in rows))
    args_ff = ["-f","concat","-safe",1,"-i","join.txt"]
    if audio:
        # Derive a local reference track at sample zero. Do not stretch, loop, fill or synthesize audio.
        ff(["-protocol_whitelist","file,pipe","-i",audio,"-map","0:a:0","-vn","-ar",48000,
            "-af",f"aresample=48000,atrim=end_sample={cut['frames']*(48000//fps)},asetpts=PTS-STARTPTS",
            "-c:a","pcm_s24le","-map_metadata","-1",output/"supplied.wav"])
        args_ff += ["-i","supplied.wav","-map","0:v:0","-map","1:a:0","-c:a","aac","-b:a","256k"]
    else:
        args_ff += ["-map","0:v:0","-an"]
    ff([*args_ff,"-c:v","copy","-bsf:v","setts=pts=N*1000:dts=N*1000:duration=1000",
        "-video_track_timescale",fps*1000,"-movflags","+faststart",
        "-map_metadata","-1","assembled.mp4"], output)
    verify(output/"assembled.mp4",cut["frames"],fps,width,bool(audio))
    os.replace(output/"assembled.mp4", file)
    save(output/"delivery.json", dict(version=ident, movie=file.name, sha256=sha(file),
            clips=rows, plan=cut["revision"], audio_source=sound_hash, width=width, fps=fps,
            audio_sha256=sha(output/"supplied.wav") if audio else None))
    save(root/(args.command+"-latest.json"),dict(version=ident))
    return dict(version=ident,file=str(file),frames=cut["frames"],width=width,
                placeholders=[c["id"] for c in rows if c["origin"]=="placeholder"], audio=bool(audio))


def delivered(root, version):
    cut = load_plan(root)
    ident = version or read(root/"cut-latest.json")["version"]
    if not re.fullmatch(r"(cut|preview)-[0-9a-f]{20}", ident):
        raise ValueError("Invalid version ID")
    output = inside(root,"deliveries",ident)
    receipt = read(output/"delivery.json")
    if (receipt["plan"]!=cut["revision"] or receipt["version"]!=ident or
        receipt["sha256"]!=sha(inside(output,receipt["movie"]))):
        raise ValueError("Edit changed since conform.")
    for c in receipt["clips"]:
        if sha(inside(output,c["name"]))!=c["sha256"]:
            raise ValueError("Changed or incomplete intermediate "+c["id"])
    if receipt["audio_sha256"] and sha(output/"supplied.wav")!=receipt["audio_sha256"]:
        raise ValueError("Linked sound changed.")
    return cut, receipt, output


def make_vse(root, args):
    _, cfg = settings(root,args)
    cut, receipt, output = delivered(root,args.version)
    target = output/"edit.blend"
    if target.exists():
        raise ValueError("edit.blend already exists. Preserve the edited copy.")
    clips = [c | dict(path=str(inside(output,c["name"]))) for c in receipt["clips"]]
    sound = str(output/"supplied.wav") if receipt["audio_source"] else None
    worker(root, dict(op="edit",cut=cut,clips=clips,sound=sound,config=cfg,
                      width=receipt["width"],output=str(target)),120,args.ac_confirmed)
    return dict(project=str(target), movie_strips=len(clips), sound=bool(sound), reopened=True)


def decode_stats(path):
    cmd = [tool("ffmpeg"), "-nostdin","-v","error","-xerror","-threads","2","-filter_threads","1",
           "-i",str(path),"-map","0:v:0","-an","-vf","scale=96:54:flags=area,format=gray",
           "-fps_mode","passthrough","-f","rawvideo","pipe:1"]
    stats, prev = [], None
    size = 96*54
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as p:
        while True:
            plane = p.stdout.read(size)
            if not plane:
                break
            if len(plane) != size:
                raise ValueError("Incomplete decoded frame.")
            delta = sum(abs(a-b) for a,b in zip(plane,prev))/size if prev else 0
            stats.append((sum(plane)/size, delta))
            prev = plane
        if p.wait():
            raise ValueError("Decode failed.")
    return stats


def sheet_proofs(cut, file, output):
    Image, Draw, _ = image_tools()
    samples = []
    for r in cut["shots"]:
        for i in sorted({r["start"],(r["start"]+r["end"]-1)//2,r["end"]-1}):
            samples.append((i,r["id"]))
    # Stream every source frame once, retaining at most one 4-row page.
    cmd = [tool("ffmpeg"),"-v","error","-nostdin","-xerror","-threads","2","-filter_threads","1",
           "-i",str(file),"-map","0:v:0","-an","-vf","scale=320:180:flags=area,format=rgb24",
           "-fps_mode","passthrough","-f","rawvideo","pipe:1"]
    pos, index, pages = 0,0,[]
    with subprocess.Popen(cmd,stdout=subprocess.PIPE) as p:
        while True:
            pixels = p.stdout.read(320*180*3)
            if not pixels:
                break
            if index < len(samples) and samples[index][0] == pos:
                sub = index%12
                if sub == 0:
                    page = Image.new("RGB",(990,4*213),"#101719")
                    draw = Draw.Draw(page)
                x,y = sub%3*330+5,sub//3*213+5
                page.paste(Image.frombytes("RGB",(320,180),pixels),(x,y))
                draw.text((x,y+183),f"{samples[index][1]}    {pos}    {frame_text(pos,cut['fps'])}",fill="#f8d9a1",font_size=14)
                index += 1
                if sub == 11 or index == len(samples):
                    dest = output/f"check-{len(pages)+1:03d}.jpg"
                    page.crop((0,0,990,213*(sub//3+1))).save(dest,quality=93)
                    pages.append(dest.name)
            pos += 1
        if p.wait() or index != len(samples) or pos != cut["frames"]:
            raise ValueError("Incomplete review sheet decode.")
    return pages


def audit(root, args):
    cut, receipt, output = delivered(root,args.version)
    path = output/receipt["movie"]
    fps, count = cut["fps"],cut["frames"]
    streams = verify(path,count,fps,receipt["width"],bool(receipt["audio_source"]))
    pts = probe(path,True)
    tb = Fraction(pts["streams"][0]["time_base"])
    if len(pts["frames"])!=count or any(abs(int(f["best_effort_timestamp"])*tb-i/Fraction(fps)) > tb
                                      for i,f in enumerate(pts["frames"])):
        raise ValueError("Missing, repeated or mistimed frame timestamps.")
    if receipt["audio_source"]:
        ff(["-i",path,"-map","0:a:0","-vn","-f","null","-"])
    stats = decode_stats(path)
    if len(stats) != count:
        raise ValueError("Frame count differs after decoding.")
    flags = []
    for row, clip in zip(cut["shots"],receipt["clips"]):
        a, z = row["start"], row["end"]
        if a != clip["start"] or z != clip["end"] or clip["id"] != row["id"]:
            raise ValueError("Shot boundaries changed.")
        dark = False
        still = 0
        med = statistics.median([d for _,d in stats[a+1:z]] or [0])
        for n in range(a,z):
            lum, diff = stats[n]
            if (lum < 3 or lum > 252) and not dark:
                flags.append([row["id"],n,"near black/white"])
            dark = lum < 3 or lum > 252
            if n == a or clip["origin"] not in ("cg","album"):
                continue
            if diff>max(13,7*med):
                flags.append([row["id"], n,"interior jump"])
            still = still+1 if diff < .035 else 0
            if still == max(5,fps//2) and row["camera"]!="still":
                flags.append([row["id"],n-still,"possible freeze"])
    pages = sheet_proofs(cut,path,output)
    save(output/"audit.json",dict(frames=count, fps=fps, streams=streams, sha256=receipt["sha256"],
        flags=flags, pages=pages, status="Decoded. Visual inspection still required.", plan_warnings=cut["warnings"]))
    template = Path(__file__).with_name("review.html").read_text(encoding="utf-8")
    if receipt["movie"] not in ("cut.mp4","preview.mp4"):
        raise ValueError("Unexpected movie name.")
    cues = [{k:r[k] for k in ("id","action","start","end","check","role")} | {"origin":c["origin"]}
            for r,c in zip(cut["shots"],receipt["clips"])]
    payload = json.dumps(dict(fps=fps, frames=count, flags=flags, title=cut["title"],
                              movie=receipt["movie"],shots=cues),ensure_ascii=True).replace("<",r"\u003c")
    write(output/"review.html",template.replace("__AF_DATA__",payload))
    rows = [f"- [ ] {r['id']} · {frame_text(r['start'],fps)} · {r['check']}" for r in cut["shots"]]
    rows += [f"- [ ] {s} · {frame_text(n,fps)} · {reason}" for s,n,reason in flags]
    write(output/"review.md", "# 逐镜复看\n\n原速看一遍。慢放动作和转场，记录复核结果后再交付。\n\n"+"\n".join(rows)+"\n")
    return dict(decoded=count,flags=len(flags),folder=str(output),sheets=len(pages),status="Human review pending")

"""Ingest stills locally. Never infer private facts from metadata or filenames."""
from datetime import datetime
from pathlib import Path
import re
import warnings
from common import photo, read, save, sha, signature, inside

EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp", ".heic", ".heif", ".avif"}


def image_tools():
    try:
        from PIL import Image, ImageDraw, ImageOps
    except ImportError as exc:
        raise ValueError("Photo processing needs Pillow. Use a project environment.") from exc
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    return Image, ImageDraw, ImageOps


def date_from(image):
    try:
        ex = image.getexif()
        sub = ex.get_ifd(34665) if 34665 in ex else {}
        date = sub.get(36867) or ex.get(36867) or sub.get(36868)
        return datetime.strptime(str(date).strip(), "%Y:%m:%d %H:%M:%S").date().isoformat()
    except (OSError, ValueError, TypeError, KeyError, SyntaxError):
        return None


def describe(image):
    """Small compositional clues. No face recognition or uploads."""
    small = image.resize((48, 32))
    gray = small.convert("L")
    tones = tuple(small.resize((1, 1)).getpixel((0, 0)))
    value = gray.resize((1, 1)).getpixel((0, 0))
    detail = []
    for x in range(3):
        region = gray.crop((16*x, 0, 16*x+16, 32))
        hist = region.histogram()
        mean = sum(i*v for i, v in enumerate(hist))/512
        detail.append(round(sum((i-mean)**2*v for i, v in enumerate(hist))/512)**.5)
    side = "center" if max(detail)-min(detail) < 9 else ("left", "center", "right")[detail.index(max(detail))]
    tiny = gray.resize((9, 8))
    bits = "".join("1" if tiny.getpixel((x, y)) > tiny.getpixel((x+1, y)) else "0"
                   for y in range(8) for x in range(8))
    return dict(rgb=list(tones), brightness=value, contrast_side=side,
                light="low" if value < 72 else "bright" if value > 174 else "soft",
                dhash=f"{int(bits, 2):016x}")


def scan(root, source, max_edge=2560):
    Image, _, ImageOps = image_tools()
    source = source.expanduser().resolve(strict=True)
    if not source.is_dir() or source == root or source.is_relative_to(root) or root.is_relative_to(source):
        raise ValueError("Use separate, non-nested input and work directories.")
    listed = []
    for p in source.rglob("*"):
        if (p.suffix.lower() in EXT and p.is_file() and not p.is_symlink()
                and p.resolve().is_relative_to(source) and not any(part.startswith(".") for part in p.relative_to(source).parts)):
            listed.append(p)

    def natural(f):
        return [int(x) if i % 2 else x.casefold() for i, x in enumerate(re.split(r"(\d+)", f.relative_to(source).as_posix()))]
    listed.sort(key=natural)
    (root/"photos").mkdir(exist_ok=True)
    photos, skipped, seen, private, duplicates = [], [], {}, {}, []
    # Originals are read-only. Retain neither GPS, captions, device IDs nor camera timestamps.
    for pos, p in enumerate(listed, 1):
        try:
            digest = sha(p)
            ident = "P" + digest[:12]
            if ident in seen:
                if seen[ident] != digest:
                    raise ValueError("Photo identifier collision")
                duplicates.append(dict(item=pos, matches=ident))
                continue
            with warnings.catch_warnings(), Image.open(p) as src:
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                w, h = src.size
                if w*h > 96_000_000 or min(w, h) < 8:
                    raise ValueError("Image dimensions outside 8 px to 96 MP")
                date = date_from(src)
                src.draft("RGB", (max_edge, max_edge))
                frame = ImageOps.exif_transpose(src)
                frame.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
                if "A" in frame.getbands() or "transparency" in frame.info:
                    rgba = frame.convert("RGBA")
                    frame = Image.new("RGB", frame.size, (240, 237, 228))
                    frame.paste(rgba, mask=rgba.getchannel("A"))
                else:
                    frame = frame.convert("RGB")
                frame.info.clear()
                dst = photo(root, ident)
                tmp = dst.with_suffix(".part")
                frame.save(tmp, "JPEG", quality=95, subsampling=0, optimize=True)
                tmp.replace(dst)
                rec = dict(id=ident, date=date, size=list(frame.size), source_pixels=w*h,
                           source_sha256=sha(dst), **describe(frame))
                rec["similar"] = [o["id"] for o in photos[-30:]
                                  if (int(o["dhash"], 16) ^ int(rec["dhash"], 16)).bit_count() <= 4
                                  and sum(abs(a-b) for a, b in zip(o["rgb"], rec["rgb"])) < 45]
                photos.append(rec)
                seen[ident] = digest
                private[ident] = p.relative_to(source).as_posix()
        except (ValueError, OSError, TypeError, Image.DecompressionBombError,
                Image.DecompressionBombWarning, SyntaxError) as exc:
            skipped.append(dict(item=pos, extension=p.suffix.lower(), reason=type(exc).__name__))
            private["skipped_"+str(pos)] = p.relative_to(source).as_posix()
    if not photos:
        raise ValueError("No readable pictures. Check the input directory. HEIF/HEIC may need pillow-heif. " + str(skipped[:4]))
    photos.sort(key=lambda r: (r["date"] is None, r["date"] or ""))
    data = dict(schema=1, items=photos, duplicates=duplicates, skipped=skipped)
    save(root/"catalog.json", data)
    save(root/"private-filenames.json", private)
    story_path = root/"story.json"
    story = read(story_path) if story_path.exists() else dict(title="", premise="", beats=[], pins={}, notes={})
    for r in photos:
        story["notes"].setdefault(r["id"], dict(visible="", motif="", light="", action="", location="",
                                                date="", exclude=False, check=""))
    save(story_path, story)
    pages = sheets(root, photos)
    return dict(kept=len(photos), exact_duplicates=len(duplicates), skipped=skipped,
                sheets=pages, stale_beats=sorted({b.get("photo") for b in story["beats"] if b.get("photo") not in seen}),
                undated=sum(not r["date"] for r in photos), next="Look at every sheet, annotate story.json, then plan.")


def sheets(root, items):
    Image, Draw, _ = image_tools()
    batch = signature([i["id"] for i in items])
    folder = inside(root, "sheets", batch)
    folder.mkdir(parents=True, exist_ok=True)
    pages = []
    for start in range(0, len(items), 12):
        subset = items[start:start+12]
        paper = Image.new("RGB", (1200, 308*((len(subset)+2)//3)), "#12191c")
        draw = Draw.Draw(paper)
        for i, r in enumerate(subset):
            x, y = 400*(i % 3), 308*(i//3)
            with Image.open(photo(root, r["id"])) as img:
                img.thumbnail((380, 258))
                paper.paste(img, (x+200-img.width//2, y+136-img.height//2))
            label = f"{r['id']}  {r['date'] or 'undated'}"
            if r["similar"]:
                label += "   ~"
            draw.text((x+12, y+273), label, fill="#ffdf9d", font_size=16)
        file = folder/f"page-{start//12+1:03d}.jpg"
        paper.save(file, quality=91)
        pages.append(file.relative_to(root).as_posix())
    save(root/"sheets.json", pages)
    return pages

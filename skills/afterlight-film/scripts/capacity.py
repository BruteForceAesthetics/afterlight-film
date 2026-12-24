"""Conservative local capacity checks. No installation or network access."""
import ctypes
import math
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

GIB = 1024**3
TOOLS = {"blender": "BLENDER_EXE", "ffmpeg": "FFMPEG", "ffprobe": "FFPROBE"}
# A starting budget for one small scene, never a promise of throughput.
LEVELS = {
    "boards": dict(width=640, samples=0, threads=1, backend="none"),
    "proof": dict(width=640, samples=3, threads=3, backend="CPU"),
    "balanced": dict(width=1280, samples=12, threads=5, backend="CUDA"),
    "cinema": dict(width=1920, samples=48, threads=8, backend="CUDA"),
}


def tool(name, required=True):
    value = os.environ.get(TOOLS[name]) or name
    found = shutil.which(value)
    if not found and name == "ffprobe" and os.environ.get("FFMPEG"):
        sibling = Path(os.environ["FFMPEG"]).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
        found = shutil.which(str(sibling))
    if not found and required:
        raise ValueError(f"Missing {name}. Put it on PATH or set {TOOLS[name]} to its executable.")
    return found


def run_read(args):
    try:
        p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           text=True, errors="replace", timeout=5, check=True)
        return p.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def ram_power():
    """GiB installed, GiB available, AC state, presence of a battery."""
    total, free, ac, portable = 0, 0, None, None
    try:
        if sys.platform == "win32":
            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
                    (key, ctypes.c_uint64) for key in
                    ("total", "available", "page", "avail_page", "virtual", "avail_virtual", "extended")]
            m = Status()
            m.length = ctypes.sizeof(m)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                total, free = m.total/GIB, m.available/GIB
            power = (ctypes.c_ubyte * 12)()
            if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(power)):
                ac = {1: True, 0: False}.get(power[0])
                portable = None if power[1] == 255 else not bool(power[1] & 128)
                if portable is False and ac is None:
                    ac = True
        elif sys.platform == "darwin":
            total = int(run_read(["sysctl", "-n", "hw.memsize"]) or 0)/GIB
            stat = run_read(["vm_stat"])
            size = re.search(r"page size of (\d+)", stat)
            pages = sum(map(int, re.findall(r"Pages (?:free|inactive):\s+(\d+)", stat)))
            free = (int(size[1])*pages/GIB) if size else 0
            p = run_read(["pmset", "-g", "batt"])
            portable = ("InternalBattery" in p) if p else None
            ac = True if "AC Power" in p else False if "Battery Power" in p else None
        elif sys.platform.startswith("linux"):
            raw = Path("/proc/meminfo").read_text()
            mem = {k: int(v)/1048576 for k, v in re.findall(r"^(Mem\w+):\s+(\d+)", raw, re.M)}
            total, free = mem.get("MemTotal", 0), mem.get("MemAvailable", 0)
            # Honour container limits as well as physical RAM.
            base = Path("/sys/fs/cgroup")
            lim, cur = base/"memory.max", base/"memory.current"
            if lim.exists() and cur.exists() and lim.read_text().strip().isdigit():
                maximum = int(lim.read_text())
                total = min(total, maximum/GIB)
                free = min(free, max(0, maximum-int(cur.read_text()))/GIB)
            power = [q for q in Path("/sys/class/power_supply").glob("*") if (q/"type").exists()]
            if power:
                battery = [q for q in power if (q/"type").read_text().strip() == "Battery"]
                portable = bool(battery)
                sources = [(q/"online").read_text().strip() for q in power if (q/"online").exists()]
                if any((q/"status").exists() and (q/"status").read_text().strip() == "Discharging" for q in battery):
                    ac = False
                elif sources:
                    ac = "1" in sources
    except (OSError, ValueError, AttributeError):
        pass
    return round(total, 2), round(free, 2), ac, portable


def gpus():
    # Deliberately do not infer dedicated VRAM from shared or unified memory.
    txt = run_read(["nvidia-smi", "--query-gpu=name,memory.total,memory.free",
                    "--format=csv,noheader,nounits"])
    result = []
    for line in txt.splitlines():
        try:
            model, full, free = line.rsplit(",", 2)
            result.append(dict(name=model.strip(), total=round(float(full)/1024, 2),
                               free=round(float(free)/1024, 2)))
        except ValueError:
            continue
    return result


def snapshot(root, confirmed_ac=False, inspect_tools=True):
    ram, available, ac, portable = ram_power()
    hw = dict(system=platform.system(), cpu=platform.processor() or platform.machine(),
              threads=os.cpu_count() or 1, ram=ram, available=available, ac=ac,
              portable=portable, disk=round(shutil.disk_usage(root).free/GIB, 2), gpus=gpus())
    if ac is None and confirmed_ac:
        hw["ac"] = True
        hw["ac_manual"] = True
    if inspect_tools:
        hw["tools"] = {}
        for name in TOOLS:
            path = tool(name, False)
            v = run_read([path, "--version" if name == "blender" else "-version"]) if path else ""
            hw["tools"][name] = v.splitlines()[0][:86] if v else None
    return hw


def choose(hw, cap=None):
    warnings = []
    if hw["ac"] is not True:
        warnings.append("Battery power or AC unconfirmed. Connect power. Use --ac-confirmed only if detection is unavailable.")
    if hw["ram"] < 11.5 or hw["available"] < 5 or hw["threads"] < 4:
        warnings.append("Low or unknown RAM, available memory or CPU capacity.")
    if hw["disk"] < 6:
        warnings.append("Less than 6 GiB available on the work volume.")
    if "tools" in hw and not hw["tools"].get("blender"):
        warnings.append("Blender unavailable.")
    level = "boards" if warnings else "proof"
    gpu = hw["gpus"][0] if len(hw["gpus"]) == 1 else None
    if level == "proof" and gpu:
        if (gpu["total"] >= 5.5 and gpu["free"] >= 4 and hw["ram"] >= 15 and
                hw["available"] >= 7 and hw["disk"] >= 10):
            level = "balanced"
        if (gpu["total"] >= 10 and gpu["free"] >= 7.5 and hw["ram"] >= 30 and
                hw["available"] >= 13 and hw["disk"] >= 24 and hw["threads"] >= 8):
            level = "cinema"
    if not gpu:
        warnings.append("No single verified NVIDIA GPU. Shared, unknown and multiple devices stay on the conservative CPU path.")
    if cap:
        if cap not in LEVELS:
            raise ValueError("Unknown quality cap")
        level = min(level, cap, key=list(LEVELS).index)
    config = dict(LEVELS[level], level=level, warnings=warnings)
    config["threads"] = min(config["threads"], max(1, hw["threads"]//2))
    return config


def allowance(hw, config, frames, seconds_per_frame, minutes):
    if config["level"] == "boards":
        raise ValueError("Boards only. " + " ".join(config["warnings"]))
    if not math.isfinite(minutes) or not 0 < minutes <= 1440:
        raise ValueError("Set a positive render budget in minutes, at most 1440 per invocation.")
    if not math.isfinite(seconds_per_frame) or seconds_per_frame <= 0:
        raise ValueError("Missing measured seconds per frame")
    safe_seconds = max(seconds_per_frame, .01)*frames*1.45 + 12
    disk_needed = frames*config["width"]**2*9/16*7/GIB + 4
    if hw["disk"] <= disk_needed:
        raise ValueError(f"Need about {disk_needed:.2f} GiB including working reserve.")
    if safe_seconds > 60*minutes:
        raise ValueError(f"Estimate {safe_seconds/60:.1f} minutes exceeds agreed budget. Shorten, lower the cap or continue in smaller batches.")
    return round(safe_seconds, 2)

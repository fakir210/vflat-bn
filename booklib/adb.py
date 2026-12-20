"""Pull vFlat exports off an Android phone over USB (ADB).

vFlat has no API, so the app cannot be scripted: you run OCR there and export
TXT/DOCX/ZIP. This module finds those exports and copies them to the Mac.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys

CANDIDATE_DIRS = [
    "/sdcard/Download",
    "/sdcard/Downloads",
    "/sdcard/Documents",
    "/sdcard/vFlat",
    "/sdcard/VFlat",
    "/sdcard/DCIM/vFlat",
    "/sdcard/Pictures/vFlat",
    "/sdcard/Android/data/com.voyagerx.scanner/files",
    "/sdcard/Android/data/com.voyagerx.scanner/files/export",
]
EXTS = (".txt", ".docx", ".zip")


def find_adb():
    env = os.environ.get("ADB")
    if env and os.path.exists(env):
        return env
    found = shutil.which("adb")
    if found:
        return found
    for path in (
        os.path.expanduser("~/Library/Android/sdk/platform-tools/adb"),
        "/opt/homebrew/bin/adb",
        "/usr/local/bin/adb",
        "/opt/homebrew/Caskroom/android-platform-tools/*/platform-tools/adb",
    ):
        import glob
        matches = glob.glob(path)
        if matches:
            return matches[0]
    return None


def _run(args, timeout=60):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def devices(adb):
    proc = _run([adb, "devices", "-l"])
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "adb devices failed")
    out = []
    for line in proc.stdout.splitlines()[1:]:
        line = line.strip()
        if not line or line.startswith("*"):
            continue
        parts = line.split()
        serial = parts[0]
        state = parts[1] if len(parts) > 1 else "unknown"
        model = ""
        for p in parts[2:]:
            if p.startswith("model:"):
                model = p.split(":", 1)[1]
        out.append({"serial": serial, "state": state, "model": model})
    return out


def _shell(adb, serial, cmd, timeout=60):
    args = [adb] + (["-s", serial] if serial else []) + ["shell", cmd]
    return _run(args, timeout=timeout)


def _pull(adb, serial, src, dest, timeout=300):
    args = [adb] + (["-s", serial] if serial else []) + ["pull", src, dest]
    return _run(args, timeout=timeout)


def _unique(dest_dir, name):
    base, ext = os.path.splitext(name)
    target = os.path.join(dest_dir, name)
    n = 2
    while os.path.exists(target):
        target = os.path.join(dest_dir, f"{base}-{n}{ext}")
        n += 1
    return target


def pull(dest_dir: str, serial=None, extra_paths=(), adb=None):
    adb = adb or find_adb()
    if not adb:
        raise SystemExit(
            "adb not found. Install it first:\n"
            "  brew install android-platform-tools\n"
            "then enable Developer options -> USB debugging on the phone."
        )
    all_devs = devices(adb)
    devs = [d for d in all_devs if d["state"] == "device"]
    if not devs:
        if any(d["state"] == "unauthorized" for d in all_devs):
            raise SystemExit(
                "Phone is connected but USB debugging is not authorised. "
                "Unlock the phone and accept the RSA fingerprint prompt, "
                "then rerun."
            )
        if any(d["state"] == "offline" for d in all_devs):
            raise SystemExit(
                "Phone shows as 'offline'. Unplug and reconnect the USB "
                "cable, or run 'adb kill-server' and retry."
            )
        raise SystemExit(
            "No authorised Android device. Connect the USB cable, enable "
            "'USB debugging', and accept the RSA prompt on the phone."
        )
    if serial is None:
        serial = devs[0]["serial"]
        print(f"device: {serial} {devs[0].get('model', '')}")

    os.makedirs(dest_dir, exist_ok=True)
    dirs = list(extra_paths) + CANDIDATE_DIRS
    pulled, seen = [], set()

    for directory in dirs:
        proc = _shell(adb, serial, f'ls -1 "{directory}" 2>/dev/null')
        if proc.returncode != 0 or not proc.stdout.strip():
            continue
        names = [n.strip().strip("\r") for n in proc.stdout.splitlines() if n.strip()]
        matching = [n for n in names if n.lower().endswith(EXTS)]
        if not matching:
            continue
        print(f"{directory}: {len(matching)} export file(s)")
        for name in matching:
            src = f"{directory}/{name}"
            if src in seen:
                continue
            seen.add(src)
            target = _unique(dest_dir, name)
            result = _pull(adb, serial, src, target)
            if result.returncode == 0 and os.path.exists(target):
                size = os.path.getsize(target)
                pulled.append(target)
                print(f"  pulled {name} ({size:,} bytes) -> {target}")
            else:
                print(f"  failed {name}: {result.stderr.strip()[:200]}", file=sys.stderr)

    # Also scan one level deep for per-page exports in subfolders.
    for directory in dirs:
        proc = _shell(adb, serial, f'find "{directory}" -maxdepth 2 -type f '
                                  f'\\( -name "*.txt" -o -name "*.docx" -o -name "*.zip" \\) '
                                  f'2>/dev/null')
        if proc.returncode != 0:
            continue
        for src in (l.strip().strip("\r") for l in proc.stdout.splitlines() if l.strip()):
            if src in seen or "/" not in src:
                continue
            seen.add(src)
            name = os.path.basename(src)
            target = _unique(dest_dir, name)
            result = _pull(adb, serial, src, target)
            if result.returncode == 0 and os.path.exists(target):
                pulled.append(target)
                print(f"  pulled {name} -> {target}")

    print(f"\n{len(pulled)} file(s) in {dest_dir}")
    if not pulled:
        print("Nothing found. In vFlat: open the document -> Recognise Text -> "
              "Export/Share -> TXT, save to Download, then rerun.\n"
              "Or pass --path with the folder shown in vFlat's share screen.")
    return pulled

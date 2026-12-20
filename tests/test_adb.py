import os
import stat
import subprocess
import sys
import unittest

from base import ROOT, TempDirTest


FAKE_ADB = """#!/usr/bin/env python3
import os
import sys

args = sys.argv[1:]
while args and args[0] == "-s":
    args = args[2:]

if args[:2] == ["devices", "-l"] or args[:1] == ["devices"]:
    print("List of devices attached")
    print("RF8M30ABC12    device usb:1-1 product:x model:Pixel_6 device:oriole")
    sys.exit(0)

if args[:1] == ["shell"]:
    cmd = args[1]
    files = {
        "/sdcard/Download": ["novel_scan.txt", "notes.zip", "photo.jpg"],
    }
    if cmd.startswith("ls -1"):
        for d, names in files.items():
            if d in cmd:
                print("\\n".join(names))
                sys.exit(0)
        sys.exit(1)
    if cmd.startswith("find"):
        if "/sdcard/Download" in cmd:
            print("/sdcard/Download/novel_scan.txt")
            print("/sdcard/Download/pages/page1.txt")
            print("/sdcard/Download/pages/page2.txt")
            sys.exit(0)
        sys.exit(1)
    sys.exit(0)

if args[:1] == ["pull"]:
    src, dest = args[1], args[2]
    if "missing" in src:
        print("adb: error: remote object does not exist", file=sys.stderr)
        sys.exit(1)
    with open(dest, "w") as f:
        f.write("fake export for " + src)
    print("1 file pulled")
    sys.exit(0)

sys.exit(1)
"""

FAKE_ADB_UNAUTHORIZED = """#!/usr/bin/env python3
import sys
if sys.argv[1:] and "devices" in sys.argv[1]:
    print("List of devices attached")
    print("ZY322XYZ       unauthorized")
    sys.exit(0)
sys.exit(1)
"""

FAKE_ADB_NONE = """#!/usr/bin/env python3
import sys
if "devices" in sys.argv:
    print("List of devices attached")
    sys.exit(0)
sys.exit(1)
"""


def write_fake(test, name, body):
    path = test.path(name)
    with open(path, "w") as f:
        f.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path


class AdbPull(TempDirTest):
    def pull(self, adb_path, *extra):
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, "pipeline.py"), "pull",
             "--dest", self.path("out"), "--adb", adb_path] + list(extra),
            capture_output=True, text=True, cwd=ROOT,
        )

    def test_pull_from_fake_phone(self):
        fake = write_fake(self, "adb", FAKE_ADB)
        proc = self.pull(fake)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Pixel_6", proc.stdout)
        out = os.path.join(self.tmp, "out")
        self.assertTrue(os.path.exists(os.path.join(out, "novel_scan.txt")))
        self.assertTrue(os.path.exists(os.path.join(out, "notes.zip")))
        self.assertFalse(os.path.exists(os.path.join(out, "photo.jpg")))
        self.assertTrue(os.path.exists(os.path.join(out, "page1.txt")))
        self.assertTrue(os.path.exists(os.path.join(out, "page2.txt")))
        with open(os.path.join(out, "novel_scan.txt")) as f:
            self.assertIn("fake export", f.read())

    def test_no_devices(self):
        fake = write_fake(self, "adb", FAKE_ADB_NONE)
        proc = self.pull(fake)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("No authorised Android device", proc.stderr + proc.stdout)

    def test_unauthorized_device_hint(self):
        fake = write_fake(self, "adb", FAKE_ADB_UNAUTHORIZED)
        proc = self.pull(fake)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("RSA fingerprint", proc.stderr + proc.stdout)

    def test_missing_adb_binary(self):
        proc = self.pull(self.path("does-not-exist"))
        self.assertNotEqual(proc.returncode, 0)

    def test_extra_path_scanned_first(self):
        fake = write_fake(self, "adb", FAKE_ADB)
        proc = self.pull(fake, "--path", "/sdcard/MyFolder")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_pull_cli(self):
        fake = write_fake(self, "adb", FAKE_ADB)
        proc = self.pull(fake)
        self.assertIn("file(s) in", proc.stdout)


FAKE_ADB_CRLF = """#!/usr/bin/env python3
import sys
args = sys.argv[1:]
while args and args[0] == "-s":
    args = args[2:]
if "devices" in args:
    print("List of devices attached")
    print("SERIAL123      device model:Test_Phone")
    sys.exit(0)
if args[:1] == ["shell"]:
    cmd = args[1]
    if cmd.startswith("ls -1") and "/sdcard/Download" in cmd:
        sys.stdout.write("crlf scan.txt\\r\\n")
        sys.exit(0)
    sys.exit(1)
if args[:1] == ["pull"]:
    with open(args[2], "w") as f:
        f.write("data")
    sys.exit(0)
sys.exit(1)
"""

FAKE_ADB_FAILING_PULL = """#!/usr/bin/env python3
import sys
args = sys.argv[1:]
while args and args[0] == "-s":
    args = args[2:]
if "devices" in args:
    print("List of devices attached")
    print("SERIAL123      device model:Test_Phone")
    sys.exit(0)
if args[:1] == ["shell"]:
    if args[1].startswith("ls -1") and "/sdcard/Download" in args[1]:
        print("ghost.txt")
        sys.exit(0)
    sys.exit(1)
print("adb: error: remote object does not exist", file=sys.stderr)
sys.exit(1)
"""


class AdbPullEdgeCases(TempDirTest):
    def pull(self, adb_path, *extra):
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, "pipeline.py"), "pull",
             "--dest", self.path("out"), "--adb", adb_path] + list(extra),
            capture_output=True, text=True, cwd=ROOT,
        )

    def test_crlf_filenames_are_stripped(self):
        fake = write_fake(self, "adb", FAKE_ADB_CRLF)
        proc = self.pull(fake)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "out", "crlf scan.txt")),
                        os.listdir(os.path.join(self.tmp, "out")))

    def test_failed_pull_reports_and_continues(self):
        fake = write_fake(self, "adb", FAKE_ADB_FAILING_PULL)
        proc = self.pull(fake)
        self.assertIn("failed", proc.stderr)
        self.assertIn("Nothing found", proc.stdout)

    def test_unique_names_on_repeat_pull(self):
        fake = write_fake(self, "adb", FAKE_ADB)
        self.pull(fake)
        proc = self.pull(fake)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = os.path.join(self.tmp, "out")
        self.assertTrue(os.path.exists(os.path.join(out, "novel_scan-2.txt")),
                        os.listdir(out))

    def test_doctor_shows_device_hints(self):
        fake = write_fake(self, "adb", FAKE_ADB_UNAUTHORIZED)
        env = dict(os.environ, ADB=fake)
        proc = subprocess.run(
            [sys.executable, os.path.join(ROOT, "pipeline.py"), "doctor"],
            capture_output=True, text=True, cwd=ROOT, env=env,
        )
        self.assertIn("unauthorized", proc.stdout)
        self.assertIn("RSA fingerprint", proc.stdout)


class AdbDevicesParsing(TempDirTest):
    def test_devices_parse(self):
        sys.path.insert(0, ROOT)
        from booklib import adb as adbmod
        fake = write_fake(self, "adb", FAKE_ADB)
        devs = adbmod.devices(fake)
        self.assertEqual(len(devs), 1)
        self.assertEqual(devs[0]["state"], "device")
        self.assertEqual(devs[0]["model"], "Pixel_6")


if __name__ == "__main__":
    unittest.main()

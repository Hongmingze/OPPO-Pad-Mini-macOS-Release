#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""scripts/verify_and_boot_ipados_mvp.sh against a disk in a file: adb and fastboot are replaced by small programs that run the same
read commands on it and write down every call."""
import contextlib
import io
import json
import os
import re
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
import uuid
import zlib
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_shngroot  # noqa: E402
import ipados_mvp_gate as gate  # noqa: E402

S = 4096
DATA = uuid.UUID("ebd0a0a2-b9e5-4433-87c0-68b6b72699c7")
GIB = 1 << 30

ADB = r'''#!/usr/bin/env python3
import json, os, re, subprocess, sys
d = json.load(open(os.environ["FAKE"])); a = sys.argv[1:]
open(d["log"], "a").write("adb " + " ".join(a) + "\n")
if a[0] == "devices": print("List of devices attached\n" + d.get("serial", "X") + "\tdevice" if d.get("adb", True) else "List of devices attached"); sys.exit()
if a[0] == "shell": print(d.get("model", "OPD2515") + "\ncanoe"); sys.exit()
assert a[0] == "exec-out"
c = re.fullmatch(r"su -c '(.*)'", a[1]).group(1)
if c == "id": print("uid=0(root)"); sys.exit()
if c.startswith("blockdev"): print(d["size"]); sys.exit()
if c.startswith("readlink"): print("/dev/block/" + d["node"][c.rsplit("/", 1)[1]]); sys.exit()
m = re.fullmatch(r"cat /sys/class/block/(\w+)/(start|size)", c)
if m: print(d["sys"][m.group(1)][m.group(2)]); sys.exit()
m = re.fullmatch(r"dd if=(\S+) bs=(\d+)(?: skip=(\d+))? count=(\d+) 2>/dev/null( \| sha256sum)?", c)
assert m, c
base = 0 if m.group(1) == "/dev/block/sda" else d["at"][m.group(1).rsplit("/", 1)[1]]
import hashlib
with open(d["disk"], "rb") as f:
    f.seek(base + int(m.group(2)) * int(m.group(3) or 0)); b = f.read(int(m.group(2)) * int(m.group(4)))
if m.group(5): print(hashlib.sha256(b).hexdigest() + "  -")
else: sys.stdout.buffer.write(b)
'''
FASTBOOT = r'''#!/usr/bin/env python3
import json, os, sys
d = json.load(open(os.environ["FAKE"])); a = sys.argv[1:]
open(d["log"], "a").write("fastboot " + " ".join(a) + "\n")
if a == ["devices"]: print("X\tfastboot"); sys.exit()
assert a[:2] == ["-s", "X"], a
if a[2:] == ["getvar", "product"]: print("product: " + d.get("product", "canoe"), file=sys.stderr); sys.exit(d.get("getvar_rc", 0))
assert a[2] == "boot", a
'''


def table(parts, total):
    entries = bytearray(4 * S)
    for i, (name, first, last, kind) in enumerate(parts):
        entries[128 * i:128 * i + 56] = kind.bytes_le + uuid.uuid5(DATA, name).bytes_le + struct.pack("<QQQ", first, last, 0)
        raw = name.encode("utf-16-le")
        entries[128 * i + 56:128 * i + 56 + len(raw)] = raw

    def head(mine, other, at):
        h = bytearray(struct.pack("<8sIIIIQQQQ16sQIII", b"EFI PART", 0x10000, 92, 0, 0, mine, other, 6, total - 6, bytes(16), at, 128, 128,
                                  zlib.crc32(entries)))
        h[16:20] = struct.pack("<I", zlib.crc32(h))
        return bytes(h).ljust(S, b"\0")
    return bytes(S) + head(1, total - 1, 2) + bytes(entries), bytes(entries) + head(total - 1, 1, total - 5)


def image(args, path=("EFI", "UniXNU", "unixnu.toml"), before="args = \"what this file held before it was replaced\"\n", seed=2 * GIB):
    """A boot image with a FAT32 disk as mtools leaves it: the text of the replaced file is still in a free cluster, the new one is in two pieces."""
    text = f'path = "x"\nargs = "{args}"\n'.encode()
    data = struct.pack("<8sIIQQ", b"DBRDISK1", 1, 4096, seed, 0)

    def entry(name, cluster, size, attr):
        raw = (name + "\0").encode("utf-16-le").ljust(-(-(2 * len(name) + 2) // 26) * 26, b"\xff")
        rows = [raw[i:i + 26] for i in range(0, len(raw), 26)]
        long = b"".join(bytes([i + 1 | (0x40 if i + 1 == len(rows) else 0)]) + r[:10] + b"\x0f\0\0" + r[10:22] + bytes(2) + r[22:]
                        for i, r in reversed(list(enumerate(rows))))
        return long + b"SHORT~1    " + bytes([attr]) + bytes(8) + struct.pack("<HIHI", cluster >> 16, 0, cluster & 0xffff, size)

    fat = [0x0FFFFFF8, 0x0FFFFFFF] + [0x0FFFFFFF] * 3 + [7, 0, 0x0FFFFFFF, 0x0FFFFFFF, 0x0FFFFFFF]
    clusters = [entry(path[0], 3, 0, 0x10), entry(path[1], 4, 0, 0x10), b"\xe5" + bytes(31) + entry(path[2], 5, len(text), 0x20) + entry("Payloads", 8, 0, 0x10),
                text[:512], before.encode(), text[512:] or b"", entry("scratch-data.img", 9, len(data), 0x20), data]
    boot = bytearray(512)
    struct.pack_into("<HBHB", boot, 11, 512, 1, 1, 1)
    struct.pack_into("<I", boot, 36, 1)
    struct.pack_into("<I", boot, 44, 2)
    disk = bytes(boot) + struct.pack(f"<{len(fat)}I", *fat).ljust(512, b"\0") + b"".join(c.ljust(512, b"\0") for c in clusters)
    return b"ANDROID!" + struct.pack("<9I", 5000, 0, len(disk), 0, 0, 0, 0, 4096, 0) + bytes(4096 - 44) + bytes(8192) + disk


ARGS = "cpus=8 opd2515-root-part=unixnu_ipados data-persist=0 ufsprobe={}"


class Tablet(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        (self.dir / "bin").mkdir()
        for name, text in (("adb", ADB), ("fastboot", FASTBOOT)):
            p = self.dir / "bin" / name
            p.write_text(text)
            p.chmod(p.stat().st_mode | stat.S_IXUSR)
        self.log = self.dir / "log"
        self.log.touch()
        self.state = self.dir / "state"
        self.fake = {"disk": str(self.dir / "disk"), "log": str(self.log)}
        self.layout()
        old = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(old)))
        os.environ["PATH"] = f"{self.dir / 'bin'}:{os.environ['PATH']}"
        os.environ["FAKE"] = str(self.dir / "fake.json")
        images = {n: self.dir / f"opd2515-ipados27-stage{n}.img" for n in (2, 4)}
        old_images, gate.IMAGES = gate.IMAGES, images
        self.addCleanup(setattr, gate, "IMAGES", old_images)
        self.write_images()

    def layout(self, ipados_gib=41, extra=(), names=("unixnu", "unixnu_ipados"), kind=DATA):
        """A sparse 120 GiB disk: 60 GiB macOS, then the partition for iPadOS."""
        total = 120 * GIB // S
        parts, at = [], 256
        for name, gib in zip(names, (60, ipados_gib)):
            parts.append((name, at, at + gib * GIB // S - 1, kind if name == "unixnu_ipados" else DATA))
            at += gib * GIB // S
        self.parts = parts + list(extra)
        p, b = table(self.parts, total)
        with open(self.fake["disk"], "wb") as f:
            f.truncate(total * S)
            f.write(p)
            f.seek((total - 5) * S)
            f.write(b)
            f.seek(256 * S + 20 * GIB)
            f.write(b"SHNGDATA")
        self.fake.update(size=total * S, at={n: a * S for n, a, _, _ in parts}, node={n: f"sda{i + 16}" for i, (n, *_) in enumerate(parts)},
                         sys={f"sda{i + 16}": {"start": a * 8, "size": (z - a + 1) * 8} for i, (_, a, z, _) in enumerate(parts)})

    def write_images(self, two=ARGS.format(0), four=ARGS.format(1), listed=True, seed=2 * GIB):
        lines = []
        for n, args in ((2, two), (4, four)):
            gate.IMAGES[n].write_bytes(image(args, seed=seed))
            lines.append(f"{hashlib.sha256(gate.IMAGES[n].read_bytes()).hexdigest()}  {gate.IMAGES[n].name}")
        (self.dir / "opd2515-ipados27-SHA256SUMS.txt").write_text("\n".join(lines if listed else ["0" * 64 + "  x"]) + "\n")

    def poke(self, at, data=b"changed"):
        with open(self.fake["disk"], "r+b") as f:
            f.seek(at)
            f.write(data)

    def put_system(self):
        """The real first block, put together from the digests that build_shngroot.py has for 24A446. The rest of the system stays zero."""
        windows, mib = build_shngroot.OS_TARGETS["ipados-27.0.1-24A446"]["windows"], 1 << 20
        rows, at = [], mib
        for suffix, size, digest, unit, flags in (("", "image_bytes", "image_sha256", 512, 1), (".vroot", "blocks", "table_sha256", S, 3)):
            for w in windows:
                length = w[size] * (32 if suffix else 1)
                rows.append(struct.pack("<32sQQII32s40s", (w["name"] + suffix).encode(), at, length, unit, flags, bytes.fromhex(w[digest]), b""))
                at += -(-length // mib) * mib
        self.assertEqual(at, gate.ROOT_BYTES)
        block = (struct.pack("<8sIIQ", b"SHNGROOT", 2, len(rows), at) + b"".join(rows)).ljust(4064, b"\0")
        self.poke(self.fake["at"]["unixnu_ipados"], block + hashlib.sha256(block).digest())

    def go(self, *args):
        (self.dir / "fake.json").write_text(json.dumps(self.fake))
        return gate.main(["--state", str(self.state), *args])

    def refused(self, pattern, *args):
        with self.assertRaises(SystemExit) as stopped:
            self.go(*args)
        self.assertRegex(str(stopped.exception), pattern)
        self.assertNotRegex(self.log.read_text(), r"fastboot .*\bboot\b")

    def test_whole_way(self):
        self.put_system()
        self.assertEqual(self.go("check"), 0)
        self.assertEqual((self.state / "sda-gpt-primary.bin").stat().st_size, 6 * S)
        self.assertEqual((self.state / "sda-gpt-backup.bin").stat().st_size, 5 * S)
        self.refused("start stage 2 first", "boot", "4")
        self.assertEqual(self.go("boot", "2"), 0)
        self.assertEqual(self.go("boot", "4"), 0)
        self.assertEqual(self.go("after"), 0)
        calls = self.log.read_text()
        self.assertEqual(re.findall(r"fastboot (?!devices|-s X getvar)(.*)", calls), [f"-s X boot {gate.IMAGES[2]}", f"-s X boot {gate.IMAGES[4]}"])
        self.assertNotRegex(calls, r"\bof=|push|exec-in|flash|erase|format")

    def test_partition_is_missing_small_or_an_esp(self):
        self.layout(names=("unixnu",))
        self.refused("no partition unixnu_ipados", "check")
        self.layout(ipados_gib=39)
        self.state = self.dir / "b"
        self.refused("at least 40", "check")
        self.layout(kind=gate.EFI_SYSTEM)
        self.state = self.dir / "c"
        self.refused("EF00", "check")

    def test_table_is_damaged_overlaps_or_not_loaded_yet(self):
        self.poke(2 * S + 40, b"\x01")
        self.refused("differ or are damaged", "check")
        first, last = self.parts[0][1], self.parts[0][2]
        self.layout(extra=[("x", last, last + 10, DATA)])
        self.refused("overlap", "check")
        self.layout(extra=[("unixnu", last + 41 * GIB // S + 1, last + 41 * GIB // S + 2, DATA)])
        self.refused("two partitions are called unixnu", "check")
        self.layout()
        self.fake["sys"]["sda17"]["start"] = first * 8
        self.refused("not where the partition table has unixnu_ipados", "check")

    def test_any_change_to_macos_or_the_table_is_found(self):
        self.go("check")
        start, end = self.fake["at"]["unixnu"], self.fake["at"]["unixnu_ipados"]
        for at in (start, start + 20 * GIB + 12345, end - 7):
            with open(self.fake["disk"], "rb") as f:
                f.seek(at)
                before = f.read(7)
            self.poke(at)
            self.refused("CHANGED: unixnu at byte", "after")
            self.refused("different from the first check", "check")
            self.poke(at, before)
            self.assertEqual(self.go("after"), 0)
        self.layout(ipados_gib=42)
        self.refused("CHANGED: the partition table; the backup", "after")
        # A write in the partition of iPadOS is not a change of macOS.
        self.layout()
        self.poke(end)
        self.assertEqual(self.go("after"), 0)

    def test_nothing_starts_without_the_check_or_the_right_fastboot(self):
        self.refused("run the check in Android first", "boot", "2")
        self.go("check")
        self.refused("did not find the system", "boot", "4")
        self.fake["product"] = "sun"
        self.refused("not canoe", "boot", "2")

    def test_images_that_could_reach_macos_are_refused(self):
        self.go("check")
        for two, why in ((ARGS.format(1), "ufsprobe is 1"), (ARGS.format(0).replace("_ipados", ""), "root-part is unixnu,"),
                         ("ufsprobe=0 data-persist=0", "root-part is None"), (ARGS.format(0).replace("persist=0", "persist=2"), "data-persist is 2"),
                         (ARGS.format(0) + " data-reset=1", "data-reset"), (ARGS.format(0) + " data-persist=2", "given twice")):
            self.write_images(two=two)
            self.refused(why, "boot", "2")
        self.write_images(listed=False)
        self.refused("does not match", "boot", "2")

    def test_only_the_file_that_the_loader_reads_counts(self):
        good = ARGS.format(1)
        self.assertEqual(gate.boot_arguments(image(good, before=f'args = "{ARGS.format(0)}"\n')), good.split())
        for bad in (image(good, path=("EFI", "UniXNU", "other.toml")), image(good)[:12000], b"ANDROID!" + bytes(100), image(good + '"\nargs = "x')):
            with self.assertRaises(SystemExit):
                gate.boot_arguments(bad)

    def test_data_disk_that_memory_cannot_hold_is_refused(self):
        # QEMU showed it: with 18 GiB every write to Data failed and the Home Screen never came.
        self.go("check")
        for seed in (18 * GIB, 2 * GIB + 4096, 0):
            self.write_images(seed=seed)
            self.refused("Data disk is missing or larger than 2 GiB", "boot", "2")

    def test_a_failed_check_takes_the_permission_back(self):
        self.put_system()
        self.go("check")
        self.refused("is not the image that was built", "check", "--system")      # the first block is right, the rest is not
        self.refused("found something wrong", "boot", "2")
        self.go("check")                                                           # looks at the first block only
        self.assertEqual(self.go("boot", "2"), 0)
        with self.assertRaisesRegex(SystemExit, "did not find the system"):
            self.go("boot", "4")
        self.log.write_text("")
        self.poke(self.fake["at"]["unixnu"])
        self.refused("different from the first check", "check")
        self.refused("found something wrong", "boot", "2")

    def test_a_change_found_afterwards_stops_the_next_start(self):
        self.go("check")
        self.poke(self.fake["at"]["unixnu"])
        self.refused("CHANGED", "after")
        self.refused("found something wrong", "boot", "2")

    def test_fastboot_that_fails_or_has_another_name(self):
        self.go("check")
        self.fake["getvar_rc"] = 1
        self.refused("not canoe", "boot", "2")
        self.fake.update(getvar_rc=0, serial="Y")
        self.go("check")
        with contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(self.go("boot", "2", "--dry-run"), 0)
        self.assertIn("[WARN] this fastboot calls itself X", said.getvalue())

    def test_other_tablet(self):
        self.fake["model"] = "OPD2405"
        self.refused("not an OPPO Pad Mini", "check")
        self.fake.pop("model")
        self.fake["adb"] = False
        self.refused("exactly one tablet", "check")

    def test_shell_refuses_writes(self):
        for script in ("dd if=/dev/zero of=/dev/block/sda", "echo x > /dev/block/sda", "sgdisk -d 1 /dev/block/sda"):
            with self.assertRaises(SystemExit):
                gate.shell(script)
        self.assertEqual(self.log.read_text(), "")

    def test_wrapper(self):
        out = subprocess.run(["bash", str(ROOT / "scripts/verify_and_boot_ipados_mvp.sh"), "--help"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("{check,boot,after,images}", out.stdout)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Checks and start commands behind verify_and_boot_ipados_mvp.sh. Reads from the tablet, never writes to it."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import subprocess
import sys
import time
import uuid
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECTOR = 4096
GIB = 1 << 30
MACOS, IPADOS = "unixnu", "unixnu_ipados"
MIN_IPADOS = 40 * GIB
DISK = "/dev/block/sda"
EFI_SYSTEM = uuid.UUID("c12a7328-f81f-11d2-ba4b-00a0c93ec93b")
# The system image of 24A446: board/opd2515/configs/opd2515_ipados27_defconfig belongs to it.
ROOT_BYTES = 15753805824
ROOT_SHA256 = "981110dacccc9ee7fc6778b2b13a83473856665770aea929edf933b499677694"
# SHA-256 of its first 4096 bytes ("manifest_sha256" of build_shngroot.py). The block ends with a digest of its own first 4064 bytes, another number.
ROOT_MANIFEST = "ebf57107c50274b8e05ce0c39a15901329e54e76d9ea351a4d637c3bd1639b07"
# Parts of the macOS partition that change with nearly any write: the head of the system, the head and page map of its Data at 20 GiB, the end.
MARK = 16 << 20
DATA_AT = 20 * GIB
CONFIG = "EFI/UniXNU/unixnu.toml"          # in the FAT32 disk inside the image
SEED = "EFI/UniXNU/Payloads/scratch-data.img"
MEMORY_DATA = 2 * GIB                     # RamBlock does not write to a larger Data disk without the UFS store (data-persist=2)
IMAGES = {2: ROOT / "out/opd2515-ipados27-stage2.img", 4: ROOT / "out/opd2515-ipados27-stage4.img"}


def stop(text: str):
    raise SystemExit(f"[STOP] {text}")


def ok(text: str) -> None:
    print(f"[ OK ] {text}")


# --- GPT -------------------------------------------------------------------------------------------------------------------------------

def gpt_header(block: bytes, lba: int, what: str) -> dict:
    if block[:8] != b"EFI PART":
        stop(f"{what}: no GPT header")
    size, crc = struct.unpack_from("<II", block, 12)
    if not 92 <= size <= SECTOR or zlib.crc32(block[:16] + bytes(4) + block[20:size]) != crc:
        stop(f"{what}: the header's checksum is wrong")
    mine, other, first, last = struct.unpack_from("<QQQQ", block, 24)
    table, count, each, table_crc = struct.unpack_from("<QIII", block, 72)
    if mine != lba:
        stop(f"{what}: the header is for sector {mine}, not {lba}")
    return dict(other=other, first=first, last=last, table=table, count=count, each=each, table_crc=table_crc)


def parse_gpt(primary: bytes, backup: bytes, disk_bytes: int) -> dict[str, tuple[int, int, uuid.UUID]]:
    """Name -> (first byte, length, type) from the first 6 and the last 5 sectors of the disk. Both copies have to be whole and equal."""
    total = disk_bytes // SECTOR
    if len(primary) != 6 * SECTOR or len(backup) != 5 * SECTOR or disk_bytes % SECTOR:
        stop("the GPT could not be read completely")
    head = gpt_header(primary[SECTOR:2 * SECTOR], 1, "GPT")
    tail = gpt_header(backup[4 * SECTOR:], total - 1, "backup GPT")
    length = head["count"] * head["each"]
    if head["each"] != 128 or length > 4 * SECTOR or head["table"] != 2 or tail["table"] != total - 5 or head["other"] != total - 1:
        stop("the GPT is laid out differently from this tablet's")
    table = primary[2 * SECTOR:2 * SECTOR + length]
    if table != backup[:length] or zlib.crc32(table) != head["table_crc"] or tail["table_crc"] != head["table_crc"]:
        stop("the partition table and its backup differ or are damaged")
    parts, spans = {}, []
    for at in range(0, length, 128):
        kind = uuid.UUID(bytes_le=table[at:at + 16])
        if kind.int == 0:
            continue
        first, last = struct.unpack_from("<QQ", table, at + 32)
        name = table[at + 56:at + 128].decode("utf-16-le").rstrip("\0")
        if name in parts:
            stop(f"two partitions are called {name}")
        if not head["first"] <= first <= last <= head["last"]:
            stop(f"{name} lies outside the usable disk")
        parts[name] = (first * SECTOR, (last - first + 1) * SECTOR, kind)
        spans.append((first, last, name))
    spans.sort()
    for a, b in zip(spans, spans[1:]):
        if a[1] >= b[0]:
            stop(f"{a[2]} and {b[2]} overlap")
    return parts


def check_layout(parts: dict) -> None:
    if IPADOS not in parts:
        stop(f"there is no partition {IPADOS}. iPadOS needs its own, at least {MIN_IPADOS // GIB} GiB; it must never use {MACOS}, that is macOS")
    start, size, kind = parts[IPADOS]
    if size < MIN_IPADOS:
        stop(f"{IPADOS} has {size / GIB:.2f} GiB, at least {MIN_IPADOS // GIB} are needed")
    if kind == EFI_SYSTEM:
        stop(f"{IPADOS} has the type EF00; it has to be 0700")
    ok(f"{IPADOS}: {size / GIB:.2f} GiB at {start}")


def marks(size: int) -> list[tuple[int, int]]:
    found = [(0, min(MARK, size))]
    if size >= DATA_AT + MARK:
        found.append((DATA_AT, MARK))
    if size > MARK:
        found.append((size - MARK, MARK))
    return found


# --- boot images ----------------------------------------------------------------------------------------------------------------------

def fat32_file(disk: bytes, path: str) -> bytes | None:
    """A file of a FAT32 disk. Looking for its text in the whole disk is not enough: what a file held before it was replaced is still there."""
    sector, per_cluster, reserved, fats = struct.unpack_from("<HBHB", disk, 11)
    fat_sectors, root = struct.unpack_from("<I", disk, 36)[0], struct.unpack_from("<I", disk, 44)[0]
    fat, data, size = reserved * sector, (reserved + fats * fat_sectors) * sector, per_cluster * sector
    if not size or not fat_sectors:
        return None

    def content(cluster: int) -> bytes:
        out, seen = bytearray(), set()
        while 2 <= cluster < 0x0FFFFFF8 and cluster not in seen:
            seen.add(cluster)
            out += disk[data + (cluster - 2) * size:data + (cluster - 1) * size]
            cluster = struct.unpack_from("<I", disk, fat + 4 * cluster)[0] & 0x0FFFFFFF
        return bytes(out)

    found, length = root, None
    for wanted in path.split("/"):
        folder, long_name = content(found), ""
        for at in range(0, len(folder), 32):
            e = folder[at:at + 32]
            if e[0] == 0:
                return None
            if e[0] == 0xE5:
                long_name = ""
            elif e[11] == 0x0F:
                long_name = (e[1:11] + e[14:26] + e[28:32]).decode("utf-16-le", "replace").split("\0")[0] + long_name
            else:
                short = e[:8].decode("latin-1").rstrip() + ("." + e[8:11].decode("latin-1").rstrip()).rstrip(".")
                if wanted.lower() in (long_name.lower(), short.lower()):
                    found = struct.unpack_from("<H", e, 20)[0] << 16 | struct.unpack_from("<H", e, 26)[0]
                    length = struct.unpack_from("<I", e, 28)[0]
                    break
                long_name = ""
        else:
            return None
    return content(found)[:length]


def payload_file(image: bytes, path: str) -> bytes | None:
    if image[:8] != b"ANDROID!":
        stop("not a boot image")
    kernel, _, ramdisk, _, _, _, _, page = struct.unpack_from("<8I", image, 8)
    at = page + (kernel + page - 1) // page * page if page else 0
    try:
        return fat32_file(image[at:at + ramdisk], path)
    except struct.error:
        return None


def boot_arguments(image: bytes) -> list[str]:
    config = payload_file(image, CONFIG)
    lines = re.findall(rb'^args = "([ -!#-~]*)"$', config or b"", re.M)
    if len(lines) != 1:
        stop(f"not one of our boot images ({len(lines)} kernel command lines in {CONFIG})")
    return lines[0].decode().split()


def check_image(stage: int, path: Path) -> str:
    if not path.is_file():
        stop(f"{path} is missing: bash scripts/build_ipados.sh")
    data = path.read_bytes()
    arguments = boot_arguments(data)
    values: dict[str, str] = {}
    for item in arguments:
        key, _, value = item.partition("=")
        if key in values:
            stop(f"{path.name}: {key} is given twice")
        values[key] = value
    wanted = {"opd2515-root-part": IPADOS, "data-persist": "0", "ufsprobe": "1" if stage == 4 else "0"}
    for key, value in wanted.items():
        if values.get(key) != value:
            stop(f"{path.name}: {key} is {values.get(key)}, expected {value}")
    if "data-reset" in values:
        stop(f"{path.name}: contains data-reset")
    seed = payload_file(data, SEED) or b""
    if seed[:8] != b"DBRDISK1" or not 0 < (size := struct.unpack_from("<Q", seed, 16)[0]) <= MEMORY_DATA:
        stop(f"{path.name}: the Data disk is missing or larger than {MEMORY_DATA // GIB} GiB; in memory it could not be written")
    digest = hashlib.sha256(data).hexdigest()
    listed = path.with_name("opd2515-ipados27-SHA256SUMS.txt")
    sums = dict(reversed(line.split(None, 1)) for line in listed.read_text().splitlines() if line.strip()) if listed.is_file() else {}
    if sums.get(path.name) != digest:
        stop(f"{path.name} does not match {listed.name}: build it again")
    ok(f"{path.name}: {len(data) >> 20} MiB, {digest[:16]}…, {len(' '.join(arguments))} bytes of arguments")
    return digest


# --- tablet ---------------------------------------------------------------------------------------------------------------------------

def run(command: list[str], seconds: int) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=seconds)
    except FileNotFoundError:
        stop(f"{command[0]} is not installed (Android platform-tools)")
    except subprocess.TimeoutExpired:
        stop(f"no answer in {seconds} s: {' '.join(command)[:80]}")


def shell(script: str, seconds: int = 20) -> bytes:
    """Run a read-only command as root. exec-out keeps binary data as it is."""
    if "'" in script or re.search(r"\bof=|>\s*/dev/block|\b(mkfs|sgdisk|blkdiscard|tee)\b", script):
        stop(f"internal error: refused {script}")
    done = run(["adb", "exec-out", f"su -c '{script}'"], seconds)
    if done.returncode:
        stop(f"adb: {done.stderr.decode(errors='replace').strip() or done.returncode}")
    return done.stdout


def number(script: str) -> int:
    text = shell(script).decode(errors="replace").strip()
    if not text.isdigit():
        stop(f"unexpected answer to {script}: {text[:80] or 'nothing (root allowed?)'}")
    return int(text)


def read_tablet() -> dict:
    devices = [l.split() for l in run(["adb", "devices"], 10).stdout.decode().splitlines()[1:] if l.strip()]
    if len(devices) != 1 or devices[0][1] != "device":
        stop(f"exactly one tablet with USB debugging is needed, adb lists {len(devices)}: {' '.join(' '.join(d[1:]) for d in devices)}")
    model = run(["adb", "shell", "getprop ro.product.model; getprop ro.board.platform"], 10).stdout.decode().split()
    if model != ["OPD2515", "canoe"]:
        stop(f"this is not an OPPO Pad Mini OPD2515: {model}")
    if not shell("id").startswith(b"uid=0"):
        stop("root is needed (su)")
    total = number(f"blockdev --getsize64 {DISK}")
    primary = shell(f"dd if={DISK} bs={SECTOR} count=6 2>/dev/null")
    backup = shell(f"dd if={DISK} bs={SECTOR} skip={total // SECTOR - 5} count=5 2>/dev/null")
    parts = parse_gpt(primary, backup, total)
    # The names Android made out of the table have to lead to the same place.
    for name in (MACOS, IPADOS):
        if name in parts:
            node = shell(f"readlink -f /dev/block/by-name/{name}").decode().strip()
            if not re.fullmatch(r"/dev/block/sda\d+", node):
                stop(f"by-name/{name} leads to {node or 'nothing'}; restart the tablet after changing the table")
            sysfs = f"/sys/class/block/{node.rsplit('/', 1)[1]}"
            if (number(f"cat {sysfs}/start") * 512, number(f"cat {sysfs}/size") * 512) != parts[name][:2]:
                stop(f"{node} is not where the partition table has {name}; restart the tablet after changing the table")
    macos = None
    if MACOS in parts:
        macos = {}
        for at, length in marks(parts[MACOS][1]):
            text = shell(f"dd if=/dev/block/by-name/{MACOS} bs={MARK} skip={at // MARK} count=1 2>/dev/null | sha256sum" if at % MARK == 0 else
                         f"dd if=/dev/block/by-name/{MACOS} bs={SECTOR} skip={at // SECTOR} count={length // SECTOR} 2>/dev/null | sha256sum", 60).decode()
            if not re.match(r"[0-9a-f]{64}\b", text) or text.startswith(hashlib.sha256(b"").hexdigest()):
                stop(f"{MACOS} could not be read at {at}")
            macos[str(at)] = text[:64]
    return dict(disk_bytes=total, primary=primary, backup=backup, parts=parts, macos=macos, serial=devices[0][0])


def record(tablet: dict) -> dict:
    return dict(disk_bytes=tablet["disk_bytes"], gpt_primary=hashlib.sha256(tablet["primary"]).hexdigest(),
                gpt_backup=hashlib.sha256(tablet["backup"]).hexdigest(), macos=tablet["macos"])


def compare(before: dict, now: dict) -> list[str]:
    changed = [text for key, text in (("disk_bytes", "the disk's size"), ("gpt_primary", "the partition table"), ("gpt_backup", "the backup partition table"))
               if before[key] != now[key]]
    old, new = before["macos"] or {}, now["macos"] or {}
    return changed + [f"{MACOS} at byte {at}" for at in sorted(old.keys() | new.keys(), key=int) if old.get(at) != new.get(at)]


def allow(state: Path, **values) -> dict:
    """Change the record. What a failed check leaves behind has to stop the next start, so permissions are taken away before a check and given after it."""
    seen = json.loads(state.read_text())
    seen.update(values)
    fresh = state.with_suffix(".new")
    fresh.write_text(json.dumps(seen, indent=2) + "\n")
    fresh.replace(state)
    return seen


def check(folder: Path, system: bool) -> int:
    if (folder / "before.json").is_file():
        allow(folder / "before.json", passed=False, system=False)
    tablet = read_tablet()
    ok(f"OPD2515, disk of {tablet['disk_bytes'] / GIB:.1f} GiB, partition table and its backup are whole")
    state = folder / "before.json"
    now = record(tablet)
    if state.is_file():
        changed = compare(json.loads(state.read_text())["tablet"], now)
        if changed:
            stop("different from the first check: " + "; ".join(changed) + f". If you did that (new partition, macOS used), move {folder} away and check again")
        ok("nothing changed since the first check")
    else:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "sda-gpt-primary.bin").write_bytes(tablet["primary"])
        (folder / "sda-gpt-backup.bin").write_bytes(tablet["backup"])
        ok(f"partition table saved to {folder}")
    check_layout(tablet["parts"])
    if tablet["macos"] is None:
        print(f"[INFO] no partition {MACOS}: macOS is not installed, nothing to compare later")
    else:
        ok(f"{MACOS} (macOS): {len(tablet['macos'])} areas recorded")
    block = shell(f"dd if=/dev/block/by-name/{IPADOS} bs={SECTOR} count=1 2>/dev/null")
    whole = hashlib.sha256(block).hexdigest() == ROOT_MANIFEST
    if not state.is_file():
        state.write_text("{}\n")
    # Once the whole system was read and found damaged, a look at its first block is not enough any more.
    damaged = system or json.loads(state.read_text()).get("damaged", False)
    allow(state, tablet=now, serial=tablet["serial"], passed=not system, system=whole and not damaged, damaged=damaged, booted=[])
    if system:
        check_system()
        allow(state, passed=True, system=True, damaged=False)
    elif whole and damaged:
        print(f"[INFO] the last check of the whole system in {IPADOS} failed. Stage 2 runs without it. For stage 4 write it again, then\n"
              "  bash scripts/verify_and_boot_ipados_mvp.sh check --system")
        return 0
    if whole:
        ok(f"{IPADOS} starts with the system of 24A446")
        print("Next: GBL fastboot (switch off, hold volume up, press power; Enter Fastboot), then\n"
              "  bash scripts/verify_and_boot_ipados_mvp.sh boot 2")
    else:
        print(f"[INFO] the system of 24A446 is not in {IPADOS} yet. Stage 2 runs without it. For stage 4, on the machine that has the image\n"
              "       (this WRITES to the tablet, run it yourself after reading it):\n"
              "  sha256sum -c SHA256SUMS.txt\n"
              f"  adb exec-in \"su -c 'dd of=/dev/block/by-name/{IPADOS} bs=4194304 conv=fsync'\" < shngroot-opd2515-24A446.img\n"
              "       then: bash scripts/verify_and_boot_ipados_mvp.sh check --system")
    return 0


def check_system() -> None:
    """All 14.7 GiB, hashed on the tablet."""
    mib, rest = divmod(ROOT_BYTES, 1 << 20)
    if rest:
        stop("internal error: image size")
    print("reading 14.7 GiB on the tablet, one or two minutes")
    text = shell(f"dd if=/dev/block/by-name/{IPADOS} bs=1048576 count={mib} 2>/dev/null | sha256sum", 900).decode()
    if text[:64] != ROOT_SHA256:
        stop(f"the system in {IPADOS} is not the image that was built: {text[:64]}")
    ok("the whole system is as it was built")


def after(folder: Path) -> int:
    state = folder / "before.json"
    if not state.is_file():
        stop(f"{state} is missing: there was no check before the start")
    changed = compare(json.loads(state.read_text())["tablet"], record(read_tablet()))
    if changed:
        allow(state, passed=False)
        stop("CHANGED: " + "; ".join(changed) + f". Do not start iPadOS again. The saved partition table is in {folder}. "
             "(If macOS ran in between, a change at its Data or end is macOS itself.)")
    ok(f"partition table and {MACOS} are the same as before")
    return 0


def boot(folder: Path, stage: int, dry: bool) -> int:
    image = IMAGES[stage]
    digest = check_image(stage, image)
    state = folder / "before.json"
    if not state.is_file():
        stop("run the check in Android first: bash scripts/verify_and_boot_ipados_mvp.sh check")
    seen = json.loads(state.read_text())
    if not seen["passed"]:
        stop("the last check found something wrong: bash scripts/verify_and_boot_ipados_mvp.sh check")
    if stage == 4 and not seen["system"]:
        stop(f"the last check did not find the system in {IPADOS}: write it, then check again")
    if stage == 4 and 2 not in seen["booted"]:
        stop("start stage 2 first: bash scripts/verify_and_boot_ipados_mvp.sh boot 2")
    devices = [l for l in run(["fastboot", "devices"], 5).stdout.decode().splitlines() if len(l.split()) >= 2]
    if len(devices) != 1:
        stop(f"exactly one tablet in GBL fastboot is needed, found {len(devices)}")
    serial = devices[0].split()[0]
    if serial != seen["serial"]:
        print(f"[WARN] this fastboot calls itself {serial}, the tablet that was checked {seen['serial']}. The same tablet can have two names; "
              "make sure it is the one you checked")
    answer = run(["fastboot", "-s", serial, "getvar", "product"], 5)
    product = re.findall(r"^(?:\(bootloader\)\s*)?product:\s*(\S+)\s*$", (answer.stdout + answer.stderr).decode(errors="replace"), re.M)
    if answer.returncode or product != ["canoe"]:
        stop(f"product is {product or 'unknown'}, not canoe. The factory fastboot, where a restart from adb leads, is the wrong one: "
             "switch off, hold volume up, press power, Enter Fastboot")
    ok("GBL fastboot, product canoe")
    command = ["fastboot", "-s", serial, "boot", str(image)]
    print("  " + " ".join(command))
    if dry:
        return 0
    if subprocess.run(command, stdin=subprocess.DEVNULL).returncode:
        stop("fastboot boot failed")
    allow(state, booted=sorted({*seen["booted"], stage}), log=[*seen.get("log", []), [time.strftime("%Y-%m-%d %H:%M:%S"), stage, digest]])
    print("Serial console: python3 scripts/usb_console.py    Way back: \"reboot gbl\" there, or hold power for 10 s")
    print("Once back in Android: bash scripts/verify_and_boot_ipados_mvp.sh after")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="verify_and_boot_ipados_mvp.sh", description=__doc__)
    ap.add_argument("--state", type=Path, default=ROOT / "work/ipados-device", help="where the GPT and the record are kept (default: %(default)s)")
    sub = ap.add_subparsers(dest="step", required=True)
    c = sub.add_parser("check", help="Android: save the GPT, check the partitions, record macOS")
    c.add_argument("--system", action="store_true", help="also read the whole system in unixnu_ipados and compare it")
    b = sub.add_parser("boot", help="GBL fastboot: start an image from memory")
    b.add_argument("stage", type=int, choices=sorted(IMAGES))
    b.add_argument("--dry-run", action="store_true", help="check everything, print the command, do not start")
    sub.add_parser("after", help="Android: compare with the record")
    sub.add_parser("images", help="check only the two images")
    args = ap.parse_args(argv)
    if args.step == "check":
        return check(args.state, args.system)
    if args.step == "boot":
        return boot(args.state, args.stage, args.dry_run)
    if args.step == "images":
        for stage, path in IMAGES.items():
            check_image(stage, path)
        return 0
    return after(args.state)


if __name__ == "__main__":
    sys.exit(main())

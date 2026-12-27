#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Make the Data volume that iPadOS 27.0.1 (24A446) starts with on OPD2515. It opens the Home Screen, not the setup assistant.

Two steps, because the 9 GB image of the system is on the machine that built the root disk and APFS can only be written on a Mac:

  build_ipados_data_seed.py extract OS.dmg var.tgz      any machine, reads only; needs the Python module pyfsapfs (libfsapfs)
  build_ipados_data_seed.py build var.tgz data.dbr      a Mac; needs work/UniXNU

"extract" takes /private/var of the decrypted system image (a few hundred files, about 1 MB) with its permissions. "build" makes the volume
with UniXNU's scripts/make-data-seed.py, sets the preferences that skip setup, automatic lock and data migration for exactly this build, and
gives the volume the UUID that configs/opd2515_ipados27_defconfig is compiled with. The result is a DBRDISK1 file: a disk of --gib GiB of which
only the used pages are stored. The boot image carries it and the kernel keeps the disk in memory (data-persist=0).
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import plistlib
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UNIXNU = ROOT / "work/UniXNU"
DEFCONFIG = ROOT / "board/opd2515/configs/opd2515_ipados27_defconfig"
BUILD = "24A446"
# The largest disk that RamBlock keeps in memory on its own. A larger one can only be written once it is joined to the UFS store (data-persist=2);
# with data-persist=0 every write fails with "device is not ready" and the programs that need Data stop one after the other.
MEMORY_GIB = 2
SKIP = {"staged_system_apps"}       # apps that wait to be installed: large, and not needed for a start


def compiled_volume_uuid(defconfig: Path = DEFCONFIG) -> str:
    found = re.findall(r'^CONFIG_XNU_OWNER_DATA_VOLUME_UUID="([0-9A-F-]{36})"$', defconfig.read_text(encoding="utf-8"), re.M)
    if len(found) != 1:
        raise SystemExit(f"ERROR: {defconfig} needs exactly one CONFIG_XNU_OWNER_DATA_VOLUME_UUID")
    return str(uuid.UUID(found[0])).upper()


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))        # it imports its neighbours
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(path.parent))
    return module


def extract(image: Path, out: Path) -> int:
    try:
        import pyfsapfs
    except ImportError:
        raise SystemExit("ERROR: needs pyfsapfs: python3 -m pip install libfsapfs-python") from None
    container = pyfsapfs.container()
    container.open(str(image))
    if container.number_of_volumes != 1:
        raise SystemExit(f"ERROR: {image} has {container.number_of_volumes} volumes; expected the decrypted OS image")
    volume = container.get_volume(0)
    top = volume.get_file_entry_by_path("/private/var")
    if top is None or volume.get_file_entry_by_path("/sbin/launchd") is None:
        raise SystemExit(f"ERROR: {image} is not a system volume")
    entries = 0
    with tarfile.open(out, "w:gz") as tar:
        def walk(entry, prefix: str) -> None:
            nonlocal entries
            for i in range(entry.number_of_sub_file_entries):
                sub = entry.get_sub_file_entry(i)
                if sub.name in SKIP:
                    continue
                info = tarfile.TarInfo(prefix + sub.name)
                info.mode, info.uid, info.gid, info.mtime = stat.S_IMODE(sub.file_mode), sub.owner_identifier, sub.group_identifier, 1
                data = b""
                if stat.S_ISDIR(sub.file_mode):
                    info.type = tarfile.DIRTYPE
                elif stat.S_ISLNK(sub.file_mode):
                    info.type, info.linkname = tarfile.SYMTYPE, sub.symbolic_link_target
                elif stat.S_ISREG(sub.file_mode):
                    data = (sub.read(sub.size) or b"") if sub.size else b""
                    if len(data) != sub.size:
                        raise SystemExit(f"ERROR: {info.name}: read {len(data)} of {sub.size} bytes")
                    info.size = sub.size
                else:
                    continue
                tar.addfile(info, io.BytesIO(data))
                entries += 1
                if info.type == tarfile.DIRTYPE:
                    walk(sub, info.name + "/")
        walk(top, "")
    print(f"OK: {out}: {entries} entries of /private/var")
    return 0


def unpack(archive: Path, mount: Path) -> int:
    """Lay the archive out as the mounted system volume that make-data-seed.py expects."""
    var = mount / "private/var"
    var.mkdir(parents=True)
    (mount / "sbin").mkdir()
    (mount / "sbin/launchd").touch()        # only asked for to see that this is a system volume
    folders = []
    with tarfile.open(archive) as tar:
        members = tar.getmembers()
        for m in members:
            target = var / m.name
            if m.name.startswith("/") or ".." in Path(m.name).parts or not (m.isdir() or m.issym() or m.isfile()):
                raise SystemExit(f"ERROR: unexpected entry in {archive}: {m.name}")
            if any(p.is_symlink() for p in target.parents if p != var and var in p.parents):
                raise SystemExit(f"ERROR: {m.name} lies behind a link")
            target.parent.mkdir(parents=True, exist_ok=True)
            if m.isdir():
                target.mkdir(exist_ok=True)
                folders.append((target, m.mode))
            elif m.issym():
                target.symlink_to(m.linkname)
            else:
                target.write_bytes(tar.extractfile(m).read())
                target.chmod(m.mode)
    for target, mode in reversed(folders):
        target.chmod(mode | 0o700)          # make-data-seed.py copies as this user and has to get in
    return len(members)


def preferences(raw: Path, work: Path) -> dict[str, dict]:
    """Read back what was set, from the finished volume."""
    mount = work / "check"
    mount.mkdir()
    attached = plistlib.loads(subprocess.check_output(["hdiutil", "attach", "-readonly", "-imagekey", "diskimage-class=CRawDiskImage", "-nobrowse",
                                                       "-owners", "off", "-mountpoint", str(mount), "-plist", str(raw)]))
    try:
        folder = mount / "mobile/Library/Preferences"
        return {n: plistlib.loads((folder / f"{n}.plist").read_bytes()) for n in ("com.apple.purplebuddy", "com.apple.migration", "com.apple.springboard")}
    finally:
        subprocess.run(["hdiutil", "detach", attached["system-entities"][0]["dev-entry"]], check=True, stdout=subprocess.DEVNULL)


def check_preferences(p: dict[str, dict]) -> None:
    buddy, migration, board = p["com.apple.purplebuddy"], p["com.apple.migration"], p["com.apple.springboard"]
    if not (buddy.get("SetupDone") is True and buddy.get("SetupFinishedAllSteps") is True):
        raise SystemExit("ERROR: the seed would open the setup assistant")
    if migration.get("LastSystemVersion") != BUILD or migration.get("DMUserDataDisposition", {}).get("buildVersion") != BUILD:
        raise SystemExit(f"ERROR: the seed is for {migration.get('LastSystemVersion')}, not {BUILD}: it would migrate its data at every start")
    if not (board.get("SBDisableAutoDim") is True and board.get("SBDisableIdleSleep") is True):
        raise SystemExit("ERROR: the seed would switch the screen off by itself")


def expand(packed, blob: bytes, raw: Path) -> int:
    logical, extents = packed.regions(blob)
    with raw.open("wb") as f:
        f.truncate(logical)
        for offset, data in extents:
            f.seek(offset)
            f.write(data)
    return logical


SMALLER = """
import subprocess, sys
from pathlib import Path
def start(path, arguments, run):
    text = Path(path).read_text()
    if text.count("if not 3 <= ") != 1: raise SystemExit(f"{path}: another version, look at its smallest size")
    sys.argv = [str(path), *arguments]
    sys.path.insert(0, str(Path(path).parent))
    subprocess.run = run
    exec(compile(text.replace("if not 3 <= ", "if not 1 <= "), str(path), "exec"), {"__name__": "__main__", "__file__": str(path)})
original = subprocess.run
def nested(command, *a, **k):
    command = [str(c) for c in command]
    if len(command) > 1 and command[1].endswith("seed-data-grow.py"):
        command = [command[0], "-c", program, *command[1:]]
    return original(command, *a, **k)
program = sys.orig_argv[sys.orig_argv.index("-c") + 1]
start(sys.argv[1], sys.argv[2:], nested)
"""


def make_seed(scripts: Path, arguments: list[str]) -> None:
    """UniXNU's make-data-seed.py and the seed-data-grow.py it starts. Both want at least 3 GiB, for a volume on the storage of the device."""
    subprocess.run([sys.executable, "-c", SMALLER, str(scripts / "make-data-seed.py"), *arguments], check=True)


def build(archive: Path, output: Path, gib: int, unixnu: Path, volume: str) -> int:
    if sys.platform != "darwin":
        raise SystemExit("ERROR: APFS can only be written on a Mac")
    if output.exists():
        raise SystemExit(f"ERROR: {output} exists; a new seed is a new installation. Move it away first")
    packed = load(unixnu / "drivers/DarwinBoot/Test/packed_ramdisk.py", "packed_ramdisk")
    macos = load(unixnu / "scripts/make-macos-data-seed.py", "make_macos_data_seed")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ipados-seed-", dir=output.parent) as td:
        work = Path(td)
        entries = unpack(archive, work / "os")
        first, second = work / "first.dbr", work / "second.dbr"
        make_seed(unixnu / "scripts", [str(work / "os"), str(first), "--gib", str(gib), f"--build={BUILD}", "--skip-setup"])
        # Its default build is an iPadOS 17 one, so the number is always given.
        subprocess.run([sys.executable, str(unixnu / "scripts/seed-data-skip-setup.py"), str(first), str(second),
                        "--no-auto-dim", f"--build={BUILD}"], check=True)
        raw = work / "seed.raw"
        logical = expand(packed, second.read_bytes(), raw)
        macos.set_volume_uuid(raw, uuid.UUID(volume))
        check_preferences(preferences(raw, work))
        final = work / "final.dbr"
        packed.pack(raw, final)
        # The kernel compares this UUID before it mounts Data.
        found = {str(uuid.UUID(bytes=bytes(b[at + 240:at + 256]))).upper() for _, b in packed.regions(final.read_bytes())[1]
                 for at in range(0, len(b), 4096) if b[at + 32:at + 36] == b"APSB"}
        if found != {volume}:
            raise SystemExit(f"ERROR: volume UUID {found}, expected {volume}")
        final.replace(output)
    info = packed.inspect(output)[0]
    report = {"build": BUILD, "volume_uuid": volume, "logical_bytes": logical, "bytes": output.stat().st_size, "sha256": info["sha256"], "entries": entries}
    output.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="step", required=True)
    e = sub.add_parser("extract", help="copy /private/var out of the decrypted system image")
    e.add_argument("image", type=Path)
    e.add_argument("archive", type=Path)
    b = sub.add_parser("build", help="make the packed Data volume")
    b.add_argument("archive", type=Path)
    b.add_argument("output", type=Path)
    b.add_argument("--gib", type=int, default=MEMORY_GIB)
    b.add_argument("--persistent", action="store_true", help="for data-persist=2: may be larger than %d GiB" % MEMORY_GIB)
    b.add_argument("--unixnu", type=Path, default=UNIXNU)
    args = ap.parse_args()
    if args.step == "extract":
        return extract(args.image, args.archive)
    if not 1 <= args.gib or (args.gib > MEMORY_GIB and not args.persistent):
        raise SystemExit(f"ERROR: a Data disk in memory (data-persist=0) has at most {MEMORY_GIB} GiB, RamBlock refuses to write to a larger one")
    return build(args.archive.resolve(), args.output.resolve(), args.gib, args.unixnu.resolve(), compiled_volume_uuid())


if __name__ == "__main__":
    raise SystemExit(main())

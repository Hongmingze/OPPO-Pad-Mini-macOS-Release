#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The iPadOS image of the tablet in QEMU's virt machine. scripts/build_ipados_qemu.sh uses "device" and "esp" on the Mac; "disk", "run", "say",
"shot", "savevm", "loadvm" and "stop" work on the Linux machine that has the system image, with this file alone.

The kernel, its patches, the prelink, the display, key store, AES, storage and touch drivers, the trust cache and the Data seed are the ones of
stage 4. Different is what the machine does not have: "device" copies board/opd2515, takes the memory mapped registers of the SoC away from its
drivers, adds board/opd2515/qemu/0900-qemu-console-and-disk.patch and describes QEMU instead of the tablet."""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
import tomllib
import uuid
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "board/opd2515"
OS = "ipados-27.0.1-24A446"
PARTITION = "unixnu_ipados"
# Stage 4 and these. No USB, buttons or UFS interrupt; the console and the disk are the ones of the patch. The kernel gives up on a ticket lock
# after 0.16 s, but the threads that emulate the CPUs stand still for longer now and then: 40 s instead.
ARGUMENTS = {"usbcon": "0", "buttons": "0", "ufs-irq": "0", "qemu": "1", "ml-timeout-global-scale": "256"}
# Sources that map registers of the SoC at fixed addresses, and how often. They get nothing and report the part as absent.
REGISTERS = {"Opd2515Buttons": 1, "Opd2515DispCold": 2, "Opd2515DpuProbe": 1, "Opd2515HwSurvey": 1, "Opd2515Lpm": 1, "Opd2515PmicIrq": 1,
             "Opd2515Rtc": 1, "Opd2515TouchProbe": 1, "Opd2515UfsPark": 1, "Opd2515Usb": 1}


def once(text: str, old: str, new: str, what: str, times: int = 1) -> str:
    if text.count(old) != times:
        raise SystemExit(f"{what}: expected {times} x {old[:70]!r}, found {text.count(old)}: adapt scripts/ipados_qemu.py")
    return text.replace(old, new)


def toml(table: dict, path: tuple[str, ...] = ()) -> str:
    """Enough TOML for a board file."""
    def value(v) -> str:
        if isinstance(v, list):
            return "[" + ", ".join(value(i) for i in v) + "]"
        if isinstance(v, dict):
            return "{ " + ", ".join(f"{json.dumps(k)} = {value(i)}" for k, i in v.items()) + " }"
        return json.dumps(v)
    lines = [f"\n[{'.'.join(json.dumps(p) for p in path)}]"] if path else []
    lines += [f"{json.dumps(k)} = {value(v)}" for k, v in table.items() if not isinstance(v, dict)]
    return "\n".join(lines) + "\n" + "".join(toml(v, (*path, k)) for k, v in table.items() if isinstance(v, dict))


def qemu_board(board: dict) -> dict:
    board = copy.deepcopy(board)
    board["board"]["name"] = "opd2515qemu"
    board["device_tree"] = {"source": "device:qemu/qemu-virt.dts", "include_dirs": []}
    chosen = board["os_overrides"][OS]
    chosen["kernel"]["patch_series"].append("device:qemu/series")
    chosen["payload"]["title"] += ", QEMU"
    chosen["payload"]["dram_size"] = "0x300000000"
    chosen["payload"]["adt"]["psci_method"] = "hvc"
    given = [a for a in chosen["payload"]["kernel_args"] if a.split("=", 1)[0] not in ARGUMENTS]
    chosen["payload"]["kernel_args"] = given + [f"{k}={v}" for k, v in ARGUMENTS.items()]
    return board


def device(out: Path) -> None:
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(BOARD, out, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "board/sm8845", out.parent / "sm8845", dirs_exist_ok=True)
    (out / "qemu/series").write_text("0900-qemu-console-and-disk.patch\n")
    for name, times in REGISTERS.items():
        path = out / f"package/{name}.cpp"
        text = once(path.read_text(), "IODeviceMemory::withRange(", "opdQemuNoRegisters(", name, times)
        first = re.search(r"^#include .*\n", text, re.M).end()
        path.write_text(text[:first] + "#include <IOKit/IODeviceMemory.h>\n[[maybe_unused]] static inline IODeviceMemory *opdQemuNoRegisters(uint64_t, uint64_t)"
                        " { return nullptr; }\n" + text[first:])
    # The touch screen's HID device starts without the controller; "touch ..." on the serial console moves the fingers.
    path = out / "package/Opd2515TouchProbe.cpp"
    text = path.read_text()
    start = text.index("    dumpGccAndQup();\n", text.index('extern "C" void opd2515_touch_probe(void) {'))
    end = text.index("    dumpSmmuSid();\n", start) + len("    dumpSmmuSid();\n")
    text = text[:start] + "    (void)dumpGccAndQup; (void)dumpTlmmPin; (void)dumpCmdDbAndRsc; (void)dumpSmmuSid; (void)touchBringupThread;\n" + text[end:]
    path.write_text(once(text, "        thread_t th = nullptr;\n        if (kernel_thread_start(touchBringupThread, nullptr, &th) == KERN_SUCCESS) {\n"
                               "            thread_deallocate(th);\n        }\n", "        opd2515_touch_hid_start();\n", "touch start"))
    (out / "board.toml").write_text(toml(qemu_board(tomllib.loads((BOARD / "board.toml").read_text()))))
    print(f"{out}: the board for QEMU")


def esp(payload: Path, out: Path, llvm: Path) -> None:
    """The payload volume as a disk that the firmware starts from."""
    work = out.parent / "esp-work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    subprocess.run([llvm / "clang", "-target", "aarch64-unknown-windows", "-ffreestanding", "-fshort-wchar", "-mstrict-align", "-O1", "-Wall", "-Wextra",
                    "-Werror", "-c", BOARD / "qemu/ramfb-size.c", "-o", work / "ramfb.obj"], check=True)
    linker = shutil.which("lld-link") or "/opt/homebrew/opt/lld/bin/lld-link"
    subprocess.run([linker, "/subsystem:efi_boot_service_driver", "/entry:DriverEntry", "/nodefaultlib", "/driver", "/align:4096", "/filealign:4096",
                    f"/out:{work / 'RamfbSize.efi'}", work / "ramfb.obj"], check=True)
    shutil.copyfile(payload, out)
    config = subprocess.run(["mcopy", "-i", out, "::/EFI/UniXNU/unixnu.toml", "-"], check=True, capture_output=True, text=True).stdout
    drivers = "".join(f'[[driver]]\npath = "Drivers/{n}.efi"\nconnect = false\n\n' for n in ("RamfbSize", "DarwinBoot"))
    (work / "unixnu.toml").write_text(once(config, '[[entry]]\nid = "xnu"\n', drivers + '[[entry]]\nid = "xnu"\n', "unixnu.toml"))
    for folder in ("EFI/BOOT", "EFI/UniXNU/Drivers"):
        subprocess.run(["mmd", "-D", "s", "-i", out, f"::/{folder}"], check=False, capture_output=True)
    for source, target in ((ROOT / "releases/efi/UniXNU.efi", "EFI/BOOT/BOOTAA64.EFI"), (ROOT / "releases/efi/DarwinBoot.efi", "EFI/UniXNU/Drivers/DarwinBoot.efi"),
                           (work / "RamfbSize.efi", "EFI/UniXNU/Drivers/RamfbSize.efi"), (work / "unixnu.toml", "EFI/UniXNU/unixnu.toml")):
        subprocess.run(["mcopy", "-o", "-i", out, source, f"::/{target}"], check=True)
    shutil.rmtree(work)
    print(f"{out}: {out.stat().st_size >> 20} MiB")


# --- on the machine with QEMU ---------------------------------------------------------------------------------------------------------

def gpt(blocks: int, parts: list[tuple[str, int, int]]) -> tuple[bytes, bytes]:
    """The first 6 and the last 5 blocks of 4 KiB."""
    table = bytearray(4 * 4096)
    for i, (name, first, last) in enumerate(parts):
        table[128 * i:128 * i + 56] = (uuid.UUID("ebd0a0a2-b9e5-4433-87c0-68b6b72699c7").bytes_le + uuid.uuid5(uuid.NAMESPACE_DNS, name).bytes_le +
                                       struct.pack("<QQQ", first, last, 0))
        table[128 * i + 56:128 * i + 56 + 2 * len(name)] = name.encode("utf-16-le")

    def head(mine: int, other: int, at: int) -> bytes:
        h = bytearray(struct.pack("<8sIIIIQQQQ16sQIII", b"EFI PART", 0x10000, 92, 0, 0, mine, other, 6, blocks - 6, bytes(range(16)), at, 128, 128,
                                  zlib.crc32(table)))
        h[16:20] = struct.pack("<I", zlib.crc32(h))
        return bytes(h).ljust(4096, b"\0")
    return bytes(4096) + head(1, blocks - 1, 2) + table, bytes(table) + head(blocks - 1, 1, blocks - 5)


def sudo(*command) -> str:
    return subprocess.run(["sudo", "-n", *map(str, command)], check=True, capture_output=True, text=True).stdout.strip()


def disk_down(name: str) -> None:
    subprocess.run(["sudo", "-n", "dmsetup", "remove", "--retry", name], capture_output=True)
    for line in subprocess.run(["sudo", "-n", "losetup", "-l", "-n", "-O", "NAME,BACK-FILE"], capture_output=True, text=True).stdout.splitlines():
        loop, _, file = line.partition(" ")
        if f"/{name}-" in file or (name and file.strip() == str(getattr(disk_down, "image", ""))):
            sudo("losetup", "-d", loop)


def disk_up(image: Path, folder: Path, name: str) -> Path:
    """The disk of the tablet as the kernel sees it: a partition table, an empty partition of macOS, and the system image in unixnu_ipados. Nothing
    is copied: device mapper puts the pieces together, read only."""
    disk_down.image = image.resolve()
    disk_down(name)
    size = image.stat().st_size // 4096
    macos, first, length = (256, 256 + (1 << 18) - 1), 256 + (1 << 18), 41 << 18
    blocks = first + length + 256
    head, tail = gpt(blocks, [("unixnu", *macos), (PARTITION, first, first + length - 1)])
    loops = []
    for part, data in (("head", head), ("tail", tail)):
        (folder / f"{name}-{part}.bin").write_bytes(data)
        loops.append(sudo("losetup", "-r", "-f", "--show", folder / f"{name}-{part}.bin"))
    loops.append(sudo("losetup", "-r", "-f", "--show", image.resolve()))
    table = [(6, f"linear {loops[0]} 0"), (first - 6, "zero"), (size, f"linear {loops[2]} 0"), (blocks - 5 - first - size, "zero"), (5, f"linear {loops[1]} 0")]
    at, lines = 0, []
    for count, target in table:
        lines.append(f"{8 * at} {8 * count} {target}")
        at += count
    subprocess.run(["sudo", "-n", "dmsetup", "create", name, "-r"], input="\n".join(lines) + "\n", text=True, check=True)
    path = Path("/dev/mapper") / name
    sudo("chown", str(os.getuid()), path.resolve())
    return path


def qmp(folder: Path, *commands: dict, seconds: int = 60) -> list:
    answers = []
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(seconds)
        s.connect(str(folder / "qmp.sock"))
        f = s.makefile("rw")
        f.readline()
        for command in ({"execute": "qmp_capabilities"}, *commands):
            f.write(json.dumps(command) + "\n")
            f.flush()
            while "event" in (answer := json.loads(f.readline())):
                pass
            answers.append(answer)
    return answers[1:]


def shot(folder: Path, name: str) -> Path:
    path = (folder / f"{name}.png").resolve()
    # The machine and its clock stand still meanwhile, so that writing the picture costs the guest no time.
    _, answer, _ = qmp(folder, {"execute": "stop"}, {"execute": "screendump", "arguments": {"filename": str(path), "format": "png"}}, {"execute": "cont"})
    if "error" in answer:
        raise SystemExit(f"screendump: {answer['error']['desc']}")
    return path


def snapshot(folder: Path, verb: str, name: str) -> None:
    """savevm, loadvm or delvm: the whole machine in FOLDER/../state.qcow2, some GiB. A start until the lock screen takes half an hour here."""
    start = time.time()
    answer = qmp(folder, {"execute": "human-monitor-command", "arguments": {"command-line": f"{verb} {name}"}}, {"execute": "cont"}, seconds=900)[0]
    if answer.get("return") or "error" in answer:
        raise SystemExit(f"{verb}: {answer}")
    print(f"{verb} {name}: {time.time() - start:.0f} s")


def say(folder: Path, line: str) -> None:
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(str(folder / "serial.sock"))
        for c in line + "\r":
            s.sendall(c.encode())
            time.sleep(0.01)
        time.sleep(0.3)


def run(args) -> int:
    folder = args.folder
    folder.mkdir(parents=True, exist_ok=True)
    disk = disk_up(args.system, folder, args.name)
    for old in ("serial.log", "serial.sock", "qmp.sock", "qemu.log"):
        (folder / old).unlink(missing_ok=True)
    state = folder.parent / "state.qcow2"
    if not state.exists():
        subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", state, "1M"], check=True)
    command = ["qemu-system-aarch64", "-name", args.name, "-M", "virt,gic-version=3", "-cpu", args.cpu, "-accel", "tcg,thread=multi,tb-size=2048",
               "-smp", "8", "-m", "12G", "-nodefaults", "-display", "none", "-device", "ramfb", "-fw_cfg", f"name=opt/opd2515/size,string={args.screen}",
               "-bios", args.firmware, "-global", "virtio-mmio.force-legacy=false",
               "-drive", f"if=none,id=esp,format=raw,readonly=on,file={args.esp}", "-device", "virtio-blk-pci,drive=esp,bootindex=0",
               "-drive", f"if=none,id=system,format=raw,readonly=on,cache=unsafe,file={disk}", "-device", "virtio-blk-device,drive=system",
               "-drive", f"if=none,id=state,format=qcow2,cache=unsafe,file={state}",
               "-chardev", f"socket,id=serial,path={folder}/serial.sock,server=on,wait=off,logfile={folder}/serial.log", "-serial", "chardev:serial",
               "-qmp", f"unix:{folder}/qmp.sock,server=on,wait=off", "-no-reboot",
               *(["-loadvm", args.load] if args.load else []), *args.more]
    (folder / "command.txt").write_text(" ".join(command) + "\n")
    start = time.time()
    with open(folder / "qemu.log", "w") as log:
        machine = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    print(time.strftime("%H:%M:%S"), "started, pid", machine.pid, flush=True)
    size, quiet, number = 0, 0, 0
    try:
        while (left := args.seconds - (time.time() - start)) > 0:
            try:
                machine.wait(min(args.every, left))
                break
            except subprocess.TimeoutExpired:
                pass
            now = (folder / "serial.log").stat().st_size if (folder / "serial.log").exists() else 0
            quiet = quiet + 1 if now == size else 0
            size, number = now, number + 1
            try:
                shot(folder, f"screen-{int(time.time() - start):04d}")
            except (OSError, SystemExit, ValueError) as error:
                print("no picture:", error, flush=True)
            tail = (folder / "serial.log").read_bytes()[-200:].decode(errors="replace").strip().splitlines()[-1:] if now else [""]
            print(f"{time.strftime('%H:%M:%S')} +{int(time.time() - start)} s, log {now} bytes{', quiet' if quiet else ''}: {tail[0][:130] if tail else ''}", flush=True)
    finally:
        if machine.poll() is None:
            machine.terminate()
            try:
                machine.wait(15)
            except subprocess.TimeoutExpired:
                machine.kill()
        print(time.strftime("%H:%M:%S"), "QEMU ended, rc", machine.wait(), flush=True)
        disk_down(args.name)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="step", required=True)
    c = sub.add_parser("device")
    c.add_argument("out", type=Path)
    c = sub.add_parser("esp")
    c.add_argument("payload", type=Path)
    c.add_argument("out", type=Path)
    c.add_argument("--llvm", type=Path, default=Path("/opt/homebrew/opt/llvm/bin"))
    c = sub.add_parser("run", help="start, take pictures, stop after --seconds")
    c.add_argument("esp", type=Path)
    c.add_argument("system", type=Path, help="shngroot-opd2515-24A446.img; opened read only")
    c.add_argument("folder", type=Path, help="log, pictures and sockets")
    c.add_argument("--name", default="ipados27qemu")
    c.add_argument("--screen", default="1680x2520")
    c.add_argument("--cpu", default="neoverse-n2,pauth-impdef=on,cntfrq=19200000,sve=off")
    c.add_argument("--firmware", default="/usr/share/qemu-efi-aarch64/QEMU_EFI.fd")
    c.add_argument("--seconds", type=int, default=2700)
    c.add_argument("--every", type=int, default=120, help="seconds between two pictures")
    c.add_argument("--load", help="go on from this snapshot")
    c.add_argument("more", nargs="*", help="after --: more arguments for QEMU")
    c = sub.add_parser("say", help="a line for the serial console of a running machine")
    c.add_argument("folder", type=Path)
    c.add_argument("line")
    for name in ("savevm", "loadvm", "delvm"):
        c = sub.add_parser(name, help="snapshot of a running machine")
        c.add_argument("folder", type=Path)
        c.add_argument("name")
    c = sub.add_parser("stop")
    c.add_argument("folder", type=Path)
    c = sub.add_parser("shot")
    c.add_argument("folder", type=Path)
    c.add_argument("name")
    args = ap.parse_args()
    if args.step == "device":
        device(args.out)
    elif args.step == "esp":
        esp(args.payload, args.out, args.llvm)
    elif args.step == "run":
        return run(args)
    elif args.step == "stop":
        qmp(args.folder, {"execute": "quit"})
    elif args.step in ("savevm", "loadvm", "delvm"):
        snapshot(args.folder, args.step, args.name)
    elif args.step == "say":
        say(args.folder, args.line)
    else:
        print(shot(args.folder, args.name))
    return 0


if __name__ == "__main__":
    sys.exit(main())

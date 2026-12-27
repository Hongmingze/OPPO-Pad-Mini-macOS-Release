#!/usr/bin/env bash
# SPDX-License-Identifier: BSD-2-Clause-Patent
# OPPO Pad Mini (OPD2515): the iPadOS 27.0.1 (24A446) image for a test in QEMU, out/qemu-ipados27-esp.img.
#
# Same inputs as scripts/build_ipados.sh (work/ipados), same kernel patches, prelink, drivers, trust cache and Data seed. What differs is in
# scripts/ipados_qemu.py and board/opd2515/qemu. The images for the tablet and their folder in work/UniXNU/out are not touched.
# Start it on a Linux machine that has qemu-system-aarch64 and the system image:
#   python3 ipados_qemu.py run qemu-ipados27-esp.img shngroot-opd2515-24A446.img run-1
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OS=ipados-27.0.1-24A446
UX="$ROOT/work/UniXNU"
IN="$ROOT/work/ipados"
DEVICE="$ROOT/work/ipados-qemu/board/opd2515"
WORK="$UX/out/opd2515qemu/$OS/opd2515_ipados27"
step() { echo "==> $(date +%H:%M:%S) $*"; }

for f in kernelcache.decompressed trust.bin data.dbr unixnu.toml policies/OS/manifest.header.bin policies/SystemOS/manifest.header.bin; do
  [[ -f "$IN/$f" ]] || { echo "ERROR: $IN/$f is missing (see scripts/build_ipados.sh)" >&2; exit 1; }
done
if command -v brew >/dev/null 2>&1; then PATH="$(brew --prefix llvm)/bin:$PATH"; fi
export PATH LC_ALL=C ZERO_AR_DATE=1 UNIXNU_DEVICE="$DEVICE" UNIXNU_IPSW="$IN/no-ipsw-on-this-computer.ipsw"
unset SDKROOT

mkdir -p "$ROOT/out" "$(dirname "$DEVICE")"
ln -sfn "$ROOT/scripts" "$ROOT/work/ipados-qemu/scripts"     # the driver build looks for ../../scripts
step "board for QEMU"
python3 "$ROOT/scripts/ipados_qemu.py" device "$DEVICE"
sed '/^device *=/d' "$IN/unixnu.toml" > "$IN/unixnu-qemu.toml"
ux() { (cd "$UX" && ./unixnu "$@" --os "$OS" --config "$IN/unixnu-qemu.toml"); }

if [[ "${1:-}" != --pack-only ]]; then       # with it: only the arguments, the device tree or the seed changed
step "kernel"
ux defconfig opd2515_ipados27_defconfig
ux tree
for d in "$UX/scripts/policies/$OS" "$WORK/tree/build/verified-root-24A446"; do
  for w in OS SystemOS; do
    mkdir -p "$d/$w"
    cp "$IN/policies/$w/"{manifest.header.bin,trusted-key.bin,verification.json} "$d/$w/"
  done
done
ux build kernel --kernelcache "$IN/kernelcache.decompressed"
fi
step "payload"
ux build payload --trust-cache "$IN/trust.bin" --data-ramdisk "$IN/data.dbr"
step "disk to start from"
python3 "$ROOT/scripts/ipados_qemu.py" esp "$WORK/payload/payload.img" "$ROOT/out/qemu-ipados27-esp.img"
step "done"

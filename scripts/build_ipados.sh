#!/usr/bin/env bash
# SPDX-License-Identifier: BSD-2-Clause-Patent
# OPPO Pad Mini (OPD2515): build the two iPadOS 27.0.1 (24A446) images for `fastboot boot`.
#
#   out/opd2515-ipados27-stage2.img   kernel, screen, serial console; the storage driver stays off (ufsprobe=0)
#   out/opd2515-ipados27-stage4.img   the same kernel with the system from the partition unixnu_ipados, Data in memory
#
# Inputs, none of them in the repository (docs of each script say how to make them):
#   work/ipados/kernelcache.decompressed      of the 24A446 IPSW for iPad17,3 (J820AP)
#   work/ipados/trust.bin                     work/UniXNU/scripts/bundle-ipsw-trust.py OUT OS.trustcache SystemOS.trustcache
#   work/ipados/data.dbr                      scripts/build_ipados_data_seed.py
#   work/ipados/policies/{OS,SystemOS}        written together with the system image; signed with the key of the installation
#   work/ipados/unixnu.toml                   local values for UniXNU: [build] unique_chip_id, clang_bin
# Nothing of the tablet's own firmware is needed. The macOS build (scripts/build_and_audit.sh) does not use this file, and both keep
# their output in different folders of work/UniXNU/out.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OS=ipados-27.0.1-24A446
UX="$ROOT/work/UniXNU"
IN="$ROOT/work/ipados"
OUT="$ROOT/out"
WORK="$UX/out/opd2515/$OS/opd2515_ipados27"
KERNELCACHE_SHA256=38e6d9fa5f789b8228f4617ef4c6d2a3fd8ab564abdc9b62920f1db53fc1780a

die() { echo "ERROR: $*" >&2; exit 1; }
step() { echo "==> $(date +%H:%M:%S) $*"; }
sha() { shasum -a 256 "$1" | cut -d' ' -f1; }

PACK_ONLY=0
case "${1:-}" in
  "") ;;
  --pack-only) PACK_ONLY=1 ;;       # the kernel is built; only the payload and the images
  *) sed -n '3,/^set /p' "$0" | sed '$d'; exit 2 ;;
esac

[[ -x "$UX/unixnu" ]] || die "work/UniXNU is missing: bash scripts/setup_build.sh"
for f in kernelcache.decompressed trust.bin data.dbr unixnu.toml policies/OS/manifest.header.bin policies/SystemOS/manifest.header.bin; do
  [[ -f "$IN/$f" ]] || die "$IN/$f is missing (see the top of $0)"
done
for f in UniXNU DarwinBoot; do
  [[ -f "$ROOT/releases/efi/$f.efi" ]] || die "releases/efi/$f.efi is missing: git sparse-checkout add releases/efi"
done
[[ "$(sha "$IN/kernelcache.decompressed")" == "$KERNELCACHE_SHA256" ]] || die "the kernelcache is not the one of 24A446 for iPad17,3"

if command -v brew >/dev/null 2>&1; then PATH="$(brew --prefix llvm)/bin:$PATH"; fi
export PATH LC_ALL=C ZERO_AR_DATE=1 UNIXNU_DEVICE="$ROOT/board/opd2515"
# Everything of the IPSW comes from work/ipados. UniXNU reads the IPSW from Apple's server when it misses a file: let it stop instead.
export UNIXNU_IPSW="$IN/no-ipsw-on-this-computer.ipsw"
unset SDKROOT
ux() { (cd "$UX" && ./unixnu "$@" --os "$OS" --config "$IN/unixnu.toml"); }

mkdir -p "$OUT"
if [[ "$PACK_ONLY" -eq 0 ]]; then
  step "kernel"
  ux defconfig opd2515_ipados27_defconfig
  ux tree
  # UniXNU takes the signed block tables from its own profile folder, the driver build from the tree.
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

step "images"
S4="$OUT/opd2515-ipados27-stage4.img"
S2="$OUT/opd2515-ipados27-stage2.img"
python3 "$ROOT/scripts/pack_bootimg.py" --unixnu-efi "$ROOT/releases/efi/UniXNU.efi" --darwinboot-efi "$ROOT/releases/efi/DarwinBoot.efi" \
  --payload "$WORK/payload/payload.img" --output "$S4"
python3 "$ROOT/scripts/patch_bootimg_args.py" "$S4" "$S2" --add-arg ufsprobe=0 --add-arg native-source-storage=0
(cd "$OUT" && shasum -a 256 "$(basename "$S2")" "$(basename "$S4")" > opd2515-ipados27-SHA256SUMS.txt)

step "checks"
bash "$ROOT/scripts/verify_and_boot_ipados_mvp.sh" images
step "done: $S2 $S4"

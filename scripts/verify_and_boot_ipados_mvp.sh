#!/usr/bin/env bash
# SPDX-License-Identifier: BSD-2-Clause-Patent
# OPPO Pad Mini (OPD2515): check the tablet, then start the iPadOS 27.0.1 test images from memory.
#
#   bash scripts/verify_and_boot_ipados_mvp.sh check          Android with root (adb): back up the GPT, check the partitions, record macOS
#   bash scripts/verify_and_boot_ipados_mvp.sh boot 2         GBL fastboot: kernel, screen and serial console, no disk
#   bash scripts/verify_and_boot_ipados_mvp.sh boot 4         GBL fastboot: iPadOS from the partition unixnu_ipados
#   bash scripts/verify_and_boot_ipados_mvp.sh after          Android again: GPT and macOS partition must be what "check" recorded
#
# It never writes to the tablet: adb reads with dd, fastboot only gets "boot". Making the partition and writing the system into it are
# separate steps that "check" prints but does not run. Works the same on the Mac and on the Linux machine that has the system image.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$here/ipados_mvp_gate.py" "$@"

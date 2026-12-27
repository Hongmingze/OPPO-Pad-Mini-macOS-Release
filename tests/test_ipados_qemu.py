#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""scripts/ipados_qemu.py: the QEMU test runs what the tablet runs. No build, no QEMU."""
from __future__ import annotations

import re
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ipados_mvp_gate as gate  # noqa: E402
import ipados_qemu as qemu  # noqa: E402

BOARD = ROOT / "board/opd2515"


class QemuTests(unittest.TestCase):
    def test_board_differs_only_where_the_machine_does(self) -> None:
        board = tomllib.loads((BOARD / "board.toml").read_text(encoding="utf-8"))
        made = qemu.qemu_board(board)
        a, b = board["os_overrides"][qemu.OS], made["os_overrides"][qemu.OS]
        self.assertEqual(b["kernel"]["patch_series"], [*a["kernel"]["patch_series"], "device:qemu/series"])
        self.assertEqual({k: v for k, v in a["kernel"].items() if k != "patch_series"}, {k: v for k, v in b["kernel"].items() if k != "patch_series"})
        ours = {x.split("=", 1)[0]: x for x in a["payload"]["kernel_args"]}
        theirs = {x.split("=", 1)[0]: x for x in b["payload"]["kernel_args"]}
        self.assertEqual({k for k in ours.keys() | theirs.keys() if ours.get(k) != theirs.get(k)}, set(qemu.ARGUMENTS))
        self.assertLessEqual(len(" ".join(b["payload"]["kernel_args"])), 1000)
        self.assertEqual({k for k in board if board[k] != made[k]}, {"board", "device_tree", "os_overrides"})
        self.assertEqual(tomllib.loads(qemu.toml(made)), made)
        self.assertNotIn("qemu", (BOARD / "patches/xnu/series-ipados").read_text(encoding="utf-8").lower())

    def test_no_driver_reaches_a_register_of_the_soc(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "board/opd2515"
            out.parent.mkdir()
            qemu.device(out)
            for name in qemu.REGISTERS:
                text = (out / f"package/{name}.cpp").read_text(encoding="utf-8")
                self.assertNotIn("IODeviceMemory::withRange(", text, name)
                self.assertLess(text.index("*opdQemuNoRegisters("), text.index("= opdQemuNoRegisters("), name)
            probe = (out / "package/Opd2515TouchProbe.cpp").read_text(encoding="utf-8")
            self.assertRegex(probe, r"opd2515_touch_hid_start\(\);\n    \}\n\}")
            self.assertEqual((out / "package/Opd2515RootWindows.cpp").read_bytes(), (BOARD / "package/Opd2515RootWindows.cpp").read_bytes())

    def test_disk_has_the_table_the_tablet_check_accepts(self) -> None:
        blocks, first = 11010560, 256 + (1 << 18)
        head, tail = qemu.gpt(blocks, [("unixnu", 256, first - 1), (qemu.PARTITION, first, first + (41 << 18) - 1)])
        parts = gate.parse_gpt(head, tail, blocks * 4096)
        self.assertEqual(parts[qemu.PARTITION][:2], (first * 4096, 41 << 30))
        self.assertEqual(set(parts), {"unixnu", qemu.PARTITION})

    def test_system_image_is_opened_read_only(self) -> None:
        text = (ROOT / "scripts/ipados_qemu.py").read_text(encoding="utf-8")
        self.assertRegex(text, r'loops\.append\(sudo\("losetup", "-r", "-f", "--show", image\.resolve\(\)\)\)')
        self.assertIn('"create", name, "-r"]', text)
        self.assertEqual(len(re.findall(r"if=none,id=\w+,format=raw,readonly=on", text)), 2)


if __name__ == "__main__":
    unittest.main()

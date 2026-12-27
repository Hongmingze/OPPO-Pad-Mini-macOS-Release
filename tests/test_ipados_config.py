#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The iPadOS 27.0.1 (24A446) target next to the macOS one: board.toml, patch series, defconfig, root image and Data seed (no build, no device)."""
from __future__ import annotations

import copy
import importlib.util
import json
import re
import sys
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "board/opd2515"
XNU = BOARD / "patches/xnu"
UNIXNU = ROOT / "work/UniXNU"
IPADOS, MACOS = "ipados-27.0.1-24A446", "macos-27.3-26C5035r"


def merge(base: dict, overlay: dict) -> dict:
    """The rule of UniXNU scripts/unixnu/profiles.py: tables are merged, everything else is replaced."""
    out = copy.deepcopy(base)
    for key, value in overlay.items():
        out[key] = merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else copy.deepcopy(value)
    return out


def select(board: dict, name: str) -> dict:
    out = copy.deepcopy(board)
    chosen = out.pop("os_overrides", {}).get(name, {})
    removed = chosen.pop("remove", [])
    out = merge(out, chosen)
    for dotted in removed:
        *parents, leaf = dotted.split(".")
        node = out
        for key in parents:
            node = node.get(key, {})
        node.pop(leaf, None)
    return out


def entries(path: Path) -> list[str]:
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class IpadosConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.board = tomllib.loads((BOARD / "board.toml").read_text(encoding="utf-8"))
        cls.ipados, cls.macos = select(cls.board, IPADOS), select(cls.board, MACOS)
        cls.args = cls.ipados["payload"]["kernel_args"]

    def value(self, key: str) -> str | None:
        found = [a.split("=", 1)[1] for a in self.args if a.startswith(key + "=")]
        self.assertLessEqual(len(found), 1, f"{key} is given more than once")
        return found[0] if found else None

    def test_macos_does_not_see_the_other_system(self) -> None:
        self.assertEqual(self.board["board"]["os_profile"], MACOS, "macOS stays the default")
        self.assertEqual(self.macos, {k: v for k, v in self.board.items() if k != "os_overrides"})
        text = repr(self.macos["payload"]) + repr(self.macos["kernel"])
        for word in ("unixnu_ipados", "opd2515-root-part", "series-ipados", "24A446"):
            self.assertNotIn(word, text)
        self.assertGreater(len(self.macos["payload"]["text_fixups"]), 0)
        self.assertNotIn("ipados/", "\n".join(entries(XNU / "series")))

    def test_storage_of_macos_is_out_of_reach(self) -> None:
        self.assertEqual(self.value("opd2515-root-part"), "unixnu_ipados")
        self.assertEqual(self.value("data-persist"), "0", "Data stays in memory in the first stages")
        self.assertIsNone(self.value("data-reset"))
        self.assertIsNone(self.value("rosv"))
        # With it the loader leaves out /chosen/ephemeral-storage and there is no Data at all.
        self.assertNotIn("persistent_data", self.ipados["payload"]["adt"])
        self.assertIn("persistent_data", self.macos["payload"]["adt"])

    def test_values_of_macos_files_are_not_used(self) -> None:
        self.assertEqual(self.ipados["payload"]["text_fixups"], [])

    def test_kernel_arguments(self) -> None:
        for key, wanted in (("aks", "1"), ("aks-sls", "3"), ("offline-mobile-graphics-client", "0"), ("use_contiguous_hint", "0"),
                            ("boot-guard-timeout", "0"), ("ufsprobe", "1"), ("native-source-storage", "1")):
            self.assertEqual(self.value(key), wanted, key)
        # DarwinBoot copies the line to CommandLine[1024] and adds its own words (lesson L-18).
        self.assertLessEqual(len(" ".join(self.args).encode()), 1000)

    def test_every_removed_key_is_a_key_of_the_board(self) -> None:
        for dotted in self.board["os_overrides"][IPADOS]["remove"]:
            node = self.board
            for key in dotted.split("."):
                self.assertIn(key, node, f"remove: {dotted} takes nothing away")
                node = node[key]

    def test_patch_series(self) -> None:
        names = entries(XNU / "series-ipados")
        self.assertEqual(len(names), len(set(names)))
        own = [n for n in names if not n.startswith("os:")]
        for name in own:
            self.assertTrue((XNU / name).is_file(), name)
        on_disk = {f"ipados/{p.name}" for p in (XNU / "ipados").glob("*.patch")}
        self.assertEqual({n for n in own if n.startswith("ipados/")}, on_disk)
        self.assertEqual(self.ipados["kernel"]["patch_series"][-1], "device:patches/xnu/series-ipados")

        numbers = {n[:4] for n in own if n[:4].isdigit()}
        self.assertTrue({"0006", "0007", "0008", "0009", "0010", "0021", "0084"} <= numbers)
        self.assertFalse({"0022", "0023", "0028", "0029", "0030", "0043"} & numbers, "patches about macOS")
        # Same order as macOS, and nothing of macOS is dropped without a word about it in the file.
        macos = entries(XNU / "series")
        shared = [n for n in own if not n.startswith("ipados/")]
        self.assertEqual(shared, [n for n in macos if n in set(shared)])
        said = "\n".join(line for line in (XNU / "series-ipados").read_text(encoding="utf-8").splitlines() if line.startswith("#"))
        ranges = [(int(a), int(b)) for a, b in re.findall(r"(\d{4})\.\.(\d{4})", said)]
        for name in macos:
            n = int(name[:4])
            if name not in shared:
                self.assertTrue(name[:4] in said or any(a <= n <= b for a, b in ranges), f"{name} is left out without a reason")

    def test_defconfig(self) -> None:
        text = (BOARD / "configs/opd2515_ipados27_defconfig").read_text(encoding="utf-8")
        self.assertEqual(self.ipados["kernel"]["defconfig"], "opd2515_ipados27_defconfig")
        for name in ("NATIVE_RAM_BLOCK", "SOURCE_STORAGE", "OWNER_UNION_SYSTEMOS", "OWNER_DATA_MOUNT", "NATIVE_LEGACY_DISPLAY"):
            self.assertIn(f"\nCONFIG_XNU_{name}=y\n", text)
        for name in ("NATIVE_UFS", "NATIVE_ADRENO", "NATIVE_AES", "NATIVE_MOBILE_DISPLAY"):
            self.assertIn(f"\n# CONFIG_XNU_{name} is not set\n", text)
        seed = load(ROOT / "scripts/build_ipados_data_seed.py", "ipados_seed")
        self.assertIn(f'CONFIG_XNU_OWNER_DATA_VOLUME_UUID="{seed.compiled_volume_uuid()}"', text)

    def test_reviewed_symbols_of_the_prelink(self) -> None:
        prelink = self.ipados["kernel"]["prelink"]["tool"]
        self.assertTrue((BOARD / prelink).is_file())
        self.assertNotEqual(self.macos["kernel"].get("prelink", {}).get("tool"), prelink)
        table = json.loads((BOARD / "scripts/prelink-24A446-symbols.json").read_text(encoding="utf-8"))
        cache = re.search(r"KERNELCACHE_SHA256=([0-9a-f]{64})", (ROOT / "scripts/build_ipados.sh").read_text(encoding="utf-8")).group(1)
        self.assertEqual(table["inputs"]["kernelcache_sha256"], cache)
        for entry in table["functions"]:
            self.assertRegex(entry["original_sha256"], r"^[0-9a-f]{64}$")
            self.assertTrue(entry["evidence"])

    def test_seed_size_fits_what_ram_block_writes(self) -> None:
        seed = load(ROOT / "scripts/build_ipados_data_seed.py", "ipados_seed_size")
        self.assertEqual(self.value("data-persist"), "0")
        self.assertEqual(seed.MEMORY_GIB, 2)
        with mock.patch.object(sys, "argv", ["x", "build", "no.tgz", "no.dbr", "--gib", "3"]), self.assertRaisesRegex(SystemExit, "at most 2 GiB"):
            seed.main()

    def test_signatures_are_checked_page_by_page(self) -> None:
        """cs-lazy=1 does nothing without its patch: launchd would wait for 6 GB of the shared cache at every start."""
        self.assertEqual(self.value("cs-lazy"), "1")
        self.assertIn("ipados/cs-lazy.patch", entries(XNU / "series-ipados"))
        self.assertIn('cs_native4k_lazy, "cs-lazy"', (XNU / "ipados/cs-lazy.patch").read_text(encoding="utf-8"))

    def test_seed_that_would_not_reach_the_home_screen_is_refused(self) -> None:
        seed = load(ROOT / "scripts/build_ipados_data_seed.py", "ipados_seed_prefs")
        good = {"com.apple.purplebuddy": {"SetupDone": True, "SetupFinishedAllSteps": True},
                "com.apple.migration": {"LastSystemVersion": "24A446", "DMUserDataDisposition": {"buildVersion": "24A446"}},
                "com.apple.springboard": {"SBDisableAutoDim": True, "SBDisableIdleSleep": True}}
        seed.check_preferences(good)
        for domain, key, bad in (("com.apple.purplebuddy", "SetupDone", False), ("com.apple.migration", "LastSystemVersion", "24A437"),
                                 ("com.apple.springboard", "SBDisableAutoDim", False)):
            broken = copy.deepcopy(good)
            broken[domain][key] = bad
            with self.assertRaises(SystemExit):
                seed.check_preferences(broken)

    @unittest.skipUnless((UNIXNU / f"profiles/os/{IPADOS}/profile.toml").is_file(), "work/UniXNU is not set up")
    def test_agrees_with_unixnu(self) -> None:
        """The digests that the kernel is built with are the ones the root image is built with, and the merge rule above is the real one."""
        sys.path.insert(0, str(UNIXNU / "scripts"))
        try:
            from unixnu import profiles
        finally:
            sys.path.pop(0)
        self.assertEqual(profiles.merge(self.board, self.board["os_overrides"][IPADOS]), merge(self.board, self.board["os_overrides"][IPADOS]))
        text = (UNIXNU / f"profiles/os/{IPADOS}/profile.toml").read_text(encoding="utf-8").lower()
        for w in load(ROOT / "scripts/build_shngroot.py", "shngroot").OS_TARGETS[IPADOS]["windows"]:
            self.assertIn(w["volume_uuid"].lower(), text)
            self.assertIn(w["image_sha256"], text)


if __name__ == "__main__":
    unittest.main()

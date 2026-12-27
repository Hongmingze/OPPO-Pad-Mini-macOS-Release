#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""kits/XnuPrelink/emit_prelink.py with the function identities of prelink-24A446-symbols.json added to the ones of the kit.

The kit is pinned and shared with macOS. The table names functions of Apple's 24A446 kernel that a build with this board's compiler and patches
does not match by shape; every entry holds the digest of the original bytes, which the kit checks."""
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TABLE = HERE / 'prelink-24A446-symbols.json'
sys.path.insert(0, str(HERE.parent / 'kits/XnuPrelink'))

import emit_prelink  # noqa: E402
import fileset_match  # noqa: E402

kit_records, kit_signature = fileset_match.Matcher.reviewed_records, fileset_match.matcher_signature


def reviewed_records(self, inputs):
    yield from kit_records(self, inputs)
    record = json.loads(TABLE.read_text())
    if record['inputs'] != {key: inputs[key] for key in record['inputs']}:
        raise SystemExit(f'{TABLE.name} is for another kernelcache')
    yield record


def matcher_signature():
    """A map made with another table is not used again."""
    return hashlib.sha256(kit_signature().encode() + TABLE.read_bytes()).hexdigest()


fileset_match.Matcher.reviewed_records = reviewed_records
fileset_match.matcher_signature = matcher_signature

if __name__ == '__main__':
    emit_prelink.main()

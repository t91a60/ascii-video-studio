#!/usr/bin/env python3
"""Write a PyInstaller VERSIONINFO file from a release tag (e.g. v1.0.1 -> 1.0.1)."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

TEMPLATE = """\
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={filevers},
    prodvers={filevers},
    mask=0x3F,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('040904B0', [
        StringStruct('CompanyName', 'ASCII Video Studio'),
        StringStruct('FileDescription', 'ASCII Video Studio'),
        StringStruct('FileVersion', '{version}'),
        StringStruct('InternalName', 'ascii_gui'),
        StringStruct('LegalCopyright', 'GPL-3.0-or-later'),
        StringStruct('OriginalFilename', 'ascii_gui.exe'),
        StringStruct('ProductName', 'ASCII Video Studio'),
        StringStruct('ProductVersion', '{version}'),
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def version_from_tag(tag: str) -> tuple[str, tuple[int, int, int, int]]:
    ver = tag.strip()
    if ver.lower().startswith("v"):
        ver = ver[1:]
    nums = [int(x) for x in re.findall(r"\d+", ver)[:4]]
    nums += [0] * (4 - len(nums))
    return ver, (nums[0], nums[1], nums[2], nums[3])


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--tag", required=True, help="Release tag, e.g. v1.0.1")
    p.add_argument("--output", default="file_version_info.txt")
    args = p.parse_args()
    version, filevers = version_from_tag(args.tag)
    Path(args.output).write_text(TEMPLATE.format(version=version, filevers=filevers), encoding="utf-8")
    print(version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

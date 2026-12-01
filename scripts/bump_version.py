#!/usr/bin/env python
"""Bump the single product version in ``backend/version.py``.

    python scripts/bump_version.py patch
    python scripts/bump_version.py minor
    python scripts/bump_version.py major
    python scripts/bump_version.py --set 1.4.0-rc.1
    python scripts/bump_version.py minor --dry-run

After bumping, add the matching entry to ``CHANGELOG.md`` and follow
``docs/VERSIONING.md``. This script intentionally does not edit changelogs or
tags: those are release decisions, not mechanical substitutions.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = ROOT / "backend" / "version.py"
VERSION_RE = re.compile(r'^(?P<indent>\s*)__version__\s*=\s*"(?P<version>[^"]+)"', re.M)
SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z.-]+))?(?:\+([0-9A-Za-z.-]+))?$"
)


def read_version(text: str) -> str:
    match = VERSION_RE.search(text)
    if not match:
        raise SystemExit(f"cannot find __version__ in {VERSION_FILE}")
    return match.group("version")


def parse(version: str) -> tuple[int, int, int, str | None, str | None]:
    match = SEMVER_RE.match(version)
    if not match:
        raise SystemExit(f"not a SemVer version: {version!r}")
    major, minor, patch = (int(match.group(i)) for i in range(1, 4))
    return major, minor, patch, match.group(4), match.group(5)


def bump(version: str, part: str) -> str:
    major, minor, patch, _, _ = parse(version)
    if part == "major":
        return f"{major + 1}.0.0"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    if part == "patch":
        return f"{major}.{minor}.{patch + 1}"
    raise SystemExit(f"unknown part: {part}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Bump SlimTrack product version")
    parser.add_argument("part", nargs="?", choices=("major", "minor", "patch"))
    parser.add_argument("--set", dest="explicit", help="set an explicit SemVer value")
    parser.add_argument("--dry-run", action="store_true", help="print the change only")
    args = parser.parse_args()

    if not args.part and not args.explicit:
        parser.error("pass major|minor|patch or --set VERSION")
    if args.part and args.explicit:
        parser.error("use either a part or --set, not both")

    text = VERSION_FILE.read_text(encoding="utf-8")
    current = read_version(text)
    if args.explicit:
        parse(args.explicit)  # validate
        target = args.explicit
    else:
        target = bump(current, args.part)

    if target == current:
        print(f"version already {current}; nothing to do")
        return 0

    updated = VERSION_RE.sub(
        lambda match: f'{match.group("indent")}__version__ = "{target}"',
        text,
        count=1,
    )
    if updated == text:
        raise SystemExit("version replacement produced no change")

    print(f"{current} -> {target}")
    if args.dry_run:
        return 0

    VERSION_FILE.write_text(updated, encoding="utf-8", newline="")
    print(f"updated {VERSION_FILE.relative_to(ROOT)}")
    print("next: add CHANGELOG.md entry, run tests, build image, tag the release")
    return 0


if __name__ == "__main__":
    sys.exit(main())

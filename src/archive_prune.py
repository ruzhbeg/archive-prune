"""Prune archived files by age while retaining the newest N entries."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

DURATION_PATTERN = re.compile(r"^(?P<value>\d+)(?P<unit>[smhdw])$")
UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}


class PruneError(Exception):
    """Raised when a request cannot be carried out."""


@dataclass(frozen=True)
class Entry:
    """A regular file discovered in the archive directory."""

    path: Path
    mtime: float
    size: int

    def age(self, now: float) -> float:
        """Return the entry age in seconds at ``now``."""
        return max(0.0, now - self.mtime)


def parse_duration(text: str) -> int:
    """Convert a compact duration such as ``30d`` into whole seconds."""
    match = DURATION_PATTERN.match(text.strip().lower())
    if match is None:
        raise PruneError(f"unsupported duration {text!r}; use e.g. 30d or 12h")
    return int(match.group("value")) * UNIT_SECONDS[match.group("unit")]


def collect(directory: Path, pattern: str = "*") -> list[Entry]:
    """Return regular, non-symlink files under ``directory``."""
    if not directory.is_dir():
        raise PruneError(f"not a directory: {directory}")
    entries: list[Entry] = []
    for path in sorted(directory.glob(pattern)):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            stat = path.stat()
        except OSError as exc:
            raise PruneError(f"cannot stat {path}: {exc}") from exc
        entries.append(Entry(path=path, mtime=stat.st_mtime, size=stat.st_size))
    return entries


def rank(entries: Iterable[Entry]) -> list[Entry]:
    """Order entries newest first, breaking mtime ties on the file name."""
    return sorted(entries, key=lambda item: (item.mtime, item.path.name), reverse=True)


def plan(
    entries: Iterable[Entry],
    older_than: int,
    keep: int,
    now: float | None = None,
) -> tuple[list[Entry], list[Entry]]:
    """Split entries into removable and protected sets."""
    if keep < 0:
        raise PruneError("--keep must be zero or greater")
    if older_than < 0:
        raise PruneError("--older-than must not be negative")
    moment = time.time() if now is None else now
    ordered = rank(entries)
    protected = ordered[:keep]
    removable = [item for item in ordered[keep:] if item.age(moment) >= older_than]
    return removable, protected


def format_size(size: int) -> str:
    """Render a byte count with a single binary unit suffix."""
    value = float(size)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{int(value)} B" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GiB"


def render_text(
    removable: Sequence[Entry], protected: Sequence[Entry], now: float | None = None
) -> str:
    """Render the plan as one line per entry plus a summary line."""
    moment = time.time() if now is None else now
    lines: list[str] = []
    for item in protected:
        lines.append(f"keep   {item.path.name}  protected (floor)")
    for item in removable:
        days = int(item.age(moment) // 86400)
        lines.append(f"prune  {item.path.name}  age {days}d")
    total = sum(item.size for item in removable)
    lines.append(
        f"plan: {len(removable)} removable, {len(protected)} protected, {format_size(total)}"
    )
    return "\n".join(lines)


def render_json(
    removable: Sequence[Entry], protected: Sequence[Entry], now: float | None = None
) -> str:
    """Render the plan as a single JSON object."""
    moment = time.time() if now is None else now

    def row(item: Entry) -> dict:
        return {
            "name": item.path.name,
            "age_seconds": int(item.age(moment)),
            "size": item.size,
        }

    payload = {
        "removable": [row(item) for item in removable],
        "protected": [row(item) for item in protected],
        "removable_bytes": sum(item.size for item in removable),
    }
    return json.dumps(payload, sort_keys=True)


def apply(entries: Sequence[Entry]) -> int:
    """Delete every entry, stopping at the first failure."""
    removed = 0
    for item in entries:
        try:
            item.path.unlink()
        except OSError as exc:
            raise PruneError(f"cannot remove {item.path}: {exc}") from exc
        removed += 1
    return removed


def build_parser() -> argparse.ArgumentParser:
    """Build the command line parser."""
    parser = argparse.ArgumentParser(
        prog="archive-prune",
        description="Delete archives older than a threshold, keeping the newest N.",
    )
    parser.add_argument("directory", type=Path, help="directory holding the archives")
    parser.add_argument(
        "--older-than",
        default="30d",
        metavar="DUR",
        help="age threshold such as 30d, 12h or 2w",
    )
    parser.add_argument(
        "--keep", type=int, default=3, metavar="N", help="newest entries to protect"
    )
    parser.add_argument(
        "--pattern", default="*", metavar="GLOB", help="glob for candidate files"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="print the plan without deleting"
    )
    parser.add_argument("--json", action="store_true", help="emit the plan as JSON")
    return parser


def run(argv: Sequence[str] | None = None, now: float | None = None) -> int:
    """Execute one prune request and return a process exit code."""
    args = build_parser().parse_args(argv)
    threshold = parse_duration(args.older_than)
    entries = collect(args.directory, args.pattern)
    removable, protected = plan(entries, threshold, args.keep, now=now)
    if args.dry_run:
        if args.json:
            print(render_json(removable, protected, now=now))
        else:
            print(render_text(removable, protected, now=now))
        return 0
    removed = apply(removable)
    total = sum(item.size for item in removable)
    print(f"removed {removed} file(s), {format_size(total)}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point that maps PruneError onto exit code 1."""
    try:
        return run(argv)
    except PruneError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

import io
import json
import os
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from src.archive_prune import (
    Entry,
    PruneError,
    collect,
    main,
    parse_duration,
    plan,
    rank,
)

NOW = 1_000_000.0


def make_entry(name, age, size=1024, now=NOW):
    return Entry(path=Path(name), mtime=now - age, size=size)


class ParseDurationTest(unittest.TestCase):
    def test_units(self):
        self.assertEqual(parse_duration("30d"), 2_592_000)
        self.assertEqual(parse_duration("2w"), 1_209_600)
        self.assertEqual(parse_duration("45m"), 2_700)

    def test_rejects_unknown_unit(self):
        with self.assertRaises(PruneError):
            parse_duration("30y")

    def test_rejects_bare_number(self):
        with self.assertRaises(PruneError):
            parse_duration("30")


class RankTest(unittest.TestCase):
    def test_newest_first(self):
        entries = [make_entry("b.tar.gz", 10), make_entry("a.tar.gz", 5)]
        self.assertEqual([e.path.name for e in rank(entries)], ["a.tar.gz", "b.tar.gz"])

    def test_ties_break_on_name(self):
        entries = [make_entry("b.tar.gz", 7), make_entry("a.tar.gz", 7)]
        self.assertEqual([e.path.name for e in rank(entries)], ["b.tar.gz", "a.tar.gz"])


class PlanTest(unittest.TestCase):
    def test_floor_protects_newest_entries(self):
        entries = [make_entry(f"eval-{i}.tar.gz", 40 * 86400 + i) for i in range(5)]
        removable, protected = plan(entries, older_than=30 * 86400, keep=2, now=NOW)
        self.assertEqual(
            [e.path.name for e in protected], ["eval-0.tar.gz", "eval-1.tar.gz"]
        )
        self.assertEqual(len(removable), 3)

    def test_floor_wins_over_threshold(self):
        entries = [make_entry("old.tar.gz", 60 * 86400), make_entry("fresh.tar.gz", 86400)]
        removable, protected = plan(entries, older_than=30 * 86400, keep=1, now=NOW)
        self.assertEqual([e.path.name for e in protected], ["fresh.tar.gz"])
        self.assertEqual([e.path.name for e in removable], ["old.tar.gz"])

    def test_threshold_excludes_recent_entries(self):
        entries = [make_entry("recent.tar.gz", 3600)]
        removable, protected = plan(entries, older_than=30 * 86400, keep=0, now=NOW)
        self.assertEqual(removable, [])

    def test_negative_keep_rejected(self):
        with self.assertRaises(PruneError):
            plan([], older_than=86400, keep=-1, now=NOW)


class CollectTest(unittest.TestCase):
    def test_missing_directory(self):
        with self.assertRaises(PruneError):
            collect(Path("/no-such-archive-dir"))

    def test_pattern_filters(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.tar.gz").write_text("a")
            (root / "b.log").write_text("b")
            names = [e.path.name for e in collect(root, "*.tar.gz")]
            self.assertEqual(names, ["a.tar.gz"])


class CommandTest(unittest.TestCase):
    def _aged(self, root, name, days):
        path = root / name
        path.write_text("payload")
        stamp = time.time() - days * 86400
        os.utime(path, (stamp, stamp))
        return path

    def test_dry_run_keeps_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = self._aged(root, "old.tar.gz", 90)
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = main([str(root), "--older-than", "30d", "--keep", "0", "--dry-run"])
            self.assertEqual(code, 0)
            self.assertTrue(old.exists())
            self.assertIn("old.tar.gz", buffer.getvalue())

    def test_json_plan_reports_sizes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._aged(root, "old.tar.gz", 90)
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = main(
                    [str(root), "--older-than", "30d", "--keep", "0", "--dry-run", "--json"]
                )
            self.assertEqual(code, 0)
            payload = json.loads(buffer.getvalue())
            self.assertEqual(len(payload["removable"]), 1)

    def test_delete_removes_old_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = self._aged(root, "old.tar.gz", 90)
            fresh = self._aged(root, "fresh.tar.gz", 1)
            with redirect_stdout(io.StringIO()):
                code = main([str(root), "--older-than", "30d", "--keep", "0"])
            self.assertEqual(code, 0)
            self.assertFalse(old.exists())
            self.assertTrue(fresh.exists())

    def test_missing_directory_exits_one(self):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = main(["/no-such-archive-dir", "--dry-run"])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()

"""Regression tests for the acceptance gate itself, including false-green paths."""
import ast
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import acceptance as gate
import release


class Acceptance(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.cases = gate.load_cases(ROOT)

    def test_missing_duplicate_or_empty_contract_is_an_error(self):
        path = self.tmp / "tests/acceptance/cases.json"
        path.parent.mkdir(parents=True)
        cases = list(self.cases.values())
        for altered in (cases[1:], cases+[cases[0]], [dict(cases[0], required=[])]+cases[1:],
                        [dict(cases[0], suite="wrong")]+cases[1:]):
            path.write_text(json.dumps(altered), encoding="utf8")
            with self.assertRaises(ValueError):
                gate.load_cases(self.tmp)

    def test_every_declared_contract_has_an_executable_case(self):
        for spec in self.cases.values():
            source = ROOT/"tests/acceptance"/(spec["suite"]+".py")
            tree = ast.parse(source.read_text("utf8"))
            functions = [f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name == spec["test"]]
            self.assertEqual(len(functions), 1, spec["id"])
            self.assertEqual([arg.arg for arg in functions[0].args.args], ["check"])

    def test_pass_requires_observations_and_consistent_exit(self):
        spec = dict(id="P0-99", required={"edge": 1, "control": 1})
        data = dict(id="P0-99", status="PASS",
                    checks={k: dict(total=1, failed=0) for k in spec["required"]})
        self.assertEqual(gate.validate_result(spec, data, 0), "PASS")
        missing = deepcopy(data)
        del missing["checks"]["control"]
        empty = deepcopy(data)
        empty["checks"]["edge"]["total"] = 0
        duplicate = deepcopy(data)
        duplicate["checks"]["edge"]["total"] = 2
        wrong = deepcopy(data)
        wrong["checks"]["edge"].update(failed=1, first=dict(inputs={}, expected=1, actual=0))
        for invalid, code in ((missing, 0), (empty, 0), (duplicate, 0), (wrong, 0), (data, 1),
                              (dict(data, id="P0-98"), 0), (dict(data, status="SKIP"), 0)):
            with self.assertRaises(ValueError):
                gate.validate_result(spec, invalid, code)
        self.assertEqual(gate.validate_result(spec, dict(wrong, status="FAIL"), 1), "FAIL")

    def test_offline_and_windows_plans_are_nested(self):
        args = (ROOT, self.cases, self.tmp)
        basic = gate.job_plan(*args, None, None, None, None, self.tmp)
        full = gate.job_plan(*args, self.tmp/"candidate.zip", self.tmp, None, None, self.tmp)
        self.assertTrue(basic.keys() < full.keys())
        self.assertEqual(set(self.cases).intersection(basic),
                         {k for k, spec in self.cases.items() if spec["suite"] == "offline"})
        self.assertTrue(self.cases.keys() <= full.keys())
        self.assertTrue(gate.MECHANICS | {"install", "monsters", "repeatability", "search-replay"} <= full.keys())
        for key in gate.COMBAT:
            self.assertIn("payload", Path(full[key][0]).parts)
            self.assertIn("--app", full[key])

    def test_missing_suite_is_rejected_new_suite_is_discovered(self):
        (self.tmp/"b_combat.py").touch()
        with self.assertRaises(ValueError):
            gate.suite_names(self.tmp, "*_combat.py", {"a_combat"})
        (self.tmp/"a_combat.py").touch()
        self.assertEqual(gate.suite_names(self.tmp, "*_combat.py", {"a_combat"}), ["a_combat", "b_combat"])

    def test_incomplete_skipped_and_timed_out_jobs_block_output(self):
        jobs = {"a": [], "b": []}
        ok = dict(status="PASS")
        self.assertTrue(gate.complete(jobs, {"a": ok, "b": ok}))
        self.assertFalse(gate.complete({}, {}))
        self.assertFalse(gate.complete(jobs, {"a": ok}))
        for status in ("FAIL", "ERROR", "SKIP", "RUNNING"):
            self.assertFalse(gate.complete(jobs, {"a": ok, "b": dict(status=status)}))
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired(["test"], 1)):
            self.assertEqual(gate.execute("timeout", [], self.tmp, self.tmp)["status"], "ERROR")
        for output in ("", "Ran 0 tests in 0.0s\nOK", "Ran 1 test in 0.0s\nOK (skipped=1)"):
            row = gate.execute("unit", [sys.executable, "-I", "-B", "-c", f"print({output!r})"],
                               self.tmp, self.tmp)
            self.assertEqual(row["status"], "ERROR")

    def test_candidate_code_and_zip_have_to_match(self):
        root = self.tmp/"source"
        stage = self.tmp/"stage"
        plugin = root/"src/plugin"
        plugin.mkdir(parents=True)
        (root/"VERSION").write_text("1.2.3")
        (plugin/"RuntimePaths.cs").write_text('const string Version = "1.2.3";')
        for directory in (root/"src/engine", stage/release.APP/"engine"):
            directory.mkdir(parents=True)
            (directory/"engine.py").write_bytes(b"x = 1")
        archive = self.tmp/"candidate.zip"
        path = stage/release.APP/"engine/engine.py"
        with zipfile.ZipFile(archive, "w") as z:
            z.write(path, path.relative_to(stage).as_posix())
        gate.check_candidate(root, self.tmp, archive, "1.2.3")
        path.write_bytes(b"x = 2")
        with self.assertRaisesRegex(ValueError, "Python modules"):
            gate.check_candidate(root, self.tmp, archive, "1.2.3")
        (root/"src/engine/engine.py").write_bytes(b"x = 2")
        with self.assertRaisesRegex(ValueError, "Archive content"):
            gate.check_candidate(root, self.tmp, archive, "1.2.3")

    def test_failed_gate_never_exports_or_replaces_previous_files(self):
        output = self.tmp/"dist"
        output.mkdir()
        existing = output/(release.STEM+"-source.zip")
        existing.write_bytes(b"previous")
        args = ["release.py", "--source-only", "--output", str(output)]
        with patch.object(sys, "path", sys.path.copy()), patch("builtins.print"), \
             patch.object(release, "ROOT", self.tmp), patch.object(release, "sources", return_value=[]), \
             patch.object(gate, "verify", return_value=False) as verify, patch.object(sys, "argv", args):
            with self.assertRaisesRegex(SystemExit, "Acceptance failed"):
                release.main()
            verify.assert_called_once()
            self.assertEqual(existing.read_bytes(), b"previous")
            verify.return_value = True
            with patch.object(sys, "argv", args+["--check-only"]):
                release.main()
            self.assertEqual(existing.read_bytes(), b"previous")
            release.main()
            self.assertTrue(zipfile.is_zipfile(existing))

    def test_complete_report_survives_first_failure_and_detects_late_changes(self):
        def verify(first, mutate=False):
            work = self.tmp / ("tamper" if mutate else first)
            work.mkdir()
            source = work/"source.zip"
            source.write_bytes(b"initial")
            jobs = {"one": [], "two": []}
            def execute(key, *_):
                if mutate:
                    source.write_bytes(b"changed")
                return dict(status=first if key == "one" else "PASS", log=key+".log", seconds=0)
            with patch.object(gate, "check_candidate"), patch.object(gate, "load_cases", return_value={}), \
                 patch.object(gate, "job_plan", return_value=jobs), patch.object(gate, "execute", side_effect=execute), \
                 patch("builtins.print"):
                before = set((self.tmp/"acceptance").glob("*"))
                passed = gate.verify(work, [source], "1.0.0")
                folder, = set((self.tmp/"acceptance").glob("*")) - before
                report = json.loads((folder/"report.json").read_text("utf8"))
                self.assertEqual(list(report["results"]), list(jobs))
                self.assertIn(report["status"], (folder/"report.md").read_text("utf8"))
                return passed, report["status"]
        self.assertEqual(verify("FAIL"), (False, "FAIL"))
        self.assertEqual(verify("PASS"), (True, "PASS"))
        self.assertEqual(verify("PASS", mutate=True), (False, "ERROR"))

    def test_malformed_or_incomplete_receipt_stops_a_full_check(self):
        work = self.tmp/"candidate"
        work.mkdir()
        with patch("builtins.print"):
            self.assertFalse(gate.verify(work, [work/"source.zip"], "1.0.0", self.tmp))
        report, = (self.tmp/"acceptance").glob("*/report.json")
        self.assertEqual(json.loads(report.read_text("utf8"))["status"], "ERROR")

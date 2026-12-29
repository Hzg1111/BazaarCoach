"""Run one data-backed contract in an isolated Python process."""
import argparse
import importlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from acceptance import load_cases, validate_result


class Evidence:
    """Report every property, with the first counterexample for each one."""
    def __init__(self):
        self.checks = {}

    def equal(self, name, actual, expected, **inputs):
        check = self.checks.setdefault(name, dict(total=0, failed=0))
        check["total"] += 1
        if type(actual) is not type(expected) or actual != expected:
            check["failed"] += 1
            check.setdefault("first", dict(inputs=inputs, expected=expected, actual=actual))

    def result(self, spec):
        failed = any(check["failed"] for check in self.checks.values())
        result = dict(id=spec["id"], status="FAIL" if failed else "PASS", checks=self.checks)
        validate_result(spec, result, int(failed))
        return result


def main():
    cases = load_cases(ROOT)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("case", choices=cases)
    cli.add_argument("--game", type=Path)
    cli.add_argument("--app", type=Path, help="Candidate payload/BepInEx/BazaarCoach")
    args = cli.parse_args()
    spec = cases[args.case]
    combat = spec["suite"] == "combat"
    if combat and not (args.game and args.app):
        cli.error("combat contracts require both --game and --app")
    engine = args.app.resolve() / "engine" if combat else ROOT / "src/engine"
    sys.path[:0] = [str(engine), str(HERE), str(ROOT / "tests")]
    module = importlib.import_module(spec["suite"])
    check = Evidence()
    if combat:
        module.configure(args.game.resolve(), args.app.resolve())
    getattr(module, spec["test"])(check)
    result = check.result(spec)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())

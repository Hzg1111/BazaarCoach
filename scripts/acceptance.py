"""Shared offline and Windows package checks. Called before release.publish()."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import zipfile


# A renamed/missing critical test must not turn an incomplete run green.
OFFLINE = {"P0-02", "P0-04", "P0-08"}
COMBAT = {"P0-01", "P0-03", "P0-05", "P0-06", "P0-07"}
PLUGIN = {"test", "test_snapshot", "test_size", "test_hud", "test_transport", "test_update_install",
          "test_install_transaction"}
MECHANICS = {k + "_combat" for k in (
    "ammo", "aura_order", "control", "count", "destruction", "freeze_trigger",
    "opponent_health", "placement", "review", "stash", "tag", "timeline", "timing", "transform")}


def load_cases(root):
    cases = {}
    targets = set()
    for entry in json.loads((root / "tests/acceptance/cases.json").read_text("utf8")):
        for key in ("id", "suite", "test", "evidence", "given", "when", "then"):
            if not isinstance(entry.get(key), str) or not entry[key].strip():
                raise ValueError(f"Invalid contract field: {key}")
        key = entry["id"]
        if not re.fullmatch(r"P0-[0-9]{2,}", key) or key in cases:
            raise ValueError(f"Duplicate or invalid contract ID: {key}")
        target = entry["suite"], entry["test"]
        if (target[0] not in {"offline", "combat"} or not re.fullmatch("[a-z][a-z0-9_]*", target[1])
                or target in targets):
            raise ValueError(f"Duplicate or invalid test: {target}")
        required = entry.get("required")
        if (not isinstance(required, dict) or not required
                or not all(k.strip() and type(n) is int and n > 0 for k, n in required.items())):
            raise ValueError(f"Invalid required observations: {key}")
        targets.add(target)
        cases[key] = entry
    for scope, expected in (("offline", OFFLINE), ("combat", COMBAT)):
        missing = expected - {k for k, case in cases.items() if case["suite"] == scope}
        if missing:
            raise ValueError(f"Missing {scope} contracts: {sorted(missing)}")
    return cases


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def validate_result(case, data, code):
    if data.get("id") != case["id"] or not isinstance(data.get("checks"), dict):
        raise ValueError("No matching contract result")
    checks = data["checks"]
    observed = {k: v["total"] for k, v in checks.items()}
    if observed != case["required"]:
        raise ValueError(f"Observation counts differ from the contract: {observed}")
    failed = False
    for name, row in checks.items():
        total, errors = row["total"], row["failed"]
        if type(total) is not int or type(errors) is not int or total < 1 or not 0 <= errors <= total:
            raise ValueError(f"Invalid observation count: {name}")
        if errors:
            failed = True
            if not {"inputs", "expected", "actual"} <= row["first"].keys():
                raise ValueError(f"Missing counterexample: {name}")
    status = "FAIL" if failed else "PASS"
    if data.get("status") != status or code != int(failed):
        raise ValueError("Exit code, status and observations disagree")
    return status


def suite_names(directory, pattern, required):
    names = {p.stem for p in directory.glob(pattern)}
    if required - names:
        raise ValueError(f"Required suites missing: {sorted(required-names)}")
    return sorted(names)


def job_plan(root, cases, tmp, binary, game, upgrade, reference, report):
    tests = root / "tests"
    py = [sys.executable, "-I", "-B", "-u", "-X", "utf8"]
    shell = ["pwsh", "-NoLogo", "-NoProfile", "-NonInteractive"]
    jobs = {"unit": [*py, "-m", "unittest", "discover", "-s", "tests/engine", "-v"],
            "installer-syntax": [*shell, "-Command",
                "$e=$null; $p=(Resolve-Path -LiteralPath 'scripts/installer/setup.ps1').Path; "
                "$null=[Management.Automation.Language.Parser]::ParseFile($p,[ref]$null,[ref]$e); "
                "if($e){throw ($e | Out-String)}; Write-Output 'PASS'"]}
    for name in suite_names(tests/"plugin", "test*.ps1", PLUGIN):
        ps = shell if name != "test_install_transaction" else [
            "powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass"]
        extra = ["-Python", sys.executable] if name in ("test_hud", "test_transport", "test_snapshot") else []
        jobs["plugin-"+name] = [*ps, "-File", tests/"plugin"/(name+".ps1"), *extra]
    for key, case in cases.items():
        if case["suite"] == "offline":
            jobs[key] = [*py, tests/"acceptance/run_case.py", key]
    mechanics = suite_names(tests, "*_combat.py", MECHANICS)
    if binary is None:
        return jobs

    app = tmp / "stage/payload/BepInEx/BazaarCoach"
    dll = app / "engine/battle/CoachBattle.dll"
    runtime = [app/"runtime/python/python.exe", "-I", "-B", "-u", "-X", "utf8"]
    for key, case in cases.items():
        if case["suite"] == "combat":
            jobs[key] = [*runtime, tests/"acceptance/run_case.py", key, "--game", game, "--app", app]
    # Some original tests import timing_combat or release_smoke by name.
    # Isolate from user site packages and insert only this candidate's tests.
    launch = [*runtime, "-c",
              "import runpy,sys; sys.argv.pop(0); sys.path.insert(0,'tests'); "
              "runpy.run_path(sys.argv[0],run_name='__main__')"]
    for name in mechanics:
        worker = [] if name == "review_combat" else ["--worker", dll]
        jobs[name] = [*launch, tests/(name+".py"), "--game", game, "--app", app, *worker]
    parity = [*launch, tests/"engine_parity.py", "--game", game, "--after", dll,
              "--pwsh", app/"runtime/pwsh/pwsh.exe"]
    jobs["repeatability"] = [*parity, "--repeat"]
    jobs["search-replay"] = [*launch, tests/"replay_compare.py", "--synthetic", "--limit", "512",
                             "--game", game, "--worker", dll, "--pwsh", app/"runtime/pwsh/pwsh.exe"]
    if reference:
        jobs["baseline-parity"] = [*parity, "--before", reference.resolve()]
    jobs["monsters"] = [*launch, tests/"monster_audit.py", "--game", game, "--app", app,
                        "--samples", "64", "--stress", "--json", report/"monsters.json"]
    smoke = [*runtime, tests/"release_smoke.py", "--game", game, "--zip", binary]
    jobs["install"] = smoke
    if upgrade:
        jobs["upgrade"] = [*smoke, "--upgrade-from", upgrade.resolve()]
    return jobs


def execute(key, command, root, folder, contract=None):
    log = folder / (key+".log")
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("COACH_LAB_", "PYTHONPATH", "PYTHONHOME", "PYTHONOPTIMIZE"))}
    env.update(POWERSHELL_TELEMETRY_OPTOUT="1", POWERSHELL_UPDATECHECK="Off")
    start = time.monotonic()
    row = dict(status="ERROR", log=log.name)
    try:
        with log.open("wb") as out:
            proc = subprocess.run(command, cwd=root, stdin=subprocess.DEVNULL,
                                  stdout=out, stderr=subprocess.STDOUT, env=env,
                                  timeout=600 if key in {"monsters", "install", "upgrade"} else 240,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        row["exit"] = proc.returncode
        text = log.read_text(encoding="utf8", errors="replace").strip()
        if not text:
            raise ValueError("Empty test log")
        if contract:
            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Missing contract result: {text.splitlines()[-1][:170]}") from exc
            row["status"] = validate_result(contract, data, proc.returncode)
            row["checks"] = data["checks"]
        elif proc.returncode:
            row.update(status="FAIL", detail=text.splitlines()[-1][:240])
        elif key == "unit":
            count = re.search(r"^Ran (\d+) tests? in ", text, re.MULTILINE)
            if not count or int(count[1]) < 1 or text.splitlines()[-1] != "OK":
                raise ValueError("Missing, skipped or incomplete unit tests")
            row.update(status="PASS", tests=int(count[1]))
        elif key == "monsters":
            stats = json.loads((folder/"monsters.json").read_text("utf8"))
            groups = ("status", "weapons", "survival")
            expected = (stats["scheduled_days"] + stats["extra"]) * 64
            if (stats["samples"] != 64 or stats["unverified"] or expected <= 0 or
                    any(stats["profiles"][k] != expected or sorted(stats["stress"][k].values()) != [512]*3
                        for k in groups)):
                raise ValueError("Incomplete monster audit")
            row.update(status="PASS", profiles=stats["profiles"], stress=stats["stress"],
                       warnings=stats["warnings"])
        else:
            row.update(status="PASS")
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.TimeoutExpired) as exc:
        row.update(status="ERROR", detail=f"{type(exc).__name__}: {str(exc)[:220]}")
    row["seconds"] = round(time.monotonic()-start, 3)
    return row


def check_candidate(root, tmp, binary, version):
    if (root/"VERSION").read_text("utf8").strip() != version:
        raise ValueError("Source version mismatch")
    if f'const string Version = "{version}";' not in (root/"src/plugin/RuntimePaths.cs").read_text("utf8"):
        raise ValueError("Plugin version mismatch")
    if not binary:
        return
    stage = tmp/"stage"
    engine = stage/"payload/BepInEx/BazaarCoach/engine"
    def modules(path):
        return {p.name: digest(p) for p in path.glob("*.py")}
    bundled = modules(engine)
    if not bundled or modules(root/"src/engine") != bundled:
        raise ValueError("Packaged Python modules differ from the candidate source ZIP")
    # Verify the temporary tree used by the probes against every member of
    # the actual Windows archive. Smoke tests install from that ZIP separately.
    files = {f.relative_to(stage).as_posix(): f for f in stage.rglob("*") if f.is_file()}
    with zipfile.ZipFile(binary) as z:
        if len(z.namelist()) != len(files) or set(z.namelist()) != files.keys():
            raise ValueError("Archive membership mismatch")
        for name, path in files.items():
            with z.open(name) as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest(path):
                    raise ValueError(f"Archive content mismatch: {name}")


def complete(jobs, results):
    return bool(jobs) and jobs.keys() == results.keys() and all(
        item["status"] == "PASS" for item in results.values())


def save(report, data):
    tmp = report / "report.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf8")
    tmp.replace(report/"report.json")
    rows = data["results"]
    failed = [k for k, row in rows.items() if row["status"] != "PASS"]
    summary = [f"# BazaarCoach {data['version']} · {data['profile']} · {data['status']}", "",
               f"已完成 {len(rows)}/{len(data['plan'])} 组，通过 {len(rows)-len(failed)} 组，未通过 {len(failed)} 组。"]
    if failed:
        summary.append("未通过的检查为 " + "、".join(failed) + "。")
    if data["deferred"]:
        summary.append("本次范围外的战斗契约为 " + "、".join(data["deferred"]) + "。离线通过不能代替发版验收。")
    if data["profile"] == "windows":
        omitted = [name for name in ("upgrade", "baseline-parity") if name not in data["plan"]]
        if omitted:
            summary.append("未指定的附加对照为 " + "、".join(omitted) + "。")
        summary.append("本报告只含自动检查。实机交互、帧率与服务器回放需另行核对。")
    if "error" in data:
        summary.append(f"\n运行错误 `{data['error']}`")
    summary.extend(["", "| 检查 | 结果 | 耗时（秒） | 明细 |", "| --- | --- | ---: | --- |"])
    for key, row in rows.items():
        detail = data["contracts"].get(key, {}).get("evidence", "")
        if "tests" in row:
            detail = f"{row['tests']} 项单测"
        if "profiles" in row:
            total = sum(row["profiles"].values()) + sum(sum(v.values()) for v in row["stress"].values())
            detail = f"{total:,} 场常规及压力测试，{len(row['warnings'])} 项提示"
        if "checks" in row:
            checks = row["checks"]
            detail += f" · {sum(c['failed'] for c in checks.values())}/{sum(c['total'] for c in checks.values())} 条断言失败"
        summary.append(f"| [{key}]({row['log']}) | {row['status']} | {row['seconds']} | {detail} |")
    for key in failed:
        row = rows[key]
        spec = data["contracts"].get(key)
        summary.extend(["", f"## {key} · {row['status']}", ""])
        if spec:
            summary += [spec["given"]+"。"+spec["when"]+"。", "", "**验收条件**　"+spec["then"]+"。", ""]
        if row.get("detail"):
            summary.append(row["detail"])
        for label, check in row.get("checks", {}).items():
            if check["failed"]:
                example = check["first"]
                fmt = lambda x: json.dumps(x, ensure_ascii=False, separators=(",", ":"))
                summary.append(f"- **{label}**　{check['failed']}/{check['total']} 条失败。"
                               f"首例输入 `{fmt(example['inputs'])}`，预期 `{fmt(example['expected'])}`，"
                               f"实际 `{fmt(example['actual'])}`。")
    summary.extend(["", "## 本次输入", ""])
    for name, sha in data["sha256"].items():
        summary.append(f"- {name}　`{sha}`")
    (report/"report.md").write_text("\n".join(summary)+"\n", encoding="utf8")


def verify(tmp, outputs, version, game=None, *, upgrade=None, reference=None):
    """Only consume internally built archives. Leave all diagnostics outside dist."""
    dest = tmp.parent/"acceptance"
    dest.mkdir(exist_ok=True)
    report = Path(tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"), dir=dest))
    print("Acceptance:", report, flush=True)
    data = dict(schema=1, version=version, profile="windows" if game else "offline",
                started=datetime.now(timezone.utc).isoformat(), status="RUNNING",
                sha256={}, contracts={}, plan=[], results={}, deferred=[])
    try:
        if len(outputs) != (3 if game else 1):
            raise ValueError("Incomplete candidate")
        source = outputs[0]
        binary = outputs[1] if game else None
        inputs = {p.name: p for p in outputs}
        if game:
            inputs["GameData.db.zip"] = game/"TheBazaar_Data/StreamingAssets/GameData.db.zip"
            inputs["BazaarGameShared.dll"] = game/"TheBazaar_Data/Managed/BazaarGameShared.dll"
            inputs["CoachBattle.dll"] = tmp/"stage/payload/BepInEx/BazaarCoach/engine/battle/CoachBattle.dll"
            inputs["BazaarCoach.dll"] = tmp/"stage/payload/BepInEx/plugins/BazaarCoach.dll"
        if upgrade:
            inputs["upgrade-from"] = upgrade
        if reference:
            inputs["compare-worker"] = reference
        data["sha256"] = {name: digest(path) for name, path in inputs.items()}
        if game:
            expected = "".join(f"{data['sha256'][name]}  {name}\n"
                               for name in sorted((source.name, binary.name)))
            if outputs[2].read_bytes() != expected.encode("utf8"):
                raise ValueError("Checksum file does not match both candidate archives")
        root = tmp/"verification/BazaarCoach"
        check_candidate(root, tmp, binary, version)
        cases = data["contracts"] = load_cases(root)
        jobs = job_plan(root, cases, tmp, binary, game, upgrade, reference, report)
        data["plan"] = list(jobs)
        data["deferred"] = [k for k in cases if k not in jobs]
        if any(game or cases[k]["suite"] == "offline" for k in data["deferred"]):
            raise ValueError("Incomplete contract plan")
        save(report, data)
        for key, cmd in jobs.items():
            row = execute(key, cmd, root, report, cases.get(key))
            data["results"][key] = row
            print(row["status"], key, row["seconds"], row.get("detail", ""), flush=True)
            save(report, data)
        if any(digest(path) != data["sha256"][name] for name, path in inputs.items()):
            raise ValueError("Candidate, game data or comparison input changed during verification")
        data["status"] = "PASS" if complete(jobs, data["results"]) else "FAIL"
        if any(item["status"] == "ERROR" for item in data["results"].values()):
            data["status"] = "ERROR"
    except Exception as exc:
        data.update(status="ERROR", error=f"{type(exc).__name__}: {exc}")
        print(data["error"], file=sys.stderr)
    data["finished"] = datetime.now(timezone.utc).isoformat()
    save(report, data)
    print(data["status"], report/"report.md", flush=True)
    return data["status"] == "PASS"

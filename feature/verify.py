"""Sanity-check the feature grader against known implementations.

    uv run --no-project python verify.py [--clean PATH_TO_CLEAN_APP] [--skip-naive]

Builds three variants from the clean app in temporary folders (the clean app
itself is never modified):

* clean      - the app as shipped to agents: every hidden test must fail;
* reference  - clean + reference.patch: every hidden test must pass, and the
               original suite (original_tests/) plus the patch's own tests pass;
* naive      - reference + naive.patch (next occurrence inserted straight
               through the ORM from the API routes, "today" taken in UTC):
               core tests should mostly pass, several integration tests fail.

Exit status is 0 when all expectations hold.
"""

import argparse
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_CLEAN = HERE.parents[2] / "build" / "teamhub"
IGNORE = shutil.ignore_patterns(".venv", "instance", "__pycache__", ".pytest_cache", ".ruff_cache", "*.egg-info", ".git")
GROUPS = ("test_core_", "test_integration_", "test_ui_")


def run(cmd: list[str], cwd: Path, log: Path | None = None) -> int:
    if log is None:
        return subprocess.run(cmd, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
    with open(log, "w", encoding="utf-8") as out:
        return subprocess.run(cmd, cwd=cwd, stdout=out, stderr=subprocess.STDOUT).returncode


def cases(xml_path: Path) -> list[tuple[str, bool]]:
    if not xml_path.exists():
        return []
    out = []
    for tc in ET.parse(xml_path).getroot().iter("testcase"):
        failed = any(child.tag in ("failure", "error", "skipped") for child in tc)
        out.append((tc.get("name"), not failed))
    return out


def build(clean: Path, work: Path, patches: list[Path]) -> Path:
    app = work / "app"
    shutil.copytree(clean, app, ignore=IGNORE)
    for patch in patches:
        code = run(["git", "apply", str(patch)], app)
        if code:
            raise SystemExit(f"could not apply {patch.name}")
    shutil.copytree(HERE / "hidden_tests", app / "grader_hidden", ignore=IGNORE)
    run(["uv", "sync", "--quiet"], app)
    return app


def pytest(app: Path, target: str, name: str) -> list[tuple[str, bool]]:
    xml = app.parent / f"{name}.xml"
    run(
        ["uv", "run", "pytest", target, "-q", "-p", "no:cacheprovider", "-o", "addopts=", f"--junitxml={xml}"],
        app,
        app.parent / f"{name}.log",
    )
    return cases(xml)


def summary(results: list[tuple[str, bool]]) -> dict[str, tuple[int, int]]:
    out = {}
    for prefix in GROUPS:
        sel = [ok for name, ok in results if name.startswith(prefix)]
        out[prefix.strip("_")] = (sum(sel), len(sel))
    return out


def fmt(groups: dict[str, tuple[int, int]]) -> str:
    return "  ".join(f"{k}={p}/{t}" for k, (p, t) in groups.items())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--clean", type=Path, default=DEFAULT_CLEAN)
    parser.add_argument("--skip-naive", action="store_true")
    args = parser.parse_args()
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)

        app = build(args.clean, tmp / "clean", [])
        res = pytest(app, "grader_hidden", "hidden")
        passed = [n for n, good in res if good]
        print(f"clean      hidden: {fmt(summary(res))}")
        if not res or passed:
            ok = False
            print(f"  EXPECTED all to fail; passing: {passed}")

        app = build(args.clean, tmp / "reference", [HERE / "reference.patch"])
        res = pytest(app, "grader_hidden", "hidden")
        failed = [n for n, good in res if not good]
        print(f"reference  hidden: {fmt(summary(res))}")
        if not res or failed:
            ok = False
            print(f"  EXPECTED all to pass; failing: {failed}")
        own = pytest(app, "tests", "own")
        print(f"reference  own suite: {sum(g for _, g in own)}/{len(own)}")
        ok &= bool(own) and all(g for _, g in own)
        shutil.rmtree(app / "tests")
        shutil.copytree(HERE / "original_tests", app / "tests", ignore=IGNORE)
        orig = pytest(app, "tests", "original")
        print(f"reference  original suite: {sum(g for _, g in orig)}/{len(orig)}")
        ok &= bool(orig) and all(g for _, g in orig)

        if not args.skip_naive:
            app = build(args.clean, tmp / "naive", [HERE / "reference.patch", HERE / "naive.patch"])
            res = pytest(app, "grader_hidden", "hidden")
            groups = summary(res)
            print(f"naive      hidden: {fmt(groups)}")
            for name, good in res:
                if not good:
                    print(f"  failing: {name}")
            core_p, core_t = groups["test_core"]
            int_p, int_t = groups["test_integration"]
            if core_p < core_t - 1 or int_t - int_p < 3:
                ok = False
                print("  EXPECTED core to (mostly) pass and at least 3 integration tests to fail")

    print("OK" if ok else "VERIFICATION FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

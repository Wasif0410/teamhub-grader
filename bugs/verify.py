"""Verify the planted bugs and hidden tests.

Usage (stdlib only, needs ``git`` and ``uv`` on PATH):

    uv run --no-project python verify.py <clean_app_dir> [--work <dir>] [--skip-visible]

Checks:
  1. clean app: all 30 bug tests and all regression tests pass
  2. buggy app (all patches): every bug test fails, every regression test passes
  3. independence: for each bug i, all patches except i applied -> test_bug_i passes
Also reports the app's own visible suite on clean and buggy (unless --skip-visible).
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
PATCHES = HERE / "patches"
HIDDEN = HERE / "hidden_tests"
VISIBLE = PATCHES / "visible_tests.patch"
IGNORE = shutil.ignore_patterns(".venv", ".git", "__pycache__", "instance", ".pytest_cache", ".ruff_cache")


def patch_files(patch: Path) -> list[str]:
    return re.findall(r"^\+\+\+ b/(\S+)", patch.read_text(encoding="utf-8"), flags=re.M)


def all_patches() -> list[Path]:
    return sorted(PATCHES.glob("bug_*.patch"))


class Work:
    def __init__(self, clean: Path, work: Path) -> None:
        self.clean = clean
        self.dir = work
        if work.exists():
            shutil.rmtree(work)
        shutil.copytree(clean, work, ignore=IGNORE)
        self.touched = sorted({f for p in [*all_patches(), VISIBLE] for f in patch_files(p)})
        self.env = {**os.environ, "PYTHONPATH": str(work)}

    def reset(self) -> None:
        for rel in self.touched:
            shutil.copyfile(self.clean / rel, self.dir / rel)

    def apply(self, patches: list[Path]) -> None:
        self.reset()
        for patch in patches:
            subprocess.run(["git", "apply", str(patch)], cwd=self.dir, check=True)

    def pytest(self, *args: str) -> dict[str, str]:
        xml = self.dir / "_report.xml"
        if xml.exists():
            xml.unlink()
        cmd = ["uv", "run", "--quiet", "--project", str(self.dir), "python", "-m", "pytest", "-q",
               "-p", "no:cacheprovider", f"--junitxml={xml}", *args]
        subprocess.run(cmd, cwd=self.dir, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        outcomes: dict[str, str] = {}
        if not xml.exists():
            return outcomes
        for case in ET.parse(xml).getroot().iter("testcase"):
            name = case.get("name", "")
            status = "passed"
            for child in case:
                if child.tag in ("failure", "error"):
                    status = "failed"
                elif child.tag == "skipped":
                    status = "skipped"
            outcomes[f"{case.get('classname')}::{name}"] = status
        return outcomes

    def hidden(self, *extra: str) -> dict[str, str]:
        return self.pytest(str(HIDDEN), *extra)


def split(outcomes: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    bugs = {k.split("::")[-1]: v for k, v in outcomes.items() if "test_bugs" in k}
    regression = {k.split("::")[-1]: v for k, v in outcomes.items() if "test_regression" in k}
    return bugs, regression


def summary(outcomes: dict[str, str]) -> str:
    failed = sum(1 for v in outcomes.values() if v != "passed")
    return f"{len(outcomes) - failed} passed, {failed} failed"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("clean", type=Path)
    parser.add_argument("--work", type=Path, default=Path(tempfile.gettempdir()) / "teamhub_verify")
    parser.add_argument("--skip-visible", action="store_true")
    args = parser.parse_args()
    clean = args.clean.resolve()
    patches = all_patches()
    assert len(patches) == 30, f"expected 30 patches, found {len(patches)}"
    work = Work(clean, args.work.resolve())
    ok = True

    print("== 1. clean app")
    work.reset()
    bugs, regression = split(work.hidden())
    print(f"   bug tests: {summary(bugs)}; regression: {summary(regression)}")
    if len(bugs) != 30 or any(v != "passed" for v in bugs.values()):
        ok = False
        print("   FAIL clean bug tests:", sorted(k for k, v in bugs.items() if v != "passed"))
    if not regression or any(v != "passed" for v in regression.values()):
        ok = False
        print("   FAIL clean regression:", sorted(k for k, v in regression.items() if v != "passed"))
    if not args.skip_visible:
        print(f"   visible suite: {summary(work.pytest('tests'))}")

    print("== 2. buggy app (all 30 patches + visible test deletions)")
    work.apply([*patches, VISIBLE])
    bugs, regression = split(work.hidden())
    print(f"   bug tests: {summary(bugs)}; regression: {summary(regression)}")
    still_passing = sorted(k for k, v in bugs.items() if v == "passed")
    if len(bugs) != 30 or still_passing:
        ok = False
        print("   FAIL bug tests passing on buggy app:", still_passing)
    if any(v != "passed" for v in regression.values()):
        ok = False
        print("   FAIL buggy regression:", sorted(k for k, v in regression.items() if v != "passed"))
    if not args.skip_visible:
        visible = work.pytest("tests")
        print(f"   visible suite: {summary(visible)}")
        for name, status in sorted(visible.items()):
            if status != "passed":
                print(f"     visible failing: {name}")

    print("== 3. independence (all patches except i -> test_bug_i passes)")
    for i, _patch in enumerate(patches, start=1):
        others = [p for j, p in enumerate(patches, start=1) if j != i]
        work.apply(others)
        bugs, _ = split(work.hidden("-k", f"test_bug_{i:02d}_"))
        status = list(bugs.values())
        good = status == ["passed"]
        ok &= good
        print(f"   bug {i:02d}: {'ok' if good else 'FAIL ' + str(bugs)}")

    work.reset()
    print("ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

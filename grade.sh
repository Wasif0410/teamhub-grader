#!/usr/bin/env bash
# Grade an agent's finished Teamhub repo with the hidden tests.
#
#   ./grade.sh bugs    <path-to-agent-repo> <run-label>   e.g. ./grade.sh bugs ~/study/bugs/fh-1 fh-1
#   ./grade.sh feature <path-to-agent-repo> <run-label>
#
# The agent's repo is copied to a temp folder first, so it is never modified.
# One line per run is appended to results.csv next to this script.
set -euo pipefail

TASK="${1:?usage: grade.sh bugs|feature <agent-repo> <run-label>}"
AGENT_REPO="$(cd "${2:?missing agent repo path}" && pwd)"
LABEL="${3:?missing run label}"
GRADER="$(cd "$(dirname "$0")" && pwd)"
RESULTS="$GRADER/results.csv"

case "$TASK" in
  bugs)    HIDDEN="$GRADER/bugs/hidden_tests" ;;
  feature) HIDDEN="$GRADER/feature/hidden_tests" ;;
  *) echo "task must be 'bugs' or 'feature'" >&2; exit 2 ;;
esac

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
echo "Copying $AGENT_REPO -> $WORK/app"
mkdir -p "$WORK/app"
tar --exclude=.venv --exclude=instance --exclude=.pytest_cache --exclude=__pycache__ \
    -cf - -C "$AGENT_REPO" . | tar -xf - -C "$WORK/app"
cp -r "$HIDDEN" "$WORK/app/grader_hidden"
rm -rf "$WORK/app/grader_hidden/__pycache__"

cd "$WORK/app"
uv sync --quiet

echo "Running hidden tests..."
uv run pytest grader_hidden -q -p no:cacheprovider -o addopts="" \
    --junitxml="$WORK/hidden.xml" > "$WORK/hidden.log" 2>&1 || true

ORIG_XML=""
if [ "$TASK" = "feature" ]; then
  # The clean app's original test suite must still pass against the agent's code.
  echo "Running the original test suite against the agent's code..."
  rm -rf tests && cp -r "$GRADER/feature/original_tests" tests
  uv run pytest tests -q -p no:cacheprovider -o addopts="" \
      --junitxml="$WORK/original.xml" > "$WORK/original.log" 2>&1 || true
  ORIG_XML="$WORK/original.xml"
fi

uv run python - "$TASK" "$LABEL" "$WORK/hidden.xml" "$ORIG_XML" "$RESULTS" <<'PY'
import csv, datetime, os, sys, xml.etree.ElementTree as ET
task, label, hidden_xml, orig_xml, results = sys.argv[1:6]

def cases(path):
    if not path or not os.path.exists(path):
        return []
    out = []
    for tc in ET.parse(path).getroot().iter("testcase"):
        failed = any(child.tag in ("failure", "error", "skipped") for child in tc)
        # classname is e.g. "grader_hidden.test_regression"; prefix it so file-based groups work too
        out.append((f"{tc.get('classname', '').split('.')[-1]}::{tc.get('name')}", not failed))
    return out

hidden = cases(hidden_xml)
def score(prefix):
    sel = [ok for name, ok in hidden
           if name.split("::")[-1].startswith(prefix) or name.split("::")[0].startswith(prefix)]
    return sum(sel), len(sel)

row = {"timestamp": datetime.datetime.now().isoformat(timespec="seconds"), "task": task, "run": label}
if task == "bugs":
    row["bugs_fixed"], row["bugs_total"] = score("test_bug_")
    row["regression_passed"], row["regression_total"] = score("test_regression")
    fixed = [name.split("::")[-1] for name, ok in hidden if name.split("::")[-1].startswith("test_bug_") and ok]
    row["detail"] = " ".join(n.split("_")[2] for n in fixed)
else:
    row["core_passed"], row["core_total"] = score("test_core_")
    row["integration_passed"], row["integration_total"] = score("test_integration_")
    row["ui_passed"], row["ui_total"] = score("test_ui_")
    orig = cases(orig_xml)
    row["original_suite_passed"], row["original_suite_total"] = sum(ok for _, ok in orig), len(orig)

fields = ["timestamp", "task", "run", "bugs_fixed", "bugs_total", "regression_passed", "regression_total",
          "core_passed", "core_total", "integration_passed", "integration_total", "ui_passed", "ui_total",
          "original_suite_passed", "original_suite_total", "detail"]
new = not os.path.exists(results)
with open(results, "a", newline="") as f:
    w = csv.DictWriter(f, fieldnames=fields)
    if new:
        w.writeheader()
    w.writerow(row)

print("\nRESULT")
for k, v in row.items():
    if k not in ("timestamp", "detail"):
        print(f"  {k}: {v}")
if task == "bugs":
    print(f"  fixed bug ids: {row['detail'] or '(none)'}")
print(f"\nAppended to {results}")
PY

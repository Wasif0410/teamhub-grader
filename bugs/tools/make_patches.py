"""Generate patches/bug_NN.patch from bugs_spec.py against a clean app copy.

Usage: uv run python make_patches.py <clean_app_dir> [<out_dir>]
"""

import difflib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bugs_spec import BUGS  # noqa: E402


def main() -> int:
    app = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent.parent / "patches"
    out.mkdir(parents=True, exist_ok=True)
    ok = True
    for bug_id, slug, _difficulty, rel, old, new in BUGS:
        path = app / rel
        text = path.read_bytes().decode("utf-8").replace("\r\n", "\n")
        olds, news = (old, new) if isinstance(old, list) else ([old], [new])
        buggy = text
        for o, nw in zip(olds, news, strict=True):
            n = buggy.count(o)
            if n != 1:
                print(f"bug {bug_id:02d} ({slug}): expected 1 match in {rel}, found {n}: {o!r}")
                ok = False
            buggy = buggy.replace(o, nw)
        diff = difflib.unified_diff(
            text.splitlines(keepends=True),
            buggy.splitlines(keepends=True),
            fromfile=f"a/{rel}",
            tofile=f"b/{rel}",
            n=3,
        )
        patch = f"diff --git a/{rel} b/{rel}\n" + "".join(diff)
        (out / f"bug_{bug_id:02d}.patch").write_bytes(patch.encode("utf-8"))
    print("ok" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

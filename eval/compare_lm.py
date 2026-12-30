"""Compare language-model binaries on recorded typing sessions.

Scores every aligned sentence word (decoded with its real previous-word context, which is where the
language model matters) and every isolated word, using the same calibration for each model.

    python eval/compare_lm.py --sessions data/sessions/s*.jsonl --lm old.binary new.binary
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

_EVAL_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _EVAL_DIR.parent
if str(_EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(_EVAL_DIR))

from fit_calibration import _DEFAULT_DYLIB, _DEFAULT_TRIE, _eval_samples, _load_session_samples
from keymonk_ctypes import KeymonkEngine


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sessions", type=Path, nargs="+", required=True)
    parser.add_argument("--lm", type=Path, nargs="+", required=True)
    parser.add_argument("--trie", type=Path, default=_DEFAULT_TRIE)
    parser.add_argument("--dylib", type=Path, default=_DEFAULT_DYLIB)
    parser.add_argument("--calibration", type=Path, default=None, help="calibration JSON; omit for none")
    parser.add_argument("--show-diffs", action="store_true", help="list words where the models disagree")
    args = parser.parse_args(argv)

    dx = dy = None
    sx = sy = 1.0
    if args.calibration:
        cal = json.loads(args.calibration.read_text(encoding="utf-8"))
        dx, dy = cal.get("dx_norm"), cal.get("dy_norm")
        sx, sy = float(cal.get("sigma_x_scale", 1.0)), float(cal.get("sigma_y_scale", 1.0))

    iso, sent = _load_session_samples(args.sessions)
    print(f"{len(sent)} sentence words (with context), {len(iso)} isolated words, from {len(args.sessions)} sessions")

    outcomes: dict[str, list[bool]] = {}
    for lm_path in args.lm:
        with KeymonkEngine(dylib_path=args.dylib) as eng:
            assert eng.load_trie(args.trie) == 1, f"Failed to load trie: {args.trie}"
            ok, _, err = eng.load_kenlm_lazy(0, lm_path)
            assert ok == 1, f"Failed to load LM {lm_path}: {err}"
            rs = _eval_samples(eng, sent, True, dx, dy, sx, sy)
            ri = _eval_samples(eng, iso, False, dx, dy, sx, sy)
            size_mb = lm_path.stat().st_size / (1024 * 1024)
            print(f"\n{lm_path.name} ({size_mb:.1f} MiB)")
            print(f"  sentence words: top1 {rs['top1']}/{rs['n']} ({rs['top1_pct']}%)  top3 {rs['top3_pct']}%  top5 {rs['top5_pct']}%")
            print(f"  isolated words: top1 {ri['top1']}/{ri['n']} ({ri['top1_pct']}%)  top3 {ri['top3_pct']}%")
            missed = {(t, g) for t, g, _ in rs["misses"]}
            outcomes[lm_path.name] = rs["misses"]

    if args.show_diffs and len(args.lm) == 2:
        a, b = (outcomes[p.name] for p in args.lm)
        sa = {(t, tuple(c)) for t, _, c in a}
        sb = {(t, tuple(c)) for t, _, c in b}
        ta, tb = [t for t, _, _ in a], [t for t, _, _ in b]
        print(f"\nMissed only by {args.lm[0].name}: {sorted(set(ta) - set(tb))}")
        print(f"Missed only by {args.lm[1].name}: {sorted(set(tb) - set(ta))}")
        print(f"{args.lm[1].name} misses (target -> got): {[(t, g) for t, g, _ in b][:60]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Fit empirical-Bayes personal key offsets & anisotropic spatial scales on training JSONL traces.

Strictly fits and cross-validates hyperparameters on --train sessions ONLY (e.g., s1 + s2),
then reports uncalibrated vs calibrated accuracy on held-out --test session(s) (e.g., s3).
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import re
import sys

_EVAL_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _EVAL_DIR.parent
if str(_EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(_EVAL_DIR))

from keymonk_ctypes import (
    KM_EVENT_CANCEL,
    KM_EVENT_DOWN,
    KM_EVENT_MOVE,
    KM_EVENT_UP,
    KeymonkEngine,
    KmKeyRect,
    KmPoint,
)

_EVENT_MAP = {
    "down": KM_EVENT_DOWN,
    "move": KM_EVENT_MOVE,
    "up": KM_EVENT_UP,
    "cancel": KM_EVENT_CANCEL,
}
_LEFT_KEYS = frozenset("qwertasdfgzxcvb")
_RIGHT_KEYS = frozenset("yuiophjklnm")
_DEFAULT_DYLIB = _REPO_ROOT / "build" / "libkeymonk_core.dylib"
_DEFAULT_TRIE = _REPO_ROOT / "ios" / "GeneratedAssets" / "lexicon_en.trie"
_DEFAULT_LM = _REPO_ROOT / "ios" / "GeneratedAssets" / "lm_en.binary"
_DEFAULT_OUT = _REPO_ROOT / "ios" / "GeneratedAssets" / "calibration_default.json"


def _norm_word(w: str) -> str:
    return re.sub(r"[^a-z']", "", w.strip().lower())


def _alpha_only(w: str) -> str:
    return "".join(ch for ch in w.lower() if "a" <= ch <= "z")


def _extract_letter_layout(rec: dict) -> tuple[dict[str, dict], list[KmKeyRect]]:
    key_map: dict[str, dict] = {}
    rects: list[KmKeyRect] = []
    for k in rec.get("layout", {}).get("keys", []):
        lbl = k.get("label")
        if isinstance(lbl, str) and len(lbl) == 1 and "a" <= lbl.lower() <= "z":
            ch = lbl.lower()
            key_map[ch] = k
            rects.append(
                KmKeyRect(
                    ord(ch) - ord("a"),
                    float(k["x"]),
                    float(k["y"]),
                    float(k["w"]),
                    float(k["h"]),
                )
            )
    return key_map, rects


def _group_strokes(events: list[dict], letter_keys: dict[str, dict]) -> tuple[list[list[dict]], bool]:
    """Group raw pointer streams into letter strokes; return (strokes, had_backspace)."""
    active: dict[int, list[dict]] = {}
    strokes: list[list[dict]] = []
    had_bs = False

    def _hit_letter(x: float, y: float) -> bool:
        for k in letter_keys.values():
            if k["x"] - 6 <= x <= k["x"] + k["w"] + 6 and k["y"] - 6 <= y <= k["y"] + k["h"] + 6:
                return True
        return False

    for ev in events:
        etype = ev.get("type")
        if etype not in _EVENT_MAP:
            continue
        pid = int(ev["pointer_id"])
        x = float(ev["x"])
        y = float(ev["y"])
        if etype == "down":
            if not _hit_letter(x, y):
                # Check if likely backspace / space / return zone (ignore space/period for word split)
                max_letter_x = max((k["x"] + k["w"] for k in letter_keys.values()), default=0.0)
                max_letter_y = max((k["y"] + k["h"] for k in letter_keys.values()), default=0.0)
                if x > max_letter_x * 0.80 and y < max_letter_y * 1.05:
                    had_bs = True
                continue
            active[pid] = [ev]
        elif etype == "move":
            if pid in active:
                active[pid].append(ev)
        elif etype in ("up", "cancel"):
            if pid in active:
                active[pid].append(ev)
                st = active.pop(pid)
                if etype == "up":
                    strokes.append(st)

    for st in active.values():
        if st:
            strokes.append(st)
    strokes.sort(key=lambda s: float(s[0]["t"]))
    return strokes, had_bs


def _segment_strokes_by_gap(strokes: list[list[dict]], gap_ms: float = 80.0) -> list[list[list[dict]]]:
    if not strokes:
        return []
    groups: list[list[list[dict]]] = [[strokes[0]]]
    cur_end = float(strokes[0][-1]["t"])
    for st in strokes[1:]:
        s_t = float(st[0]["t"])
        e_t = float(st[-1]["t"])
        if s_t - cur_end > gap_ms:
            groups.append([st])
            cur_end = e_t
        else:
            groups[-1].append(st)
            cur_end = max(cur_end, e_t)
    return groups


def _to_km_points(stroke_group: list[list[dict]]) -> list[KmPoint]:
    pts: list[KmPoint] = []
    for st in stroke_group:
        for ev in st:
            pts.append(
                KmPoint(
                    t_ms=float(ev["t"]),
                    x=float(ev["x"]),
                    y=float(ev["y"]),
                    size=float(ev.get("size", 0.2)),
                    pointer_id=int(ev["pointer_id"]),
                    type=_EVENT_MAP[ev["type"]],
                )
            )
    pts.sort(key=lambda p: p.t_ms)
    return pts


def _is_tap_stroke(st: list[dict], key_w: float) -> bool:
    x0, y0 = float(st[0]["x"]), float(st[0]["y"])
    max_d = max(math.hypot(float(p["x"]) - x0, float(p["y"]) - y0) for p in st)
    return max_d < 0.38 * key_w


def _load_session_samples(paths: list[Path], gap_ms: float = 80.0) -> tuple[list[dict], list[dict]]:
    """Return (isolated_samples, sentence_word_samples) from JSONL files."""
    isolated: list[dict] = []
    sent_words: list[dict] = []

    for path in paths:
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                if rec.get("flag") != "ok":
                    continue
                key_map, rects = _extract_letter_layout(rec)
                if len(rects) != 26:
                    continue
                raw_words = [w for w in str(rec.get("prompt", "")).strip().split() if _alpha_only(w)]
                if not raw_words:
                    continue
                strokes, had_bs = _group_strokes(rec.get("events", []), key_map)
                if not strokes or had_bs:
                    continue

                if len(raw_words) == 1:
                    isolated.append({
                        "session": path.stem,
                        "target": _norm_word(raw_words[0]),
                        "prev1": None,
                        "prev2": None,
                        "rects": rects,
                        "key_map": key_map,
                        "strokes": strokes,
                        "points": _to_km_points(strokes),
                    })
                else:
                    groups = _segment_strokes_by_gap(strokes, gap_ms=gap_ms)
                    if len(groups) != len(raw_words):
                        continue
                    norm_words = [_norm_word(w) for w in raw_words]
                    for idx, (grp, tgt) in enumerate(zip(groups, norm_words)):
                        sent_words.append({
                            "session": path.stem,
                            "target": tgt,
                            "prev1": norm_words[idx - 1] if idx >= 1 else None,
                            "prev2": norm_words[idx - 2] if idx >= 2 else None,
                            "rects": rects,
                            "key_map": key_map,
                            "strokes": grp,
                            "points": _to_km_points(grp),
                        })
    return isolated, sent_words


def _extract_anchor_residuals(samples: list[dict]) -> dict[str, list[tuple[float, float]]]:
    """Extract normalized (dx/w, dy/h) residuals for unambiguous first/last/single-tap anchors."""
    residuals: dict[str, list[tuple[float, float]]] = defaultdict(list)

    def _record_if_plausible(ch: str, x: float, y: float, key_map: dict[str, dict]) -> None:
        if ch not in key_map:
            return
        k = key_map[ch]
        cx = float(k["x"]) + 0.5 * float(k["w"])
        cy = float(k["y"]) + 0.5 * float(k["h"])
        dx_n = (x - cx) / float(k["w"])
        dy_n = (y - cy) / float(k["h"])
        # Guard against mis-aligned samples / wild outlier drags.
        if abs(dx_n) <= 0.90 and abs(dy_n) <= 0.75:
            residuals[ch].append((dx_n, dy_n))

    for sm in samples:
        word = _alpha_only(sm["target"])
        strokes = sm["strokes"]
        key_map = sm["key_map"]
        if not word or not strokes:
            continue
        kw = float(key_map["a"]["w"])

        # Single-letter word tapped cleanly.
        if len(word) == 1 and len(strokes) == 1:
            st = strokes[0]
            mx = sum(float(p["x"]) for p in st) / len(st)
            my = sum(float(p["y"]) for p in st) / len(st)
            _record_if_plausible(word[0], mx, my, key_map)
            continue

        # Single-stroke word: both start and end anchors are unambiguous!
        if len(strokes) == 1:
            st = strokes[0]
            _record_if_plausible(word[0], float(st[0]["x"]), float(st[0]["y"]), key_map)
            _record_if_plausible(word[-1], float(st[-1]["x"]), float(st[-1]["y"]), key_map)
            continue

        # Multi-stroke word: use first-starting stroke start anchor if no other stroke starts within 30ms.
        s0, s1 = strokes[0], strokes[1]
        if float(s1[0]["t"]) - float(s0[0]["t"]) > 30.0:
            if _is_tap_stroke(s0, kw):
                mx = sum(float(p["x"]) for p in s0) / len(s0)
                my = sum(float(p["y"]) for p in s0) / len(s0)
                _record_if_plausible(word[0], mx, my, key_map)
            else:
                _record_if_plausible(word[0], float(s0[0]["x"]), float(s0[0]["y"]), key_map)

        # Last-ending stroke end anchor if strictly last by 30ms.
        by_end = sorted(strokes, key=lambda s: float(s[-1]["t"]))
        if float(by_end[-1][-1]["t"]) - float(by_end[-2][-1]["t"]) > 30.0:
            sl = by_end[-1]
            if _is_tap_stroke(sl, kw):
                mx = sum(float(p["x"]) for p in sl) / len(sl)
                my = sum(float(p["y"]) for p in sl) / len(sl)
                _record_if_plausible(word[-1], mx, my, key_map)
            else:
                _record_if_plausible(word[-1], float(sl[-1]["x"]), float(sl[-1]["y"]), key_map)

    return residuals


def _fit_shrunken_offsets(
    residuals: dict[str, list[tuple[float, float]]],
    k0: float,
    offset_scale: float,
) -> tuple[list[float], list[float], dict]:
    left_dx = [dx for ch in _LEFT_KEYS for dx, _ in residuals.get(ch, [])]
    left_dy = [dy for ch in _LEFT_KEYS for _, dy in residuals.get(ch, [])]
    right_dx = [dx for ch in _RIGHT_KEYS for dx, _ in residuals.get(ch, [])]
    right_dy = [dy for ch in _RIGHT_KEYS for _, dy in residuals.get(ch, [])]

    mu_lx = (sum(left_dx) / len(left_dx)) if left_dx else 0.0
    mu_ly = (sum(left_dy) / len(left_dy)) if left_dy else 0.0
    mu_rx = (sum(right_dx) / len(right_dx)) if right_dx else 0.0
    mu_ry = (sum(right_dy) / len(right_dy)) if right_dy else 0.0

    dx_out: list[float] = []
    dy_out: list[float] = []
    for idx in range(26):
        ch = chr(ord("a") + idx)
        is_left = ch in _LEFT_KEYS
        px = mu_lx if is_left else mu_rx
        py = mu_ly if is_left else mu_ry
        pts = residuals.get(ch, [])
        n = float(len(pts))
        est_x = (sum(p[0] for p in pts) + k0 * px) / (n + k0)
        est_y = (sum(p[1] for p in pts) + k0 * py) / (n + k0)
        est_x = max(-0.45, min(0.45, est_x * offset_scale))
        est_y = max(-0.45, min(0.45, est_y * offset_scale))
        dx_out.append(round(est_x, 5))
        dy_out.append(round(est_y, 5))

    stats = {
        "n_residuals": sum(len(v) for v in residuals.values()),
        "left_n": len(left_dx),
        "left_mean_dx": round(mu_lx, 4),
        "left_mean_dy": round(mu_ly, 4),
        "right_n": len(right_dx),
        "right_mean_dx": round(mu_rx, 4),
        "right_mean_dy": round(mu_ry, 4),
    }
    return dx_out, dy_out, stats


def _eval_samples(
    eng: KeymonkEngine,
    samples: list[dict],
    use_context: bool,
    dx_norm: list[float] | None,
    dy_norm: list[float] | None,
    sx: float,
    sy: float,
) -> dict:
    assert eng.set_calibration(dx_norm, dy_norm, sx, sy) == 1
    top1 = 0
    top3 = 0
    top5 = 0
    top1_no_apos = 0
    misses: list[tuple[str, str, list[str]]] = []

    for sm in samples:
        eng.set_layout(sm["rects"])
        cands = eng.decode_soft(
            sm["points"],
            max_candidates=5,
            prev1=sm["prev1"] if use_context else None,
            prev2=sm["prev2"] if use_context else None,
        )
        texts = [c.text.lower() for c in cands]
        tgt = sm["target"]
        tgt_a = _alpha_only(tgt)
        ok1 = bool(texts) and texts[0] == tgt
        ok3 = tgt in texts[:3]
        ok5 = tgt in texts[:5]
        ok1_a = bool(texts) and _alpha_only(texts[0]) == tgt_a
        top1 += int(ok1)
        top3 += int(ok3)
        top5 += int(ok5)
        top1_no_apos += int(ok1_a)
        if not ok1:
            misses.append((tgt, texts[0] if texts else "<none>", texts[:3]))

    n = len(samples)
    return {
        "n": n,
        "top1": top1,
        "top3": top3,
        "top5": top5,
        "top1_pct": round(100.0 * top1 / n, 1) if n else 0.0,
        "top3_pct": round(100.0 * top3 / n, 1) if n else 0.0,
        "top5_pct": round(100.0 * top5 / n, 1) if n else 0.0,
        "top1_no_apos_pct": round(100.0 * top1_no_apos / n, 1) if n else 0.0,
        "misses": misses,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fit personal key calibration on train sessions, evaluate held-out test")
    parser.add_argument("--train", type=Path, nargs="+", required=True)
    parser.add_argument("--test", type=Path, nargs="+", required=True)
    parser.add_argument("--trie", type=Path, default=_DEFAULT_TRIE)
    parser.add_argument("--lm", type=Path, default=_DEFAULT_LM)
    parser.add_argument("--dylib", type=Path, default=_DEFAULT_DYLIB)
    parser.add_argument("--gap-ms", type=float, default=80.0)
    parser.add_argument("--output", type=Path, default=_DEFAULT_OUT)
    args = parser.parse_args(argv)

    train_iso, train_sent = _load_session_samples(args.train, gap_ms=args.gap_ms)
    test_iso, test_sent = _load_session_samples(args.test, gap_ms=args.gap_ms)
    train_all = train_iso + train_sent
    train_sessions = sorted({sm["session"] for sm in train_all})
    print(f"Train sessions ({train_sessions}): {len(train_iso)} isolated + {len(train_sent)} aligned sentence words")
    print(f"Held-out test ({[p.stem for p in args.test]}): {len(test_iso)} isolated + {len(test_sent)} aligned sentence words")

    with KeymonkEngine(dylib_path=args.dylib) as eng:
        assert eng.load_trie(args.trie) == 1, f"Failed to load trie: {args.trie}"
        if args.lm and args.lm.exists():
            ok, lms, err = eng.load_kenlm_lazy(0, args.lm)
            assert ok == 1, f"Failed to load LM: {err}"
            print(f"Loaded KenLM {args.lm.name} in {lms:.2f} ms")

        # 2-fold CV over train sessions ONLY to select hyperparameters cleanly.
        best_cfg = None
        best_score = -1.0
        print("\n=== Cross-validation on TRAIN sessions only ===")
        grid = [
            (k0, scale, sx, sy)
            for k0 in (4.0, 6.0, 10.0)
            for scale in (0.5, 0.75, 1.0)
            for sx in (0.85, 1.0, 1.15)
            for sy in (0.65, 0.75, 0.85, 1.0)
        ]

        # Precompute per-fold residuals to keep CV fast.
        fold_res: list[tuple[list[dict], list[dict], dict[str, list[tuple[float, float]]]]] = []
        if len(train_sessions) >= 2:
            for val_sess in train_sessions:
                tr_sub = [sm for sm in train_all if sm["session"] != val_sess]
                va_sub = [sm for sm in train_all if sm["session"] == val_sess]
                fold_res.append((tr_sub, va_sub, _extract_anchor_residuals(tr_sub)))
        else:
            fold_res.append((train_all, train_all, _extract_anchor_residuals(train_all)))

        # Baseline CV (uncalibrated)
        base_cv_t1 = 0
        base_cv_n = 0
        for _, va_sub, _ in fold_res:
            r = _eval_samples(eng, va_sub, use_context=True, dx_norm=None, dy_norm=None, sx=1.0, sy=1.0)
            base_cv_t1 += r["top1"]
            base_cv_n += r["n"]
        print(f"CV baseline (uncalibrated): {base_cv_t1}/{base_cv_n} ({100.0 * base_cv_t1 / max(1, base_cv_n):.1f}%)")

        for k0, scale, sx, sy in grid:
            cv_t1 = 0
            cv_t3 = 0
            cv_n = 0
            for _, va_sub, res_map in fold_res:
                dx_f, dy_f, _ = _fit_shrunken_offsets(res_map, k0=k0, offset_scale=scale)
                r = _eval_samples(eng, va_sub, use_context=True, dx_norm=dx_f, dy_norm=dy_f, sx=sx, sy=sy)
                cv_t1 += r["top1"]
                cv_t3 += r["top3"]
                cv_n += r["n"]
            # Primary: Top-1; tiny tie-break on Top-3 and mild regularization toward (scale=0.75, sx=1, sy=1).
            score = (cv_t1 + 0.05 * cv_t3) / max(1, cv_n)
            if score > best_score:
                best_score = score
                best_cfg = (k0, scale, sx, sy, cv_t1, cv_t3, cv_n)

        assert best_cfg is not None
        k0, scale, sx, sy, cv_t1, cv_t3, cv_n = best_cfg
        print(
            f"Best CV config: k0={k0}, offset_scale={scale}, sigma_x_scale={sx}, sigma_y_scale={sy} "
            f"-> Top-1 {cv_t1}/{cv_n} ({100.0 * cv_t1 / cv_n:.1f}%), Top-3 {100.0 * cv_t3 / cv_n:.1f}%"
        )

        # Refit on ALL train sessions combined (NEVER touches test!).
        full_residuals = _extract_anchor_residuals(train_all)
        dx_fit, dy_fit, fit_stats = _fit_shrunken_offsets(full_residuals, k0=k0, offset_scale=scale)
        print(f"Fit residual stats (train only): {fit_stats}")

        payload = {
            "version": 1,
            "source_sessions": train_sessions,
            "hyperparams": {"k0": k0, "offset_scale": scale},
            "dx_norm": dx_fit,
            "dy_norm": dy_fit,
            "sigma_x_scale": sx,
            "sigma_y_scale": sy,
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote calibration: {args.output}")

        # Evaluate strictly held-out test session!
        print("\n=== HELD-OUT TEST EVALUATION (s3 — never seen during fit or CV) ===")
        for label, subset, use_ctx in [
            ("isolated", test_iso, False),
            ("sentences (80ms seg + KenLM)", test_sent, True),
        ]:
            before = _eval_samples(eng, subset, use_context=use_ctx, dx_norm=None, dy_norm=None, sx=1.0, sy=1.0)
            after = _eval_samples(eng, subset, use_context=use_ctx, dx_norm=dx_fit, dy_norm=dy_fit, sx=sx, sy=sy)
            print(
                f"\n[{label}, n={before['n']}]\n"
                f"  BEFORE (uncalibrated): Top-1={before['top1_pct']:.1f}% ({before['top1']}/{before['n']}), "
                f"no-apos={before['top1_no_apos_pct']:.1f}%, Top-3={before['top3_pct']:.1f}%, Top-5={before['top5_pct']:.1f}%\n"
                f"  AFTER  (calibrated):   Top-1={after['top1_pct']:.1f}% ({after['top1']}/{after['n']}), "
                f"no-apos={after['top1_no_apos_pct']:.1f}%, Top-3={after['top3_pct']:.1f}%, Top-5={after['top5_pct']:.1f}%\n"
                f"  DELTA Top-1: {after['top1_pct'] - before['top1_pct']:+.1f}% ({after['top1'] - before['top1']:+d} words)"
            )
            if after["misses"]:
                print(f"  Remaining misses ({len(after['misses'])}): " +
                      ", ".join(f"{t}->{g}({top3})" for t, g, top3 in after["misses"][:12]))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

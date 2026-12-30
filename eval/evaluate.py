"""Evaluation harness for DyadKeyboard decoders (simulated slices & real JSONL traces)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

_EVAL_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _EVAL_DIR.parent
if str(_EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(_EVAL_DIR))

from keymonk_ctypes import KM_EVENT_CANCEL, KM_EVENT_DOWN, KM_EVENT_MOVE, KM_EVENT_UP, KeymonkEngine, KmKeyRect, KmPoint
import simulator

_DEFAULT_TRIE = _REPO_ROOT / "ios" / "GeneratedAssets" / "lexicon_en.trie"
_DEFAULT_DYLIB = _REPO_ROOT / "build" / "libkeymonk_core.dylib"


def _pct(num: int, den: int) -> float:
    return (100.0 * num / den) if den > 0 else 0.0


def _percentile(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    pos = (q / 100.0) * (len(s) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    frac = pos - lo
    return s[lo] * (1.0 - frac) + s[hi] * frac


def _norm_eq(a: str, b: str, case_sensitive: bool = False) -> bool:
    if case_sensitive:
        return a == b
    return a.lower() == b.lower()


def run_sim_eval(
    trie_path: Path,
    lm_path: Path | None,
    dylib_path: Path,
    n_words: int,
    seed: int,
    decoder: str = "soft",
) -> dict:
    suite = simulator.build_simulation_suite(n_words=n_words, seed=seed)
    layout = simulator.default_layout()
    rows: list[dict] = []

    with KeymonkEngine(dylib_path=dylib_path) as eng:
        assert eng.set_layout(layout) == 1, "set_layout failed"
        assert eng.load_trie(trie_path) == 1, f"load_trie failed: {trie_path}"
        if lm_path is not None and lm_path.exists():
            ok, load_ms, err = eng.load_kenlm_lazy(0, lm_path)
            if ok != 1:
                raise RuntimeError(f"load_kenlm_lazy failed: {err}")
            print(f"Loaded KenLM {lm_path.name} in {load_ms:.2f} ms")

        for slice_name, samples in suite.items():
            top1 = 0
            top3 = 0
            lat_ms: list[float] = []
            sample_misses: list[tuple[str, str, list[str]]] = []

            for sm in samples:
                t0 = time.perf_counter()
                if decoder == "patent":
                    cands = eng.decode_baseline_a(sm.points, max_candidates=5)
                else:
                    cands = eng.decode_soft(sm.points, max_candidates=5, prev1=sm.prev1, prev2=sm.prev2)
                dt = (time.perf_counter() - t0) * 1000.0
                lat_ms.append(dt)

                texts = [c.text for c in cands]
                case_sens = False
                ok1 = bool(texts) and _norm_eq(texts[0], sm.target, case_sens)
                ok3 = any(_norm_eq(t, sm.target, case_sens) for t in texts[:3])
                top1 += int(ok1)
                top3 += int(ok3)
                if not ok1 and len(sample_misses) < 5:
                    ctx = f"{sm.prev2} {sm.prev1} | " if sm.prev1 else ""
                    sample_misses.append((f"{ctx}{sm.target}", texts[0] if texts else "<none>", texts[:3]))

            rows.append({
                "slice": slice_name,
                "n": len(samples),
                "top1": top1,
                "top3": top3,
                "top1_pct": round(_pct(top1, len(samples)), 1),
                "top3_pct": round(_pct(top3, len(samples)), 1),
                "p50_ms": round(_percentile(lat_ms, 50.0), 2),
                "p99_ms": round(_percentile(lat_ms, 99.0), 2),
                "misses": sample_misses,
            })

    return {"decoder": decoder, "trie": str(trie_path), "lm": str(lm_path) if lm_path else None, "rows": rows}


def run_jsonl_eval(jsonl_path: Path, trie_path: Path, lm_path: Path | None, dylib_path: Path) -> dict:
    event_map = {"down": KM_EVENT_DOWN, "move": KM_EVENT_MOVE, "up": KM_EVENT_UP, "cancel": KM_EVENT_CANCEL}
    top1 = 0
    top3 = 0
    total = 0
    lat_ms: list[float] = []

    with KeymonkEngine(dylib_path=dylib_path) as eng:
        assert eng.load_trie(trie_path) == 1
        if lm_path is not None and lm_path.exists():
            ok, _, err = eng.load_kenlm_lazy(0, lm_path)
            if ok != 1:
                raise RuntimeError(f"load_kenlm_lazy failed: {err}")

        with jsonl_path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                if rec.get("flag") != "ok":
                    continue
                keys = rec.get("layout", {}).get("keys", [])
                rects = [
                    KmKeyRect(ord(k["label"].lower()) - ord("a"), float(k["x"]), float(k["y"]), float(k["w"]), float(k["h"]))
                    for k in keys
                    if isinstance(k.get("label"), str) and len(k["label"]) == 1 and "a" <= k["label"].lower() <= "z"
                ]
                if not rects:
                    continue
                eng.set_layout(rects)
                pts = [
                    KmPoint(float(e["t"]), float(e["x"]), float(e["y"]), float(e.get("size", 0.2)), int(e["pointer_id"]), event_map[e["type"]])
                    for e in rec.get("events", [])
                    if e.get("type") in event_map
                ]
                prompt_words = str(rec.get("prompt", "")).strip().split()
                if len(prompt_words) != 1 or not pts:
                    continue
                target = prompt_words[0]
                t0 = time.perf_counter()
                cands = eng.decode_soft(pts, max_candidates=5)
                lat_ms.append((time.perf_counter() - t0) * 1000.0)
                texts = [c.text for c in cands]
                total += 1
                if texts and _norm_eq(texts[0], target):
                    top1 += 1
                if any(_norm_eq(t, target) for t in texts[:3]):
                    top3 += 1

    return {
        "jsonl": str(jsonl_path),
        "n": total,
        "top1": top1,
        "top3": top3,
        "top1_pct": round(_pct(top1, total), 1),
        "top3_pct": round(_pct(top3, total), 1),
        "p50_ms": round(_percentile(lat_ms, 50.0), 2),
        "p99_ms": round(_percentile(lat_ms, 99.0), 2),
    }


def format_markdown_report(result: dict) -> str:
    lines = [
        f"Decoder: `{result['decoder']}` | Trie: `{Path(result['trie']).name}` | LM: `{Path(result['lm']).name if result['lm'] else 'none'}`",
        "",
        "| Slice | N | Top-1 | Top-3 | p50 ms | p99 ms |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for r in result["rows"]:
        lines.append(
            f"| {r['slice']} | {r['n']} | {r['top1_pct']:.1f}% ({r['top1']}/{r['n']}) | "
            f"{r['top3_pct']:.1f}% | {r['p50_ms']:.2f} | {r['p99_ms']:.2f} |"
        )
    lines.append("")
    lines.append("Sample misses:")
    for r in result["rows"]:
        if r["misses"]:
            sample_str = "; ".join(f"{t}->{got} ({top3})" for t, got, top3 in r["misses"][:3])
            lines.append(f"- `{r['slice']}`: {sample_str}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate DyadKeyboard decoders")
    parser.add_argument("--mode", choices=("sim", "jsonl"), default="sim")
    parser.add_argument("--jsonl", type=Path)
    parser.add_argument("--trie", type=Path, default=_DEFAULT_TRIE)
    parser.add_argument("--lm", type=Path, default=None)
    parser.add_argument("--dylib", type=Path, default=_DEFAULT_DYLIB)
    parser.add_argument("--n-words", type=int, default=300)
    parser.add_argument("--seed", type=int, default=20261221)
    parser.add_argument("--decoder", choices=("soft", "patent"), default="soft")
    parser.add_argument("--save", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.mode == "jsonl":
        if not args.jsonl:
            parser.error("--jsonl required when --mode jsonl")
        res = run_jsonl_eval(args.jsonl, args.trie, args.lm, args.dylib)
        text = json.dumps(res, indent=2)
    else:
        res = run_sim_eval(args.trie, args.lm, args.dylib, args.n_words, args.seed, decoder=args.decoder)
        text = format_markdown_report(res)

    print(text)
    if args.save:
        args.save.parent.mkdir(parents=True, exist_ok=True)
        args.save.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Phase 0/1 JSONL analyzer for DyadKeyboard (stdlib only)."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import json
import math
from pathlib import Path
import sys
from typing import Any, Iterable

EDGE_KEYS = frozenset({"q", "a", "z", "p", "l", "m"})
VALID_EVENT_TYPES = frozenset({"down", "move", "up", "cancel"})
VALID_FLAGS = frozenset({"ok", "mistake", "skipped"})


def percentile(values: list[float], q: float) -> float | None:
    """Linear-interpolated percentile for q in [0, 100]."""
    if not values:
        return None
    s = sorted(values)
    if len(s) == 1:
        return float(s[0])
    pos = (q / 100.0) * (len(s) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(s) - 1)
    frac = pos - lo
    return float(s[lo] * (1.0 - frac) + s[hi] * frac)


def summarize_dist(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"count": 0}
    return {
        "count": len(values),
        "mean": round(sum(values) / len(values), 3),
        "p10": round(percentile(values, 10.0) or 0.0, 3),
        "p25": round(percentile(values, 25.0) or 0.0, 3),
        "p50": round(percentile(values, 50.0) or 0.0, 3),
        "p95": round(percentile(values, 95.0) or 0.0, 3),
        "p99": round(percentile(values, 99.0) or 0.0, 3),
    }


@dataclass
class Stroke:
    pointer_id: int
    samples: list[dict[str, Any]]
    ended_type: str

    @property
    def t_start(self) -> float:
        return float(self.samples[0]["t"])

    @property
    def t_end(self) -> float:
        return float(self.samples[-1]["t"])

    @property
    def duration_ms(self) -> float:
        return max(0.0, self.t_end - self.t_start)

    @property
    def chord_pt(self) -> float:
        dx = float(self.samples[-1]["x"]) - float(self.samples[0]["x"])
        dy = float(self.samples[-1]["y"]) - float(self.samples[0]["y"])
        return math.hypot(dx, dy)

    @property
    def path_len_pt(self) -> float:
        total = 0.0
        for i in range(1, len(self.samples)):
            dx = float(self.samples[i]["x"]) - float(self.samples[i - 1]["x"])
            dy = float(self.samples[i]["y"]) - float(self.samples[i - 1]["y"])
            total += math.hypot(dx, dy)
        return total


def _validate_record_schema(rec: dict[str, Any], line_no: int) -> list[str]:
    errors: list[str] = []
    if not isinstance(rec, dict):
        return [f"line {line_no}: record is not a JSON object"]

    req_top = ("schema_version", "session_id", "prompt", "prompt_category", "device", "layout", "events", "flag")
    for k in req_top:
        if k not in rec:
            errors.append(f"line {line_no}: missing key {k!r}")

    if rec.get("schema_version") != 2:
        errors.append(f"line {line_no}: schema_version={rec.get('schema_version')!r} != 2")
    if rec.get("flag") not in VALID_FLAGS:
        errors.append(f"line {line_no}: invalid flag={rec.get('flag')!r}")

    dev = rec.get("device")
    has_os_ver = isinstance(dev, dict) and ("ios_version" in dev or "os_version" in dev)
    if not isinstance(dev, dict) or not {"model", "screen_w", "screen_h", "dpr"}.issubset(dev.keys()) or not has_os_ver:
        errors.append(f"line {line_no}: invalid or incomplete device object")

    layout = rec.get("layout")
    if not isinstance(layout, dict) or not isinstance(layout.get("keys"), list) or not layout["keys"]:
        errors.append(f"line {line_no}: invalid or empty layout.keys")
    else:
        for idx, kr in enumerate(layout["keys"]):
            if not isinstance(kr, dict) or not {"label", "x", "y", "w", "h"}.issubset(kr.keys()):
                errors.append(f"line {line_no}: invalid layout key at index {idx}")
                break

    events = rec.get("events")
    if not isinstance(events, list):
        errors.append(f"line {line_no}: events is not a list")
    else:
        for idx, ev in enumerate(events):
            if not isinstance(ev, dict):
                errors.append(f"line {line_no}: event[{idx}] not an object")
                break
            if not {"t", "type", "pointer_id", "x", "y", "size"}.issubset(ev.keys()):
                errors.append(f"line {line_no}: event[{idx}] missing required fields")
                break
            if ev["type"] not in VALID_EVENT_TYPES:
                errors.append(f"line {line_no}: event[{idx}] invalid type={ev['type']!r}")
                break
    return errors


def _hit_key_label(x: float, y: float, keys: list[dict[str, Any]]) -> tuple[str | None, bool]:
    """Return (nearest_or_hit_label, inside_alpha_band)."""
    if not keys:
        return None, True
    max_y = max(float(k["y"]) + float(k["h"]) for k in keys)
    min_y = min(float(k["y"]) for k in keys)
    in_band = (min_y - 12.0) <= y <= (max_y + 12.0)

    for k in keys:
        kx, ky, kw, kh = float(k["x"]), float(k["y"]), float(k["w"]), float(k["h"])
        if kx <= x <= kx + kw and ky <= y <= ky + kh:
            return str(k["label"]).lower(), in_band

    best_label = None
    best_dist = float("inf")
    avg_w = sum(float(k["w"]) for k in keys) / len(keys)
    for k in keys:
        cx = float(k["x"]) + 0.5 * float(k["w"])
        cy = float(k["y"]) + 0.5 * float(k["h"])
        d = math.hypot(x - cx, y - cy)
        if d < best_dist:
            best_dist = d
            best_label = str(k["label"]).lower()
    if best_dist <= 1.5 * avg_w:
        return best_label, in_band
    return None, in_band


def _sample_at_offset(stroke: Stroke, target_t: float) -> tuple[float, float] | None:
    """Find sample inside [t_end-50, t_end-30] if present, else linearly interpolate at target_t."""
    t_end = stroke.t_end
    in_window = [
        s for s in stroke.samples[:-1] if (t_end - 50.0) <= float(s["t"]) <= (t_end - 30.0)
    ]
    if in_window:
        best = min(in_window, key=lambda s: abs(float(s["t"]) - target_t))
        return float(best["x"]), float(best["y"])

    # Linearly interpolate across bracketing samples
    for i in range(1, len(stroke.samples)):
        t0 = float(stroke.samples[i - 1]["t"])
        t1 = float(stroke.samples[i]["t"])
        if t0 <= target_t <= t1 and t1 > t0:
            alpha = (target_t - t0) / (t1 - t0)
            x = float(stroke.samples[i - 1]["x"]) * (1.0 - alpha) + float(stroke.samples[i]["x"]) * alpha
            y = float(stroke.samples[i - 1]["y"]) * (1.0 - alpha) + float(stroke.samples[i]["y"]) * alpha
            return x, y
    return None


def analyze_records(records: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Analyze Phase 0/1 JSONL records and return structured EDA metrics."""
    num_records = 0
    schema_errors: list[str] = []
    flag_counts: Counter[str] = Counter()
    category_counts: Counter[str] = Counter()

    dup_coalesced_exact = 0
    dup_timestamp_same_type = 0
    non_monotonic_events = 0

    polling_dts: list[float] = []
    edge_began_latencies: list[float] = []
    center_began_latencies: list[float] = []
    edge_first_move_dts: list[float] = []
    center_first_move_dts: list[float] = []
    edge_first_move_jumps: list[float] = []
    center_first_move_jumps: list[float] = []

    total_ok_words = 0
    total_ok_strokes = 0
    total_ok_alpha_strokes = 0

    lift_drift_dists: list[float] = []
    lift_drift_dxs: list[float] = []
    lift_drift_dys: list[float] = []
    lift_overshoots: list[float] = []

    all_chords: list[float] = []
    tap_chords: list[float] = []
    tap_paths: list[float] = []
    total_strokes = 0

    cross_thumb_dts: list[float] = []

    for line_no, rec in enumerate(records, start=1):
        num_records += 1
        errs = _validate_record_schema(rec, line_no)
        if errs:
            schema_errors.extend(errs)
            continue

        flag = rec["flag"]
        flag_counts[flag] += 1
        category_counts[str(rec["prompt_category"])] += 1

        events = rec["events"]
        keys = rec["layout"]["keys"]

        # Duplicate coalesced & monotonicity checks
        prev_global_t: float | None = None
        last_ev_by_ptr: dict[int, dict[str, Any]] = {}
        for ev in events:
            t = float(ev["t"])
            pid = int(ev["pointer_id"])
            if prev_global_t is not None and t < prev_global_t:
                non_monotonic_events += 1
            prev_global_t = t

            prev_ptr = last_ev_by_ptr.get(pid)
            if prev_ptr is not None:
                if (
                    float(prev_ptr["t"]) == t
                    and float(prev_ptr["x"]) == float(ev["x"])
                    and float(prev_ptr["y"]) == float(ev["y"])
                ):
                    dup_coalesced_exact += 1
                elif float(prev_ptr["t"]) == t and prev_ptr["type"] == ev["type"]:
                    dup_timestamp_same_type += 1
            last_ev_by_ptr[pid] = ev

        # Segment strokes per pointer_id
        active: dict[int, list[dict[str, Any]]] = {}
        strokes: list[Stroke] = []
        for ev in events:
            pid = int(ev["pointer_id"])
            etype = ev["type"]
            if etype == "down":
                if pid in active and active[pid]:
                    strokes.append(Stroke(pid, active[pid], "implicit_end"))
                active[pid] = [ev]
            elif etype == "move":
                if pid in active:
                    active[pid].append(ev)
            elif etype in ("up", "cancel"):
                if pid in active:
                    active[pid].append(ev)
                    strokes.append(Stroke(pid, active.pop(pid), etype))

        for pid, samples in active.items():
            if samples:
                strokes.append(Stroke(pid, samples, "unclosed"))

        strokes.sort(key=lambda s: s.t_start)
        total_strokes += len(strokes)

        prompt_words = len(str(rec["prompt"]).split())
        if flag == "ok" and prompt_words > 0:
            total_ok_words += prompt_words
            total_ok_strokes += len(strokes)

        # Cross-thumb landing deltas: detect via temporal overlap OR spatial jump >= 1.5 key widths
        # (raw pointer_id alone can recycle across sequential same-thumb strokes).
        avg_key_w = (
            sum(float(k["w"]) for k in keys) / len(keys)
            if keys else 35.0
        )
        for i in range(1, len(strokes)):
            prev_s = strokes[i - 1]
            cur_s = strokes[i]
            dt_down = cur_s.t_start - prev_s.t_start
            if not (0.0 <= dt_down <= 500.0):
                continue
            overlaps = cur_s.t_start < prev_s.t_end
            start_sep = math.hypot(
                float(cur_s.samples[0]["x"]) - float(prev_s.samples[0]["x"]),
                float(cur_s.samples[0]["y"]) - float(prev_s.samples[0]["y"]),
            )
            if overlaps or start_sep >= 1.5 * avg_key_w:
                cross_thumb_dts.append(dt_down)

        trial_latency = rec.get("latency_ms")
        target_key = str(rec.get("target_key", "")).lower() or None

        for st in strokes:
            # Polling rate within active stroke
            for i in range(1, len(st.samples)):
                dt = float(st.samples[i]["t"]) - float(st.samples[i - 1]["t"])
                if 0.0 < dt <= 200.0:
                    polling_dts.append(dt)

            # Alpha band / edge vs center key
            down_ev = st.samples[0]
            hit_label, in_alpha = _hit_key_label(float(down_ev["x"]), float(down_ev["y"]), keys)
            if flag == "ok" and prompt_words > 0 and in_alpha:
                total_ok_alpha_strokes += 1

            key_for_edge = target_key or hit_label
            explicit_lat = down_ev.get("began_latency_ms", down_ev.get("latency_ms", trial_latency))
            if key_for_edge is not None:
                is_edge = key_for_edge in EDGE_KEYS
                if explicit_lat is not None:
                    if is_edge:
                        edge_began_latencies.append(float(explicit_lat))
                    else:
                        center_began_latencies.append(float(explicit_lat))
                if len(st.samples) >= 2:
                    dt_move = float(st.samples[1]["t"]) - float(down_ev["t"])
                    jump = math.hypot(
                        float(st.samples[1]["x"]) - float(down_ev["x"]),
                        float(st.samples[1]["y"]) - float(down_ev["y"]),
                    )
                    if is_edge:
                        edge_first_move_dts.append(dt_move)
                        edge_first_move_jumps.append(jump)
                    else:
                        center_first_move_dts.append(dt_move)
                        center_first_move_jumps.append(jump)

            # Tap vs swipe displacement
            chord = st.chord_pt
            all_chords.append(chord)
            if chord <= 20.0 and st.duration_ms <= 160.0:
                tap_chords.append(chord)
                tap_paths.append(st.path_len_pt)

            # Lift-off end drift (compare final up against 30-50 ms earlier)
            if st.ended_type == "up" and st.duration_ms >= 50.0 and len(st.samples) >= 3:
                ref = _sample_at_offset(st, st.t_end - 40.0)
                if ref is not None:
                    rx, ry = ref
                    ex, ey = float(st.samples[-1]["x"]), float(st.samples[-1]["y"])
                    dx, dy = ex - rx, ey - ry
                    dist = math.hypot(dx, dy)
                    lift_drift_dists.append(dist)
                    lift_drift_dxs.append(dx)
                    lift_drift_dys.append(dy)
                    # Estimate incoming direction from start/earlier sample to ref
                    sx, sy = float(st.samples[0]["x"]), float(st.samples[0]["y"])
                    vx, vy = rx - sx, ry - sy
                    v_norm = math.hypot(vx, vy)
                    if v_norm > 1e-6:
                        lift_overshoots.append((dx * vx + dy * vy) / v_norm)

    dt_p50 = percentile(polling_dts, 50.0)
    mean_dt = (sum(polling_dts) / len(polling_dts)) if polling_dts else None
    polling_summary = {
        "interval_count": len(polling_dts),
        "dt_ms": summarize_dist(polling_dts),
        "implied_hz_p50": round(1000.0 / dt_p50, 2) if dt_p50 and dt_p50 > 0 else None,
        "implied_hz_mean": round(1000.0 / mean_dt, 2) if mean_dt and mean_dt > 0 else None,
    }

    cross_thumb_summary = summarize_dist(cross_thumb_dts)
    if cross_thumb_dts:
        n_ct = len(cross_thumb_dts)
        cross_thumb_summary["within_40ms_pct"] = round(100.0 * sum(1 for d in cross_thumb_dts if d <= 40.0) / n_ct, 2)
        cross_thumb_summary["within_80ms_pct"] = round(100.0 * sum(1 for d in cross_thumb_dts if d <= 80.0) / n_ct, 2)
        cross_thumb_summary["within_120ms_pct"] = round(100.0 * sum(1 for d in cross_thumb_dts if d <= 120.0) / n_ct, 2)

    return {
        "num_records": num_records,
        "schema_error_count": len(schema_errors),
        "schema_errors_sample": schema_errors[:10],
        "flags": dict(flag_counts),
        "categories": dict(category_counts),
        "duplicate_check": {
            "duplicate_coalesced_exact": dup_coalesced_exact,
            "duplicate_timestamp_same_type": dup_timestamp_same_type,
            "non_monotonic_events": non_monotonic_events,
        },
        "polling": polling_summary,
        "edge_vs_center": {
            "edge_explicit_latency_ms": summarize_dist(edge_began_latencies),
            "center_explicit_latency_ms": summarize_dist(center_began_latencies),
            "edge_down_to_move_dt_ms": summarize_dist(edge_first_move_dts),
            "center_down_to_move_dt_ms": summarize_dist(center_first_move_dts),
            "edge_down_to_move_jump_pt": summarize_dist(edge_first_move_jumps),
            "center_down_to_move_jump_pt": summarize_dist(center_first_move_jumps),
        },
        "strokes_per_word": {
            "ok_words": total_ok_words,
            "ok_strokes": total_ok_strokes,
            "ok_alpha_strokes": total_ok_alpha_strokes,
            "total_strokes_per_word": round(total_ok_strokes / total_ok_words, 3) if total_ok_words else None,
            "alpha_strokes_per_word": round(total_ok_alpha_strokes / total_ok_words, 3) if total_ok_words else None,
        },
        "lift_off_end_drift": {
            "dist_pt": summarize_dist(lift_drift_dists),
            "dx_pt": summarize_dist(lift_drift_dxs),
            "dy_pt": summarize_dist(lift_drift_dys),
            "overshoot_pt": summarize_dist(lift_overshoots),
        },
        "tap_displacement": {
            "total_strokes": total_strokes,
            "tap_count": len(tap_chords),
            "tap_fraction": round(len(tap_chords) / total_strokes, 4) if total_strokes else None,
            "tap_chord_pt": summarize_dist(tap_chords),
            "tap_path_pt": summarize_dist(tap_paths),
            "all_stroke_chord_pt": summarize_dist(all_chords),
        },
        "cross_thumb_landing_dt_ms": cross_thumb_summary,
    }


def analyze_file(path: Path) -> dict[str, Any]:
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                records.append(json.loads(stripped))
            except json.JSONDecodeError as exc:
                records.append({"__parse_error__": f"line {line_no}: {exc}"})
    return analyze_records(records)


def print_report(summary: dict[str, Any]) -> None:
    print(f"Records: {summary['num_records']} | Flags: {summary['flags']} | Schema errors: {summary['schema_error_count']}")
    if summary["schema_errors_sample"]:
        for err in summary["schema_errors_sample"]:
            print(f"  SCHEMA ERR: {err}")
    dup = summary["duplicate_check"]
    print(
        f"Coalesced/timestamp check: exact_dups={dup['duplicate_coalesced_exact']}, "
        f"same_type_ts_dups={dup['duplicate_timestamp_same_type']}, "
        f"non_monotonic={dup['non_monotonic_events']}"
    )
    pol = summary["polling"]
    print(
        f"Polling rate: {pol['implied_hz_p50']} Hz (p50 dt={pol['dt_ms'].get('p50')} ms, "
        f"p95={pol['dt_ms'].get('p95')} ms, p99={pol['dt_ms'].get('p99')} ms, n={pol['interval_count']})"
    )
    spw = summary["strokes_per_word"]
    print(
        f"Strokes/word (ok={spw['ok_words']} words): total={spw['total_strokes_per_word']}, "
        f"alpha_band={spw['alpha_strokes_per_word']}"
    )
    ec = summary["edge_vs_center"]
    print(
        f"Edge vs center down->move dt (ms): edge={ec['edge_down_to_move_dt_ms']}, "
        f"center={ec['center_down_to_move_dt_ms']}"
    )
    if ec["edge_explicit_latency_ms"]["count"] or ec["center_explicit_latency_ms"]["count"]:
        print(
            f"Edge vs center explicit latency (ms): edge={ec['edge_explicit_latency_ms']}, "
            f"center={ec['center_explicit_latency_ms']}"
        )
    drift = summary["lift_off_end_drift"]
    print(f"Lift-off end drift (pt): {drift['dist_pt']} | overshoot: {drift['overshoot_pt']}")
    tap = summary["tap_displacement"]
    print(
        f"Taps: {tap['tap_count']}/{tap['total_strokes']} ({tap['tap_fraction']}), "
        f"chord_pt={tap['tap_chord_pt']}"
    )
    print(f"Cross-thumb landing dt (ms): {summary['cross_thumb_landing_dt_ms']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analyze DyadKeyboard Phase 0/1 JSONL traces")
    parser.add_argument("jsonl_file", type=Path, help="Input .jsonl file")
    parser.add_argument("--json", action="store_true", help="Output raw JSON summary")
    args = parser.parse_args(argv)

    if not args.jsonl_file.exists():
        print(f"File not found: {args.jsonl_file}", file=sys.stderr)
        return 1

    summary = analyze_file(args.jsonl_file)
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print_report(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

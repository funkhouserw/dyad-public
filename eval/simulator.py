"""Deterministic two-thumb & one-thumb swipe simulator for regression evaluation.

Covers these failure modes:
- clean two-thumb alternation
- 300 ms resting thumb before lift-off
- 200 ms early landing of next thumb
- right-thumb middle-column tap overlapping a left-thumb swipe (usage, pages, etc.)
- one-thumb straight / moderate corner rounding / heavy corner rounding (with deceleration)
- short adjacent-key flicks
- pure-tap out-of-vocabulary strings
- contextual homograph triples (prev2, prev1, target)
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import random
from typing import Sequence

from keymonk_ctypes import (
    KM_EVENT_DOWN,
    KM_EVENT_MOVE,
    KM_EVENT_UP,
    KmKeyRect,
    KmPoint,
    build_qwerty_layout,
)

LEFT_KEYS = frozenset("qwertasdfgzxcvb")
MIDDLE_KEYS = frozenset("tgbhy")

FALLBACK_WORDS: tuple[str, ...] = (
    "the", "be", "to", "of", "and", "in", "that", "have", "it", "for",
    "not", "on", "with", "he", "as", "you", "do", "at", "this", "but",
    "his", "by", "from", "they", "we", "say", "her", "she", "or", "an",
    "will", "my", "one", "all", "would", "there", "their", "what", "so", "up",
    "out", "if", "about", "who", "get", "which", "go", "me", "when", "make",
    "can", "like", "time", "no", "just", "him", "know", "take", "people", "into",
    "year", "your", "good", "some", "could", "them", "see", "other", "than", "then",
    "now", "look", "only", "come", "its", "over", "think", "also", "back", "after",
    "use", "two", "how", "our", "work", "first", "well", "way", "even", "new",
    "want", "because", "any", "these", "give", "day", "most", "us", "hello", "coffee",
    "tomorrow", "minimum", "around", "later", "before", "should", "really", "always",
    "never", "morning", "tonight", "night", "right", "light", "thought", "through",
    "better", "letter", "matter", "water", "paper", "money", "world", "great", "little",
    "place", "house", "phone", "group", "family", "friend", "school", "system", "number",
    "usage", "pages", "height", "bright", "eight", "together", "nothing", "something",
    "everything", "anything", "remember", "question", "answer", "person", "reason",
)

MID_OVERLAP_WORDS: tuple[str, ...] = (
    "usage", "pages", "night", "thought", "right", "light", "height", "bright",
    "eight", "together", "nothing", "something", "sight", "fight", "might", "tight",
    "weight", "caught", "bought", "brought", "taught", "stage", "page", "wage",
    "bag", "tag", "gate", "date", "rate", "late", "hate", "wait", "part", "start",
    "target", "garden", "larger", "sugar", "forget", "budget", "digest", "change",
    "charge", "bridge", "fridge", "orange", "strange", "flight", "slight", "single",
)

SHORT_FLICKS: tuple[str, ...] = (
    "as", "we", "in", "on", "no", "to", "hi", "er", "re", "op", "io", "sa", "de", "ed", "rt", "ty", "yu", "ui", "gh", "df",
)

OOV_WORDS: tuple[str, ...] = (
    "keymonk", "ilse", "xkcd", "dyadboard", "funkhouser",
    "qwertyuiop", "zxcvbnm", "blarg", "kinetica", "florb",
)

# Realistic (prev2, prev1, target) triples emphasizing homographs & context disambiguation
CONTEXT_HOMOGRAPHS: tuple[tuple[str, str, str], ...] = (
    ("i", "think", "it's"),
    ("if", "you", "want"),
    ("it", "lost", "its"),
    ("dog", "wagged", "its"),
    ("in", "the", "house"),
    ("turn", "it", "off"),
    ("turn", "off", "the"),
    ("kind", "of", "weird"),
    ("out", "of", "here"),
    ("one", "of", "the"),
    ("part", "of", "it"),
    ("go", "to", "bed"),
    ("want", "to", "go"),
    ("going", "to", "be"),
    ("me", "too", "and"),
    ("is", "too", "late"),
    ("was", "too", "much"),
    ("that's", "too", "bad"),
    ("as", "well", "as"),
    ("doing", "well", "today"),
    ("pretty", "well", "done"),
    ("i", "think", "we'll"),
    ("maybe", "we'll", "go"),
    ("tomorrow", "we'll", "see"),
    ("they", "were", "here"),
    ("we", "were", "there"),
    ("you", "were", "right"),
    ("think", "we're", "ready"),
    ("sure", "we're", "going"),
    ("now", "we're", "back"),
    ("out", "for", "coffee"),
    ("grab", "some", "coffee"),
    ("cup", "of", "coffee"),
    ("morning", "coffee", "before"),
    ("write", "the", "code"),
    ("clean", "code", "for"),
    ("in", "her", "hand"),
    ("she", "said", "she's"),
    ("think", "she's", "coming"),
    ("sure", "he's", "here"),
    ("if", "he's", "late"),
    ("okay", "let's", "go"),
    ("hey", "let's", "meet"),
    ("please", "don't", "leave"),
    ("i", "don't", "know"),
    ("you", "can't", "be"),
    ("i", "can't", "wait"),
    ("hope", "that's", "fine"),
    ("if", "that's", "true"),
    ("know", "what's", "going"),
    ("it", "didn't", "work"),
    ("she", "doesn't", "like"),
    ("see", "you", "later"),
    ("you", "know", "you're"),
    ("if", "you're", "free"),
)


@dataclass(frozen=True)
class SimSample:
    slice_name: str
    target: str
    points: list[KmPoint]
    prev1: str | None = None
    prev2: str | None = None


def default_layout() -> list[KmKeyRect]:
    return build_qwerty_layout(keyboard_w=412.0, keyboard_h=177.0)


def key_centers(layout: Sequence[KmKeyRect]) -> tuple[dict[str, tuple[float, float]], float, float]:
    centers = {
        chr(ord("a") + k.key_id): (k.x + 0.5 * k.w, k.y + 0.5 * k.h)
        for k in layout
    }
    return centers, layout[0].w, layout[0].h


def fold_target(word: str) -> str:
    return "".join(ch for ch in word.lower() if "a" <= ch <= "z")


def sample_freq_words(count: int, seed: int = 20261221) -> list[str]:
    rng = random.Random(seed)
    try:
        import wordfreq  # type: ignore
        raw = [
            w for w in wordfreq.top_n_list("en", 20000)
            if w.isascii() and w.isalpha() and w.islower() and 2 <= len(w) <= 12
        ]
        # Avoid ultra-rare abbreviations at the very tail, sample frequency-weighted.
        weights = [max(wordfreq.word_frequency(w, "en"), 1e-9) ** 0.65 for w in raw]
        chosen = rng.choices(raw, weights=weights, k=count)
        return chosen
    except ImportError:
        return [rng.choice(FALLBACK_WORDS) for _ in range(count)]


def _noisy_xy(
    centers: dict[str, tuple[float, float]],
    ch: str,
    sigma_w: float,
    key_w: float,
    rng: random.Random,
) -> tuple[float, float]:
    cx, cy = centers[ch]
    if sigma_w <= 0.0:
        return cx, cy
    return cx + rng.gauss(0.0, sigma_w * key_w), cy + rng.gauss(0.0, sigma_w * key_w)


def _moving_average(xy: list[tuple[float, float]], passes: int) -> list[tuple[float, float]]:
    if passes <= 0 or len(xy) < 3:
        return xy
    cur = list(xy)
    for _ in range(passes):
        nxt = [cur[0]]
        for i in range(1, len(cur) - 1):
            x = 0.25 * cur[i - 1][0] + 0.50 * cur[i][0] + 0.25 * cur[i + 1][0]
            y = 0.25 * cur[i - 1][1] + 0.50 * cur[i][1] + 0.25 * cur[i + 1][1]
            nxt.append((x, y))
        nxt.append(cur[-1])
        cur = nxt
    return cur


def _emit_stroke(
    chars: str,
    pid: int,
    t_start: float,
    centers: dict[str, tuple[float, float]],
    key_w: float,
    rng: random.Random,
    sigma_w: float = 0.0,
    dt_per_key: float = 110.0,
    rest_end_ms: float = 0.0,
    smooth_passes: int = 0,
    decelerate_at_keys: bool = False,
) -> tuple[list[KmPoint], float]:
    if not chars:
        return [], t_start
    if len(chars) == 1:
        x, y = _noisy_xy(centers, chars[0], sigma_w, key_w, rng)
        t_end = t_start + 45.0 + rest_end_ms
        pts = [KmPoint(t_start, x, y, 0.22, pid, KM_EVENT_DOWN)]
        if rest_end_ms > 0.0:
            # Tiny jitter samples while resting
            steps = max(1, int(rest_end_ms / 40.0))
            for k in range(1, steps):
                tk = t_start + 20.0 + (k / steps) * rest_end_ms
                pts.append(KmPoint(tk, x + 0.2, y - 0.1, 0.22, pid, KM_EVENT_MOVE))
        pts.append(KmPoint(t_end, x, y, 0.22, pid, KM_EVENT_UP))
        return pts, t_end

    # Collapse consecutive identical letters for stroke anchors
    dedup = [chars[0]]
    for ch in chars[1:]:
        if ch != dedup[-1]:
            dedup.append(ch)
    if len(dedup) == 1:
        return _emit_stroke(dedup[0], pid, t_start, centers, key_w, rng, sigma_w, dt_per_key, rest_end_ms)

    anchors = [_noisy_xy(centers, ch, sigma_w, key_w, rng) for ch in dedup]
    steps_per_seg = 12
    raw_xy: list[tuple[float, float]] = []
    raw_t: list[float] = []
    t_cur = t_start

    for s in range(len(anchors) - 1):
        x0, y0 = anchors[s]
        x1, y1 = anchors[s + 1]
        seg_dt = dt_per_key
        for k in range(steps_per_seg):
            if s > 0 and k == 0:
                continue
            a = k / steps_per_seg
            if decelerate_at_keys:
                # Cosine ease-in-out slows near each key vertex (realistic human kinematics)
                a_pos = 0.5 - 0.5 * math.cos(math.pi * a)
            else:
                a_pos = a
            raw_xy.append((x0 + a_pos * (x1 - x0), y0 + a_pos * (y1 - y0)))
            raw_t.append(t_cur + a * seg_dt)
        t_cur += seg_dt

    raw_xy.append(anchors[-1])
    raw_t.append(t_cur)

    if smooth_passes > 0:
        raw_xy = _moving_average(raw_xy, smooth_passes)

    pts: list[KmPoint] = []
    for i, ((x, y), ti) in enumerate(zip(raw_xy, raw_t)):
        ev_type = KM_EVENT_DOWN if i == 0 else (KM_EVENT_UP if i == len(raw_xy) - 1 and rest_end_ms <= 0.0 else KM_EVENT_MOVE)
        pts.append(KmPoint(ti, x, y, 0.22, pid, ev_type))

    t_end = t_cur + rest_end_ms
    if rest_end_ms > 0.0:
        ex, ey = raw_xy[-1]
        steps = max(1, int(rest_end_ms / 40.0))
        for k in range(1, steps):
            tk = t_cur + (k / steps) * rest_end_ms
            pts.append(KmPoint(tk, ex + 0.15, ey - 0.15, 0.22, pid, KM_EVENT_MOVE))
        pts.append(KmPoint(t_end, ex, ey, 0.22, pid, KM_EVENT_UP))
    return pts, t_end


def _split_runs_by_hand(word: str) -> list[tuple[int, str]]:
    runs: list[tuple[int, str]] = []
    for ch in word:
        h = 0 if ch in LEFT_KEYS else 1
        if runs and runs[-1][0] == h:
            runs[-1] = (h, runs[-1][1] + ch)
        else:
            runs.append((h, ch))
    return runs


def make_two_thumb_trace(
    word: str,
    centers: dict[str, tuple[float, float]],
    key_w: float,
    rng: random.Random,
    sigma_w: float = 0.20,
    rest_end_ms: float = 0.0,
    early_land_ms: float = 0.0,
    gap_ms: float = 25.0,
) -> list[KmPoint]:
    folded = fold_target(word)
    runs = _split_runs_by_hand(folded)
    pts: list[KmPoint] = []
    t_prev_end = 0.0
    t_prev_start = 0.0
    t_prev_move_end = 0.0
    for idx, (hand, chars) in enumerate(runs):
        # Each physical touch-down gets a unique pointer_id so resting/early strokes
        # never collide artificially in extract_traces() (real OSes enforce this).
        pid = idx
        if idx == 0:
            t_start = 0.0
        elif early_land_ms > 0.0:
            # Land early relative to previous stroke's end, without inverting stroke starts.
            t_start = max(t_prev_start + 35.0, t_prev_end - early_land_ms)
        else:
            # Next thumb begins relative to when previous thumb *finished moving*,
            # even if the previous thumb rests on its last key before lifting!
            t_start = t_prev_move_end + gap_ms
        st_pts, t_end = _emit_stroke(
            chars, pid, t_start, centers, key_w, rng,
            sigma_w=sigma_w, dt_per_key=100.0, rest_end_ms=rest_end_ms,
        )
        pts.extend(st_pts)
        t_prev_start = t_start
        t_prev_end = t_end
        t_prev_move_end = t_end - rest_end_ms
    pts.sort(key=lambda p: p.t_ms)
    return pts


def make_mid_overlap_trace(
    word: str,
    centers: dict[str, tuple[float, float]],
    key_w: float,
    rng: random.Random,
    sigma_w: float = 0.12,
) -> list[KmPoint]:
    """Simulate a right-thumb tap on a middle-column key overlapping an earlier left-thumb swipe."""
    folded = fold_target(word)
    mid_idx = -1
    for i, ch in enumerate(folded):
        if i > 0 and i < len(folded) - 1 and ch in MIDDLE_KEYS:
            mid_idx = i
            break
    if mid_idx < 0:
        return make_two_thumb_trace(word, centers, key_w, rng, sigma_w=sigma_w)

    # Specifically stress the forward-only partner bug:
    # Stroke 0 (left thumb) swipes the ENTIRE word's remaining letters [0..end].
    # Stroke 1 (right thumb) taps the middle-column key strictly INSIDE Stroke 0's lifespan.
    left_part = folded[:mid_idx] + folded[mid_idx + 1:]
    mid_ch = folded[mid_idx]

    pts: list[KmPoint] = []
    l_pts, l_end = _emit_stroke(left_part, 0, 0.0, centers, key_w, rng, sigma_w=sigma_w, dt_per_key=100.0)
    pts.extend(l_pts)

    t_mid = max(25.0, min(l_end - 35.0, mid_idx * 95.0))
    r_pts, _ = _emit_stroke(mid_ch, 1, t_mid, centers, key_w, rng, sigma_w=sigma_w)
    pts.extend(r_pts)
    pts.sort(key=lambda p: p.t_ms)
    return pts


def make_one_thumb_trace(
    word: str,
    centers: dict[str, tuple[float, float]],
    key_w: float,
    rng: random.Random,
    sigma_w: float = 0.0,
    smooth_passes: int = 0,
    decelerate_at_keys: bool = False,
) -> list[KmPoint]:
    folded = fold_target(word)
    pts, _ = _emit_stroke(
        folded, 0, 0.0, centers, key_w, rng,
        sigma_w=sigma_w, dt_per_key=110.0,
        smooth_passes=smooth_passes,
        decelerate_at_keys=decelerate_at_keys,
    )
    return pts


def make_pure_taps(
    word: str,
    centers: dict[str, tuple[float, float]],
    key_w: float,
    rng: random.Random,
    sigma_w: float = 0.0,
) -> list[KmPoint]:
    folded = fold_target(word)
    pts: list[KmPoint] = []
    t = 0.0
    for idx, ch in enumerate(folded):
        st_pts, t_end = _emit_stroke(ch, idx % 2, t, centers, key_w, rng, sigma_w=sigma_w)
        pts.extend(st_pts)
        t = t_end + 35.0
    pts.sort(key=lambda p: p.t_ms)
    return pts


def build_simulation_suite(n_words: int = 300, seed: int = 20261221) -> dict[str, list[SimSample]]:
    layout = default_layout()
    centers, key_w, _ = key_centers(layout)
    words = sample_freq_words(n_words, seed=seed)
    multi_words = [w for w in words if len(w) >= 3]

    suite: dict[str, list[SimSample]] = {
        "two_thumb_clean": [],
        "two_thumb_rest_300ms": [],
        "two_thumb_early_200ms": [],
        "two_thumb_mid_overlap": [],
        "one_thumb_straight": [],
        "one_thumb_round_mod": [],
        "one_thumb_round_heavy": [],
        "short_flicks": [],
        "oov_taps": [],
        "context_homographs": [],
    }

    rng = random.Random(seed + 1)
    for w in words:
        suite["two_thumb_clean"].append(
            SimSample("two_thumb_clean", w, make_two_thumb_trace(w, centers, key_w, rng, sigma_w=0.20))
        )

    rng = random.Random(seed + 2)
    for w in words:
        suite["two_thumb_rest_300ms"].append(
            SimSample("two_thumb_rest_300ms", w, make_two_thumb_trace(w, centers, key_w, rng, sigma_w=0.20, rest_end_ms=300.0))
        )

    rng = random.Random(seed + 3)
    for w in words:
        suite["two_thumb_early_200ms"].append(
            SimSample("two_thumb_early_200ms", w, make_two_thumb_trace(w, centers, key_w, rng, sigma_w=0.20, early_land_ms=200.0))
        )

    rng = random.Random(seed + 4)
    for w in MID_OVERLAP_WORDS:
        suite["two_thumb_mid_overlap"].append(
            SimSample("two_thumb_mid_overlap", w, make_mid_overlap_trace(w, centers, key_w, rng, sigma_w=0.10))
        )

    rng = random.Random(seed + 5)
    for w in multi_words:
        suite["one_thumb_straight"].append(
            SimSample("one_thumb_straight", w, make_one_thumb_trace(w, centers, key_w, rng, sigma_w=0.0, smooth_passes=0))
        )

    rng = random.Random(seed + 6)
    for w in multi_words:
        suite["one_thumb_round_mod"].append(
            SimSample("one_thumb_round_mod", w, make_one_thumb_trace(w, centers, key_w, rng, sigma_w=0.15, smooth_passes=3, decelerate_at_keys=True))
        )

    rng = random.Random(seed + 7)
    for w in multi_words:
        suite["one_thumb_round_heavy"].append(
            SimSample("one_thumb_round_heavy", w, make_one_thumb_trace(w, centers, key_w, rng, sigma_w=0.15, smooth_passes=7, decelerate_at_keys=True))
        )

    rng = random.Random(seed + 8)
    for w in SHORT_FLICKS:
        suite["short_flicks"].append(
            SimSample("short_flicks", w, make_one_thumb_trace(w, centers, key_w, rng, sigma_w=0.0))
        )

    rng = random.Random(seed + 9)
    for w in OOV_WORDS:
        suite["oov_taps"].append(
            SimSample("oov_taps", w, make_pure_taps(w, centers, key_w, rng, sigma_w=0.0))
        )

    rng = random.Random(seed + 10)
    for p2, p1, target in CONTEXT_HOMOGRAPHS:
        pts = make_two_thumb_trace(target, centers, key_w, rng, sigma_w=0.05)
        suite["context_homographs"].append(
            SimSample("context_homographs", target, pts, prev1=p1, prev2=p2)
        )

    return suite

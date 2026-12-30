"""Stdlib ctypes wrapper matching core/include/keymonk_c.h verbatim."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

KM_MAX_KENLM_SLOTS = 2

# Touch event types
KM_EVENT_DOWN = 0
KM_EVENT_MOVE = 1
KM_EVENT_UP = 2
KM_EVENT_CANCEL = 3

# Candidate flags
KM_CAND_FLAG_LITERAL = 1 << 0
KM_CAND_FLAG_SHORTHAND = 1 << 1
KM_CAND_FLAG_CAPITALIZED = 1 << 2

QWERTY_ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm")

_DEFAULT_DYLIB = Path(__file__).resolve().parent.parent / "build" / "libkeymonk_core.dylib"


class KmPoint(ctypes.Structure):
    _fields_ = [
        ("t_ms", ctypes.c_double),
        ("x", ctypes.c_float),
        ("y", ctypes.c_float),
        ("size", ctypes.c_float),
        ("pointer_id", ctypes.c_int32),
        ("type", ctypes.c_int32),
    ]


class KmKeyRect(ctypes.Structure):
    _fields_ = [
        ("key_id", ctypes.c_uint8),
        ("x", ctypes.c_float),
        ("y", ctypes.c_float),
        ("w", ctypes.c_float),
        ("h", ctypes.c_float),
    ]


class KmCandidate(ctypes.Structure):
    _fields_ = [
        ("text", ctypes.c_char * 64),
        ("score", ctypes.c_float),
        ("flags", ctypes.c_uint32),
    ]


class KmKenlmBenchResult(ctypes.Structure):
    _fields_ = [
        ("ok", ctypes.c_int32),
        ("queries_run", ctypes.c_int32),
        ("load_ms", ctypes.c_double),
        ("query_total_ms", ctypes.c_double),
        ("sum_score", ctypes.c_double),
        ("error", ctypes.c_char * 128),
    ]


@dataclass(frozen=True)
class Candidate:
    text: str
    score: float
    flags: int

    @property
    def is_literal(self) -> bool:
        return bool(self.flags & KM_CAND_FLAG_LITERAL)

    @property
    def is_shorthand(self) -> bool:
        return bool(self.flags & KM_CAND_FLAG_SHORTHAND)

    @property
    def is_capitalized(self) -> bool:
        return bool(self.flags & KM_CAND_FLAG_CAPITALIZED)


@dataclass(frozen=True)
class KenlmBenchResult:
    ok: bool
    queries_run: int
    load_ms: float
    query_total_ms: float
    sum_score: float
    error: str


def build_qwerty_layout(
    keyboard_w: float = 393.0,
    keyboard_h: float = 162.0,
    h_gap: float = 4.0,
    v_gap: float = 8.0,
    top_y: float = 8.0,
) -> list[KmKeyRect]:
    """Build standard 26-key QWERTY layout (key_id 0..25 for 'a'..'z')."""
    row_h = (keyboard_h - top_y - 2 * v_gap) / 3.0
    key_w = (keyboard_w - 11 * h_gap) / 10.0
    rects: list[KmKeyRect] = []
    for row_idx, row in enumerate(QWERTY_ROWS):
        y = top_y + row_idx * (row_h + v_gap)
        row_total_w = len(row) * key_w + (len(row) - 1) * h_gap
        start_x = (keyboard_w - row_total_w) * 0.5
        for col_idx, ch in enumerate(row):
            x = start_x + col_idx * (key_w + h_gap)
            rects.append(
                KmKeyRect(
                    key_id=ord(ch) - ord("a"),
                    x=float(x),
                    y=float(y),
                    w=float(key_w),
                    h=float(row_h),
                )
            )
    rects.sort(key=lambda r: r.key_id)
    return rects


def _bind_functions(lib: ctypes.CDLL) -> None:
    c_engine_p = ctypes.c_void_p

    lib.km_engine_create.argtypes = []
    lib.km_engine_create.restype = c_engine_p

    lib.km_engine_destroy.argtypes = [c_engine_p]
    lib.km_engine_destroy.restype = None

    lib.km_engine_set_layout.argtypes = [
        c_engine_p,
        ctypes.POINTER(KmKeyRect),
        ctypes.c_int32,
    ]
    lib.km_engine_set_layout.restype = ctypes.c_int32

    lib.km_engine_load_trie.argtypes = [c_engine_p, ctypes.c_char_p]
    lib.km_engine_load_trie.restype = ctypes.c_int32

    lib.km_engine_trie_word_count.argtypes = [c_engine_p]
    lib.km_engine_trie_word_count.restype = ctypes.c_int32

    lib.km_engine_load_kenlm_lazy.argtypes = [
        c_engine_p,
        ctypes.c_int32,
        ctypes.c_char_p,
        ctypes.POINTER(ctypes.c_double),
        ctypes.c_char_p,
        ctypes.c_int32,
    ]
    lib.km_engine_load_kenlm_lazy.restype = ctypes.c_int32

    lib.km_engine_unload_kenlm.argtypes = [c_engine_p, ctypes.c_int32]
    lib.km_engine_unload_kenlm.restype = None

    lib.km_engine_kenlm_loaded.argtypes = [c_engine_p, ctypes.c_int32]
    lib.km_engine_kenlm_loaded.restype = ctypes.c_int32

    lib.km_engine_bench_kenlm.argtypes = [
        c_engine_p,
        ctypes.c_int32,
        ctypes.c_int32,
        ctypes.POINTER(KmKenlmBenchResult),
    ]
    lib.km_engine_bench_kenlm.restype = ctypes.c_int32

    lib.km_engine_decode_baseline_a.argtypes = [
        c_engine_p,
        ctypes.POINTER(KmPoint),
        ctypes.c_int32,
        ctypes.POINTER(KmCandidate),
        ctypes.c_int32,
    ]
    lib.km_engine_decode_baseline_a.restype = ctypes.c_int32

    lib.km_engine_decode_soft.argtypes = [
        c_engine_p,
        ctypes.POINTER(KmPoint),
        ctypes.c_int32,
        ctypes.POINTER(KmCandidate),
        ctypes.c_int32,
    ]
    lib.km_engine_decode_soft.restype = ctypes.c_int32

    if hasattr(lib, "km_engine_decode_soft_with_context"):
        lib.km_engine_decode_soft_with_context.argtypes = [
            c_engine_p,
            ctypes.POINTER(KmPoint),
            ctypes.c_int32,
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.POINTER(KmCandidate),
            ctypes.c_int32,
        ]
        lib.km_engine_decode_soft_with_context.restype = ctypes.c_int32

    if hasattr(lib, "km_engine_record_user_word"):
        lib.km_engine_record_user_word.argtypes = [c_engine_p, ctypes.c_char_p, ctypes.c_char_p]
        lib.km_engine_record_user_word.restype = ctypes.c_int32

    if hasattr(lib, "km_engine_load_personal_lm"):
        lib.km_engine_load_personal_lm.argtypes = [c_engine_p, ctypes.c_char_p]
        lib.km_engine_load_personal_lm.restype = ctypes.c_int32

    if hasattr(lib, "km_engine_save_personal_lm"):
        lib.km_engine_save_personal_lm.argtypes = [c_engine_p, ctypes.c_char_p]
        lib.km_engine_save_personal_lm.restype = ctypes.c_int32

    if hasattr(lib, "km_engine_clear_personal_lm"):
        lib.km_engine_clear_personal_lm.argtypes = [c_engine_p]
        lib.km_engine_clear_personal_lm.restype = None

    if hasattr(lib, "km_engine_set_calibration"):
        lib.km_engine_set_calibration.argtypes = [
            c_engine_p,
            ctypes.POINTER(ctypes.c_float),
            ctypes.POINTER(ctypes.c_float),
            ctypes.c_float,
            ctypes.c_float,
        ]
        lib.km_engine_set_calibration.restype = ctypes.c_int32


class KeymonkEngine:
    """Wrapper around km_engine_t* via libkeymonk_core.dylib."""

    def __init__(self, dylib_path: str | Path | None = None) -> None:
        path = Path(dylib_path) if dylib_path is not None else _DEFAULT_DYLIB
        if not path.exists():
            raise FileNotFoundError(f"Keymonk core dylib not found: {path}")
        self._lib = ctypes.CDLL(str(path))
        _bind_functions(self._lib)
        self._engine = self._lib.km_engine_create()
        if not self._engine:
            raise RuntimeError("km_engine_create returned NULL")

    def __enter__(self) -> KeymonkEngine:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        if getattr(self, "_engine", None):
            self._lib.km_engine_destroy(self._engine)
            self._engine = None

    def __del__(self) -> None:
        self.close()

    def _require_engine(self) -> ctypes.c_void_p:
        if not self._engine:
            raise RuntimeError("KeymonkEngine is closed")
        return self._engine

    def set_layout(self, keys: Sequence[KmKeyRect]) -> int:
        engine = self._require_engine()
        arr_t = KmKeyRect * len(keys)
        arr = arr_t(*keys)
        return int(self._lib.km_engine_set_layout(engine, arr, len(keys)))

    def set_qwerty_layout(
        self,
        keyboard_w: float = 393.0,
        keyboard_h: float = 162.0,
        h_gap: float = 4.0,
        v_gap: float = 8.0,
        top_y: float = 8.0,
    ) -> int:
        keys = build_qwerty_layout(
            keyboard_w=keyboard_w,
            keyboard_h=keyboard_h,
            h_gap=h_gap,
            v_gap=v_gap,
            top_y=top_y,
        )
        return self.set_layout(keys)

    def load_trie(self, path: str | Path) -> int:
        engine = self._require_engine()
        encoded = str(path).encode("utf-8")
        return int(self._lib.km_engine_load_trie(engine, encoded))

    def trie_word_count(self) -> int:
        engine = self._require_engine()
        return int(self._lib.km_engine_trie_word_count(engine))

    def load_kenlm_lazy(self, slot: int, path: str | Path) -> tuple[int, float, str]:
        if not (0 <= slot < KM_MAX_KENLM_SLOTS):
            raise ValueError(f"slot must be in [0, {KM_MAX_KENLM_SLOTS}), got {slot}")
        engine = self._require_engine()
        load_ms = ctypes.c_double(0.0)
        err_buf = ctypes.create_string_buffer(256)
        rc = int(
            self._lib.km_engine_load_kenlm_lazy(
                engine,
                int(slot),
                str(path).encode("utf-8"),
                ctypes.byref(load_ms),
                err_buf,
                len(err_buf),
            )
        )
        err_msg = err_buf.value.decode("utf-8", errors="replace")
        return rc, float(load_ms.value), err_msg

    def unload_kenlm(self, slot: int) -> None:
        if not (0 <= slot < KM_MAX_KENLM_SLOTS):
            raise ValueError(f"slot must be in [0, {KM_MAX_KENLM_SLOTS}), got {slot}")
        engine = self._require_engine()
        self._lib.km_engine_unload_kenlm(engine, int(slot))

    def kenlm_loaded(self, slot: int) -> bool:
        if not (0 <= slot < KM_MAX_KENLM_SLOTS):
            raise ValueError(f"slot must be in [0, {KM_MAX_KENLM_SLOTS}), got {slot}")
        engine = self._require_engine()
        return bool(self._lib.km_engine_kenlm_loaded(engine, int(slot)))

    def bench_kenlm(self, slot: int, num_queries: int = 1000) -> KenlmBenchResult:
        if not (0 <= slot < KM_MAX_KENLM_SLOTS):
            raise ValueError(f"slot must be in [0, {KM_MAX_KENLM_SLOTS}), got {slot}")
        engine = self._require_engine()
        res = KmKenlmBenchResult()
        self._lib.km_engine_bench_kenlm(engine, int(slot), int(num_queries), ctypes.byref(res))
        return KenlmBenchResult(
            ok=bool(res.ok),
            queries_run=int(res.queries_run),
            load_ms=float(res.load_ms),
            query_total_ms=float(res.query_total_ms),
            sum_score=float(res.sum_score),
            error=res.error.decode("utf-8", errors="replace"),
        )

    def _to_c_points(self, points: Iterable[KmPoint | dict | Sequence]) -> list[KmPoint]:
        c_points: list[KmPoint] = []
        event_map = {"down": KM_EVENT_DOWN, "move": KM_EVENT_MOVE, "up": KM_EVENT_UP, "cancel": KM_EVENT_CANCEL}
        for pt in points:
            if isinstance(pt, KmPoint):
                c_points.append(pt)
            elif isinstance(pt, dict):
                raw_type = pt["type"]
                ev_type = event_map[raw_type] if isinstance(raw_type, str) else int(raw_type)
                c_points.append(
                    KmPoint(
                        t_ms=float(pt.get("t_ms", pt.get("t", 0.0))),
                        x=float(pt["x"]),
                        y=float(pt["y"]),
                        size=float(pt.get("size", 18.0)),
                        pointer_id=int(pt["pointer_id"]),
                        type=ev_type,
                    )
                )
            else:
                t_ms, x, y, size, pointer_id, ev_type = pt
                c_points.append(
                    KmPoint(
                        t_ms=float(t_ms),
                        x=float(x),
                        y=float(y),
                        size=float(size),
                        pointer_id=int(pointer_id),
                        type=int(ev_type),
                    )
                )
        return c_points

    def _decode_with_fn(
        self,
        fn,
        points: Iterable[KmPoint | dict | Sequence],
        max_candidates: int = 10,
        prev1: str | None = None,
        prev2: str | None = None,
        with_context: bool = False,
    ) -> list[Candidate]:
        engine = self._require_engine()
        c_points = self._to_c_points(points)
        if max_candidates <= 0 or not c_points:
            return []
        pt_arr = (KmPoint * len(c_points))(*c_points)
        cand_arr = (KmCandidate * max_candidates)()
        if with_context:
            p1 = prev1.encode("utf-8") if prev1 else None
            p2 = prev2.encode("utf-8") if prev2 else None
            count = int(fn(engine, pt_arr, len(c_points), p1, p2, cand_arr, int(max_candidates)))
        else:
            count = int(fn(engine, pt_arr, len(c_points), cand_arr, int(max_candidates)))
        out: list[Candidate] = []
        for i in range(max(0, min(count, max_candidates))):
            c = cand_arr[i]
            out.append(
                Candidate(
                    text=c.text.decode("utf-8", errors="replace"),
                    score=float(c.score),
                    flags=int(c.flags),
                )
            )
        return out

    def decode_baseline_a(
        self,
        points: Iterable[KmPoint | dict | Sequence],
        max_candidates: int = 10,
    ) -> list[Candidate]:
        return self._decode_with_fn(self._lib.km_engine_decode_baseline_a, points, max_candidates)

    def decode_soft(
        self,
        points: Iterable[KmPoint | dict | Sequence],
        max_candidates: int = 10,
        prev1: str | None = None,
        prev2: str | None = None,
    ) -> list[Candidate]:
        if (prev1 or prev2) and hasattr(self._lib, "km_engine_decode_soft_with_context"):
            return self._decode_with_fn(
                self._lib.km_engine_decode_soft_with_context,
                points,
                max_candidates,
                prev1=prev1,
                prev2=prev2,
                with_context=True,
            )
        if hasattr(self._lib, "km_engine_decode_soft_with_context"):
            return self._decode_with_fn(
                self._lib.km_engine_decode_soft_with_context,
                points,
                max_candidates,
                prev1=prev1,
                prev2=prev2,
                with_context=True,
            )
        return self._decode_with_fn(self._lib.km_engine_decode_soft, points, max_candidates)

    def record_user_word(self, word: str, prev1: str | None = None) -> int:
        if not hasattr(self._lib, "km_engine_record_user_word"):
            return 0
        engine = self._require_engine()
        return int(
            self._lib.km_engine_record_user_word(
                engine,
                word.encode("utf-8"),
                prev1.encode("utf-8") if prev1 else None,
            )
        )

    def load_personal_lm(self, path: str | Path) -> int:
        if not hasattr(self._lib, "km_engine_load_personal_lm"):
            return 0
        engine = self._require_engine()
        return int(self._lib.km_engine_load_personal_lm(engine, str(path).encode("utf-8")))

    def save_personal_lm(self, path: str | Path) -> int:
        if not hasattr(self._lib, "km_engine_save_personal_lm"):
            return 0
        engine = self._require_engine()
        return int(self._lib.km_engine_save_personal_lm(engine, str(path).encode("utf-8")))

    def clear_personal_lm(self) -> None:
        if not hasattr(self._lib, "km_engine_clear_personal_lm"):
            return
        engine = self._require_engine()
        self._lib.km_engine_clear_personal_lm(engine)

    def set_calibration(
        self,
        dx_norm: Sequence[float] | None,
        dy_norm: Sequence[float] | None,
        sigma_x_scale: float = 1.0,
        sigma_y_scale: float = 1.0,
    ) -> int:
        if not hasattr(self._lib, "km_engine_set_calibration"):
            return 0
        engine = self._require_engine()
        dx_ptr = None
        dy_ptr = None
        if dx_norm is not None:
            if len(dx_norm) != 26:
                raise ValueError(f"dx_norm must have length 26, got {len(dx_norm)}")
            dx_arr = (ctypes.c_float * 26)(*[float(v) for v in dx_norm])
            dx_ptr = ctypes.cast(dx_arr, ctypes.POINTER(ctypes.c_float))
        if dy_norm is not None:
            if len(dy_norm) != 26:
                raise ValueError(f"dy_norm must have length 26, got {len(dy_norm)}")
            dy_arr = (ctypes.c_float * 26)(*[float(v) for v in dy_norm])
            dy_ptr = ctypes.cast(dy_arr, ctypes.POINTER(ctypes.c_float))
        return int(
            self._lib.km_engine_set_calibration(
                engine,
                dx_ptr,
                dy_ptr,
                ctypes.c_float(float(sigma_x_scale)),
                ctypes.c_float(float(sigma_y_scale)),
            )
        )

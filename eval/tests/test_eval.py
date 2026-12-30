"""Unit tests for DyadKeyboard eval pipeline."""

from __future__ import annotations

import ctypes
import json
from pathlib import Path
import sys
import tempfile
import unittest

_EVAL_DIR = Path(__file__).resolve().parent.parent
_REPO_ROOT = _EVAL_DIR.parent
if str(_EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(_EVAL_DIR))

import build_bench_lm
import build_trie
import eda
import keymonk_ctypes
import prompt_generator
import word_filter


def _make_qwerty_layout_dicts() -> list[dict]:
    rects = keymonk_ctypes.build_qwerty_layout()
    return [
        {
            "label": chr(ord("a") + r.key_id),
            "x": r.x,
            "y": r.y,
            "w": r.w,
            "h": r.h,
        }
        for r in rects
    ]


class TestBuildTrie(unittest.TestCase):
    def test_binary_format_homographs_and_multilang_folding(self) -> None:
        entries = [
            ("the", -2.5, 0),
            ("well", -5.2, 0),
            ("we'll", -4.8, build_trie.KM_WORD_FLAG_CONTRACTION_OR_DIACRITIC),
            ("its", -5.0, 0),
            ("it's", -4.6, build_trie.KM_WORD_FLAG_CONTRACTION_OR_DIACRITIC),
            ("btw", -6.1, build_trie.KM_WORD_FLAG_SHORTHAND),
            ("für", -5.5, 0),
            ("Straße", -6.0, 0),
            ("não", -4.9, 0),
            ("vc", -6.3, build_trie.KM_WORD_FLAG_SHORTHAND),
        ]
        blob = build_trie.compile_trie_bytes(entries, lang="de")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "test.trie"
            p.write_bytes(blob)
            parsed = build_trie.read_and_validate_trie(p)

        self.assertGreater(parsed.num_nodes, 10)
        well_hits = build_trie.lookup_trie(parsed, "well")
        self.assertEqual([w.surface for w in well_hits], ["we'll", "well"])
        self.assertTrue(well_hits[0].flags & build_trie.KM_WORD_FLAG_CONTRACTION_OR_DIACRITIC)

        btw_hits = build_trie.lookup_trie(parsed, "btw")
        self.assertEqual(len(btw_hits), 1)
        self.assertTrue(btw_hits[0].flags & build_trie.KM_WORD_FLAG_SHORTHAND)

        # German single-letter + digraph folding
        self.assertEqual([w.surface for w in build_trie.lookup_trie(parsed, "fur")], ["für"])
        self.assertEqual([w.surface for w in build_trie.lookup_trie(parsed, "fuer")], ["für"])
        self.assertEqual([w.surface for w in build_trie.lookup_trie(parsed, "strasse")], ["Straße"])
        self.assertEqual([w.surface for w in build_trie.lookup_trie(parsed, "strase")], ["Straße"])
        self.assertTrue(build_trie.lookup_trie(parsed, "strasse")[0].flags & build_trie.KM_WORD_FLAG_CAPITALIZED)

        # Portuguese diacritic folding
        self.assertEqual([w.surface for w in build_trie.lookup_trie(parsed, "nao")], ["não"])

    def test_seed_en_trie_asset_if_present(self) -> None:
        seed_path = _REPO_ROOT / "ios" / "GeneratedAssets" / "lexicon_en.trie"
        if not seed_path.exists():
            self.skipTest("ios/GeneratedAssets/lexicon_en.trie not generated yet")
        parsed = build_trie.read_and_validate_trie(seed_path)
        build_trie.spot_check_en(parsed)
        self.assertGreater(parsed.num_words, 10000)

        # Ensure zero blocked slurs in compiled EN trie.
        blocked = [w.surface for w in parsed.words if word_filter.is_blocked_word(w.surface)]
        self.assertEqual(blocked, [])

        # Ensure junk abbreviations removed while real words/shorthand remain.
        for junk in ("wh", "wth", "ig", "ooooh", "www", "csr", "cbr"):
            self.assertEqual(build_trie.lookup_trie(parsed, junk), [], f"junk leaked: {junk}")
        for keep, exp in [
            ("the", "the"), ("i", "I"), ("im", "I'm"), ("shes", "she's"),
            ("coffee", "coffee"), ("tomorrow", "tomorrow"), ("sam", "Sam"),
            ("podcast", "podcast"), ("btw", "btw"), ("rn", "rn"), ("bc", "bc"),
        ]:
            surfs = [w.surface for w in build_trie.lookup_trie(parsed, keep)]
            self.assertIn(exp, surfs, f"missing {exp} under {keep}: got {surfs}")

    def test_seed_pt_de_tries_and_slur_filter_if_present(self) -> None:
        pt_path = _REPO_ROOT / "ios" / "GeneratedAssets" / "lexicon_pt.trie"
        de_path = _REPO_ROOT / "ios" / "GeneratedAssets" / "lexicon_de.trie"
        if pt_path.exists():
            pt = build_trie.read_and_validate_trie(pt_path)
            self.assertGreater(pt.num_words, 25000)
            self.assertEqual([w.surface for w in pt.words if word_filter.is_blocked_word(w.surface)], [])
            for k, exp in [("nao", "não"), ("voce", "você"), ("amanha", "amanhã")]:
                self.assertIn(exp, [w.surface for w in build_trie.lookup_trie(pt, k)])
        if de_path.exists():
            de = build_trie.read_and_validate_trie(de_path)
            self.assertGreater(de.num_words, 25000)
            self.assertEqual([w.surface for w in de.words if word_filter.is_blocked_word(w.surface)], [])
            for k, exp in [("fur", "für"), ("fuer", "für"), ("uber", "über"), ("strasse", "Straße")]:
                self.assertIn(exp, [w.surface for w in build_trie.lookup_trie(de, k)])

        arpa_path = _REPO_ROOT / "data" / "corpora" / "lm_en.arpa"
        if arpa_path.exists():
            bad = []
            with arpa_path.open("r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("\\2-grams:"):
                        break
                    parts = line.strip().split("\t")
                    if len(parts) >= 2 and parts[1] not in ("<unk>", "<s>", "</s>"):
                        if word_filter.is_blocked_word(parts[1]):
                            bad.append(parts[1])
            self.assertEqual(bad, [])


class TestPromptGenerator(unittest.TestCase):
    def test_invariants_on_generated_prompts(self) -> None:
        data = prompt_generator.generate_prompts(seed=20261221)
        stats = data["stats"]

        self.assertEqual(stats["tutor"]["sentences"], 30)
        self.assertEqual(stats["tutor"]["isolated_words"], 15)
        self.assertEqual(len(data["sessions"]), 8)

        anchor_set = set(data["anchors"])
        self.assertEqual(len(anchor_set), 50)

        for sess in data["sessions"]:
            sid = sess["session_id"]
            if sid in ("s5", "s8"):
                self.assertEqual(sess["split"], "sealed_test")
            else:
                self.assertEqual(sess["split"], "train_cv")
            anchors = [it["text"] for it in sess["items"] if it["category"] == "anchor"]
            self.assertEqual(len(anchors), 50)
            self.assertEqual(set(anchors), anchor_set)

        for ch in ("q", "z", "x", "j", "v"):
            self.assertGreaterEqual(stats["rare_letters_non_anchor"][ch], 15)
            self.assertGreaterEqual(stats["rare_letters_total"][ch], 15)

        self.assertGreaterEqual(stats["s1_s8_total_words"], 1500)
        self.assertEqual(stats["pt_eval"]["sentences"], 25)
        self.assertEqual(stats["pt_eval"]["drills"], 10)
        self.assertEqual(stats["de_eval"]["sentences"], 25)
        self.assertEqual(stats["de_eval"]["drills"], 10)
        self.assertEqual(len(data["one_hand_sessions"]), 4)
        self.assertEqual([s["session_id"] for s in data["one_hand_sessions"]], ["oh_tutor", "oh_s1", "oh_s2", "oh_test"])
        for s in data["one_hand_sessions"]:
            self.assertEqual(s["input_mode"], "one_hand")
        self.assertEqual(data["one_hand_sessions"][0]["split"], "practice")
        self.assertEqual(data["one_hand_sessions"][3]["split"], "sealed_test")

        prompts_json = _REPO_ROOT / "ios" / "GeneratedAssets" / "prompts_v1.json"
        if prompts_json.exists():
            loaded = json.loads(prompts_json.read_text(encoding="utf-8"))
            self.assertEqual(loaded["version"], 1)
            self.assertEqual(len(loaded["sessions"]), 8)


class TestEda(unittest.TestCase):
    def test_eda_on_synthetic_jsonl(self) -> None:
        keys = _make_qwerty_layout_dicts()
        key_map = {k["label"]: k for k in keys}
        q_cx = key_map["q"]["x"] + 0.5 * key_map["q"]["w"]
        q_cy = key_map["q"]["y"] + 0.5 * key_map["q"]["h"]
        g_cx = key_map["g"]["x"] + 0.5 * key_map["g"]["w"]
        g_cy = key_map["g"]["y"] + 0.5 * key_map["g"]["h"]

        # Build a clean 2-stroke trial:
        # Stroke 1 (pointer 101): swipe starting on 'q', 120Hz (dt=8.333ms), with 6pt lift-off drift at end
        dt = 1000.0 / 120.0
        s1_events = [{"t": 0.0, "type": "down", "pointer_id": 101, "x": q_cx, "y": q_cy, "size": 18.0, "began_latency_ms": 22.0}]
        for k in range(1, 10):
            s1_events.append({
                "t": round(k * dt, 3),
                "type": "move",
                "pointer_id": 101,
                "x": q_cx + k * 5.0,
                "y": q_cy,
                "size": 18.0,
            })
        # Last sample at ~83.33ms, jump +6pt right vs ~40ms earlier
        s1_events.append({
            "t": round(10 * dt, 3),
            "type": "up",
            "pointer_id": 101,
            "x": q_cx + 9 * 5.0 + 6.0,
            "y": q_cy,
            "size": 16.0,
        })

        # Stroke 2 (pointer 202): tap on 'g' starting at 35ms (cross-thumb dt = 35ms)
        s2_events = [
            {"t": 35.0, "type": "down", "pointer_id": 202, "x": g_cx, "y": g_cy, "size": 19.0, "began_latency_ms": 4.0},
            {"t": round(35.0 + dt, 3), "type": "move", "pointer_id": 202, "x": g_cx + 2.0, "y": g_cy + 1.0, "size": 19.0},
            {"t": round(35.0 + 2 * dt, 3), "type": "up", "pointer_id": 202, "x": g_cx + 3.0, "y": g_cy + 1.0, "size": 17.0},
        ]

        merged = sorted(s1_events + s2_events, key=lambda e: e["t"])
        rec_clean = {
            "schema_version": 2,
            "session_id": "2026-12-26-s1",
            "prompt": "go quick",
            "prompt_category": "common",
            "device": {"model": "iPhone16,2", "ios_version": "27.0", "screen_w": 393.0, "screen_h": 852.0, "dpr": 3.0},
            "layout": {"keys": keys},
            "events": merged,
            "flag": "ok",
        }

        # Adversarial record with duplicate coalesced touch and timestamp inversion
        rec_dup = {
            "schema_version": 2,
            "session_id": "2026-12-26-s1",
            "prompt": "ok",
            "prompt_category": "common",
            "device": {"model": "iPhone16,2", "ios_version": "27.0", "screen_w": 393.0, "screen_h": 852.0, "dpr": 3.0},
            "layout": {"keys": keys},
            "events": [
                {"t": 10.0, "type": "down", "pointer_id": 1, "x": g_cx, "y": g_cy, "size": 18.0},
                {"t": 10.0, "type": "move", "pointer_id": 1, "x": g_cx, "y": g_cy, "size": 18.0},
                {"t": 5.0, "type": "up", "pointer_id": 1, "x": g_cx, "y": g_cy, "size": 18.0},
            ],
            "flag": "mistake",
        }

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "traces.jsonl"
            p.write_text(json.dumps(rec_clean) + "\n" + json.dumps(rec_dup) + "\n", encoding="utf-8")
            res = eda.analyze_file(p)

        self.assertEqual(res["num_records"], 2)
        self.assertEqual(res["schema_error_count"], 0)
        self.assertEqual(res["duplicate_check"]["duplicate_coalesced_exact"], 1)
        self.assertEqual(res["duplicate_check"]["non_monotonic_events"], 1)
        self.assertAlmostEqual(res["polling"]["implied_hz_p50"], 120.0, delta=0.5)
        self.assertEqual(res["strokes_per_word"]["total_strokes_per_word"], 1.0)
        self.assertEqual(res["tap_displacement"]["tap_count"], 2)
        self.assertGreater(res["lift_off_end_drift"]["dist_pt"]["mean"], 6.0)
        self.assertEqual(res["cross_thumb_landing_dt_ms"]["within_40ms_pct"], 100.0)
        self.assertEqual(res["edge_vs_center"]["edge_explicit_latency_ms"]["p50"], 22.0)
        self.assertEqual(res["edge_vs_center"]["center_explicit_latency_ms"]["p50"], 4.0)

        # Verify Android Schema v2 record (device.os_version instead of ios_version) validates cleanly
        rec_android = dict(rec_clean)
        rec_android["device"] = {"model": "Google Pixel 10 Pro", "os_version": "Android 17 (API 37)", "screen_w": 412.0, "screen_h": 915.0, "dpr": 3.0}
        with tempfile.TemporaryDirectory() as tmp:
            pa = Path(tmp) / "android.jsonl"
            pa.write_text(json.dumps(rec_android) + "\n", encoding="utf-8")
            resa = eda.analyze_file(pa)
        self.assertEqual(resa["schema_error_count"], 0)


class TestBuildBenchLm(unittest.TestCase):
    def test_synthetic_arpa_syntax_and_vocab(self) -> None:
        spec = build_bench_lm.BenchSpec(
            name="unit_test_arpa",
            num_context_words=20,
            bigrams_per_context=10,
            trigrams_per_bigram=6,
            vocab_size=300,
            seed=7,
        )
        vocab = build_bench_lm.build_realistic_vocab(spec.vocab_size, seed=spec.seed)
        self.assertEqual(len(vocab), 300)
        self.assertIn("the", vocab)
        self.assertIn("não", vocab)
        self.assertIn("für", vocab)

        with tempfile.TemporaryDirectory() as tmp:
            arpa_path = Path(tmp) / "test.arpa"
            n1, n2, n3 = build_bench_lm.write_synthetic_arpa(arpa_path, spec, vocab=vocab)
            v1, v2, v3 = build_bench_lm.validate_arpa_file(arpa_path)
            self.assertEqual((n1, n2, n3), (v1, v2, v3))
            self.assertEqual(v1, 303)
            self.assertEqual(v2, 20 * 10 + 2 * 20)
            self.assertEqual(v3, 20 * 10 * 6 + 20 * 10)


class TestKeymonkCtypes(unittest.TestCase):
    def test_abi_struct_sizes_and_layout(self) -> None:
        self.assertEqual(ctypes.sizeof(keymonk_ctypes.KmPoint), 32)
        self.assertEqual(ctypes.sizeof(keymonk_ctypes.KmKeyRect), 20)
        self.assertEqual(ctypes.sizeof(keymonk_ctypes.KmCandidate), 72)
        self.assertEqual(ctypes.sizeof(keymonk_ctypes.KmKenlmBenchResult), 160)

        rects = keymonk_ctypes.build_qwerty_layout()
        self.assertEqual(len(rects), 26)
        self.assertEqual([r.key_id for r in rects], list(range(26)))

    @unittest.skipUnless(
        (_REPO_ROOT / "build" / "libkeymonk_core.dylib").exists(),
        "build/libkeymonk_core.dylib not built yet",
    )
    def test_dylib_smoke(self) -> None:
        seed_trie = _REPO_ROOT / "ios" / "GeneratedAssets" / "lexicon_en.trie"
        with keymonk_ctypes.KeymonkEngine() as eng:
            self.assertEqual(eng.set_qwerty_layout(), 1)
            if seed_trie.exists():
                self.assertEqual(eng.load_trie(seed_trie), 1)
                self.assertGreater(eng.trie_word_count(), 10000)
            # Verify calibration & clear_personal_lm bindings work cleanly.
            self.assertEqual(eng.set_calibration([0.0] * 26, [0.0] * 26, 1.0, 0.9), 1)
            self.assertEqual(eng.set_calibration(None, None, 0.1, 1.0), 0)
            self.assertEqual(eng.set_calibration(None, None, 1.0, 1.0), 1)
            eng.clear_personal_lm()


if __name__ == "__main__":
    unittest.main()

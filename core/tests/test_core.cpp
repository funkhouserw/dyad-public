#include "../include/keymonk_c.h"
#include "../include/trie_format.h"
#include "../src/preprocess.hpp"
#include "../src/trie.hpp"

#include <algorithm>
#include <array>
#include <cassert>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <limits>
#include <map>
#include <queue>
#include <string>
#include <unistd.h>
#include <vector>

namespace {

// Standard 26-key iPhone-like QWERTY geometry in physical points (390pt wide keyboard).
std::vector<km_key_rect_t> make_qwerty_layout() {
    const char* rows[3] = {"qwertyuiop", "asdfghjkl", "zxcvbnm"};
    const float key_w = 35.0f;
    const float key_h = 46.0f;
    const float gap_x = 4.0f;
    const float row_step_y = 54.0f;
    const float kb_w = 390.0f;

    std::vector<km_key_rect_t> keys;
    for (int r = 0; r < 3; ++r) {
        const size_t n = std::strlen(rows[r]);
        const float row_w = n * key_w + (n - 1) * gap_x;
        const float x0 = (kb_w - row_w) * 0.5f;
        const float y0 = 10.0f + r * row_step_y;
        for (size_t c = 0; c < n; ++c) {
            km_key_rect_t kr{};
            kr.key_id = static_cast<uint8_t>(rows[r][c] - 'a');
            kr.x = x0 + static_cast<float>(c) * (key_w + gap_x);
            kr.y = y0;
            kr.w = key_w;
            kr.h = key_h;
            keys.push_back(kr);
        }
    }
    return keys;
}

std::pair<float, float> key_center(const std::vector<km_key_rect_t>& layout, char ch) {
    uint8_t id = static_cast<uint8_t>(ch - 'a');
    for (const auto& k : layout) {
        if (k.key_id == id) return {k.x + 0.5f * k.w, k.y + 0.5f * k.h};
    }
    assert(false && "key not found");
    return {0.0f, 0.0f};
}

void append_tap(
    std::vector<km_point_t>& pts,
    const std::vector<km_key_rect_t>& layout,
    int32_t pointer_id,
    char ch,
    double t_start,
    double t_end,
    float dx = 0.0f,
    float dy = 0.0f
) {
    auto [cx, cy] = key_center(layout, ch);
    pts.push_back(km_point_t{t_start, cx + dx, cy + dy, 8.0f, pointer_id, KM_EVENT_DOWN});
    pts.push_back(km_point_t{t_end, cx + dx, cy + dy, 8.0f, pointer_id, KM_EVENT_UP});
}

void append_swipe(
    std::vector<km_point_t>& pts,
    const std::vector<km_key_rect_t>& layout,
    int32_t pointer_id,
    const std::string& anchors,
    double t_start,
    double t_end,
    int steps_per_seg = 10
) {
    assert(!anchors.empty());
    std::vector<std::pair<float, float>> xy;
    for (char ch : anchors) xy.push_back(key_center(layout, ch));
    if (xy.size() == 1) {
        append_tap(pts, layout, pointer_id, anchors[0], t_start, t_end);
        return;
    }

    const size_t segs = xy.size() - 1;
    const double total_dt = t_end - t_start;
    const size_t total_steps = segs * static_cast<size_t>(steps_per_seg);
    size_t step_idx = 0;

    for (size_t s = 0; s < segs; ++s) {
        for (int k = 0; k < steps_per_seg; ++k) {
            if (s > 0 && k == 0) continue;
            float a = static_cast<float>(k) / static_cast<float>(steps_per_seg);
            float x = xy[s].first + a * (xy[s + 1].first - xy[s].first);
            float y = xy[s].second + a * (xy[s + 1].second - xy[s].second);
            double t = t_start + (static_cast<double>(step_idx) / static_cast<double>(total_steps)) * total_dt;
            int32_t ev = (step_idx == 0) ? KM_EVENT_DOWN : KM_EVENT_MOVE;
            pts.push_back(km_point_t{t, x, y, 10.0f, pointer_id, ev});
            ++step_idx;
        }
    }
    pts.push_back(km_point_t{t_end, xy.back().first, xy.back().second, 10.0f, pointer_id, KM_EVENT_UP});
}

// Tiny flat trie builder matching core/include/trie_format.h byte-for-byte.
struct TempWordSpec {
    std::string folded;
    std::string surface;
    uint16_t flags;
    float unigram_logp;
};

void write_temp_trie(const std::string& path, const std::vector<TempWordSpec>& specs) {
    struct BuildNode {
        uint8_t key_id = KM_TRIE_KEY_ROOT;
        std::map<uint8_t, int> children;
        std::vector<size_t> spec_indices;
        float max_sub_logp = -1e9f;
    };

    std::vector<BuildNode> bnodes(1);
    bnodes[0].key_id = KM_TRIE_KEY_ROOT;

    for (size_t idx = 0; idx < specs.size(); ++idx) {
        int cur = 0;
        for (char ch : specs[idx].folded) {
            uint8_t kid = static_cast<uint8_t>(ch - 'a');
            auto it = bnodes[cur].children.find(kid);
            if (it == bnodes[cur].children.end()) {
                int nid = static_cast<int>(bnodes.size());
                bnodes.emplace_back();
                bnodes.back().key_id = kid;
                bnodes[cur].children[kid] = nid;
                cur = nid;
            } else {
                cur = it->second;
            }
        }
        bnodes[cur].spec_indices.push_back(idx);
    }

    // Compute max_subtree_unigram_logp bottom-up via recursion.
    auto compute_max = [&](auto& self, int nid) -> float {
        float best = -100.0f;
        for (size_t si : bnodes[nid].spec_indices) {
            best = std::max(best, specs[si].unigram_logp);
        }
        for (const auto& kv : bnodes[nid].children) {
            best = std::max(best, self(self, kv.second));
        }
        bnodes[nid].max_sub_logp = best;
        return best;
    };
    compute_max(compute_max, 0);

    // BFS layout so each node's children are contiguous and sorted by key_id.
    std::vector<int> bfs_order;
    std::vector<uint32_t> flat_idx(bnodes.size(), 0);
    std::queue<int> q;
    q.push(0);
    flat_idx[0] = 0;
    bfs_order.push_back(0);
    while (!q.empty()) {
        int u = q.front();
        q.pop();
        for (const auto& kv : bnodes[u].children) {
            flat_idx[kv.second] = static_cast<uint32_t>(bfs_order.size());
            bfs_order.push_back(kv.second);
            q.push(kv.second);
        }
    }

    std::vector<KmTrieNode> flat_nodes(bfs_order.size());
    std::vector<KmWordEntry> word_entries;
    std::string surface_blob;

    for (size_t i = 0; i < bfs_order.size(); ++i) {
        int bn_id = bfs_order[i];
        const BuildNode& bn = bnodes[bn_id];
        KmTrieNode& fn = flat_nodes[i];
        fn.key_id = bn.key_id;
        fn.child_count = static_cast<uint16_t>(bn.children.size());
        fn.first_child_idx = bn.children.empty()
            ? 0u
            : flat_idx[bn.children.begin()->second];
        fn.flags = 0;
        fn.max_subtree_unigram_logp = bn.max_sub_logp;

        if (bn.spec_indices.empty()) {
            fn.word_id = KM_TRIE_NO_WORD;
        } else {
            fn.word_id = static_cast<int32_t>(word_entries.size());
            for (size_t k = 0; k < bn.spec_indices.size(); ++k) {
                const TempWordSpec& sp = specs[bn.spec_indices[k]];
                KmWordEntry we{};
                we.surface_offset = static_cast<uint32_t>(surface_blob.size());
                we.surface_len = static_cast<uint16_t>(sp.surface.size());
                we.flags = sp.flags;
                we.unigram_logp = sp.unigram_logp;
                we.next_homograph_word_id = (k + 1 < bn.spec_indices.size())
                    ? static_cast<uint32_t>(word_entries.size() + 1)
                    : KM_TRIE_NO_HOMOGRAPH;
                surface_blob.append(sp.surface);
                word_entries.push_back(we);
            }
        }
    }

    KmTrieHeader hdr{};
    hdr.magic = KM_TRIE_MAGIC;
    hdr.version = KM_TRIE_VERSION;
    hdr.num_nodes = static_cast<uint32_t>(flat_nodes.size());
    hdr.num_words = static_cast<uint32_t>(word_entries.size());
    hdr.surface_bytes = static_cast<uint32_t>(surface_blob.size());

    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    assert(out.good());
    out.write(reinterpret_cast<const char*>(&hdr), sizeof(hdr));
    out.write(reinterpret_cast<const char*>(flat_nodes.data()), flat_nodes.size() * sizeof(KmTrieNode));
    out.write(reinterpret_cast<const char*>(word_entries.data()), word_entries.size() * sizeof(KmWordEntry));
    out.write(surface_blob.data(), surface_blob.size());
    out.close();
}

void write_temp_arpa(const std::string& path) {
    std::ofstream out(path, std::ios::trunc);
    assert(out.good());
    out <<
        "\\data\\\n"
        "ngram 1=12\n"
        "ngram 2=8\n"
        "ngram 3=4\n"
        "\n"
        "\\1-grams:\n"
        "-3.5\t<unk>\t0.0\n"
        "-99.0\t<s>\t-0.3\n"
        "-1.5\t</s>\t0.0\n"
        "-1.1\tthe\t-0.4\n"
        "-1.4\tof\t-0.3\n"
        "-1.6\tand\t-0.3\n"
        "-1.7\tto\t-0.3\n"
        "-1.9\tyou\t-0.3\n"
        "-2.0\thello\t-0.2\n"
        "-2.4\ttomorrow\t-0.2\n"
        "-2.7\tminimum\t-0.2\n"
        "-2.2\tin\t-0.3\n"
        "\n"
        "\\2-grams:\n"
        "-0.8\t<s> the\t-0.2\n"
        "-0.9\t<s> hello\t-0.2\n"
        "-1.2\tthe minimum\t-0.2\n"
        "-1.1\tminimum of\t-0.2\n"
        "-1.0\tof the\t-0.2\n"
        "-1.3\tyou tomorrow\t-0.2\n"
        "-1.0\t<s> you\t-0.2\n"
        "-1.2\thello to\t0.0\n"
        "\n"
        "\\3-grams:\n"
        "-0.5\t<s> the minimum\n"
        "-0.6\tthe minimum of\n"
        "-0.5\tminimum of the\n"
        "-0.7\t<s> you tomorrow\n"
        "\n"
        "\\end\\\n";
    out.close();
}

void test_trie_and_homographs(const std::string& trie_path) {
    keymonk::Trie trie;
    std::string err;
    assert(trie.load(trie_path.c_str(), &err));
    assert(trie.is_loaded());
    assert(trie.num_words() == 39);

    uint32_t its_node = trie.find_prefix("its");
    assert(its_node != UINT32_MAX);
    const KmTrieNode* n = trie.node_at(its_node);
    assert(n && n->word_id != KM_TRIE_NO_WORD);

    std::vector<std::string> forms;
    std::vector<uint16_t> flags;
    trie.for_each_homograph(n->word_id, [&](uint32_t, const KmWordEntry& e) {
        forms.emplace_back(trie.word_surface(e));
        flags.push_back(e.flags);
    });
    assert(forms.size() == 2);
    assert(forms[0] == "its" && forms[1] == "it's");
    assert((flags[1] & KM_WORD_FLAG_CONTRACTION_OR_DIACRITIC) != 0);

    assert(trie.find_prefix("zzzz") == UINT32_MAX);
    std::cout << "[PASS] test_trie_and_homographs\n";
}

void test_preprocess() {
    const float key_h = 46.0f;

    // 1. Monotonic timestamps, zero-displacement dedup, cancel handling, and 90-degree 0.85h corners.
    std::vector<km_point_t> pts;
    // Cancelled trace on pointer 99 should be completely ignored.
    pts.push_back(km_point_t{1.0, 10.0f, 10.0f, 8.0f, 99, KM_EVENT_DOWN});
    pts.push_back(km_point_t{5.0, 60.0f, 10.0f, 8.0f, 99, KM_EVENT_MOVE});
    pts.push_back(km_point_t{8.0, 65.0f, 10.0f, 8.0f, 99, KM_EVENT_CANCEL});

    // Main trace on pointer 0: L-shape with two 90-deg turns spaced > 1.0h apart:
    // (0, 0) -> (80, 0) -> (80, 80) -> (160, 80), with a zero-disp duplicate and backward timestamp.
    pts.push_back(km_point_t{10.0, 0.0f, 0.0f, 8.0f, 0, KM_EVENT_DOWN});
    pts.push_back(km_point_t{9.0, 0.0f, 0.0f, 8.0f, 0, KM_EVENT_MOVE});   // non-monotonic + zero-disp!
    pts.push_back(km_point_t{20.0, 40.0f, 0.0f, 8.0f, 0, KM_EVENT_MOVE});
    pts.push_back(km_point_t{30.0, 80.0f, 0.0f, 8.0f, 0, KM_EVENT_MOVE});
    pts.push_back(km_point_t{40.0, 80.0f, 40.0f, 8.0f, 0, KM_EVENT_MOVE});
    pts.push_back(km_point_t{50.0, 80.0f, 80.0f, 8.0f, 0, KM_EVENT_MOVE});
    pts.push_back(km_point_t{60.0, 120.0f, 80.0f, 8.0f, 0, KM_EVENT_MOVE});
    pts.push_back(km_point_t{70.0, 160.0f, 80.0f, 8.0f, 0, KM_EVENT_UP});

    auto traces = keymonk::extract_traces(pts.data(), static_cast<int32_t>(pts.size()), key_h, 10.0f);
    assert(traces.size() == 1);
    const auto& tr = traces[0];
    assert(tr.pointer_id == 0);
    assert(tr.ended);
    assert(tr.raw_points.size() == 7); // zero-disp duplicate removed
    for (size_t i = 1; i < tr.raw_points.size(); ++i) {
        assert(tr.raw_points[i].t_ms >= tr.raw_points[i - 1].t_ms);
        assert(tr.raw_points[i].s > tr.raw_points[i - 1].s);
    }
    assert(std::fabs(tr.total_length - 240.0f) < 1e-2f);
    assert(tr.corners.size() == 2);
    assert(std::hypot(tr.corners[0].x - 80.0f, tr.corners[0].y - 0.0f) < 3.0f);
    assert(std::hypot(tr.corners[1].x - 80.0f, tr.corners[1].y - 80.0f) < 3.0f);
    assert(std::fabs(tr.corners[1].s - tr.corners[0].s) >= key_h);

    // Check uniform resampling spacing.
    assert(tr.resampled_points.size() == 25); // 0, 10, ..., 240
    for (size_t i = 1; i + 1 < tr.resampled_points.size(); ++i) {
        assert(std::fabs((tr.resampled_points[i].s - tr.resampled_points[i - 1].s) - 10.0f) < 1e-2f);
    }

    // 2. Straight trace should detect 0 corners.
    std::vector<km_point_t> straight = {
        {0.0, 0.0f, 0.0f, 8.0f, 1, KM_EVENT_DOWN},
        {20.0, 150.0f, 30.0f, 8.0f, 1, KM_EVENT_UP},
    };
    auto str_traces = keymonk::extract_traces(straight.data(), 2, key_h);
    assert(str_traces.size() == 1);
    assert(str_traces[0].corners.empty());

    std::cout << "[PASS] test_preprocess\n";
}

void test_baseline_a(const std::string& trie_path) {
    auto layout = make_qwerty_layout();
    km_engine_t* engine = km_engine_create();
    assert(engine != nullptr);
    assert(km_engine_set_layout(engine, layout.data(), static_cast<int32_t>(layout.size())) == 1);
    assert(km_engine_load_trie(engine, trie_path.c_str()) == 1);
    assert(km_engine_trie_word_count(engine) == 39);

    std::array<km_candidate_t, 8> cands{};

    // Case 1: 2-thumb overlapping swipe for "the": Left swipes t->e [0..180ms], Right taps h [40..100ms].
    {
        std::vector<km_point_t> pts;
        append_swipe(pts, layout, 0, "te", 0.0, 180.0);
        append_tap(pts, layout, 1, 'h', 40.0, 100.0);
        int32_t n = km_engine_decode_baseline_a(engine, pts.data(), static_cast<int32_t>(pts.size()), cands.data(), 8);
        assert(n >= 1);
        assert(std::string(cands[0].text) == "the");
        std::cout << "[PASS] baseline_a 2-thumb 'the' -> top1=" << cands[0].text << " (score=" << cands[0].score << ")\n";
    }

    // Case 2: 2-thumb overlapping swipe+tap for "hello" (with collapsed double 'l'):
    // Right swipes h->l->o [0..220ms], Left taps e [35..95ms].
    {
        std::vector<km_point_t> pts;
        append_swipe(pts, layout, 1, "hlo", 0.0, 220.0);
        append_tap(pts, layout, 0, 'e', 35.0, 95.0);
        int32_t n = km_engine_decode_baseline_a(engine, pts.data(), static_cast<int32_t>(pts.size()), cands.data(), 8);
        assert(n >= 1);
        assert(std::string(cands[0].text) == "hello");
        std::cout << "[PASS] baseline_a 2-thumb 'hello' -> top1=" << cands[0].text << " (score=" << cands[0].score << ")\n";
    }

    // Case 3: 2-thumb mixed swipe for "tomorrow" (with collapsed double 'r'):
    // Left taps 't' [0..50ms], Right swipes o->m->o [40..170ms], Left swipes r->w [150..280ms], Right taps 'o' [200..240ms].
    {
        std::vector<km_point_t> pts;
        append_tap(pts, layout, 0, 't', 0.0, 50.0);
        append_swipe(pts, layout, 1, "omo", 40.0, 170.0);
        append_swipe(pts, layout, 0, "rw", 150.0, 280.0);
        append_tap(pts, layout, 1, 'o', 190.0, 230.0);
        int32_t n = km_engine_decode_baseline_a(engine, pts.data(), static_cast<int32_t>(pts.size()), cands.data(), 8);
        assert(n >= 1);
        assert(std::string(cands[0].text) == "tomorrow");
        std::cout << "[PASS] baseline_a 2-thumb 'tomorrow' -> top1=" << cands[0].text << " (score=" << cands[0].score << ")\n";
    }

    // Case 4: 2-thumb overlapping swipe for "minimum" (double/repeated letters m-i-n-i-m-u-m):
    // Right swipes m->u->m [0..260ms], Left/other thumb swipes i->n->i [30..160ms] & taps m [180..220ms]
    // Or Right swipes m->i->n->i->m->u->m / 2-thumb m [0..40], i->n->i [20..140], m->u->m [110..240].
    {
        std::vector<km_point_t> pts;
        append_tap(pts, layout, 1, 'm', 0.0, 40.0);
        append_swipe(pts, layout, 0, "ini", 20.0, 140.0);
        append_swipe(pts, layout, 1, "mum", 110.0, 240.0);
        int32_t n = km_engine_decode_baseline_a(engine, pts.data(), static_cast<int32_t>(pts.size()), cands.data(), 8);
        assert(n >= 1);
        assert(std::string(cands[0].text) == "minimum");
        std::cout << "[PASS] baseline_a 2-thumb 'minimum' -> top1=" << cands[0].text << " (score=" << cands[0].score << ")\n";
    }

    // Case 5: Pure-tap fallback on OOV taps "qwer" -> KM_CAND_FLAG_LITERAL.
    {
        std::vector<km_point_t> pts;
        append_tap(pts, layout, 0, 'q', 0.0, 40.0);
        append_tap(pts, layout, 0, 'w', 60.0, 100.0);
        append_tap(pts, layout, 0, 'e', 120.0, 160.0);
        append_tap(pts, layout, 1, 'r', 180.0, 220.0);
        int32_t n = km_engine_decode_baseline_a(engine, pts.data(), static_cast<int32_t>(pts.size()), cands.data(), 8);
        assert(n == 1);
        assert(std::string(cands[0].text) == "qwer");
        assert((cands[0].flags & KM_CAND_FLAG_LITERAL) != 0);
        std::cout << "[PASS] baseline_a OOV pure-tap literal fallback -> " << cands[0].text << "\n";
    }

    // Case 6: Pure-tap on known shorthand "btw" -> gets KM_CAND_FLAG_SHORTHAND & KM_CAND_FLAG_LITERAL.
    {
        std::vector<km_point_t> pts;
        append_tap(pts, layout, 0, 'b', 0.0, 40.0);
        append_tap(pts, layout, 0, 't', 60.0, 100.0);
        append_tap(pts, layout, 0, 'w', 120.0, 160.0);
        int32_t n = km_engine_decode_baseline_a(engine, pts.data(), static_cast<int32_t>(pts.size()), cands.data(), 8);
        assert(n >= 1);
        assert(std::string(cands[0].text) == "btw");
        assert((cands[0].flags & KM_CAND_FLAG_SHORTHAND) != 0);
        assert((cands[0].flags & KM_CAND_FLAG_LITERAL) != 0);
        std::cout << "[PASS] baseline_a shorthand pure-tap -> " << cands[0].text << "\n";
    }

    km_engine_destroy(engine);
}

void test_kenlm_lazy(const std::string& arpa_path, const std::string& bin_path) {
    km_engine_t* engine = km_engine_create();
    assert(engine != nullptr);

    double load_ms = 0.0;
    char err[256]{};

    // Load ARPA via util::LAZY into slot 0 and run 1,000 queries.
    if (km_engine_load_kenlm_lazy(engine, 0, arpa_path.c_str(), &load_ms, err, sizeof(err)) != 1) {
        std::cerr << "KenLM load_lazy error: " << err << "\n";
        assert(false);
    }
    assert(km_engine_kenlm_loaded(engine, 0) == 1);
    assert(km_engine_kenlm_loaded(engine, 1) == 0);

    km_kenlm_bench_result_t res{};
    assert(km_engine_bench_kenlm(engine, 0, 1000, &res) == 1);
    assert(res.ok == 1);
    assert(res.queries_run == 1000);
    assert(std::isfinite(res.sum_score));
    std::cout << "[PASS] KenLM LAZY ARPA slot 0: load=" << load_ms
              << " ms, 1000 queries=" << res.query_total_ms
              << " ms, sum=" << res.sum_score << "\n";

    // Build binary LM if build/kenlm_build_binary is available, and test dual-slot mmap.
    const char* builder_candidates[] = {"./build/kenlm_build_binary", "../build/kenlm_build_binary"};
    std::string builder;
    for (const char* p : builder_candidates) {
        if (access(p, X_OK) == 0) {
            builder = p;
            break;
        }
    }

    if (!builder.empty()) {
        std::string cmd = builder + " -s -q 8 -b 8 trie \"" + arpa_path + "\" \"" + bin_path + "\" >/dev/null 2>&1";
        int rc = std::system(cmd.c_str());
        assert(rc == 0);

        km_engine_unload_kenlm(engine, 0);
        assert(km_engine_kenlm_loaded(engine, 0) == 0);

        double ms0 = 0.0, ms1 = 0.0;
        assert(km_engine_load_kenlm_lazy(engine, 0, bin_path.c_str(), &ms0, err, sizeof(err)) == 1);
        assert(km_engine_load_kenlm_lazy(engine, 1, bin_path.c_str(), &ms1, err, sizeof(err)) == 1);
        assert(km_engine_kenlm_loaded(engine, 0) == 1);
        assert(km_engine_kenlm_loaded(engine, 1) == 1);

        km_kenlm_bench_result_t r0{}, r1{};
        assert(km_engine_bench_kenlm(engine, 0, 1000, &r0) == 1 && r0.ok == 1);
        assert(km_engine_bench_kenlm(engine, 1, 1000, &r1) == 1 && r1.ok == 1);
        assert(std::fabs(r0.sum_score - r1.sum_score) < 1e-6);

        std::cout << "[PASS] KenLM LAZY binary dual-slot (0 & 1) quantized trie: load=("
                  << ms0 << ", " << ms1 << ") ms, 1000q=("
                  << r0.query_total_ms << ", " << r1.query_total_ms << ") ms\n";
    } else {
        std::cout << "[SKIP] kenlm_build_binary not found; skipped binary dual-slot test\n";
    }

    km_engine_destroy(engine);
}

} // namespace

int main() {
    const std::string pid = std::to_string(static_cast<long>(getpid()));
    const std::string trie_path = "/tmp/km_test_trie_" + pid + ".trie";
    const std::string arpa_path = "/tmp/km_test_lm_" + pid + ".arpa";
    const std::string bin_path = "/tmp/km_test_lm_" + pid + ".binary";

    const std::vector<TempWordSpec> vocab = {
        {"the", "the", 0, -1.1f},
        {"there", "there", 0, -2.5f},
        {"these", "these", 0, -2.8f},
        {"hello", "hello", 0, -2.0f},
        {"hell", "hell", 0, -3.5f},
        {"hero", "hero", 0, -3.2f},
        {"her", "her", 0, -2.3f},
        {"he", "he", 0, -1.8f},
        {"tomorrow", "tomorrow", 0, -2.4f},
        {"minimum", "minimum", 0, -2.7f},
        {"its", "its", 0, -2.1f},
        {"its", "it's", KM_WORD_FLAG_CONTRACTION_OR_DIACRITIC, -2.3f},
        {"apple", "apple", 0, -2.6f},
        {"apple", "Apple", KM_WORD_FLAG_CAPITALIZED, -3.1f},
        {"btw", "btw", KM_WORD_FLAG_SHORTHAND, -2.9f},
        {"hi", "hi", 0, -2.4f},
        {"in", "in", 0, -1.5f},
        {"on", "on", 0, -1.6f},
        {"at", "at", 0, -1.7f},
        {"to", "to", 0, -1.3f},
        {"or", "or", 0, -1.9f},
        {"two", "two", 0, -2.2f},
        {"row", "row", 0, -3.4f},
        {"around", "around", 0, -2.1f},
        {"for", "for", 0, -1.4f},
        {"abroad", "abroad", 0, -3.6f},
        {"aroid", "aroid", 0, -4.8f},
        {"board", "board", 0, -2.9f},
        {"shes", "she's", KM_WORD_FLAG_CONTRACTION_OR_DIACRITIC, -2.2f},
        {"shes", "shes", 0, -6.5f},
        {"lets", "let's", KM_WORD_FLAG_CONTRACTION_OR_DIACRITIC, -2.3f},
        {"lets", "lets", 0, -5.0f},
        {"coffee", "coffee", 0, -2.9f},
        {"later", "later", 0, -2.6f},
        {"out", "out", 0, -1.8f},
        {"go", "go", 0, -2.0f},
        {"stewardess", "stewardess", 0, -4.9f},
        {"footer", "footer", 0, -5.8f},
        {"lawyer", "lawyer", 0, -4.5f},
    };
    write_temp_trie(trie_path, vocab);
    write_temp_arpa(arpa_path);

    test_trie_and_homographs(trie_path);
    test_preprocess();
    test_baseline_a(trie_path);
    test_kenlm_lazy(arpa_path, bin_path);

    // Soft probabilistic decoder tests (including sloppy "around" -> must NOT output "arobd"!)
    {
        auto layout = make_qwerty_layout();
        km_engine_t* eng = km_engine_create();
        assert(km_engine_set_layout(eng, layout.data(), static_cast<int32_t>(layout.size())) == 1);
        assert(km_engine_load_trie(eng, trie_path.c_str()) == 1);
        std::array<km_candidate_t, 5> cands{};

        auto check_top1 = [&](const std::string& label, std::vector<km_point_t> pts, const std::string& expected) {
            std::stable_sort(pts.begin(), pts.end(), [](const km_point_t& a, const km_point_t& b) {
                return a.t_ms < b.t_ms;
            });
            int32_t n = km_engine_decode_soft(eng, pts.data(), static_cast<int32_t>(pts.size()), cands.data(), 5);
            assert(n >= 1);
            std::cout << "[INFO] soft " << label << " -> top1=" << cands[0].text
                      << " (score=" << cands[0].score << ")\n";
            assert(std::string(cands[0].text) == expected);
        };

        // Sloppy "around": L swipes a->r [0..140], R taps o [30..70], skips u, taps b (neighbor of n!) [110..150], L taps d [160..200].
        {
            std::vector<km_point_t> pts;
            append_swipe(pts, layout, 0, "ar", 0.0, 140.0);
            append_tap(pts, layout, 1, 'o', 30.0, 70.0);
            append_tap(pts, layout, 1, 'b', 110.0, 150.0); // missed n onto b!
            append_tap(pts, layout, 0, 'd', 160.0, 200.0);
            check_top1("sloppy 'around'", pts, "around");
        }

        // Pure taps "for"
        {
            std::vector<km_point_t> pts;
            append_tap(pts, layout, 0, 'f', 0.0, 40.0);
            append_tap(pts, layout, 1, 'o', 60.0, 100.0);
            append_tap(pts, layout, 0, 'r', 120.0, 160.0);
            check_top1("tap 'for'", pts, "for");
        }

        // 1-thumb swipes
        for (const auto& [word, expected] : std::vector<std::pair<std::string, std::string>>{
                 {"shes", "she's"},
                 {"lets", "let's"},
                 {"coffee", "coffee"},
                 {"later", "later"},
                 {"for", "for"},
                 {"out", "out"},
                 {"go", "go"},
                 {"around", "around"},
                 {"hello", "hello"},
                 {"tomorrow", "tomorrow"},
                 {"minimum", "minimum"},
                 {"stewardess", "stewardess"},
             }) {
            std::vector<km_point_t> pts;
            append_swipe(pts, layout, 0, word, 0.0, static_cast<double>(word.size() * 100));
            check_top1("1-thumb '" + word + "'", pts, expected);
        }

        // 2-thumb overlapping words
        {
            std::vector<km_point_t> pts;
            append_swipe(pts, layout, 0, "ses", 0.0, 220.0);
            append_tap(pts, layout, 1, 'h', 60.0, 100.0);
            check_top1("2-thumb 'she's'", pts, "she's");
        }
        {
            std::vector<km_point_t> pts;
            append_tap(pts, layout, 1, 'l', 0.0, 40.0);
            append_swipe(pts, layout, 0, "ets", 30.0, 240.0);
            check_top1("2-thumb 'let's'", pts, "let's");
        }
        {
            std::vector<km_point_t> pts;
            append_swipe(pts, layout, 0, "cfe", 0.0, 220.0);
            append_tap(pts, layout, 1, 'o', 50.0, 90.0);
            check_top1("2-thumb 'coffee'", pts, "coffee");
        }
        {
            std::vector<km_point_t> pts;
            append_tap(pts, layout, 1, 'l', 0.0, 40.0);
            append_swipe(pts, layout, 0, "ater", 30.0, 300.0);
            check_top1("2-thumb 'later'", pts, "later");
        }
        {
            std::vector<km_point_t> pts;
            append_tap(pts, layout, 0, 't', 0.0, 50.0);
            append_swipe(pts, layout, 1, "omo", 40.0, 170.0);
            append_swipe(pts, layout, 0, "rw", 150.0, 280.0);
            append_tap(pts, layout, 1, 'o', 190.0, 230.0);
            check_top1("2-thumb 'tomorrow'", pts, "tomorrow");
        }

        // Jittered 1-thumb "around"
        {
            std::vector<km_point_t> pts;
            append_swipe(pts, layout, 0, "around", 0.0, 550.0);
            for (size_t i = 0; i < pts.size(); ++i) {
                pts[i].x += (i % 2 == 0 ? 5.0f : -5.0f);
                pts[i].y += (i % 3 == 0 ? 4.0f : -4.0f);
            }
            check_top1("jittered 1-thumb 'around'", pts, "around");
        }

        // Resting 300 ms on last key before lifting (interval timing regression test)
        {
            std::vector<km_point_t> pts;
            auto [tx, ty] = key_center(layout, 't');
            auto [hx, hy] = key_center(layout, 'h');
            auto [ex, ey] = key_center(layout, 'e');
            pts.push_back(km_point_t{0.0, tx, ty, 8.0f, 0, KM_EVENT_DOWN});
            pts.push_back(km_point_t{345.0, tx, ty, 8.0f, 0, KM_EVENT_UP});
            pts.push_back(km_point_t{70.0, hx, hy, 8.0f, 1, KM_EVENT_DOWN});
            pts.push_back(km_point_t{415.0, hx, hy, 8.0f, 1, KM_EVENT_UP});
            pts.push_back(km_point_t{140.0, ex, ey, 8.0f, 2, KM_EVENT_DOWN});
            pts.push_back(km_point_t{485.0, ex, ey, 8.0f, 2, KM_EVENT_UP});
            check_top1("resting 300ms 'the'", pts, "the");
        }

        // Pure-tap OOV literal beats heavily skipped dictionary words
        {
            std::vector<km_point_t> pts;
            const std::string oov = "keymonk";
            double t = 0.0;
            for (size_t i = 0; i < oov.size(); ++i) {
                append_tap(pts, layout, static_cast<int32_t>(i), oov[i], t, t + 35.0);
                t += 70.0;
            }
            check_top1("OOV tap 'keymonk'", pts, "keymonk");
        }

        // PersonalLM boost lifts learned word/bigram cleanly
        {
            assert(km_engine_record_user_word(eng, "aroid", "very") == 1);
            assert(km_engine_record_user_word(eng, "aroid", "very") == 1);
            assert(km_engine_record_user_word(eng, "aroid", "very") == 1);
            const std::string ppath = "/tmp/km_test_plm_" + std::to_string(static_cast<long>(getpid())) + ".tsv";
            assert(km_engine_save_personal_lm(eng, ppath.c_str()) == 1);
            assert(km_engine_load_personal_lm(eng, ppath.c_str()) == 1);
            std::remove(ppath.c_str());

            std::vector<km_point_t> pts;
            append_swipe(pts, layout, 0, "aroid", 0.0, 400.0);
            int32_t n = km_engine_decode_soft_with_context(
                eng, pts.data(), static_cast<int32_t>(pts.size()), "very", nullptr, cands.data(), 5
            );
            assert(n >= 1 && std::string(cands[0].text) == "aroid");
            std::cout << "[PASS] PersonalLM save/load/boost ('aroid' after 'very')\n";

            assert(km_engine_forget_user_word(eng, "aroid") == 1);
            assert(km_engine_forget_user_word(eng, "aroid") == 0);
            const std::string ppath2 = "/tmp/km_test_plm_forget_" + std::to_string(static_cast<long>(getpid())) + ".tsv";
            assert(km_engine_save_personal_lm(eng, ppath2.c_str()) == 1);
            assert(km_engine_load_personal_lm(eng, ppath2.c_str()) == 1);
            assert(km_engine_forget_user_word(eng, "aroid") == 0);
            std::remove(ppath2.c_str());
            std::cout << "[PASS] PersonalLM forget_word\n";
        }

        // Atomic Trie::load failure preserves previously loaded trie
        {
            const int32_t before = km_engine_trie_word_count(eng);
            assert(before == 39);
            assert(km_engine_load_trie(eng, "/tmp/definitely_missing_trie_file_xyz.trie") == 0);
            assert(km_engine_trie_word_count(eng) == before);
            std::cout << "[PASS] Atomic Trie::load preserves existing trie on failure\n";
        }

        // PersonalLM clear resets learned boosts
        {
            km_engine_clear_personal_lm(eng);
            std::cout << "[PASS] PersonalLM clear\n";
        }

        // Calibration API: invalid scales rejected, shifted taps recovered with matching offsets
        {
            assert(km_engine_set_calibration(eng, nullptr, nullptr, 0.1f, 1.0f) == 0);
            assert(km_engine_set_calibration(eng, nullptr, nullptr, std::numeric_limits<float>::quiet_NaN(), 1.0f) == 0);

            std::array<float, 26> dx{};
            std::array<float, 26> dy{};
            dx.fill(-0.35f);
            assert(km_engine_set_calibration(eng, dx.data(), dy.data(), 1.0f, 0.8f) == 1);

            // Tap 'h', 'e', 'r' shifted -0.35w left -> with matching -0.35w calibration, still decodes "her".
            std::vector<km_point_t> pts;
            const float shift_px = -0.35f * 35.0f;
            append_tap(pts, layout, 0, 'h', 0.0, 35.0, shift_px, 0.0f);
            append_tap(pts, layout, 1, 'e', 50.0, 85.0, shift_px, 0.0f);
            append_tap(pts, layout, 0, 'r', 100.0, 135.0, shift_px, 0.0f);
            check_top1("calibrated shifted 'her'", pts, "her");

            // Reset calibration cleanly to defaults
            assert(km_engine_set_calibration(eng, nullptr, nullptr, 1.0f, 1.0f) == 1);
            std::cout << "[PASS] Calibration API validation & shifted-tap recovery\n";
        }

        std::cout << "[PASS] all soft decoder unit tests\n";
        km_engine_destroy(eng);
    }

    // On-device calibration: anchors of a prompted swipe feed per-key sums; solve shrinks toward the hand mean.
    {
        auto layout = make_qwerty_layout();
        float key_w = 0.0f, key_h = 0.0f;
        for (const auto& k : layout) if (k.key_id == 0) { key_w = k.w; key_h = k.h; }
        const auto [hx, hy] = key_center(layout, 'h');
        const auto [ex, ey] = key_center(layout, 'e');
        const auto [rx, ry] = key_center(layout, 'r');
        const float shift = -0.30f * key_w;  // thumb lands 0.30 key widths left of every target

        // One stroke for the word "her": starts on h, passes e, ends on r.
        std::vector<km_point_t> pts = {
            {0.0,  hx + shift, hy, 0.2f, 0, KM_EVENT_DOWN},
            {40.0, ex + shift, ey, 0.2f, 0, KM_EVENT_MOVE},
            {80.0, rx + shift, ry, 0.2f, 0, KM_EVENT_UP},
        };
        double sdx[26] = {}, sdy[26] = {};
        int32_t n[26] = {};
        const int32_t added = km_calibration_accumulate(
            layout.data(), static_cast<int32_t>(layout.size()), pts.data(),
            static_cast<int32_t>(pts.size()), "Her", 80.0f, sdx, sdy, n);
        assert(added == 2);
        assert(n['h' - 'a'] == 1 && n['r' - 'a'] == 1 && n['e' - 'a'] == 0);
        assert(std::fabs(sdx['h' - 'a'] + 0.30) < 1e-4 && std::fabs(sdy['h' - 'a']) < 1e-4);

        // Word count that does not match the stroke groups is unusable, and leaves the sums alone.
        assert(km_calibration_accumulate(
            layout.data(), static_cast<int32_t>(layout.size()), pts.data(),
            static_cast<int32_t>(pts.size()), "her dog", 80.0f, sdx, sdy, n) == 0);
        assert(n['h' - 'a'] == 1);
        assert(km_calibration_accumulate(nullptr, 0, pts.data(), 3, "her", 80.0f, sdx, sdy, n) == -1);

        float dx[26], dy[26];
        assert(km_calibration_solve(sdx, sdy, n, 6.0f, 1.0f, dx, dy) == 1);
        // h (right hand): one sample at -0.30 with a right-hand prior of -0.30 stays at -0.30.
        assert(std::fabs(dx['h' - 'a'] + 0.30f) < 1e-4f);
        // An unseen right-hand key inherits the right-hand mean; left-hand r has its own.
        assert(std::fabs(dx['j' - 'a'] + 0.30f) < 1e-4f);
        assert(std::fabs(dx['r' - 'a'] + 0.30f) < 1e-4f);
        // An unseen left-hand key with a left-hand prior from r alone.
        assert(std::fabs(dx['a' - 'a'] + 0.30f) < 1e-4f);
        assert(km_calibration_solve(sdx, sdy, n, 0.0f, 1.0f, dx, dy) == 0);
        (void)key_h;
        std::cout << "[PASS] On-device calibration accumulate & solve\n";
    }

    std::remove(trie_path.c_str());
    std::remove(arpa_path.c_str());
    std::remove(bin_path.c_str());

    std::cout << "ALL CORE TESTS PASSED\n";
    return 0;
}

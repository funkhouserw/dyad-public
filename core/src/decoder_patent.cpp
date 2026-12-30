#include "decoder_patent.hpp"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

namespace keymonk {

namespace {

constexpr size_t kMaxTraces = 16;
constexpr size_t kMaxStatesPerNode = 32;
constexpr float  kTravelThresholdRatio = 0.30f;
constexpr float  kShortTapLenRatio = 0.55f;
constexpr float  kShortTapDispRatio = 0.50f;
constexpr float  kSecondaryEllipseLimit = 0.70f;

constexpr float kKeyMatchBase = 1.0f;
constexpr float kEllipseDistPenalty = 0.35f;
constexpr float kPrimaryBonus = 0.25f;
constexpr float kLandmarkBonus = 2.0f;
constexpr float kDoubleReuseScore = -0.05f;
constexpr float kUnigramWeight = 0.55f;

struct TraceKey {
    uint8_t key_id = 0;
    float   arc_s = 0.0f;
    float   ellipse_dist = 0.0f;
    int32_t landmark_group = -1;
    bool    is_primary = false;
    bool    is_start = false;
    bool    is_end = false;
};

struct PatentTrace {
    double   start_t_ms = 0.0;
    double   end_t_ms = 0.0;
    bool     is_tap = false;
    bool     is_trailing = false;
    uint64_t landmark_mask = 0;
    uint8_t  primary_tap_key = 255;
    std::vector<TraceKey> keys;
};

struct MatchState {
    std::array<uint8_t, kMaxTraces> pos{};
    uint16_t closed_mask = 0;
    uint64_t covered_landmarks = 0;
    int8_t   last_trace = -1;
    uint8_t  last_key_idx = 0;
    uint8_t  last_key_id = 255;
    bool     last_was_end = false;
    float    score = 0.0f;

    bool same_config(const MatchState& o, size_t n_traces) const {
        if (closed_mask != o.closed_mask ||
            covered_landmarks != o.covered_landmarks ||
            last_trace != o.last_trace ||
            last_key_idx != o.last_key_idx ||
            last_key_id != o.last_key_id ||
            last_was_end != o.last_was_end) {
            return false;
        }
        for (size_t i = 0; i < n_traces; ++i) {
            if (pos[i] != o.pos[i]) return false;
        }
        return true;
    }
};

struct Candidate {
    std::string text;
    float       score = 0.0f;
    uint32_t    flags = 0;
};

template <typename KeyArr>
float ellipse_dist(float x, float y, const KeyArr& k) {
    return std::hypot((x - k.cx) / k.w, (y - k.cy) / k.h);
}

template <typename KeyArr>
uint8_t closest_key(float x, float y, const KeyArr& keys, float* out_de = nullptr) {
    uint8_t best = 255;
    float best_d = 1e9f;
    for (uint8_t id = 0; id < 26; ++id) {
        if (!keys[id].valid) continue;
        float d = ellipse_dist(x, y, keys[id]);
        if (d < best_d) {
            best_d = d;
            best = id;
        }
    }
    if (out_de) *out_de = best_d;
    return best;
}

template <typename KeyArr>
void add_landmark_keys(
    float x,
    float y,
    float arc_s,
    int32_t group_id,
    bool is_start,
    bool is_end,
    const KeyArr& keys,
    std::vector<TraceKey>& out
) {
    float best_de = 0.0f;
    uint8_t primary = closest_key(x, y, keys, &best_de);
    if (primary == 255) return;

    out.push_back(TraceKey{primary, arc_s, std::min(best_de, 1.0f), group_id, true, is_start, is_end});
    for (uint8_t id = 0; id < 26; ++id) {
        if (id == primary || !keys[id].valid) continue;
        float de = ellipse_dist(x, y, keys[id]);
        if (de <= kSecondaryEllipseLimit) {
            out.push_back(TraceKey{id, arc_s, de, group_id, false, is_start, is_end});
        }
    }
}

template <typename KeyArr>
PatentTrace build_patent_trace(
    const Trace& raw,
    const KeyArr& keys,
    float key_w,
    int32_t& next_landmark_id
) {
    PatentTrace pt;
    pt.start_t_ms = raw.start_t_ms;
    pt.end_t_ms = raw.end_t_ms;
    if (raw.raw_points.empty()) return pt;

    const auto& rpts = raw.raw_points;
    float max_disp = 0.0f;
    float sum_x = 0.0f, sum_y = 0.0f;
    for (const auto& p : rpts) {
        max_disp = std::max(max_disp, std::hypot(p.x - rpts.front().x, p.y - rpts.front().y));
        sum_x += p.x;
        sum_y += p.y;
    }
    const float mean_x = sum_x / static_cast<float>(rpts.size());
    const float mean_y = sum_y / static_cast<float>(rpts.size());

    // Linearly interpolate between move samples to catch skipped keys, and detect 2x-ellipse traversals.
    const float interp_step = std::max(1.0f, 0.12f * key_w);
    const std::vector<TracePoint> dense = resample_polyline(rpts, interp_step);
    const float travel_thresh = kTravelThresholdRatio * key_w;

    struct Visit {
        uint8_t key_id;
        float   best_s;
        float   min_de;
    };
    std::vector<Visit> visits;
    std::array<bool, 26> inside{};
    std::array<float, 26> enter_s{};
    std::array<float, 26> best_s{};
    std::array<float, 26> min_de{};
    min_de.fill(1e9f);

    for (const auto& p : dense) {
        for (uint8_t id = 0; id < 26; ++id) {
            if (!keys[id].valid) continue;
            const float de = ellipse_dist(p.x, p.y, keys[id]);
            if (de <= 1.0f) {
                if (!inside[id]) {
                    inside[id] = true;
                    enter_s[id] = p.s;
                    best_s[id] = p.s;
                    min_de[id] = de;
                } else if (de < min_de[id]) {
                    min_de[id] = de;
                    best_s[id] = p.s;
                }
            } else if (inside[id]) {
                if (p.s - enter_s[id] >= travel_thresh) {
                    visits.push_back(Visit{id, best_s[id], min_de[id]});
                }
                inside[id] = false;
                min_de[id] = 1e9f;
            }
        }
    }
    const float end_s = dense.empty() ? 0.0f : dense.back().s;
    for (uint8_t id = 0; id < 26; ++id) {
        if (inside[id] && (end_s - enter_s[id] >= travel_thresh)) {
            visits.push_back(Visit{id, best_s[id], min_de[id]});
        }
    }

    const uint8_t start_k = closest_key(rpts.front().x, rpts.front().y, keys);
    const uint8_t end_k = closest_key(rpts.back().x, rpts.back().y, keys);
    uint32_t distinct_mask = 0;
    if (start_k < 26) distinct_mask |= (1u << start_k);
    if (end_k < 26) distinct_mask |= (1u << end_k);
    for (const auto& v : visits) distinct_mask |= (1u << v.key_id);
    const int distinct_count = __builtin_popcount(distinct_mask);

    const bool very_short = (raw.total_length < kShortTapLenRatio * key_w) &&
                            (max_disp < kShortTapDispRatio * key_w);
    if (very_short || distinct_count < 2) {
        pt.is_tap = true;
        pt.primary_tap_key = closest_key(mean_x, mean_y, keys);
        if (next_landmark_id < 64) {
            const int32_t gid = next_landmark_id++;
            pt.landmark_mask |= (1ULL << gid);
            add_landmark_keys(mean_x, mean_y, 0.0f, gid, true, true, keys, pt.keys);
        }
        return pt;
    }

    pt.is_tap = false;
    std::vector<TraceKey> landmarks;
    if (next_landmark_id < 64) {
        const int32_t gid = next_landmark_id++;
        pt.landmark_mask |= (1ULL << gid);
        add_landmark_keys(rpts.front().x, rpts.front().y, 0.0f, gid, true, false, keys, landmarks);
    }
    for (const auto& c : raw.corners) {
        if (next_landmark_id >= 64) break;
        const int32_t gid = next_landmark_id++;
        pt.landmark_mask |= (1ULL << gid);
        add_landmark_keys(c.x, c.y, c.s, gid, false, false, keys, landmarks);
    }
    if (next_landmark_id < 64) {
        const int32_t gid = next_landmark_id++;
        pt.landmark_mask |= (1ULL << gid);
        add_landmark_keys(rpts.back().x, rpts.back().y, raw.total_length, gid, false, true, keys, landmarks);
    }

    // Merge visits with landmarks; drop non-landmark visits near a landmark for the same key.
    pt.keys = landmarks;
    const float dup_tol = 0.25f * key_w;
    for (const auto& v : visits) {
        bool near_lm = false;
        for (const auto& lm : landmarks) {
            if (lm.key_id == v.key_id && std::fabs(lm.arc_s - v.best_s) <= dup_tol) {
                near_lm = true;
                break;
            }
        }
        if (!near_lm) {
            pt.keys.push_back(TraceKey{v.key_id, v.best_s, v.min_de, -1, false, false, false});
        }
    }

    std::stable_sort(pt.keys.begin(), pt.keys.end(), [](const TraceKey& a, const TraceKey& b) {
        if (a.arc_s != b.arc_s) return a.arc_s < b.arc_s;
        if (a.landmark_group != b.landmark_group) return a.landmark_group > b.landmark_group;
        return a.ellipse_dist < b.ellipse_dist;
    });
    return pt;
}

void push_dedup_state(std::vector<MatchState>& dst, const MatchState& s, size_t n_traces) {
    for (auto& existing : dst) {
        if (existing.same_config(s, n_traces)) {
            if (s.score > existing.score) existing.score = s.score;
            return;
        }
    }
    dst.push_back(s);
}

void advance_states(
    const std::vector<MatchState>& cur_states,
    const std::vector<PatentTrace>& traces,
    uint8_t key_id,
    size_t depth,
    std::vector<MatchState>& out_states
) {
    out_states.clear();
    const size_t n_traces = traces.size();

    for (const auto& st : cur_states) {
        if (depth > 0 && key_id == st.last_key_id && st.last_trace >= 0) {
            MatchState dbl = st;
            dbl.score += kDoubleReuseScore;
            push_dedup_state(out_states, dbl, n_traces);
        }

        for (size_t t = 0; t < n_traces; ++t) {
            if (depth == 0 && t != 0) break; // Earliest-starting trace supplies the first letter.
            if (st.closed_mask & (1u << t)) continue;

            const PatentTrace& tr = traces[t];
            uint16_t next_closed = st.closed_mask;
            bool blocked = false;
            for (size_t u = 0; u < n_traces; ++u) {
                if (u == t) continue;
                if (traces[u].end_t_ms < tr.start_t_ms) {
                    if ((st.covered_landmarks & traces[u].landmark_mask) != traces[u].landmark_mask) {
                        blocked = true;
                        break;
                    }
                    next_closed |= static_cast<uint16_t>(1u << u);
                }
            }
            if (blocked) continue;

            const auto& tkeys = tr.keys;
            for (size_t idx = st.pos[t]; idx < tkeys.size(); ++idx) {
                const TraceKey& tk = tkeys[idx];
                if (depth == 0 && !tk.is_start) continue;

                if (tk.key_id == key_id) {
                    MatchState ns = st;
                    ns.closed_mask = next_closed;
                    float step = kKeyMatchBase - kEllipseDistPenalty * tk.ellipse_dist;
                    if (tk.is_primary) step += kPrimaryBonus;
                    if (tk.landmark_group >= 0 && !(ns.covered_landmarks & (1ULL << tk.landmark_group))) {
                        step += kLandmarkBonus;
                        ns.covered_landmarks |= (1ULL << tk.landmark_group);
                    }
                    ns.score += step;

                    size_t next_idx = idx + 1;
                    if (tk.landmark_group >= 0) {
                        while (next_idx < tkeys.size() &&
                               tkeys[next_idx].landmark_group == tk.landmark_group) {
                            ++next_idx;
                        }
                    }
                    ns.pos[t] = static_cast<uint8_t>(std::min<size_t>(next_idx, 255));
                    ns.last_trace = static_cast<int8_t>(t);
                    ns.last_key_idx = static_cast<uint8_t>(std::min<size_t>(idx, 255));
                    ns.last_key_id = key_id;
                    ns.last_was_end = tk.is_end && tr.is_trailing;
                    push_dedup_state(out_states, ns, n_traces);
                }

                // Do not skip past an uncovered landmark that has no remaining keys in this trace.
                if (tk.landmark_group >= 0 && !(st.covered_landmarks & (1ULL << tk.landmark_group))) {
                    bool more_in_group = (idx + 1 < tkeys.size() &&
                                          tkeys[idx + 1].landmark_group == tk.landmark_group);
                    if (!more_in_group) break;
                }
            }
        }
    }

    if (out_states.size() > kMaxStatesPerNode) {
        std::partial_sort(
            out_states.begin(),
            out_states.begin() + kMaxStatesPerNode,
            out_states.end(),
            [](const MatchState& a, const MatchState& b) { return a.score > b.score; }
        );
        out_states.resize(kMaxStatesPerNode);
    }
}

void dfs_trie(
    const Trie& trie,
    uint32_t node_idx,
    size_t depth,
    uint32_t allowed_keys_mask,
    uint64_t all_landmarks_mask,
    const std::vector<PatentTrace>& traces,
    const std::vector<MatchState>& states,
    std::vector<Candidate>& results
) {
    const KmTrieNode* node = trie.node_at(node_idx);
    if (!node) return;

    if (depth > 0 && node->word_id != KM_TRIE_NO_WORD) {
        float best_spatial = -1e9f;
        bool valid_complete = false;
        for (const auto& s : states) {
            if (s.last_was_end && (s.covered_landmarks & all_landmarks_mask) == all_landmarks_mask) {
                if (!valid_complete || s.score > best_spatial) {
                    best_spatial = s.score;
                    valid_complete = true;
                }
            }
        }
        if (valid_complete) {
            trie.for_each_homograph(node->word_id, [&](uint32_t, const KmWordEntry& entry) {
                std::string_view surf = trie.word_surface(entry);
                if (surf.empty() || surf.size() >= 64) return;
                uint32_t cflags = 0;
                if (entry.flags & KM_WORD_FLAG_SHORTHAND) cflags |= KM_CAND_FLAG_SHORTHAND;
                if (entry.flags & KM_WORD_FLAG_CAPITALIZED) cflags |= KM_CAND_FLAG_CAPITALIZED;
                results.push_back(Candidate{
                    std::string(surf),
                    best_spatial + kUnigramWeight * entry.unigram_logp,
                    cflags
                });
            });
        }
    }

    const uint64_t begin_idx = node->first_child_idx;
    const uint64_t end_idx = begin_idx + node->child_count;
    if (end_idx > trie.num_nodes()) return;

    std::vector<MatchState> next_states;
    for (uint64_t c_idx = begin_idx; c_idx < end_idx; ++c_idx) {
        const KmTrieNode* child = trie.node_at(static_cast<uint32_t>(c_idx));
        if (!child || child->key_id >= 26) continue;
        if (!(allowed_keys_mask & (1u << child->key_id))) continue;

        advance_states(states, traces, child->key_id, depth, next_states);
        if (!next_states.empty()) {
            dfs_trie(
                trie,
                static_cast<uint32_t>(c_idx),
                depth + 1,
                allowed_keys_mask,
                all_landmarks_mask,
                traces,
                next_states,
                results
            );
        }
    }
}

} // namespace

bool PatentDecoder::set_layout(const km_key_rect_t* keys, int32_t key_count) {
    if (!keys || key_count <= 0) return false;
    keys_.fill(KeyGeom{});
    std::vector<float> ws, hs;
    ws.reserve(26);
    hs.reserve(26);

    for (int32_t i = 0; i < key_count; ++i) {
        const km_key_rect_t& k = keys[i];
        if (k.key_id >= 26 || k.w <= 0.0f || k.h <= 0.0f) continue;
        keys_[k.key_id] = KeyGeom{true, k.x + 0.5f * k.w, k.y + 0.5f * k.h, k.w, k.h};
        ws.push_back(k.w);
        hs.push_back(k.h);
    }
    if (ws.empty()) return false;

    std::sort(ws.begin(), ws.end());
    std::sort(hs.begin(), hs.end());
    median_w_ = ws[ws.size() / 2];
    median_h_ = hs[hs.size() / 2];
    has_layout_ = true;
    return true;
}

int32_t PatentDecoder::decode(
    const Trie& trie,
    const km_point_t* points,
    int32_t point_count,
    km_candidate_t* out_candidates,
    int32_t max_candidates
) const {
    if (!has_layout_ || !points || point_count <= 0 || !out_candidates || max_candidates <= 0) {
        return 0;
    }

    std::vector<Trace> raw_traces = extract_traces(points, point_count, median_h_);
    if (raw_traces.empty()) return 0;
    if (raw_traces.size() > kMaxTraces) raw_traces.resize(kMaxTraces);

    std::vector<PatentTrace> ptraces;
    ptraces.reserve(raw_traces.size());
    int32_t next_lm_id = 0;
    bool all_taps = true;
    uint32_t allowed_keys_mask = 0;
    uint64_t all_landmarks_mask = 0;

    for (const auto& rt : raw_traces) {
        PatentTrace pt = build_patent_trace(rt, keys_, median_w_, next_lm_id);
        if (pt.keys.empty()) continue;
        if (!pt.is_tap) all_taps = false;
        all_landmarks_mask |= pt.landmark_mask;
        for (const auto& tk : pt.keys) allowed_keys_mask |= (1u << tk.key_id);
        ptraces.push_back(std::move(pt));
    }
    if (ptraces.empty()) return 0;

    for (size_t t = 0; t < ptraces.size(); ++t) {
        bool trailing = true;
        for (size_t u = 0; u < ptraces.size(); ++u) {
            if (u != t && ptraces[u].start_t_ms > ptraces[t].end_t_ms) {
                trailing = false;
                break;
            }
        }
        ptraces[t].is_trailing = trailing;
    }

    std::vector<Candidate> results;
    if (trie.is_loaded()) {
        std::vector<MatchState> init(1);
        dfs_trie(trie, 0, 0, allowed_keys_mask, all_landmarks_mask, ptraces, init, results);
    }

    std::sort(results.begin(), results.end(), [](const Candidate& a, const Candidate& b) {
        if (a.score != b.score) return a.score > b.score;
        return a.text < b.text;
    });

    if (all_taps || results.empty()) {
        std::string literal;
        for (const auto& pt : ptraces) {
            if (pt.is_tap && pt.primary_tap_key < 26) {
                literal.push_back(static_cast<char>('a' + pt.primary_tap_key));
            } else {
                for (const auto& tk : pt.keys) {
                    if (tk.is_primary && tk.key_id < 26) {
                        literal.push_back(static_cast<char>('a' + tk.key_id));
                    }
                }
            }
            if (literal.size() >= 63) {
                literal.resize(63);
                break;
            }
        }
        if (!literal.empty()) {
            bool found = false;
            for (auto& c : results) {
                if (c.text == literal) {
                    c.flags |= KM_CAND_FLAG_LITERAL;
                    found = true;
                    break;
                }
            }
            if (!found) {
                float lit_score = results.empty() ? 0.0f : (results.front().score - 0.5f);
                results.push_back(Candidate{literal, lit_score, KM_CAND_FLAG_LITERAL});
                std::sort(results.begin(), results.end(), [](const Candidate& a, const Candidate& b) {
                    if (a.score != b.score) return a.score > b.score;
                    return a.text < b.text;
                });
            }
        }
    }

    const int32_t emit = std::min<int32_t>(max_candidates, static_cast<int32_t>(results.size()));
    for (int32_t i = 0; i < emit; ++i) {
        char* dst = out_candidates[i].text;
        const size_t cap = sizeof(out_candidates[i].text);
        std::memset(dst, 0, cap);
        const std::string& src = results[static_cast<size_t>(i)].text;
        size_t len = std::min(src.size(), cap - 1);
        while (len > 0 && (static_cast<unsigned char>(src[len]) & 0xC0) == 0x80) {
            --len;
        }
        std::memcpy(dst, src.data(), len);
        dst[len] = '\0';
        out_candidates[i].score = results[static_cast<size_t>(i)].score;
        out_candidates[i].flags = results[static_cast<size_t>(i)].flags;
    }
    return emit;
}

} // namespace keymonk

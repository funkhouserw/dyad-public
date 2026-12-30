#include "decoder_soft.hpp"

#include "lm_kenlm.hpp"
#include "personal_lm.hpp"
#include "preprocess.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <queue>
#include <string>
#include <vector>

namespace keymonk {

namespace {

constexpr size_t kMaxStreamLen      = 48;
constexpr size_t kMaxBeamPerNode    = 16;
constexpr size_t kMaxActiveNodes    = 300;
constexpr size_t kMaxDepth          = 24;
constexpr size_t kMaxRescoreCands   = 48;

// Non-positive log-likelihood alignment model.
constexpr float kSigmaAnchor     = 0.50f; // tap / start / end
constexpr float kSigmaCorner     = 0.62f; // sharp direction change
constexpr float kSigmaSoftCorner = 0.68f; // rounded bend / velocity minimum
constexpr float kSigmaPass       = 0.72f; // key-transition pass sample

constexpr float kMinEmitClamp      = -12.0f;
constexpr float kMinEmitThreshold  = -5.0f;  // prune absurd cross-keyboard matches
constexpr float kSoftCornerUseCost = -0.08f; // cheap vs Pass so rounded corners still fire cleanly
constexpr float kPassUseCost       = -0.22f; // prevents hallucinating extra pass-through letters
constexpr float kSkipPassCost      =  0.0f;  // gliding over intermediate keys is free
constexpr float kSkipSoftCost      = -0.65f; // soft bend / slow point / short-flick end
constexpr float kSkipCornerCost    = -2.20f;
constexpr float kSkipAnchorCost    = -4.20f; // tap / start / end
constexpr float kMaxSkipJumpBudget = -6.50f;

constexpr float kMissingLetterCost     = -3.80f;
constexpr float kDoubleReuseCost       = -0.05f;
constexpr float kNonStartAnchorPenalty = -3.80f;
constexpr float kNonEndAnchorPenalty   = -3.80f;
constexpr float kUnigramWeight         =  0.42f;
constexpr float kRescoreLmWeight       =  0.42f;
constexpr float kOovLiteralPenalty     = -5.60f;

constexpr double kBoundaryAnchorWindowMs = 140.0;
constexpr double kEventHalfWindowMs      = 15.0;
constexpr double kSwapWindowMs           = 120.0;
constexpr float  kSwapSlope1             = 0.010f;
constexpr float  kSwapSlope2             = 0.050f;

enum class EventRole : uint8_t {
    Tap = 0,
    Start = 1,
    Corner = 2,
    SoftCorner = 3,
    Pass = 4,
    End = 5
};

struct StreamEvent {
    float x = 0.0f;
    float y = 0.0f;
    double t_ms = 0.0;
    double t_enter = 0.0;
    double t_exit = 0.0;
    EventRole role = EventRole::Pass;
    int16_t stroke_id = -1;
    uint8_t nearest_key = 255;
    bool is_word_start_anchor = false;
    bool is_word_end_anchor = false;
    bool is_soft_flick_end = false;
    std::array<float, 26> emit{};
};

struct RawStrokeEvents {
    double start_t = 0.0;
    double end_t = 0.0;
    float  mean_x = 0.0f;
    bool   is_tap = false;
    bool   is_short_flick = false;
    uint8_t nearest_tap_key = 255;
    std::vector<StreamEvent> events;
};

struct BeamState {
    uint8_t i = 0;       // cursor in stream L
    uint8_t j = 0;       // cursor in stream R
    int8_t  last_s = -1; // -1=none, 0=L, 1=R
    uint8_t last_key = 255;
    uint8_t consec_missing = 0;
    bool    last_was_end_anchor = false;
    float   score = 0.0f;
};

struct ActiveNode {
    uint32_t node_idx = 0;
    float    best_bound = 0.0f;
    std::vector<BeamState> states;
};

struct Candidate {
    std::string text;
    float       spatial_score = 0.0f;
    float       unigram_logp = 0.0f;
    float       score = 0.0f;
    uint32_t    flags = 0;
    bool        is_oov_literal = false;
};

inline float sigma_for_role(EventRole r) {
    switch (r) {
        case EventRole::Tap:
        case EventRole::Start:
        case EventRole::End:
            return kSigmaAnchor;
        case EventRole::Corner:
            return kSigmaCorner;
        case EventRole::SoftCorner:
            return kSigmaSoftCorner;
        case EventRole::Pass:
            return kSigmaPass;
    }
    return kSigmaPass;
}

inline float use_cost(EventRole r) {
    switch (r) {
        case EventRole::SoftCorner:
            return kSoftCornerUseCost;
        case EventRole::Pass:
            return kPassUseCost;
        default:
            return 0.0f;
    }
}

inline float skip_cost(const StreamEvent& e) {
    if (e.is_soft_flick_end) return kSkipSoftCost;
    switch (e.role) {
        case EventRole::Tap:
        case EventRole::Start:
        case EventRole::End:
            return kSkipAnchorCost;
        case EventRole::Corner:
            return kSkipCornerCost;
        case EventRole::SoftCorner:
            return kSkipSoftCost;
        case EventRole::Pass:
            return kSkipPassCost;
    }
    return kSkipPassCost;
}

// Interval-based temporal penalty: resting on the last key or pre-positioning the next thumb incurs ZERO penalty.
inline float interval_temporal_penalty(double ev_exit, double prev_enter, bool has_prev) {
    if (!has_prev || ev_exit >= prev_enter) return 0.0f;
    const double dt = prev_enter - ev_exit;
    if (dt <= kSwapWindowMs) {
        return -static_cast<float>(kSwapSlope1 * dt);
    }
    return -static_cast<float>(kSwapSlope1 * kSwapWindowMs + kSwapSlope2 * (dt - kSwapWindowMs));
}

template <typename KeyArr>
void fill_emit(
    StreamEvent& ev,
    const KeyArr& keys,
    const std::array<float, 26>& key_dx_norm,
    const std::array<float, 26>& key_dy_norm,
    float sigma_x_scale,
    float sigma_y_scale
) {
    const float sigma = sigma_for_role(ev.role);
    const float inv_sx = 1.0f / (sigma * sigma_x_scale);
    const float inv_sy = 1.0f / (sigma * sigma_y_scale);
    float best = -1e9f;
    uint8_t best_k = 255;
    for (uint8_t k = 0; k < 26; ++k) {
        if (!keys[k].valid) {
            ev.emit[k] = kMinEmitClamp;
            continue;
        }
        const float eff_cx = keys[k].cx + key_dx_norm[k] * keys[k].w;
        const float eff_cy = keys[k].cy + key_dy_norm[k] * keys[k].h;
        const float dx = ((ev.x - eff_cx) / keys[k].w) * inv_sx;
        const float dy = ((ev.y - eff_cy) / keys[k].h) * inv_sy;
        const float d2 = dx * dx + dy * dy;
        const float v = std::max(kMinEmitClamp, -0.5f * d2);
        ev.emit[k] = v;
        if (v > best) {
            best = v;
            best_k = k;
        }
    }
    ev.nearest_key = best_k;
}

inline void push_state(std::vector<BeamState>& dst, const BeamState& st) {
    for (auto& existing : dst) {
        if (existing.i == st.i && existing.j == st.j &&
            existing.last_s == st.last_s && existing.last_key == st.last_key &&
            existing.last_was_end_anchor == st.last_was_end_anchor) {
            if (st.score > existing.score) {
                existing.score = st.score;
                existing.consec_missing = st.consec_missing;
            } else if (st.score == existing.score && st.consec_missing < existing.consec_missing) {
                existing.consec_missing = st.consec_missing;
            }
            return;
        }
    }
    dst.push_back(st);
}

inline float remaining_skip_penalty(const std::vector<float>& skip_suf, size_t idx) {
    return (idx < skip_suf.size()) ? skip_suf[idx] : 0.0f;
}

inline void copy_utf8_safe(char* dst, size_t cap, const std::string& src) {
    if (!dst || cap == 0) return;
    std::memset(dst, 0, cap);
    size_t len = std::min(src.size(), cap - 1);
    while (len > 0 && (static_cast<unsigned char>(src[len]) & 0xC0) == 0x80) {
        --len;
    }
    std::memcpy(dst, src.data(), len);
    dst[len] = '\0';
}

} // namespace

bool SoftDecoder::set_layout(const km_key_rect_t* keys, int32_t key_count) {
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

bool SoftDecoder::set_calibration(
    const float* dx_norm_26,
    const float* dy_norm_26,
    float sigma_x_scale,
    float sigma_y_scale
) {
    if (!std::isfinite(sigma_x_scale) || !std::isfinite(sigma_y_scale)) return false;
    if (sigma_x_scale < 0.35f || sigma_x_scale > 2.5f) return false;
    if (sigma_y_scale < 0.35f || sigma_y_scale > 2.5f) return false;

    std::array<float, 26> next_dx{};
    std::array<float, 26> next_dy{};
    if (dx_norm_26 != nullptr) {
        for (size_t k = 0; k < 26; ++k) {
            const float v = dx_norm_26[k];
            next_dx[k] = std::isfinite(v) ? std::max(-0.55f, std::min(0.55f, v)) : 0.0f;
        }
    }
    if (dy_norm_26 != nullptr) {
        for (size_t k = 0; k < 26; ++k) {
            const float v = dy_norm_26[k];
            next_dy[k] = std::isfinite(v) ? std::max(-0.55f, std::min(0.55f, v)) : 0.0f;
        }
    }

    key_dx_norm_ = next_dx;
    key_dy_norm_ = next_dy;
    sigma_x_scale_ = sigma_x_scale;
    sigma_y_scale_ = sigma_y_scale;
    return true;
}

int32_t SoftDecoder::decode(
    const Trie& trie,
    const km_point_t* points,
    int32_t point_count,
    km_candidate_t* out_candidates,
    int32_t max_candidates,
    const KenLMManager* lm,
    int32_t lm_slot,
    const PersonalLM* personal,
    const char* prev1,
    const char* prev2
) const {
    if (!has_layout_ || !points || point_count <= 0 || !out_candidates || max_candidates <= 0) {
        return 0;
    }

    std::vector<Trace> raw_traces = extract_traces(points, point_count, median_h_);
    if (raw_traces.empty()) return 0;

    std::vector<RawStrokeEvents> strokes;
    strokes.reserve(raw_traces.size());
    bool all_taps = true;
    int16_t sid = 0;
    const float depart_radius = 0.65f * median_w_;

    for (const auto& rt : raw_traces) {
        if (rt.raw_points.empty()) continue;
        const auto& rpts = rt.raw_points;

        float max_disp = 0.0f;
        float sum_x = 0.0f, sum_y = 0.0f;
        for (const auto& p : rpts) {
            max_disp = std::max(max_disp, std::hypot(p.x - rpts.front().x, p.y - rpts.front().y));
            sum_x += p.x;
            sum_y += p.y;
        }
        const float cx = sum_x / static_cast<float>(rpts.size());
        const float cy = sum_y / static_cast<float>(rpts.size());
        const bool is_tap = (rt.total_length < 0.42f * median_w_) && (max_disp < 0.38f * median_w_);
        const bool is_short_flick = !is_tap && (max_disp < 0.80f * median_w_) && (rt.total_length < 1.15f * median_w_);

        RawStrokeEvents rs;
        rs.start_t = rt.start_t_ms;
        rs.end_t = rt.end_t_ms;
        rs.mean_x = cx;
        rs.is_tap = is_tap;
        rs.is_short_flick = is_short_flick;

        if (is_tap) {
            StreamEvent ev;
            ev.x = cx;
            ev.y = cy;
            ev.t_ms = 0.5 * (rt.start_t_ms + rt.end_t_ms);
            ev.t_enter = rt.start_t_ms;
            ev.t_exit = rt.end_t_ms;
            ev.role = EventRole::Tap;
            ev.stroke_id = sid;
            fill_emit(ev, keys_, key_dx_norm_, key_dy_norm_, sigma_x_scale_, sigma_y_scale_);
            rs.nearest_tap_key = ev.nearest_key;
            rs.events.push_back(std::move(ev));
        } else {
            all_taps = false;

            // Start event interval: [touch-down, time path leaves first-key neighborhood].
            double start_exit = rpts.back().t_ms;
            for (size_t i = 1; i < rpts.size(); ++i) {
                if (std::hypot(rpts[i].x - rpts.front().x, rpts[i].y - rpts.front().y) > depart_radius) {
                    start_exit = rpts[i].t_ms;
                    break;
                }
            }
            StreamEvent st_ev;
            st_ev.x = rpts.front().x;
            st_ev.y = rpts.front().y;
            st_ev.t_ms = rpts.front().t_ms;
            st_ev.t_enter = rpts.front().t_ms;
            st_ev.t_exit = start_exit;
            st_ev.role = EventRole::Start;
            st_ev.stroke_id = sid;
            fill_emit(st_ev, keys_, key_dx_norm_, key_dy_norm_, sigma_x_scale_, sigma_y_scale_);
            rs.events.push_back(st_ev);

            if (!is_short_flick) {
                // Merge sharp corners, soft bends/slow points, and sparse key-transition pass points.
                struct MidItem { float s; float x; float y; double t_ms; EventRole role; };
                std::vector<MidItem> mids;
                const float clearance = 0.28f * median_w_;
                const float total_s = rpts.back().s;

                for (const auto& c : rt.corners) {
                    mids.push_back(MidItem{c.s, c.x, c.y, c.t_ms, EventRole::Corner});
                }
                for (const auto& sc : rt.soft_corners) {
                    mids.push_back(MidItem{sc.s, sc.x, sc.y, sc.t_ms, EventRole::SoftCorner});
                }

                const auto dense = resample_polyline(rpts, std::max(3.0f, 0.30f * median_w_));
                uint8_t prev_pass_key = st_ev.nearest_key;
                for (size_t k = 1; k + 1 < dense.size(); ++k) {
                    const float ds_start = dense[k].s;
                    const float ds_end = total_s - dense[k].s;
                    if (ds_start < clearance || ds_end < clearance) continue;

                    StreamEvent tmp;
                    tmp.x = dense[k].x;
                    tmp.y = dense[k].y;
                    tmp.role = EventRole::Pass;
                    fill_emit(tmp, keys_, key_dx_norm_, key_dy_norm_, sigma_x_scale_, sigma_y_scale_);
                    if (tmp.nearest_key != prev_pass_key) {
                        bool near_feature = false;
                        for (const auto& c : rt.corners) {
                            if (std::fabs(c.s - dense[k].s) < clearance) {
                                near_feature = true;
                                break;
                            }
                        }
                        if (!near_feature) {
                            for (const auto& sc : rt.soft_corners) {
                                if (std::fabs(sc.s - dense[k].s) < clearance) {
                                    near_feature = true;
                                    break;
                                }
                            }
                        }
                        if (!near_feature) {
                            mids.push_back(MidItem{dense[k].s, dense[k].x, dense[k].y, dense[k].t_ms, EventRole::Pass});
                        }
                        prev_pass_key = tmp.nearest_key;
                    }
                }
                std::sort(mids.begin(), mids.end(), [](const MidItem& a, const MidItem& b) {
                    return a.s < b.s;
                });
                for (const auto& m : mids) {
                    StreamEvent mev;
                    mev.x = m.x;
                    mev.y = m.y;
                    mev.t_ms = m.t_ms;
                    mev.t_enter = std::max(rt.start_t_ms, m.t_ms - kEventHalfWindowMs);
                    mev.t_exit = std::min(rt.end_t_ms, m.t_ms + kEventHalfWindowMs);
                    mev.role = m.role;
                    mev.stroke_id = sid;
                    fill_emit(mev, keys_, key_dx_norm_, key_dy_norm_, sigma_x_scale_, sigma_y_scale_);
                    rs.events.push_back(std::move(mev));
                }
            }

            // End event interval: [time path entered final-key neighborhood, lift-off].
            double end_enter = rpts.front().t_ms;
            for (size_t i = rpts.size(); i > 0; --i) {
                const size_t idx = i - 1;
                if (std::hypot(rpts[idx].x - rpts.back().x, rpts[idx].y - rpts.back().y) > depart_radius) {
                    end_enter = (idx + 1 < rpts.size()) ? rpts[idx + 1].t_ms : rpts.back().t_ms;
                    break;
                }
            }
            StreamEvent en_ev;
            en_ev.x = rpts.back().x;
            en_ev.y = rpts.back().y;
            en_ev.t_ms = rpts.back().t_ms;
            en_ev.t_enter = end_enter;
            en_ev.t_exit = rpts.back().t_ms;
            en_ev.role = EventRole::End;
            en_ev.is_soft_flick_end = is_short_flick;
            en_ev.stroke_id = sid;
            fill_emit(en_ev, keys_, key_dx_norm_, key_dy_norm_, sigma_x_scale_, sigma_y_scale_);
            rs.events.push_back(std::move(en_ev));
        }
        strokes.push_back(std::move(rs));
        ++sid;
    }
    if (strokes.empty()) return 0;

    // Interval-based word-boundary anchors: resting/early thumbs never skew start/end anchor identity.
    double min_start_exit = 1e30;
    double max_end_enter = -1e30;
    for (const auto& st : strokes) {
        if (st.events.empty()) continue;
        min_start_exit = std::min(min_start_exit, st.events.front().t_exit);
        max_end_enter = std::max(max_end_enter, st.events.back().t_enter);
    }
    for (auto& st : strokes) {
        if (st.events.empty()) continue;
        if (st.events.front().t_enter <= min_start_exit + kBoundaryAnchorWindowMs) {
            st.events.front().is_word_start_anchor = true;
        }
        if (st.events.back().t_exit >= max_end_enter - kBoundaryAnchorWindowMs) {
            st.events.back().is_word_end_anchor = true;
            // Short flick may be a single-letter tap, so allow its Start event to close the word cleanly.
            if (st.is_short_flick) {
                st.events.front().is_word_end_anchor = true;
            }
        }
    }

    // Build literal tap string & its standalone spatial score for pure-tap OOV preservation.
    std::string literal;
    float literal_spatial = 0.0f;
    for (const auto& st : strokes) {
        if (st.is_tap && st.nearest_tap_key < 26) {
            literal.push_back(static_cast<char>('a' + st.nearest_tap_key));
            literal_spatial += st.events.front().emit[st.nearest_tap_key];
        } else if (!st.events.empty() && st.events.front().nearest_key < 26) {
            literal.push_back(static_cast<char>('a' + st.events.front().nearest_key));
        }
    }

    // Partition strokes into two ordered streams via symmetric overlap-graph BFS 2-coloring.
    std::vector<StreamEvent> streamL, streamR;
    streamL.reserve(kMaxStreamLen);
    streamR.reserve(kMaxStreamLen);

    float kb_mid_x = 0.0f;
    int valid_cnt = 0;
    for (const auto& kg : keys_) {
        if (kg.valid) { kb_mid_x += kg.cx; ++valid_cnt; }
    }
    kb_mid_x = valid_cnt > 0 ? kb_mid_x / static_cast<float>(valid_cnt) : 180.0f;

    const size_t num_strokes = strokes.size();
    std::vector<std::vector<size_t>> adj(num_strokes);
    for (size_t a = 0; a < num_strokes; ++a) {
        for (size_t b = a + 1; b < num_strokes; ++b) {
            if (std::max(strokes[a].start_t, strokes[b].start_t) <
                std::min(strokes[a].end_t, strokes[b].end_t)) {
                adj[a].push_back(b);
                adj[b].push_back(a);
            }
        }
    }

    std::vector<int> hand(num_strokes, -1);
    std::queue<size_t> q;
    for (size_t i = 0; i < num_strokes; ++i) {
        if (hand[i] != -1) continue;
        if (!adj[i].empty()) {
            hand[i] = (strokes[i].mean_x <= strokes[adj[i][0]].mean_x) ? 0 : 1;
        } else {
            hand[i] = (strokes[i].mean_x <= kb_mid_x) ? 0 : 1;
        }
        q.push(i);
        while (!q.empty()) {
            const size_t u = q.front();
            q.pop();
            for (size_t v : adj[u]) {
                if (hand[v] == -1) {
                    hand[v] = 1 - hand[u];
                    q.push(v);
                }
            }
        }
    }

    for (size_t i = 0; i < num_strokes; ++i) {
        auto& dst = (hand[i] == 0) ? streamL : streamR;
        for (const auto& ev : strokes[i].events) {
            if (dst.size() < kMaxStreamLen) dst.push_back(ev);
        }
    }

    const size_t M = streamL.size();
    const size_t N = streamR.size();

    std::vector<float> skipL(M + 1, 0.0f), skipR(N + 1, 0.0f);
    for (int i = static_cast<int>(M) - 1; i >= 0; --i) {
        skipL[i] = skipL[i + 1] + skip_cost(streamL[i]);
    }
    for (int j = static_cast<int>(N) - 1; j >= 0; --j) {
        skipR[j] = skipR[j + 1] + skip_cost(streamR[j]);
    }

    std::vector<Candidate> results;
    if (trie.is_loaded()) {
        std::vector<ActiveNode> level;
        ActiveNode root;
        root.node_idx = 0;
        root.states.push_back(BeamState{0, 0, -1, 255, 0, false, 0.0f});
        root.best_bound = 0.0f;
        level.push_back(std::move(root));

        std::vector<ActiveNode> next_level;
        std::vector<BeamState> child_states;

        for (size_t depth = 0; depth < kMaxDepth && !level.empty(); ++depth) {
            next_level.clear();

            for (const auto& an : level) {
                const KmTrieNode* node = trie.node_at(an.node_idx);
                if (!node) continue;

                if (depth > 0 && node->word_id != KM_TRIE_NO_WORD) {
                    float best_spatial = -1e9f;
                    for (const auto& st : an.states) {
                        float total = st.score
                                    + remaining_skip_penalty(skipL, st.i)
                                    + remaining_skip_penalty(skipR, st.j)
                                    + (st.last_was_end_anchor ? 0.0f : kNonEndAnchorPenalty);
                        if (total > best_spatial) best_spatial = total;
                    }
                    trie.for_each_homograph(node->word_id, [&](uint32_t, const KmWordEntry& e) {
                        std::string_view surf = trie.word_surface(e);
                        if (surf.empty() || surf.size() >= 64) return;
                        uint32_t cflags = 0;
                        if (e.flags & KM_WORD_FLAG_SHORTHAND) cflags |= KM_CAND_FLAG_SHORTHAND;
                        if (e.flags & KM_WORD_FLAG_CAPITALIZED) cflags |= KM_CAND_FLAG_CAPITALIZED;
                        results.push_back(Candidate{
                            std::string(surf),
                            best_spatial,
                            e.unigram_logp,
                            best_spatial + kUnigramWeight * e.unigram_logp,
                            cflags,
                            false
                        });
                    });
                }

                const uint64_t begin_c = node->first_child_idx;
                const uint64_t end_c = begin_c + node->child_count;
                if (end_c > trie.num_nodes()) continue;

                for (uint64_t ci = begin_c; ci < end_c; ++ci) {
                    const KmTrieNode* child = trie.node_at(static_cast<uint32_t>(ci));
                    if (!child || child->key_id >= 26) continue;
                    const uint8_t key = child->key_id;

                    child_states.clear();
                    for (const auto& st : an.states) {
                        const bool has_prev = (st.last_s >= 0);
                        const double prev_enter = !has_prev ? 0.0
                            : (st.last_s == 0 ? streamL[st.i - 1].t_enter : streamR[st.j - 1].t_enter);

                        // 1) Missing/grazed letter insertion (depth > 0, at most 2 in a row).
                        if (depth > 0 && st.consec_missing < 2) {
                            push_state(child_states, BeamState{
                                st.i, st.j, st.last_s, key,
                                static_cast<uint8_t>(st.consec_missing + 1),
                                false,
                                st.score + kMissingLetterCost
                            });
                        }

                        // 2) Double-letter reuse (only when previous letter was grounded, not inserted!).
                        if (depth > 0 && key == st.last_key && has_prev && st.consec_missing == 0) {
                            push_state(child_states, BeamState{
                                st.i, st.j, st.last_s, key,
                                0,
                                st.last_was_end_anchor,
                                st.score + kDoubleReuseCost
                            });
                        }

                        // 3) Advance on stream L.
                        float skipped_acc = 0.0f;
                        for (size_t ni = st.i; ni < M; ++ni) {
                            const StreamEvent& ev = streamL[ni];
                            if (ev.emit[key] >= kMinEmitThreshold) {
                                float sc = st.score + skipped_acc + ev.emit[key]
                                         + use_cost(ev.role)
                                         + interval_temporal_penalty(ev.t_exit, prev_enter, has_prev);
                                if (depth == 0 && !ev.is_word_start_anchor) {
                                    sc += kNonStartAnchorPenalty;
                                }
                                push_state(child_states, BeamState{
                                    static_cast<uint8_t>(ni + 1), st.j, 0, key,
                                    0,
                                    ev.is_word_end_anchor,
                                    sc
                                });
                            }
                            skipped_acc += skip_cost(ev);
                            if (skipped_acc < kMaxSkipJumpBudget) break;
                        }

                        // 4) Advance on stream R.
                        skipped_acc = 0.0f;
                        for (size_t nj = st.j; nj < N; ++nj) {
                            const StreamEvent& ev = streamR[nj];
                            if (ev.emit[key] >= kMinEmitThreshold) {
                                float sc = st.score + skipped_acc + ev.emit[key]
                                         + use_cost(ev.role)
                                         + interval_temporal_penalty(ev.t_exit, prev_enter, has_prev);
                                if (depth == 0 && !ev.is_word_start_anchor) {
                                    sc += kNonStartAnchorPenalty;
                                }
                                push_state(child_states, BeamState{
                                    st.i, static_cast<uint8_t>(nj + 1), 1, key,
                                    0,
                                    ev.is_word_end_anchor,
                                    sc
                                });
                            }
                            skipped_acc += skip_cost(ev);
                            if (skipped_acc < kMaxSkipJumpBudget) break;
                        }
                    }

                    if (child_states.empty()) continue;

                    if (child_states.size() > kMaxBeamPerNode) {
                        std::partial_sort(
                            child_states.begin(),
                            child_states.begin() + kMaxBeamPerNode,
                            child_states.end(),
                            [](const BeamState& a, const BeamState& b) { return a.score > b.score; }
                        );
                        child_states.resize(kMaxBeamPerNode);
                    }

                    float max_state_score = -1e9f;
                    for (const auto& s : child_states) {
                        if (s.score > max_state_score) max_state_score = s.score;
                    }
                    const float best_b = max_state_score + kUnigramWeight * child->max_subtree_unigram_logp;

                    ActiveNode cn;
                    cn.node_idx = static_cast<uint32_t>(ci);
                    cn.best_bound = best_b;
                    cn.states = std::move(child_states);
                    child_states = {};
                    next_level.push_back(std::move(cn));
                }
            }

            if (next_level.size() > kMaxActiveNodes) {
                std::partial_sort(
                    next_level.begin(),
                    next_level.begin() + kMaxActiveNodes,
                    next_level.end(),
                    [](const ActiveNode& a, const ActiveNode& b) { return a.best_bound > b.best_bound; }
                );
                next_level.resize(kMaxActiveNodes);
            }
            level.swap(next_level);
        }
    }

    // Deduplicate candidates by surface text (keep highest base score).
    std::sort(results.begin(), results.end(), [](const Candidate& a, const Candidate& b) {
        if (a.text != b.text) return a.text < b.text;
        return a.score > b.score;
    });
    results.erase(
        std::unique(results.begin(), results.end(), [](const Candidate& a, const Candidate& b) {
            return a.text == b.text;
        }),
        results.end()
    );

    std::sort(results.begin(), results.end(), [](const Candidate& a, const Candidate& b) {
        if (a.score != b.score) return a.score > b.score;
        return a.text < b.text;
    });

    // Rescore top candidates with KenLM trigram context + PersonalLM unigram/bigram boost.
    const bool use_lm = (lm != nullptr && lm->is_loaded(lm_slot));
    const size_t rescore_n = std::min(results.size(), kMaxRescoreCands);
    if (results.size() > rescore_n) results.resize(rescore_n);

    if (use_lm || personal != nullptr) {
        for (auto& c : results) {
            float lm_term = kUnigramWeight * c.unigram_logp;
            if (use_lm) {
                float lm_ln = 0.0f;
                if (lm->score_word_ln(lm_slot, prev2, prev1, c.text.c_str(), &lm_ln)) {
                    lm_term = kRescoreLmWeight * (0.78f * lm_ln + 0.22f * c.unigram_logp);
                }
            }
            const float personal_boost = personal ? personal->boost_for(c.text.c_str(), prev1) : 0.0f;
            c.score = c.spatial_score + lm_term + personal_boost;
        }
    }

    // Standalone OOV literal scoring for clean pure-tap words (beats heavily skipped dictionary words).
    if ((all_taps || results.empty()) && !literal.empty()) {
        bool found = false;
        for (auto& c : results) {
            if (c.text == literal) {
                c.flags |= KM_CAND_FLAG_LITERAL;
                found = true;
                break;
            }
        }
        if (!found) {
            const float personal_boost = personal ? personal->boost_for(literal.c_str(), prev1) : 0.0f;
            // Exact clean taps beat heavily skipped/mangled dictionary words while common real words still win.
            const float lit_score = all_taps
                ? (literal_spatial + kOovLiteralPenalty + personal_boost)
                : (results.empty() ? 0.0f : (results.front().score - 0.5f));
            results.push_back(Candidate{literal, literal_spatial, kOovLiteralPenalty, lit_score, KM_CAND_FLAG_LITERAL, true});
        }
    }

    std::sort(results.begin(), results.end(), [](const Candidate& a, const Candidate& b) {
        if (a.score != b.score) return a.score > b.score;
        return a.text < b.text;
    });

    const int32_t emit = std::min<int32_t>(max_candidates, static_cast<int32_t>(results.size()));
    for (int32_t i = 0; i < emit; ++i) {
        copy_utf8_safe(out_candidates[i].text, sizeof(out_candidates[i].text), results[i].text);
        out_candidates[i].score = results[i].score;
        out_candidates[i].flags = results[i].flags;
    }
    return emit;
}

} // namespace keymonk

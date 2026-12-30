#include "preprocess.hpp"

#include <algorithm>
#include <cmath>
#include <unordered_map>

namespace keymonk {

namespace {

constexpr float kZeroDispEps = 1e-3f;
constexpr float kCornerWindowScale = 0.85f;
constexpr float kCornerMinSpacingScale = 1.0f;
constexpr float kCornerEndClearanceScale = 0.45f;
constexpr float kCornerMinArmScale = 0.35f;
constexpr float kInvSqrt2 = 0.7071067811865475f;
constexpr float kCornerRatioThreshold = kInvSqrt2 + 1e-3f;

inline float dist2d(float x0, float y0, float x1, float y1) {
    return std::hypot(x1 - x0, y1 - y0);
}

TracePoint interpolate_at_arc(const std::vector<TracePoint>& pts, float target_s, size_t hint_lo = 0) {
    if (pts.empty()) return {};
    if (target_s <= pts.front().s) return pts.front();
    if (target_s >= pts.back().s) return pts.back();

    // Binary search for segment containing target_s.
    auto it = std::upper_bound(
        pts.begin() + static_cast<ptrdiff_t>(hint_lo),
        pts.end(),
        target_s,
        [](float s, const TracePoint& p) { return s < p.s; }
    );
    size_t hi = static_cast<size_t>(it - pts.begin());
    if (hi == 0) return pts.front();
    size_t lo = hi - 1;
    const TracePoint& a = pts[lo];
    const TracePoint& b = pts[hi];
    float ds = b.s - a.s;
    if (ds <= 1e-6f) return a;
    float alpha = std::clamp((target_s - a.s) / ds, 0.0f, 1.0f);

    TracePoint out;
    out.t_ms = a.t_ms + alpha * (b.t_ms - a.t_ms);
    out.x = a.x + alpha * (b.x - a.x);
    out.y = a.y + alpha * (b.y - a.y);
    out.size = a.size + alpha * (b.size - a.size);
    out.s = target_s;
    return out;
}

void finalize_trace(Trace& t, float key_h, float resample_step_pts) {
    if (t.raw_points.empty()) return;
    t.total_length = t.raw_points.back().s;
    float step = resample_step_pts > 0.0f ? resample_step_pts : std::max(1.0f, 0.25f * key_h);
    t.resampled_points = resample_polyline(t.raw_points, step);
    t.corners = detect_corners(t.raw_points, key_h);
    t.soft_corners = detect_soft_bends_and_slow_points(t.raw_points, key_h, t.corners);
}

} // namespace

std::vector<TracePoint> resample_polyline(const std::vector<TracePoint>& pts, float step_pts) {
    std::vector<TracePoint> out;
    if (pts.empty()) return out;
    if (pts.size() == 1 || step_pts <= 0.0f || pts.back().s <= kZeroDispEps) {
        out = pts;
        return out;
    }

    const float total_s = pts.back().s;
    const size_t approx_n = static_cast<size_t>(std::ceil(total_s / step_pts)) + 2;
    out.reserve(approx_n);
    out.push_back(pts.front());

    size_t seg = 0;
    for (float s = step_pts; s < total_s - 1e-4f; s += step_pts) {
        while (seg + 1 < pts.size() && pts[seg + 1].s < s) {
            ++seg;
        }
        if (seg + 1 >= pts.size()) break;
        out.push_back(interpolate_at_arc(pts, s, seg));
    }

    if (dist2d(out.back().x, out.back().y, pts.back().x, pts.back().y) > 1e-4f ||
        std::fabs(out.back().s - pts.back().s) > 1e-4f) {
        out.push_back(pts.back());
    }
    return out;
}

std::vector<TracePoint> detect_corners(const std::vector<TracePoint>& pts, float key_h) {
    std::vector<TracePoint> corners;
    if (pts.size() < 3 || key_h <= 1.0f) return corners;

    const float total_s = pts.back().s;
    const float window = kCornerWindowScale * key_h;
    const float min_arm = kCornerMinArmScale * key_h;
    if (total_s < 2.0f * min_arm) return corners;

    // Build evaluation samples combining uniform fine spacing and exact raw vertices
    // so sharp vertex turns are always evaluated at their exact apex.
    const float eval_step = std::clamp(0.08f * key_h, 1.0f, 4.0f);
    std::vector<float> eval_s;
    eval_s.reserve(pts.size() + static_cast<size_t>(total_s / eval_step) + 2);
    for (const auto& p : pts) eval_s.push_back(p.s);
    for (float s = 0.0f; s < total_s; s += eval_step) eval_s.push_back(s);
    std::sort(eval_s.begin(), eval_s.end());

    // Deduplicate nearly identical arc positions.
    std::vector<TracePoint> eval_pts;
    eval_pts.reserve(eval_s.size());
    float prev_s = -1.0f;
    for (float s : eval_s) {
        if (prev_s < 0.0f || (s - prev_s) > 0.25f) {
            eval_pts.push_back(interpolate_at_arc(pts, s));
            prev_s = s;
        }
    }
    if (eval_pts.size() < 3) return corners;

    std::vector<float> ratios(eval_pts.size(), 1.0f);
    for (size_t i = 0; i < eval_pts.size(); ++i) {
        const float s = eval_pts[i].s;
        const float s_back = std::max(0.0f, s - window);
        const float s_fwd = std::min(total_s, s + window);
        const float arm_back = s - s_back;
        const float arm_fwd = s_fwd - s;
        if (arm_back < min_arm || arm_fwd < min_arm) {
            ratios[i] = 1.0f;
            continue;
        }
        const TracePoint a = interpolate_at_arc(pts, s_back);
        const TracePoint b = interpolate_at_arc(pts, s_fwd);
        const float arc_span = s_fwd - s_back;
        if (arc_span <= 1e-4f) {
            ratios[i] = 1.0f;
            continue;
        }
        ratios[i] = dist2d(a.x, a.y, b.x, b.y) / arc_span;
    }

    struct Candidate {
        size_t idx;
        float ratio;
    };
    std::vector<Candidate> cands;
    const float end_clearance = kCornerEndClearanceScale * key_h;
    for (size_t i = 1; i + 1 < eval_pts.size(); ++i) {
        const float s = eval_pts[i].s;
        if (s < end_clearance || (total_s - s) < end_clearance) continue;
        if (ratios[i] <= kCornerRatioThreshold &&
            ratios[i] <= ratios[i - 1] &&
            ratios[i] <= ratios[i + 1]) {
            cands.push_back({i, ratios[i]});
        }
    }

    // Greedily accept sharpest local minima while enforcing >= 1.0h arc spacing.
    std::sort(cands.begin(), cands.end(), [](const Candidate& a, const Candidate& b) {
        if (a.ratio != b.ratio) return a.ratio < b.ratio;
        return a.idx < b.idx;
    });

    const float min_spacing = kCornerMinSpacingScale * key_h;
    std::vector<TracePoint> accepted;
    for (const auto& c : cands) {
        const TracePoint& pt = eval_pts[c.idx];
        bool too_close = false;
        for (const auto& k : accepted) {
            if (std::fabs(pt.s - k.s) < min_spacing) {
                too_close = true;
                break;
            }
        }
        if (!too_close) {
            accepted.push_back(pt);
        }
    }

    std::sort(accepted.begin(), accepted.end(), [](const TracePoint& a, const TracePoint& b) {
        return a.s < b.s;
    });
    return accepted;
}

std::vector<TracePoint> detect_soft_bends_and_slow_points(
    const std::vector<TracePoint>& pts,
    float key_h,
    const std::vector<TracePoint>& sharp_corners
) {
    std::vector<TracePoint> accepted;
    if (pts.size() < 3 || key_h <= 1.0f) return accepted;

    const float total_s = pts.back().s;
    const float end_clearance = 0.40f * key_h;
    const float min_spacing = 0.55f * key_h;
    if (total_s < 2.0f * end_clearance) return accepted;

    auto far_enough = [&](float s) -> bool {
        if (s < end_clearance || (total_s - s) < end_clearance) return false;
        for (const auto& sc : sharp_corners) {
            if (std::fabs(s - sc.s) < min_spacing) return false;
        }
        for (const auto& ac : accepted) {
            if (std::fabs(s - ac.s) < min_spacing) return false;
        }
        return true;
    };

    // 1) Broad / rounded bends evaluated at both 0.85h and 0.55h windows.
    const float eval_step = std::clamp(0.10f * key_h, 1.5f, 4.5f);
    std::vector<TracePoint> eval_pts = resample_polyline(pts, eval_step);
    if (eval_pts.size() >= 5) {
        struct BendCand {
            size_t idx;
            float ratio;
        };
        std::vector<BendCand> bends;
        const float windows[2] = {0.85f * key_h, 0.55f * key_h};
        for (float win : windows) {
            const float min_arm = 0.30f * key_h;
            std::vector<float> ratios(eval_pts.size(), 1.0f);
            for (size_t i = 0; i < eval_pts.size(); ++i) {
                const float s = eval_pts[i].s;
                const float sb = std::max(0.0f, s - win);
                const float sf = std::min(total_s, s + win);
                if ((s - sb) < min_arm || (sf - s) < min_arm) continue;
                const TracePoint a = interpolate_at_arc(pts, sb);
                const TracePoint b = interpolate_at_arc(pts, sf);
                const float span = sf - sb;
                if (span > 1e-4f) ratios[i] = dist2d(a.x, a.y, b.x, b.y) / span;
            }
            for (size_t i = 1; i + 1 < eval_pts.size(); ++i) {
                if (ratios[i] <= 0.88f && ratios[i] <= ratios[i - 1] && ratios[i] <= ratios[i + 1]) {
                    bends.push_back({i, ratios[i]});
                }
            }
        }
        std::sort(bends.begin(), bends.end(), [](const BendCand& a, const BendCand& b) {
            if (a.ratio != b.ratio) return a.ratio < b.ratio;
            return a.idx < b.idx;
        });
        for (const auto& bc : bends) {
            if (far_enough(eval_pts[bc.idx].s)) {
                accepted.push_back(eval_pts[bc.idx]);
            }
        }
    }

    // 2) Velocity minima: fingers naturally decelerate at intended keys even on rounded paths.
    const float v_step = std::max(2.5f, 0.20f * key_h);
    std::vector<TracePoint> vpts = resample_polyline(pts, v_step);
    if (vpts.size() >= 7) {
        std::vector<float> speeds(vpts.size(), 1e9f);
        std::vector<float> valid_speeds;
        valid_speeds.reserve(vpts.size());
        for (size_t i = 2; i + 2 < vpts.size(); ++i) {
            const double dt = vpts[i + 2].t_ms - vpts[i - 2].t_ms;
            if (dt > 1e-3) {
                const float ds = vpts[i + 2].s - vpts[i - 2].s;
                const float sp = ds / static_cast<float>(dt);
                speeds[i] = sp;
                valid_speeds.push_back(sp);
            }
        }
        if (valid_speeds.size() >= 5) {
            std::sort(valid_speeds.begin(), valid_speeds.end());
            const float v_med = valid_speeds[valid_speeds.size() / 2];
            if (v_med > 1e-4f) {
                struct SlowCand {
                    size_t idx;
                    float speed;
                };
                std::vector<SlowCand> slows;
                const float thresh = 0.55f * v_med;
                for (size_t i = 3; i + 3 < vpts.size(); ++i) {
                    if (speeds[i] < thresh &&
                        speeds[i] <= speeds[i - 1] &&
                        speeds[i] <= speeds[i + 1]) {
                        slows.push_back({i, speeds[i]});
                    }
                }
                std::sort(slows.begin(), slows.end(), [](const SlowCand& a, const SlowCand& b) {
                    if (a.speed != b.speed) return a.speed < b.speed;
                    return a.idx < b.idx;
                });
                for (const auto& sc : slows) {
                    if (far_enough(vpts[sc.idx].s)) {
                        accepted.push_back(vpts[sc.idx]);
                    }
                }
            }
        }
    }

    std::sort(accepted.begin(), accepted.end(), [](const TracePoint& a, const TracePoint& b) {
        return a.s < b.s;
    });
    return accepted;
}

std::vector<Trace> extract_traces(
    const km_point_t* points,
    int32_t point_count,
    float key_h,
    float resample_step_pts
) {
    std::vector<Trace> completed;
    if (!points || point_count <= 0) return completed;

    std::unordered_map<int32_t, Trace> active;

    auto start_trace = [&](const km_point_t& p) {
        auto it = active.find(p.pointer_id);
        if (it != active.end()) {
            // Defensively close an unclosed previous trace on the same pointer_id.
            finalize_trace(it->second, key_h, resample_step_pts);
            completed.push_back(std::move(it->second));
            active.erase(it);
        }
        Trace t;
        t.pointer_id = p.pointer_id;
        t.start_t_ms = p.t_ms;
        t.end_t_ms = p.t_ms;
        t.ended = false;
        t.raw_points.push_back(TracePoint{p.t_ms, p.x, p.y, p.size, 0.0f});
        active.emplace(p.pointer_id, std::move(t));
    };

    auto append_point = [&](Trace& t, const km_point_t& p, bool is_up) {
        const TracePoint& prev = t.raw_points.back();
        double t_ms = std::max(p.t_ms, prev.t_ms);
        t.end_t_ms = std::max(t.end_t_ms, t_ms);
        float d = dist2d(prev.x, prev.y, p.x, p.y);
        if (d >= kZeroDispEps) {
            t.raw_points.push_back(TracePoint{t_ms, p.x, p.y, p.size, prev.s + d});
        } else if (is_up) {
            // Preserve final contact size / timestamp on zero-displacement UP.
            t.raw_points.back().t_ms = t_ms;
        }
    };

    for (int32_t i = 0; i < point_count; ++i) {
        const km_point_t& p = points[i];
        switch (p.type) {
            case KM_EVENT_DOWN:
                start_trace(p);
                break;
            case KM_EVENT_MOVE: {
                auto it = active.find(p.pointer_id);
                if (it == active.end()) {
                    start_trace(p);
                } else {
                    append_point(it->second, p, false);
                }
                break;
            }
            case KM_EVENT_UP: {
                auto it = active.find(p.pointer_id);
                if (it != active.end()) {
                    append_point(it->second, p, true);
                    it->second.ended = true;
                    finalize_trace(it->second, key_h, resample_step_pts);
                    completed.push_back(std::move(it->second));
                    active.erase(it);
                }
                break;
            }
            case KM_EVENT_CANCEL:
                active.erase(p.pointer_id);
                break;
            default:
                break;
        }
    }

    for (auto& kv : active) {
        finalize_trace(kv.second, key_h, resample_step_pts);
        completed.push_back(std::move(kv.second));
    }

    std::stable_sort(completed.begin(), completed.end(), [](const Trace& a, const Trace& b) {
        if (a.start_t_ms != b.start_t_ms) return a.start_t_ms < b.start_t_ms;
        if (a.end_t_ms != b.end_t_ms) return a.end_t_ms < b.end_t_ms;
        return a.pointer_id < b.pointer_id;
    });

    return completed;
}

} // namespace keymonk

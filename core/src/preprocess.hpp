#ifndef KEYMONK_PREPROCESS_HPP
#define KEYMONK_PREPROCESS_HPP

#include "../include/keymonk_c.h"

#include <cstddef>
#include <cstdint>
#include <vector>

namespace keymonk {

struct TracePoint {
    double t_ms = 0.0;
    float  x = 0.0f;
    float  y = 0.0f;
    float  size = 0.0f;
    float  s = 0.0f; // Cumulative physical arc length from trace start
};

struct Trace {
    int32_t pointer_id = -1;
    double  start_t_ms = 0.0;
    double  end_t_ms = 0.0;
    bool    ended = false;
    float   total_length = 0.0f;
    std::vector<TracePoint> raw_points;       // Monotonic timestamps, zero-disp deduped
    std::vector<TracePoint> resampled_points; // Uniform physical arc-length samples
    std::vector<TracePoint> corners;          // 0.85h sharp direction changes (>= 1.0h apart)
    std::vector<TracePoint> soft_corners;     // Rounded bends & velocity minima (corner-cutting resilient)
};

// Uniformly resample a polyline in physical coordinates by arc length step.
std::vector<TracePoint> resample_polyline(const std::vector<TracePoint>& pts, float step_pts);

// Detect Keymonk 0.85h sharp direction changes (chord/arc <= 1/sqrt(2), min 1.0h spacing).
std::vector<TracePoint> detect_corners(const std::vector<TracePoint>& pts, float key_h);

// Detect rounded bends (chord/arc <= 0.88 at 0.85h/0.55h windows) and speed minima (< 0.55 * median).
std::vector<TracePoint> detect_soft_bends_and_slow_points(
    const std::vector<TracePoint>& pts,
    float key_h,
    const std::vector<TracePoint>& sharp_corners
);

// Group touch events by pointer_id, handle cancel, dedup zero-displacement moves,
// enforce monotonic timestamps, resample, and detect sharp + soft corners / slow points.
std::vector<Trace> extract_traces(
    const km_point_t* points,
    int32_t point_count,
    float key_h,
    float resample_step_pts = 0.0f
);

} // namespace keymonk

#endif // KEYMONK_PREPROCESS_HPP

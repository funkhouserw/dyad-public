// On-device personal key calibration.
//
// Given the raw touch events recorded while the user typed a known prompt, find the touches whose
// intended key is unambiguous (a word's first and last letter), measure how far each landed from its
// key centre, and keep running per-key sums. Offsets are then solved by shrinking each key's mean
// toward the mean of its hand. Mirrors eval/fit_calibration.py, which is the reference implementation.
//
// Only the 26x3 running sums need to be stored; the raw touches can be discarded after each prompt.

#include "keymonk_c.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <map>
#include <string>
#include <vector>

namespace {

using Stroke = std::vector<km_point_t>;

constexpr float kHitMargin = 6.0f;
constexpr float kTapMaxDispKeyW = 0.38f;
constexpr double kAnchorOrderGapMs = 30.0;
constexpr float kMaxResidualX = 0.90f;
constexpr float kMaxResidualY = 0.75f;
constexpr float kMaxOffset = 0.45f;

bool is_left_key(int idx) {
    static const char* kLeft = "qwertasdfgzxcvb";
    const char ch = static_cast<char>('a' + idx);
    for (const char* p = kLeft; *p; ++p) if (*p == ch) return true;
    return false;
}

struct Layout {
    const km_key_rect_t* by_letter[26] = {};
    float max_x = 0.0f;
    float max_y = 0.0f;

    bool hit_letter(float x, float y) const {
        for (const km_key_rect_t* k : by_letter) {
            if (!k) continue;
            if (k->x - kHitMargin <= x && x <= k->x + k->w + kHitMargin &&
                k->y - kHitMargin <= y && y <= k->y + k->h + kHitMargin) return true;
        }
        return false;
    }
};

bool is_tap(const Stroke& st, float key_w) {
    float max_d = 0.0f;
    for (const km_point_t& p : st) {
        max_d = std::max(max_d, std::hypot(p.x - st[0].x, p.y - st[0].y));
    }
    return max_d < kTapMaxDispKeyW * key_w;
}

void mean_xy(const Stroke& st, float* mx, float* my) {
    double sx = 0.0, sy = 0.0;
    for (const km_point_t& p : st) { sx += p.x; sy += p.y; }
    *mx = static_cast<float>(sx / st.size());
    *my = static_cast<float>(sy / st.size());
}

struct Accumulator {
    const Layout& layout;
    double* sum_dx;
    double* sum_dy;
    int32_t* n;
    int32_t added = 0;

    void record(char ch, float x, float y) {
        if (ch < 'a' || ch > 'z') return;
        const km_key_rect_t* k = layout.by_letter[ch - 'a'];
        if (!k || k->w <= 0.0f || k->h <= 0.0f) return;
        const float dx = (x - (k->x + 0.5f * k->w)) / k->w;
        const float dy = (y - (k->y + 0.5f * k->h)) / k->h;
        // Guard against mis-aligned samples and wild outlier drags.
        if (std::fabs(dx) > kMaxResidualX || std::fabs(dy) > kMaxResidualY) return;
        sum_dx[ch - 'a'] += dx;
        sum_dy[ch - 'a'] += dy;
        n[ch - 'a'] += 1;
        ++added;
    }

    // `strokes` are sorted by start time and belong to one word.
    void add_word(const std::string& word, const std::vector<Stroke>& strokes) {
        if (word.empty() || strokes.empty()) return;
        const km_key_rect_t* ka = layout.by_letter[0];
        if (!ka) return;
        const float key_w = ka->w;
        float mx = 0.0f, my = 0.0f;

        if (word.size() == 1 && strokes.size() == 1) {
            mean_xy(strokes[0], &mx, &my);
            record(word[0], mx, my);
            return;
        }
        if (strokes.size() == 1) {
            const Stroke& st = strokes[0];
            record(word.front(), st.front().x, st.front().y);
            record(word.back(), st.back().x, st.back().y);
            return;
        }

        // Start anchor: usable only when the first stroke clearly starts before the second.
        const Stroke& s0 = strokes[0];
        const Stroke& s1 = strokes[1];
        if (s1.front().t_ms - s0.front().t_ms > kAnchorOrderGapMs) {
            if (is_tap(s0, key_w)) {
                mean_xy(s0, &mx, &my);
                record(word.front(), mx, my);
            } else {
                record(word.front(), s0.front().x, s0.front().y);
            }
        }

        // End anchor: usable only when one stroke clearly ends last.
        std::vector<const Stroke*> by_end;
        by_end.reserve(strokes.size());
        for (const Stroke& s : strokes) by_end.push_back(&s);
        std::stable_sort(by_end.begin(), by_end.end(), [](const Stroke* a, const Stroke* b) {
            return a->back().t_ms < b->back().t_ms;
        });
        const Stroke& last = *by_end[by_end.size() - 1];
        const Stroke& prev = *by_end[by_end.size() - 2];
        if (last.back().t_ms - prev.back().t_ms > kAnchorOrderGapMs) {
            if (is_tap(last, key_w)) {
                mean_xy(last, &mx, &my);
                record(word.back(), mx, my);
            } else {
                record(word.back(), last.back().x, last.back().y);
            }
        }
    }
};

// Splits the prompt on whitespace and keeps the a-z letters of each word; words with none are dropped.
std::vector<std::string> prompt_words(const char* prompt) {
    std::vector<std::string> out;
    std::string cur;
    bool in_word = false;
    for (const char* p = prompt;; ++p) {
        const unsigned char c = static_cast<unsigned char>(*p);
        if (c == 0 || std::isspace(c)) {
            if (in_word && !cur.empty()) out.push_back(cur);
            cur.clear();
            in_word = false;
            if (c == 0) break;
        } else {
            in_word = true;
            const char lower = static_cast<char>(std::tolower(c));
            if (lower >= 'a' && lower <= 'z') cur.push_back(lower);
        }
    }
    return out;
}

} // namespace

extern "C" {

int32_t km_calibration_accumulate(
    const km_key_rect_t* keys,
    int32_t key_count,
    const km_point_t* points,
    int32_t point_count,
    const char* prompt,
    float gap_ms,
    double* sum_dx_26,
    double* sum_dy_26,
    int32_t* n_26
) {
    if (!keys || key_count <= 0 || !points || point_count <= 0 || !prompt ||
        !sum_dx_26 || !sum_dy_26 || !n_26) return -1;
    try {
        Layout layout;
        int letters = 0;
        for (int32_t i = 0; i < key_count; ++i) {
            const km_key_rect_t& k = keys[i];
            if (k.key_id < 26 && !layout.by_letter[k.key_id]) {
                layout.by_letter[k.key_id] = &k;
                layout.max_x = std::max(layout.max_x, k.x + k.w);
                layout.max_y = std::max(layout.max_y, k.y + k.h);
                ++letters;
            }
        }
        if (letters != 26) return -1;

        // Group raw pointer streams into letter strokes. A touch that starts off the letter keys is
        // ignored; one that starts where backspace sits means the sample was corrected, so skip it.
        std::map<int32_t, Stroke> active;
        std::vector<Stroke> strokes;
        for (int32_t i = 0; i < point_count; ++i) {
            const km_point_t& p = points[i];
            if (p.type == KM_EVENT_DOWN) {
                if (!layout.hit_letter(p.x, p.y)) {
                    if (p.x > layout.max_x * 0.80f && p.y < layout.max_y * 1.05f) return 0;
                    continue;
                }
                active[p.pointer_id] = Stroke{p};
            } else if (p.type == KM_EVENT_MOVE) {
                auto it = active.find(p.pointer_id);
                if (it != active.end()) it->second.push_back(p);
            } else if (p.type == KM_EVENT_UP || p.type == KM_EVENT_CANCEL) {
                auto it = active.find(p.pointer_id);
                if (it != active.end()) {
                    it->second.push_back(p);
                    if (p.type == KM_EVENT_UP) strokes.push_back(std::move(it->second));
                    active.erase(it);
                }
            }
        }
        for (auto& kv : active) {
            if (!kv.second.empty()) strokes.push_back(std::move(kv.second));
        }
        if (strokes.empty()) return 0;
        std::stable_sort(strokes.begin(), strokes.end(), [](const Stroke& a, const Stroke& b) {
            return a.front().t_ms < b.front().t_ms;
        });

        const std::vector<std::string> words = prompt_words(prompt);
        if (words.empty()) return 0;

        Accumulator acc{layout, sum_dx_26, sum_dy_26, n_26};
        if (words.size() == 1) {
            acc.add_word(words[0], strokes);
            return acc.added;
        }

        // Several words: split strokes wherever every thumb was up for longer than gap_ms. If that
        // does not yield exactly one group per word, the alignment is unknown, so use nothing.
        std::vector<std::vector<Stroke>> groups;
        groups.push_back({strokes[0]});
        double cur_end = strokes[0].back().t_ms;
        for (size_t i = 1; i < strokes.size(); ++i) {
            const double s_t = strokes[i].front().t_ms;
            const double e_t = strokes[i].back().t_ms;
            if (s_t - cur_end > gap_ms) {
                groups.push_back({strokes[i]});
                cur_end = e_t;
            } else {
                groups.back().push_back(strokes[i]);
                cur_end = std::max(cur_end, e_t);
            }
        }
        if (groups.size() != words.size()) return 0;
        for (size_t i = 0; i < words.size(); ++i) acc.add_word(words[i], groups[i]);
        return acc.added;
    } catch (...) {
        return -1;
    }
}

int32_t km_calibration_solve(
    const double* sum_dx_26,
    const double* sum_dy_26,
    const int32_t* n_26,
    float k0,
    float offset_scale,
    float* out_dx_norm_26,
    float* out_dy_norm_26
) {
    if (!sum_dx_26 || !sum_dy_26 || !n_26 || !out_dx_norm_26 || !out_dy_norm_26) return 0;
    if (!(k0 > 0.0f) || !std::isfinite(k0) || !std::isfinite(offset_scale)) return 0;

    // Per-hand means act as the prior each key is shrunk toward.
    double hand_dx[2] = {0.0, 0.0}, hand_dy[2] = {0.0, 0.0};
    long hand_n[2] = {0, 0};
    for (int i = 0; i < 26; ++i) {
        if (n_26[i] < 0) return 0;
        const int h = is_left_key(i) ? 0 : 1;
        hand_dx[h] += sum_dx_26[i];
        hand_dy[h] += sum_dy_26[i];
        hand_n[h] += n_26[i];
    }
    for (int i = 0; i < 26; ++i) {
        const int h = is_left_key(i) ? 0 : 1;
        const double prior_x = hand_n[h] > 0 ? hand_dx[h] / hand_n[h] : 0.0;
        const double prior_y = hand_n[h] > 0 ? hand_dy[h] / hand_n[h] : 0.0;
        const double n = static_cast<double>(n_26[i]);
        double ex = (sum_dx_26[i] + k0 * prior_x) / (n + k0) * offset_scale;
        double ey = (sum_dy_26[i] + k0 * prior_y) / (n + k0) * offset_scale;
        ex = std::max<double>(-kMaxOffset, std::min<double>(kMaxOffset, ex));
        ey = std::max<double>(-kMaxOffset, std::min<double>(kMaxOffset, ey));
        out_dx_norm_26[i] = static_cast<float>(ex);
        out_dy_norm_26[i] = static_cast<float>(ey);
    }
    return 1;
}

} // extern "C"

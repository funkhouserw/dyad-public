#ifndef KEYMONK_DECODER_SOFT_HPP
#define KEYMONK_DECODER_SOFT_HPP

#include <array>
#include <cstdint>

#include "../include/keymonk_c.h"
#include "trie.hpp"

namespace keymonk {

class KenLMManager;
class PersonalLM;

/*
 * Soft two-stream probabilistic decoder (non-positive log-likelihood alignment)
 * over the mmap'd lexicon trie:
 * - Event intervals [t_enter, t_exit] so resting or pre-positioned thumbs incur zero penalty
 * - Symmetric overlap-graph BFS 2-coloring for cross-thumb stream assignment
 * - Sharp corners + soft bends + velocity minima for corner-cutting resilience
 * - Soft short-flick merge-tap transitions (adjacent-key flicks vs single taps)
 * - Standalone OOV literal scoring for clean pure-tap words
 * - Optional KenLM trigram context rescoring + PersonalLM unigram/bigram boost
 */
class SoftDecoder {
public:
    bool set_layout(const km_key_rect_t* keys, int32_t key_count);
    bool set_calibration(
        const float* dx_norm_26,
        const float* dy_norm_26,
        float sigma_x_scale,
        float sigma_y_scale
    );
    bool has_layout() const { return has_layout_; }

    int32_t decode(
        const Trie& trie,
        const km_point_t* points,
        int32_t point_count,
        km_candidate_t* out_candidates,
        int32_t max_candidates,
        const KenLMManager* lm = nullptr,
        int32_t lm_slot = 0,
        const PersonalLM* personal = nullptr,
        const char* prev1 = nullptr,
        const char* prev2 = nullptr
    ) const;

private:
    struct KeyGeom {
        bool  valid = false;
        float cx = 0.0f;
        float cy = 0.0f;
        float w = 1.0f;
        float h = 1.0f;
    };

    std::array<KeyGeom, 26> keys_{};
    std::array<float, 26> key_dx_norm_{};
    std::array<float, 26> key_dy_norm_{};
    float sigma_x_scale_ = 1.0f;
    float sigma_y_scale_ = 1.0f;
    float median_w_ = 36.0f;
    float median_h_ = 46.0f;
    bool  has_layout_ = false;
};

} // namespace keymonk

#endif // KEYMONK_DECODER_SOFT_HPP

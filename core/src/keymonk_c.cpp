#include "../include/keymonk_c.h"

#include "decoder_patent.hpp"
#include "decoder_soft.hpp"
#include "lm_kenlm.hpp"
#include "personal_lm.hpp"
#include "trie.hpp"

#include <cstdio>
#include <cstring>
#include <memory>
#include <new>
#include <string>

struct km_engine_t {
    keymonk::Trie trie;
    keymonk::PatentDecoder patent_decoder;
    keymonk::SoftDecoder soft_decoder;
    keymonk::KenLMManager kenlm;
    keymonk::PersonalLM personal_lm;
};

namespace {
inline void write_err_buf(char* out_err, int32_t err_cap, const char* msg) {
    if (!out_err || err_cap <= 0) return;
    if (!msg) {
        out_err[0] = '\0';
        return;
    }
    std::snprintf(out_err, static_cast<size_t>(err_cap), "%s", msg);
}
} // namespace

extern "C" {

km_engine_t* km_engine_create(void) {
    try {
        return new (std::nothrow) km_engine_t();
    } catch (...) {
        return nullptr;
    }
}

void km_engine_destroy(km_engine_t* engine) {
    try {
        delete engine;
    } catch (...) {
    }
}

int32_t km_engine_set_layout(
    km_engine_t* engine,
    const km_key_rect_t* keys,
    int32_t key_count
) {
    if (!engine) return 0;
    try {
        const bool ok_a = engine->patent_decoder.set_layout(keys, key_count);
        const bool ok_b = engine->soft_decoder.set_layout(keys, key_count);
        return (ok_a && ok_b) ? 1 : 0;
    } catch (...) {
        return 0;
    }
}

int32_t km_engine_load_trie(
    km_engine_t* engine,
    const char* path
) {
    if (!engine) return 0;
    try {
        return engine->trie.load(path) ? 1 : 0;
    } catch (...) {
        return 0;
    }
}

int32_t km_engine_trie_word_count(const km_engine_t* engine) {
    if (!engine || !engine->trie.is_loaded()) return 0;
    return static_cast<int32_t>(engine->trie.num_words());
}

int32_t km_engine_load_kenlm_lazy(
    km_engine_t* engine,
    int32_t slot,
    const char* path,
    double* out_load_ms,
    char* out_err,
    int32_t err_cap
) {
    if (out_load_ms) *out_load_ms = 0.0;
    write_err_buf(out_err, err_cap, "");
    if (!engine) {
        write_err_buf(out_err, err_cap, "null engine");
        return 0;
    }
    try {
        std::string err;
        bool ok = engine->kenlm.load_lazy(slot, path, out_load_ms, &err);
        if (!ok) {
            write_err_buf(out_err, err_cap, err.c_str());
            return 0;
        }
        return 1;
    } catch (...) {
        write_err_buf(out_err, err_cap, "unexpected exception loading KenLM");
        return 0;
    }
}

void km_engine_unload_kenlm(
    km_engine_t* engine,
    int32_t slot
) {
    if (!engine) return;
    try {
        engine->kenlm.unload(slot);
    } catch (...) {
    }
}

int32_t km_engine_kenlm_loaded(
    const km_engine_t* engine,
    int32_t slot
) {
    if (!engine) return 0;
    return engine->kenlm.is_loaded(slot) ? 1 : 0;
}

int32_t km_engine_bench_kenlm(
    km_engine_t* engine,
    int32_t slot,
    int32_t num_queries,
    km_kenlm_bench_result_t* out_res
) {
    if (!out_res) return 0;
    std::memset(out_res, 0, sizeof(*out_res));
    if (!engine) {
        std::snprintf(out_res->error, sizeof(out_res->error), "null engine");
        return 0;
    }
    try {
        return engine->kenlm.bench(slot, num_queries, out_res) ? 1 : 0;
    } catch (...) {
        std::snprintf(out_res->error, sizeof(out_res->error), "unexpected exception in bench");
        return 0;
    }
}

int32_t km_engine_decode_baseline_a(
    km_engine_t* engine,
    const km_point_t* points,
    int32_t point_count,
    km_candidate_t* out_candidates,
    int32_t max_candidates
) {
    if (!engine) return 0;
    try {
        return engine->patent_decoder.decode(
            engine->trie, points, point_count, out_candidates, max_candidates
        );
    } catch (...) {
        return 0;
    }
}

int32_t km_engine_decode_soft(
    km_engine_t* engine,
    const km_point_t* points,
    int32_t point_count,
    km_candidate_t* out_candidates,
    int32_t max_candidates
) {
    return km_engine_decode_soft_with_context(
        engine, points, point_count, nullptr, nullptr, out_candidates, max_candidates
    );
}

int32_t km_engine_decode_soft_with_context(
    km_engine_t* engine,
    const km_point_t* points,
    int32_t point_count,
    const char* prev1,
    const char* prev2,
    km_candidate_t* out_candidates,
    int32_t max_candidates
) {
    if (!engine) return 0;
    try {
        const keymonk::KenLMManager* lm_ptr = engine->kenlm.is_loaded(0) ? &engine->kenlm : nullptr;
        return engine->soft_decoder.decode(
            engine->trie,
            points,
            point_count,
            out_candidates,
            max_candidates,
            lm_ptr,
            0,
            &engine->personal_lm,
            prev1,
            prev2
        );
    } catch (...) {
        return 0;
    }
}

int32_t km_engine_record_user_word(
    km_engine_t* engine,
    const char* word,
    const char* prev1
) {
    if (!engine || !word || !*word) return 0;
    try {
        engine->personal_lm.record_word(word, prev1);
        return 1;
    } catch (...) {
        return 0;
    }
}

int32_t km_engine_forget_user_word(
    km_engine_t* engine,
    const char* word
) {
    if (!engine || !word || !*word) return 0;
    try {
        return engine->personal_lm.forget_word(word) ? 1 : 0;
    } catch (...) {
        return 0;
    }
}

int32_t km_engine_load_personal_lm(
    km_engine_t* engine,
    const char* path
) {
    if (!engine || !path || !*path) return 0;
    try {
        return engine->personal_lm.load(path) ? 1 : 0;
    } catch (...) {
        return 0;
    }
}

int32_t km_engine_save_personal_lm(
    km_engine_t* engine,
    const char* path
) {
    if (!engine || !path || !*path) return 0;
    try {
        return engine->personal_lm.save(path) ? 1 : 0;
    } catch (...) {
        return 0;
    }
}

void km_engine_clear_personal_lm(
    km_engine_t* engine
) {
    if (!engine) return;
    try {
        engine->personal_lm.clear();
    } catch (...) {
    }
}

int32_t km_engine_set_calibration(
    km_engine_t* engine,
    const float* dx_norm_26,
    const float* dy_norm_26,
    float sigma_x_scale,
    float sigma_y_scale
) {
    if (!engine) return 0;
    try {
        return engine->soft_decoder.set_calibration(
            dx_norm_26, dy_norm_26, sigma_x_scale, sigma_y_scale
        ) ? 1 : 0;
    } catch (...) {
        return 0;
    }
}

} // extern "C"

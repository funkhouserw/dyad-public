#ifndef KEYMONK_C_H
#define KEYMONK_C_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define KM_MAX_KENLM_SLOTS 2

/* Touch event types */
#define KM_EVENT_DOWN   0
#define KM_EVENT_MOVE   1
#define KM_EVENT_UP     2
#define KM_EVENT_CANCEL 3

/* Candidate flags */
#define KM_CAND_FLAG_LITERAL     (1u << 0)
#define KM_CAND_FLAG_SHORTHAND   (1u << 1)
#define KM_CAND_FLAG_CAPITALIZED (1u << 2)

typedef struct km_point_t {
    double  t_ms;
    float   x;
    float   y;
    float   size;
    int32_t pointer_id;
    int32_t type; /* KM_EVENT_* */
} km_point_t;

typedef struct km_key_rect_t {
    uint8_t key_id; /* 0..25 for 'a'..'z' */
    float   x;
    float   y;
    float   w;
    float   h;
} km_key_rect_t;

typedef struct km_candidate_t {
    char     text[64];
    float    score;
    uint32_t flags;
} km_candidate_t;

typedef struct km_kenlm_bench_result_t {
    int32_t ok;
    int32_t queries_run;
    double  load_ms;
    double  query_total_ms;
    double  sum_score;
    char    error[128];
} km_kenlm_bench_result_t;

typedef struct km_engine_t km_engine_t;

km_engine_t* km_engine_create(void);
void km_engine_destroy(km_engine_t* engine);

/*
 * Return conventions:
 *   km_engine_set_layout, km_engine_load_trie, km_engine_load_kenlm_lazy,
 *   km_engine_kenlm_loaded, km_engine_bench_kenlm -> 1 on success/true, 0 on failure/false.
 *   km_engine_trie_word_count, km_engine_decode_baseline_a -> non-negative count.
 */
int32_t km_engine_set_layout(
    km_engine_t* engine,
    const km_key_rect_t* keys,
    int32_t key_count
);

int32_t km_engine_load_trie(
    km_engine_t* engine,
    const char* path
);

int32_t km_engine_trie_word_count(const km_engine_t* engine);

int32_t km_engine_load_kenlm_lazy(
    km_engine_t* engine,
    int32_t slot,
    const char* path,
    double* out_load_ms,
    char* out_err,
    int32_t err_cap
);

void km_engine_unload_kenlm(
    km_engine_t* engine,
    int32_t slot
);

int32_t km_engine_kenlm_loaded(
    const km_engine_t* engine,
    int32_t slot
);

int32_t km_engine_bench_kenlm(
    km_engine_t* engine,
    int32_t slot,
    int32_t num_queries,
    km_kenlm_bench_result_t* out_res
);

int32_t km_engine_decode_baseline_a(
    km_engine_t* engine,
    const km_point_t* points,
    int32_t point_count,
    km_candidate_t* out_candidates,
    int32_t max_candidates
);

int32_t km_engine_decode_soft(
    km_engine_t* engine,
    const km_point_t* points,
    int32_t point_count,
    km_candidate_t* out_candidates,
    int32_t max_candidates
);

int32_t km_engine_decode_soft_with_context(
    km_engine_t* engine,
    const km_point_t* points,
    int32_t point_count,
    const char* prev1,
    const char* prev2,
    km_candidate_t* out_candidates,
    int32_t max_candidates
);

int32_t km_engine_record_user_word(
    km_engine_t* engine,
    const char* word,
    const char* prev1
);

int32_t km_engine_forget_user_word(
    km_engine_t* engine,
    const char* word
);

int32_t km_engine_load_personal_lm(
    km_engine_t* engine,
    const char* path
);

int32_t km_engine_save_personal_lm(
    km_engine_t* engine,
    const char* path
);

void km_engine_clear_personal_lm(
    km_engine_t* engine
);

int32_t km_engine_set_calibration(
    km_engine_t* engine,
    const float* dx_norm_26,
    const float* dy_norm_26,
    float sigma_x_scale,
    float sigma_y_scale
);

/**
 * On-device personal calibration (see core/src/calibration.cpp).
 *
 * km_calibration_accumulate: takes every raw touch event recorded while the user typed `prompt`
 * (a known target text), finds the touches whose intended key is unambiguous, and adds their
 * normalized offsets from the key centre into the running per-key sums. `keys` must contain the 26
 * letter keys. Words in a multi-word prompt are separated wherever all thumbs were up for longer
 * than `gap_ms`. Returns the number of measurements added (0 if the sample was unusable), or -1 on
 * invalid arguments. The raw events are not retained.
 *
 * km_calibration_solve: turns the sums into per-key offsets for km_engine_set_calibration, shrinking
 * each key toward its hand's mean with prior strength `k0`. Returns 1 on success, 0 on bad input.
 */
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
);

int32_t km_calibration_solve(
    const double* sum_dx_26,
    const double* sum_dy_26,
    const int32_t* n_26,
    float k0,
    float offset_scale,
    float* out_dx_norm_26,
    float* out_dy_norm_26
);

#ifdef __cplusplus
}
#endif

#endif /* KEYMONK_C_H */

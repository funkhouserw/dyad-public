cmake_minimum_required(VERSION 3.22.1)
project(keymonk_jni LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

get_filename_component(
    KEYMONK_CORE_DIR
    "${CMAKE_CURRENT_SOURCE_DIR}/../../../../../../core"
    ABSOLUTE
)
set(KENLM_DIR "${KEYMONK_CORE_DIR}/third_party/kenlm")

set(KENLM_SOURCES
    # lm/ (15 query-only files)
    "${KENLM_DIR}/lm/bhiksha.cc"
    "${KENLM_DIR}/lm/binary_format.cc"
    "${KENLM_DIR}/lm/config.cc"
    "${KENLM_DIR}/lm/lm_exception.cc"
    "${KENLM_DIR}/lm/model.cc"
    "${KENLM_DIR}/lm/quantize.cc"
    "${KENLM_DIR}/lm/read_arpa.cc"
    "${KENLM_DIR}/lm/search_hashed.cc"
    "${KENLM_DIR}/lm/search_trie.cc"
    "${KENLM_DIR}/lm/sizes.cc"
    "${KENLM_DIR}/lm/trie.cc"
    "${KENLM_DIR}/lm/trie_sort.cc"
    "${KENLM_DIR}/lm/value_build.cc"
    "${KENLM_DIR}/lm/virtual_interface.cc"
    "${KENLM_DIR}/lm/vocab.cc"
    # util/ (14 query-only files; excludes parallel_read.cc and usage.cc)
    "${KENLM_DIR}/util/bit_packing.cc"
    "${KENLM_DIR}/util/ersatz_progress.cc"
    "${KENLM_DIR}/util/exception.cc"
    "${KENLM_DIR}/util/file.cc"
    "${KENLM_DIR}/util/file_piece.cc"
    "${KENLM_DIR}/util/float_to_string.cc"
    "${KENLM_DIR}/util/integer_to_string.cc"
    "${KENLM_DIR}/util/mmap.cc"
    "${KENLM_DIR}/util/murmur_hash.cc"
    "${KENLM_DIR}/util/pool.cc"
    "${KENLM_DIR}/util/read_compressed.cc"
    "${KENLM_DIR}/util/scoped.cc"
    "${KENLM_DIR}/util/spaces.cc"
    "${KENLM_DIR}/util/string_piece.cc"
    # util/double-conversion/ (8 files)
    "${KENLM_DIR}/util/double-conversion/bignum-dtoa.cc"
    "${KENLM_DIR}/util/double-conversion/bignum.cc"
    "${KENLM_DIR}/util/double-conversion/cached-powers.cc"
    "${KENLM_DIR}/util/double-conversion/double-to-string.cc"
    "${KENLM_DIR}/util/double-conversion/fast-dtoa.cc"
    "${KENLM_DIR}/util/double-conversion/fixed-dtoa.cc"
    "${KENLM_DIR}/util/double-conversion/string-to-double.cc"
    "${KENLM_DIR}/util/double-conversion/strtod.cc"
)

add_library(kenlm_query STATIC ${KENLM_SOURCES})
target_include_directories(kenlm_query PUBLIC "${KENLM_DIR}")
target_compile_definitions(kenlm_query PUBLIC
    KENLM_MAX_ORDER=3
    _LIBCPP_ENABLE_CXX17_REMOVED_UNARY_BINARY_FUNCTION=1
)
target_compile_options(kenlm_query PRIVATE -O2 -w)

set(CORE_SOURCES
    "${KEYMONK_CORE_DIR}/src/calibration.cpp"
    "${KEYMONK_CORE_DIR}/src/decoder_patent.cpp"
    "${KEYMONK_CORE_DIR}/src/decoder_soft.cpp"
    "${KEYMONK_CORE_DIR}/src/keymonk_c.cpp"
    "${KEYMONK_CORE_DIR}/src/lm_kenlm.cpp"
    "${KEYMONK_CORE_DIR}/src/personal_lm.cpp"
    "${KEYMONK_CORE_DIR}/src/preprocess.cpp"
    "${KEYMONK_CORE_DIR}/src/trie.cpp"
)

add_library(keymonk_jni SHARED
    "${CMAKE_CURRENT_SOURCE_DIR}/keymonk_jni.cpp"
    ${CORE_SOURCES}
)

target_include_directories(keymonk_jni PRIVATE
    "${KEYMONK_CORE_DIR}/include"
    "${KEYMONK_CORE_DIR}/src"
    "${KENLM_DIR}"
)

target_compile_definitions(keymonk_jni PRIVATE
    KENLM_MAX_ORDER=3
    _LIBCPP_ENABLE_CXX17_REMOVED_UNARY_BINARY_FUNCTION=1
)

target_compile_options(keymonk_jni PRIVATE
    -O2
    -Wall
    -Wextra
    -Wno-unused-parameter
)

find_library(LOG_LIB log)
target_link_options(keymonk_jni PRIVATE "-Wl,-z,max-page-size=16384")
target_link_libraries(keymonk_jni PRIVATE kenlm_query ${LOG_LIB})

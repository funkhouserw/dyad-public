#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CORE_DIR="$ROOT_DIR/core"
KENLM_DIR="$CORE_DIR/third_party/kenlm"
BUILD_DIR="$ROOT_DIR/build"
OBJ_DIR="$BUILD_DIR/obj"

mkdir -p "$BUILD_DIR" "$OBJ_DIR/kenlm/util/dc" "$OBJ_DIR/kenlm/util" "$OBJ_DIR/kenlm/lm" "$OBJ_DIR/core"

CXX="/usr/bin/clang++"
ARCH_FLAGS="-arch arm64"
COMMON_FLAGS="-std=c++17 -O2 -Wall -Wextra -Wno-unused-parameter -DKENLM_MAX_ORDER=3 -D_LIBCPP_ENABLE_CXX17_REMOVED_UNARY_BINARY_FUNCTION $ARCH_FLAGS"
KENLM_FLAGS="-std=c++17 -O2 -w -DKENLM_MAX_ORDER=3 -D_LIBCPP_ENABLE_CXX17_REMOVED_UNARY_BINARY_FUNCTION -I$KENLM_DIR $ARCH_FLAGS"

KENLM_OBJS=()

compile_kenlm_dir() {
    local src_dir="$1"
    local out_dir="$2"
    for src in "$src_dir"/*.cc; do
        local base
        base="$(basename "$src")"
        if [[ "$base" == *_test.cc || "$base" == *_main.cc ]]; then
            continue
        fi
        local obj="$out_dir/${base%.cc}.o"
        if [[ ! -f "$obj" || "$src" -nt "$obj" ]]; then
            "$CXX" $KENLM_FLAGS -c "$src" -o "$obj"
        fi
        KENLM_OBJS+=("$obj")
    done
}

echo "[1/5] Compiling KenLM query-only objects (-DKENLM_MAX_ORDER=3, no Boost, no zlib)..."
compile_kenlm_dir "$KENLM_DIR/util/double-conversion" "$OBJ_DIR/kenlm/util/dc"
compile_kenlm_dir "$KENLM_DIR/util" "$OBJ_DIR/kenlm/util"
compile_kenlm_dir "$KENLM_DIR/lm" "$OBJ_DIR/kenlm/lm"

echo "[2/5] Building build/kenlm_build_binary..."
"$CXX" $KENLM_FLAGS "$KENLM_DIR/lm/build_binary_main.cc" "${KENLM_OBJS[@]}" -o "$BUILD_DIR/kenlm_build_binary"

echo "[3/5] Compiling core/src/*.cpp..."
CORE_OBJS=()
for src in "$CORE_DIR/src"/*.cpp; do
    base="$(basename "$src")"
    obj="$OBJ_DIR/core/${base%.cpp}.o"
    "$CXX" $COMMON_FLAGS -fPIC -I"$CORE_DIR/include" -I"$CORE_DIR/src" -I"$KENLM_DIR" -c "$src" -o "$obj"
    CORE_OBJS+=("$obj")
done

echo "[4/5] Linking build/libkeymonk_core.dylib..."
"$CXX" $ARCH_FLAGS -shared -Wl,-install_name,@rpath/libkeymonk_core.dylib \
    "${CORE_OBJS[@]}" "${KENLM_OBJS[@]}" -o "$BUILD_DIR/libkeymonk_core.dylib"

echo "[5/5] Building build/test_core..."
"$CXX" $COMMON_FLAGS -I"$CORE_DIR/include" -I"$CORE_DIR/src" \
    "$CORE_DIR/tests/test_core.cpp" \
    -L"$BUILD_DIR" -lkeymonk_core -Wl,-rpath,"$BUILD_DIR" \
    -o "$BUILD_DIR/test_core"

echo "Build complete:"
ls -lh "$BUILD_DIR/libkeymonk_core.dylib" "$BUILD_DIR/kenlm_build_binary" "$BUILD_DIR/test_core"

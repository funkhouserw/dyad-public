"""Generate realistic synthetic trigram .arpa files and compile KenLM benchmark binaries.

Targets (with `build/kenlm_build_binary -q 8 -b 8 trie`):
  - ios/GeneratedAssets/lm_bench_15mb.binary (~14-16 MB)
  - ios/GeneratedAssets/lm_bench_a.binary    (~9-11 MB)
  - ios/GeneratedAssets/lm_bench_b.binary    (~9-11 MB)
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import math
from pathlib import Path
import random
import subprocess
import sys

from build_trie import EMBEDDED_COMMON_EN, EMBEDDED_CONTRACTIONS_EN, EMBEDDED_SHORTHAND

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_ARPA_DIR = _REPO_ROOT / "build" / "bench_arpa"
_DEFAULT_OUT_DIR = _REPO_ROOT / "ios" / "GeneratedAssets"
_DEFAULT_BUILD_BINARY = _REPO_ROOT / "build" / "kenlm_build_binary"
_SYSTEM_DICT = Path("/usr/share/dict/words")

# Realistic Portuguese and German conversational words for multilingual query mix
_MULTILINGUAL_WORDS: tuple[str, ...] = (
    # Portuguese
    "não", "você", "está", "para", "com", "uma", "por", "mais", "como", "mas",
    "foi", "são", "tem", "muito", "bem", "aqui", "agora", "hoje", "amanhã", "ontem",
    "obrigado", "obrigada", "coração", "país", "café", "casa", "trabalho", "tempo",
    "amigo", "amiga", "gente", "tudo", "nada", "sempre", "nunca", "talvez", "ainda",
    "então", "depois", "antes", "melhor", "bom", "boa", "noite", "dia", "tarde",
    "quero", "posso", "preciso", "vamos", "estou", "estava", "tinha", "fazer", "ver",
    "falar", "comer", "beber", "chegar", "sair", "voltar", "pensar", "saber", "achar",
    # German
    "und", "der", "die", "das", "ich", "nicht", "ist", "ein", "eine", "mit",
    "für", "auf", "war", "sind", "haben", "wird", "auch", "noch", "nur", "schon",
    "kann", "können", "muss", "müssen", "über", "unter", "nach", "mehr", "sehr", "gut",
    "heute", "morgen", "gestern", "zeit", "haus", "straße", "möglichkeit", "arbeit",
    "kaffee", "wasser", "freund", "freunde", "immer", "nie", "vielleicht", "eigentlich",
    "weiß", "geht", "komm", "kommen", "machen", "sehen", "sagen", "denken", "wissen",
    "gerne", "bitte", "danke", "hallo", "abend", "nacht", "woche", "jahr", "leute",
)


@dataclass(frozen=True)
class BenchSpec:
    name: str
    num_context_words: int
    bigrams_per_context: int
    trigrams_per_bigram: int
    vocab_size: int
    seed: int


BENCH_SPECS: tuple[BenchSpec, ...] = (
    BenchSpec(
        name="lm_bench_15mb",
        num_context_words=400,
        bigrams_per_context=200,
        trigrams_per_bigram=34,
        vocab_size=12000,
        seed=101,
    ),
    BenchSpec(
        name="lm_bench_a",
        num_context_words=400,
        bigrams_per_context=150,
        trigrams_per_bigram=29,
        vocab_size=12000,
        seed=202,
    ),
    BenchSpec(
        name="lm_bench_b",
        num_context_words=400,
        bigrams_per_context=150,
        trigrams_per_bigram=29,
        vocab_size=12000,
        seed=303,
    ),
)


def build_realistic_vocab(target_size: int, seed: int = 42) -> list[str]:
    """Assemble a clean list of realistic EN/PT/DE tokens without whitespace or special ARPA tokens."""
    seen: set[str] = {"<s>", "</s>", "<unk>"}
    vocab: list[str] = []

    def add_tok(tok: str) -> None:
        t = tok.strip()
        if not t or any(c.isspace() for c in t) or t in seen:
            return
        seen.add(t)
        vocab.append(t)

    # Seed top conversational English, then contractions/shorthand/PT/DE so even small test vocabs mix all 3 languages
    for w in EMBEDDED_COMMON_EN[:50]:
        add_tok(w.lower() if w != "I" else "I")
    for w, _ in EMBEDDED_CONTRACTIONS_EN[:20]:
        add_tok(w)
    for w in EMBEDDED_SHORTHAND:
        add_tok(w)
    for w in _MULTILINGUAL_WORDS:
        add_tok(w)
    for w in EMBEDDED_COMMON_EN[50:]:
        add_tok(w.lower() if w != "I" else "I")
    for w, _ in EMBEDDED_CONTRACTIONS_EN[20:]:
        add_tok(w)

    if len(vocab) < target_size and _SYSTEM_DICT.exists():
        extra: list[str] = []
        with _SYSTEM_DICT.open("r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                w = line.strip()
                if w and 2 <= len(w) <= 10 and w.isascii() and w.isalpha() and w.islower() and w not in seen:
                    extra.append(w)
        rng = random.Random(seed)
        # Keep deterministic realistic subset across A-Z
        extra.sort(key=lambda w: (len(w), w))
        head = extra[: max(0, target_size - len(vocab) + 2000)]
        rng.shuffle(head)
        for w in head:
            add_tok(w)
            if len(vocab) >= target_size:
                break

    return vocab[:target_size]


def estimate_binary_bytes(spec: BenchSpec) -> int:
    """Estimate KenLM `-q 8 -b 8 trie` binary file size in bytes (calibrated against kenlm_build_binary)."""
    n2 = spec.num_context_words * spec.bigrams_per_context + 2 * spec.num_context_words
    n3 = (
        spec.num_context_words * spec.bigrams_per_context * spec.trigrams_per_bigram
        + spec.num_context_words * 10
    )
    bytes_1 = spec.vocab_size * 56
    bytes_2 = int(n2 * 9.5)
    bytes_3 = int(n3 * 5.25)
    return bytes_1 + bytes_2 + bytes_3 + 16384


def write_synthetic_arpa(
    arpa_path: Path,
    spec: BenchSpec,
    vocab: list[str] | None = None,
) -> tuple[int, int, int]:
    """Stream a valid KenLM-compatible trigram ARPA file to `arpa_path`."""
    if vocab is None:
        vocab = build_realistic_vocab(spec.vocab_size, seed=spec.seed)

    v = len(vocab)
    c = min(spec.num_context_words, v)
    b = min(spec.bigrams_per_context, v)
    t = min(spec.trigrams_per_bigram, v)
    bos_t = min(10, v)

    n1 = v + 3  # vocab + <s>, </s>, <unk>
    n2 = c * b + 2 * c
    n3 = c * b * t + c * bos_t

    rng = random.Random(spec.seed)
    arpa_path.parent.mkdir(parents=True, exist_ok=True)

    # Precompute Zipf-like 1-gram probs so quantizer gets rich spread
    unigram_probs = [
        round(-1.2 - 1.15 * math.log10(i + 2.5) - rng.uniform(0.0, 0.15), 6)
        for i in range(v)
    ]
    unigram_bos = [round(-0.15 - rng.uniform(0.05, 1.35), 6) for _ in range(v)]

    with arpa_path.open("w", encoding="utf-8", buffering=1024 * 1024) as f:
        f.write("\n\\data\\\n")
        f.write(f"ngram 1={n1}\n")
        f.write(f"ngram 2={n2}\n")
        f.write(f"ngram 3={n3}\n")

        # 1-grams
        f.write("\n\\1-grams:\n")
        f.write("-99\t<s>\t-0.414973\n")
        f.write("-1.029493\t</s>\n")
        f.write("-5.500000\t<unk>\t-1.500000\n")
        for idx, word in enumerate(vocab):
            f.write(f"{unigram_probs[idx]:.6f}\t{word}\t{unigram_bos[idx]:.6f}\n")

        # 2-grams
        f.write("\n\\2-grams:\n")
        for i in range(c):
            w1 = vocab[i]
            p_bos = -0.5 - 0.8 * (i / max(1, c)) - rng.uniform(0.0, 0.4)
            bo_bos = -0.2 - rng.uniform(0.05, 0.9)
            f.write(f"{p_bos:.6f}\t<s> {w1}\t{bo_bos:.6f}\n")
            p_eos = -0.4 - rng.uniform(0.05, 1.2)
            f.write(f"{p_eos:.6f}\t{w1} </s>\n")

        stride_j = 7 if v % 7 != 0 else 11
        for i in range(c):
            w1 = vocab[i]
            for j_off in range(b):
                j = (i * stride_j + j_off) % v
                w2 = vocab[j]
                p2 = -0.35 - 2.4 * ((j_off + 1) / (b + 1)) - rng.uniform(0.0, 0.35)
                bo2 = -0.1 - 0.9 * rng.random()
                f.write(f"{p2:.6f}\t{w1} {w2}\t{bo2:.6f}\n")

        # 3-grams
        f.write("\n\\3-grams:\n")
        for i in range(c):
            w1 = vocab[i]
            for t_off in range(bos_t):
                k = (i * 13 + t_off) % v
                p3 = -0.25 - 1.8 * ((t_off + 1) / (bos_t + 1)) - rng.uniform(0.0, 0.3)
                f.write(f"{p3:.6f}\t<s> {w1} {vocab[k]}\n")

        for i in range(c):
            w1 = vocab[i]
            for j_off in range(b):
                j = (i * stride_j + j_off) % v
                w2 = vocab[j]
                base = i * 13 + j * 17
                for t_off in range(t):
                    k = (base + t_off) % v
                    p3 = -0.15 - 2.8 * ((t_off + 1) / (t + 1)) - rng.uniform(0.0, 0.4)
                    f.write(f"{p3:.6f}\t{w1} {w2} {vocab[k]}\n")

        f.write("\n\\end\\\n")

    return n1, n2, n3


def validate_arpa_file(arpa_path: Path) -> tuple[int, int, int]:
    """Validate ARPA syntax and context-closure invariants (suitable for small/medium test ARPAs)."""
    counts_declared: dict[int, int] = {}
    counts_seen: dict[int, int] = {1: 0, 2: 0, 3: 0}
    unigrams: set[str] = set()
    bigrams: set[tuple[str, str]] = set()
    section = 0
    saw_end = False

    with arpa_path.open("r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.rstrip("\r\n")
            if not line:
                continue
            if line == "\\data\\":
                section = 0
                continue
            if line == "\\1-grams:":
                section = 1
                continue
            if line == "\\2-grams:":
                section = 2
                continue
            if line == "\\3-grams:":
                section = 3
                continue
            if line == "\\end\\":
                saw_end = True
                break
            if section == 0:
                if line.startswith("ngram "):
                    order_str, cnt_str = line[6:].split("=", 1)
                    counts_declared[int(order_str)] = int(cnt_str)
                continue

            parts = line.split("\t")
            if len(parts) not in (2, 3):
                raise ValueError(f"Invalid ARPA line in {section}-grams: {line!r}")
            prob = float(parts[0])
            if prob > 0.0:
                raise ValueError(f"Positive log10 prob in ARPA: {prob}")
            if len(parts) == 3:
                _ = float(parts[2])
            toks = parts[1].split(" ")
            if len(toks) != section:
                raise ValueError(f"Token count {len(toks)} != order {section}: {line!r}")
            counts_seen[section] += 1

            if section == 1:
                unigrams.add(toks[0])
            elif section == 2:
                for tok in toks:
                    if tok not in unigrams:
                        raise ValueError(f"2-gram token {tok!r} missing from 1-grams")
                bigrams.add((toks[0], toks[1]))
            elif section == 3:
                for tok in toks:
                    if tok not in unigrams:
                        raise ValueError(f"3-gram token {tok!r} missing from 1-grams")
                if (toks[0], toks[1]) not in bigrams:
                    raise ValueError(f"3-gram context {(toks[0], toks[1])} missing from 2-grams")

    if not saw_end:
        raise ValueError("Missing \\end\\ marker in ARPA file")
    for req in ("<s>", "</s>", "<unk>"):
        if req not in unigrams:
            raise ValueError(f"Missing required token {req!r} in 1-grams")
    for order in (1, 2, 3):
        if counts_declared.get(order) != counts_seen[order]:
            raise ValueError(
                f"Order {order} count mismatch: declared {counts_declared.get(order)}, seen {counts_seen[order]}"
            )
    return counts_seen[1], counts_seen[2], counts_seen[3]


def compile_kenlm_binary(
    build_binary: Path,
    arpa_path: Path,
    out_binary: Path,
) -> int:
    """Compile an ARPA file via `kenlm_build_binary -q 8 -b 8 trie` and return output size."""
    out_binary.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(build_binary), "-q", "8", "-b", "8", "trie", str(arpa_path), str(out_binary)]
    subprocess.run(cmd, check=True)
    return out_binary.stat().st_size


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate synthetic KenLM benchmark ARPAs and binaries")
    parser.add_argument("--arpa-dir", type=Path, default=_DEFAULT_ARPA_DIR)
    parser.add_argument("--out-dir", type=Path, default=_DEFAULT_OUT_DIR)
    parser.add_argument("--build-binary", type=Path, default=_DEFAULT_BUILD_BINARY)
    parser.add_argument("--dry-run", action="store_true", help="Verify tiny ARPA syntax and print target sizes")
    parser.add_argument("--compile", action="store_true", help="Compile ARPAs via kenlm_build_binary")
    args = parser.parse_args(argv)

    if args.dry_run:
        tiny_spec = BenchSpec(
            name="bench_tiny_test",
            num_context_words=40,
            bigrams_per_context=25,
            trigrams_per_bigram=15,
            vocab_size=300,
            seed=99,
        )
        tiny_arpa = args.arpa_dir / "bench_tiny_test.arpa"
        n1, n2, n3 = write_synthetic_arpa(tiny_arpa, tiny_spec)
        v1, v2, v3 = validate_arpa_file(tiny_arpa)
        print(
            f"[dry-run] Validated {tiny_arpa} ({tiny_arpa.stat().st_size:,} bytes): "
            f"1g={v1}, 2g={v2}, 3g={v3}"
        )
        for spec in BENCH_SPECS:
            est_mb = estimate_binary_bytes(spec) / (1024 * 1024)
            print(
                f"  Target {spec.name}: vocab={spec.vocab_size}, ctx={spec.num_context_words}, "
                f"2g={spec.num_context_words * spec.bigrams_per_context + 2 * spec.num_context_words:,}, "
                f"3g={spec.num_context_words * spec.bigrams_per_context * spec.trigrams_per_bigram + spec.num_context_words * 10:,}, "
                f"est_bin={est_mb:.2f} MiB"
            )
        if args.build_binary.exists():
            tiny_bin = args.arpa_dir / "bench_tiny_test.binary"
            sz = compile_kenlm_binary(args.build_binary, tiny_arpa, tiny_bin)
            print(f"[dry-run] Compiled test binary {tiny_bin} ({sz:,} bytes)")
        else:
            print(f"[dry-run] {args.build_binary} not present yet; skipping binary compile check")
        return 0

    if args.compile and not args.build_binary.exists():
        print(
            f"ERROR: --compile requested but {args.build_binary} does not exist.",
            file=sys.stderr,
        )
        return 1

    for spec in BENCH_SPECS:
        arpa_path = args.arpa_dir / f"{spec.name}.arpa"
        n1, n2, n3 = write_synthetic_arpa(arpa_path, spec)
        print(
            f"Generated {arpa_path} ({arpa_path.stat().st_size / (1024*1024):.1f} MiB): "
            f"1g={n1:,}, 2g={n2:,}, 3g={n3:,}"
        )
        if args.compile:
            bin_path = args.out_dir / f"{spec.name}.binary"
            sz = compile_kenlm_binary(args.build_binary, arpa_path, bin_path)
            print(f"  Compiled {bin_path} ({sz:,} bytes / {sz / (1024*1024):.2f} MiB)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

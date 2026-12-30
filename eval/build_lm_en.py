"""Build a real quantized English 3-gram KenLM binary (`lm_en.binary`) for DyadKeyboard.

Sources (cached under gitignored data/corpora/). All permit redistributing the derived model with
attribution; see THIRD_PARTY_NOTICES.md:
  - Tatoeba English sentences (CC BY 2.0 FR): short everyday human-written sentences
  - SODA dialogues, sampled (CC BY 4.0, Allen Institute for AI): machine-generated conversation
  - NLTK gutenberg selection (public domain): literary prose for vocabulary coverage

Writes ARPA with Interpolated Absolute Discounting (Kneser-Ney-style unigram continuation
for lower orders) and compiles quantized trie binary via ./build/kenlm_build_binary.
"""

from __future__ import annotations

import argparse
import bz2
from collections import Counter, defaultdict
import math
from pathlib import Path
import re
import subprocess
import sys
import urllib.request
import zipfile

from word_filter import is_blocked_word, is_clean_en_word

_REPO_ROOT = Path(__file__).resolve().parent.parent
_CORPORA_DIR = _REPO_ROOT / "data" / "corpora"
_DEFAULT_ARPA = _CORPORA_DIR / "lm_en.arpa"
_DEFAULT_BIN = _REPO_ROOT / "ios" / "GeneratedAssets" / "lm_en.binary"
_KENLM_BUILDER = _REPO_ROOT / "build" / "kenlm_build_binary"

_NLTK = "https://raw.githubusercontent.com/nltk/nltk_data/gh-pages/packages/corpora"
CLEAN_SOURCES = {
    "clean/eng_sentences.tsv.bz2": "https://downloads.tatoeba.org/exports/per_language/eng/eng_sentences.tsv.bz2",
    "clean/soda_train.parquet": "https://huggingface.co/datasets/allenai/soda/resolve/main/train.parquet",
    "gutenberg.zip": f"{_NLTK}/gutenberg.zip",
}
_CANONICAL_CASE = {
    "i": "I",
    "i'm": "I'm",
    "i'll": "I'll",
    "i've": "I've",
    "i'd": "I'd",
}

_TOK_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
_SENT_SPLIT_RE = re.compile(r"[.!?;\n]+")

# Short everyday conversational booster lines (public common phrasing) so key
# contractions and two-thumb idioms have clean coverage even if absent in formal text.
_CONVERSATIONAL_PRIOR: tuple[str, ...] = (
    "I think it's going to be great",
    "I don't think it's ready yet",
    "it's not what you think",
    "the dog wagged its tail",
    "it lost its way",
    "turn it off please",
    "turn off the light",
    "go to bed now",
    "want to go out for coffee",
    "out for coffee later",
    "grab some coffee",
    "cup of coffee",
    "a cup of coffee please",
    "morning coffee before work",
    "write the code cleanly",
    "clean code for the app",
    "me too",
    "that's too bad",
    "it's too late",
    "it was too much",
    "as well as",
    "doing well today",
    "pretty well done",
    "I think we'll go tomorrow",
    "maybe we'll see them later",
    "they were here yesterday",
    "we were there too",
    "you were right about that",
    "I think we're ready to go",
    "make sure we're on time",
    "now we're back home",
    "she said she's coming over",
    "I think she's right",
    "I'm sure he's here",
    "if he's late let me know",
    "okay let's go",
    "hey let's meet up later",
    "please don't leave yet",
    "I don't know what to say",
    "you can't be serious",
    "I can't wait for tomorrow",
    "I hope that's fine with you",
    "if that's true we're good",
    "do you know what's going on",
    "it didn't work for me",
    "she doesn't like coffee",
    "see you later tonight",
    "you know you're right",
    "if you're free tomorrow let's grab coffee",
    "kind of weird",
    "out of here",
    "one of the best",
    "part of it",
    "in her hand",
    "in the house",
)


def download_corpora(sources: dict[str, str]) -> dict[str, Path]:
    _CORPORA_DIR.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for name, url in sources.items():
        dst = _CORPORA_DIR / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists() or dst.stat().st_size == 0:
            print(f"Downloading {name}...")
            urllib.request.urlretrieve(url, dst)
        paths[name] = dst
    return paths


def tokenize_sentence(text: str) -> list[str]:
    tokens: list[str] = []
    for raw in _TOK_RE.findall(text):
        low = raw.lower()
        # Normalize common spaced/broken contractions
        tok = _CANONICAL_CASE.get(low, low)
        if len(tok) == 1 and tok not in ("a", "I"):
            continue
        if len(tok) > 20:
            continue
        tokens.append(tok)
    return tokens


def iter_sentences_from_text(text: str):
    for chunk in _SENT_SPLIT_RE.split(text):
        toks = tokenize_sentence(chunk)
        if len(toks) >= 2:
            yield toks


def iter_tatoeba(path: Path):
    """Tatoeba per-language export: `id<TAB>lang<TAB>text`, bz2-compressed."""
    with bz2.open(path, "rt", encoding="utf-8", errors="ignore") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 3:
                yield from iter_sentences_from_text(parts[2])


def iter_soda(path: Path, every_nth: int = 8):
    """SODA dialogues (one row per dialogue). Takes every Nth dialogue so the machine-generated
    text stays a minority of the mix and the build fits in memory."""
    import pyarrow.parquet as pq  # type: ignore

    pf = pq.ParquetFile(path)
    row = 0
    for batch in pf.iter_batches(batch_size=4096, columns=["dialogue"]):
        for turns in batch.column(0).to_pylist():
            row += 1
            if row % every_nth or not turns:
                continue
            for turn in turns:
                if turn:
                    yield from iter_sentences_from_text(turn)


def load_gutenberg(zip_path: Path) -> list[list[str]]:
    sents: list[list[str]] = []
    with zipfile.ZipFile(zip_path) as zf:
        for name in zf.namelist():
            if not name.endswith(".txt"):
                continue
            txt = zf.read(name).decode("utf-8", errors="ignore")
            # Collapse single line breaks inside paragraphs
            txt = re.sub(r"\r?\n(?!\r?\n)", " ", txt)
            sents.extend(iter_sentences_from_text(txt))
    return sents


def load_allowed_vocab(max_vocab: int = 35000) -> set[str]:
    try:
        import wordfreq  # type: ignore
        vocab: set[str] = set()
        for w in wordfreq.top_n_list("en", max_vocab):
            if not is_clean_en_word(w):
                continue
            vocab.add(_CANONICAL_CASE.get(w, w))
        # Ensure high-frequency contractions always included
        for extra in ("I", "I'm", "I'll", "I've", "I'd", "she's", "he's", "let's", "it's", "its", "we'll", "we're", "don't", "can't", "won't", "didn't", "doesn't", "that's", "what's", "you're", "they're"):
            vocab.add(extra)
        return vocab
    except ImportError:
        return set()


def _log10(p: float) -> float:
    return math.log10(max(p, 1e-12))


def write_arpa_interpolated(
    arpa_path: Path,
    c1: Counter[str],
    c2: Counter[tuple[str, str]],
    c3: Counter[tuple[str, str, str]],
    min_bigram: int = 2,
    min_trigram: int = 2,
) -> tuple[int, int, int]:
    """Write a valid ARPA 3-gram with interpolated absolute discounting."""
    d2 = 0.75
    d3 = 0.75

    # Prune rare higher-order n-grams for compact quantized mobile trie
    kept2 = {bg: cnt for bg, cnt in c2.items() if cnt >= min_bigram}
    kept3 = {tg: cnt for tg, cnt in c3.items() if cnt >= min_trigram and (tg[0], tg[1]) in kept2}

    # Unigram probabilities (include <s>, </s>, <unk>)
    vocab = sorted(w for w in c1.keys() if w not in ("<s>", "</s>", "<unk>"))
    total_tokens = sum(c1.get(w, 0) for w in vocab) + c1.get("</s>", 0)
    unk_mass = 0.002
    denom1 = max(1.0, float(total_tokens))

    p1: dict[str, float] = {"<unk>": unk_mass, "<s>": 1e-12}
    for w in vocab:
        p1[w] = (1.0 - unk_mass) * (c1.get(w, 0) / denom1)
    p1["</s>"] = (1.0 - unk_mass) * (c1.get("</s>", 0) / denom1)

    # Precompute context totals & unique continuations from kept n-grams
    tot2: dict[str, float] = defaultdict(float)
    uniq2: dict[str, int] = defaultdict(int)
    for (w1, w2), cnt in kept2.items():
        tot2[w1] += cnt
        uniq2[w1] += 1

    tot3: dict[tuple[str, str], float] = defaultdict(float)
    uniq3: dict[tuple[str, str], int] = defaultdict(int)
    for (w1, w2, w3), cnt in kept3.items():
        tot3[(w1, w2)] += cnt
        uniq3[(w1, w2)] += 1

    def p2_val(w1: str, w2: str) -> float:
        t = tot2.get(w1, 0.0)
        base = p1.get(w2, unk_mass)
        if t <= 0.0:
            return base
        bow = (d2 * uniq2[w1]) / t
        cnt = kept2.get((w1, w2), 0)
        if cnt > 0:
            return max(1e-12, (cnt - d2) / t + bow * base)
        return max(1e-12, bow * base)

    def bow2_val(w1: str) -> float:
        t = tot2.get(w1, 0.0)
        if t <= 0.0:
            return 1.0
        return max(1e-9, (d2 * uniq2[w1]) / t)

    def p3_val(w1: str, w2: str, w3: str) -> float:
        t = tot3.get((w1, w2), 0.0)
        base = p2_val(w2, w3)
        if t <= 0.0:
            return base
        bow = (d3 * uniq3[(w1, w2)]) / t
        cnt = kept3.get((w1, w2, w3), 0)
        if cnt > 0:
            return max(1e-12, (cnt - d3) / t + bow * base)
        return max(1e-12, bow * base)

    def bow3_val(w1: str, w2: str) -> float:
        t = tot3.get((w1, w2), 0.0)
        if t <= 0.0:
            return 1.0
        return max(1e-9, (d3 * uniq3[(w1, w2)]) / t)

    n1 = 3 + len(vocab)
    n2 = len(kept2)
    n3 = len(kept3)

    # KenLM requires unigrams referenced in bigrams/trigrams to exist in \1-grams:,
    # and bow weight on <s> and any w1 appearing as prefix of 2-grams, and on (w1, w2) prefix of 3-grams.
    has_bg_prefix = set(tot2.keys())
    has_tg_prefix = set(tot3.keys())

    arpa_path.parent.mkdir(parents=True, exist_ok=True)
    with arpa_path.open("w", encoding="utf-8") as f:
        f.write("\\data\\\n")
        f.write(f"ngram 1={n1}\n")
        f.write(f"ngram 2={n2}\n")
        f.write(f"ngram 3={n3}\n\n")

        f.write("\\1-grams:\n")
        f.write(f"{_log10(p1['<unk>']):.6f}\t<unk>\t0.000000\n")
        f.write(f"-99.000000\t<s>\t{_log10(bow2_val('<s>')):.6f}\n")
        f.write(f"{_log10(p1['</s>']):.6f}\t</s>\t0.000000\n")
        for w in vocab:
            if w in has_bg_prefix:
                f.write(f"{_log10(p1[w]):.6f}\t{w}\t{_log10(bow2_val(w)):.6f}\n")
            else:
                f.write(f"{_log10(p1[w]):.6f}\t{w}\n")

        f.write("\n\\2-grams:\n")
        for (w1, w2) in sorted(kept2.keys()):
            lp = _log10(p2_val(w1, w2))
            if (w1, w2) in has_tg_prefix:
                f.write(f"{lp:.6f}\t{w1} {w2}\t{_log10(bow3_val(w1, w2)):.6f}\n")
            else:
                f.write(f"{lp:.6f}\t{w1} {w2}\n")

        f.write("\n\\3-grams:\n")
        for (w1, w2, w3) in sorted(kept3.keys()):
            lp = _log10(p3_val(w1, w2, w3))
            f.write(f"{lp:.6f}\t{w1} {w2} {w3}\n")

        f.write("\n\\end\\\n")

    return n1, n2, n3


def build_lm(
    arpa_path: Path,
    bin_path: Path,
    min_bigram: int = 2,
    min_trigram: int = 3,
    max_vocab: int = 32000,
    soda_every_nth: int = 8,
) -> None:
    allowed = load_allowed_vocab(max_vocab=max_vocab)
    print(f"Loaded allowed English vocab: {len(allowed):,} tokens")

    prior = [tokenize_sentence(s) for s in _CONVERSATIONAL_PRIOR]
    wanted = {k: v for k, v in CLEAN_SOURCES.items() if soda_every_nth > 0 or "soda" not in k}
    paths = download_corpora(wanted)
    weighted_sources = [
        ("tatoeba", iter_tatoeba(paths["clean/eng_sentences.tsv.bz2"]), 1),
        ("soda", iter_soda(paths["clean/soda_train.parquet"], every_nth=soda_every_nth) if soda_every_nth > 0 else [], 1),
        ("gutenberg", load_gutenberg(paths["gutenberg.zip"]), 1),
        ("prior", prior, 16),
    ]

    c1: Counter[str] = Counter()
    c2: Counter[tuple[str, str]] = Counter()
    c3: Counter[tuple[str, str, str]] = Counter()

    for label, sents, weight in weighted_sources:
        tok_total = 0
        sent_total = 0
        for s in sents:
            if not s:
                continue
            sent_total += 1
            mapped = [
                "<unk>" if (is_blocked_word(w) or (allowed and w not in allowed)) else w
                for w in s
            ]
            # Only add if at least 2 real words
            if sum(1 for w in mapped if w != "<unk>") < 2:
                continue
            seq = ["<s>"] + mapped + ["</s>"]
            tok_total += len(mapped)
            for i in range(1, len(seq)):
                w = seq[i]
                if w != "<unk>":
                    c1[w] += weight
                prev = seq[i - 1]
                if prev != "<unk>" and w != "<unk>":
                    c2[(prev, w)] += weight
                if i >= 2:
                    p2 = seq[i - 2]
                    if p2 != "<unk>" and prev != "<unk>" and w != "<unk>":
                        c3[(p2, prev, w)] += weight
        print(f"  {label:12s}: {sent_total:9,d} sents, {tok_total:11,d} tokens (weight={weight})", flush=True)

    print(f"Raw counts: 1-grams={len(c1):,}, 2-grams={len(c2):,}, 3-grams={len(c3):,}")
    n1, n2, n3 = write_arpa_interpolated(
        arpa_path, c1, c2, c3, min_bigram=min_bigram, min_trigram=min_trigram
    )
    print(f"Wrote ARPA {arpa_path} ({arpa_path.stat().st_size / (1024*1024):.2f} MiB): 1={n1:,}, 2={n2:,}, 3={n3:,}")

    if not _KENLM_BUILDER.exists():
        raise FileNotFoundError(f"Missing KenLM builder: {_KENLM_BUILDER} (run ./core/build_macos.sh)")

    bin_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [str(_KENLM_BUILDER), "-s", "-q", "8", "-b", "8", "trie", str(arpa_path), str(bin_path)]
    subprocess.run(cmd, check=True)
    print(f"Compiled quantized KenLM binary: {bin_path} ({bin_path.stat().st_size / (1024*1024):.2f} MiB)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build real English quantized KenLM binary")
    parser.add_argument("--arpa", type=Path, default=_DEFAULT_ARPA)
    parser.add_argument("--output", type=Path, default=_DEFAULT_BIN)
    # Pruning thresholds give a model of about 6 MiB.
    parser.add_argument("--min-bigram", type=int, default=3)
    parser.add_argument("--min-trigram", type=int, default=5)
    parser.add_argument("--max-vocab", type=int, default=32000)
    parser.add_argument("--soda-every-nth", type=int, default=8, help="Use every Nth SODA dialogue; 0 leaves SODA out")
    args = parser.parse_args(argv)

    build_lm(
        arpa_path=args.arpa,
        bin_path=args.output,
        min_bigram=args.min_bigram,
        min_trigram=args.min_trigram,
        max_vocab=args.max_vocab,
        soda_every_nth=args.soda_every_nth,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

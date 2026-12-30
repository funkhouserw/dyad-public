# Third-party notices

DyadKeyboard's own code is licensed under the GNU Affero General Public
License v3.0 (see [LICENSE](LICENSE)). It also includes or is built from the
following third-party work, each under its own licence.

## Code

### KenLM

- Used for: reading the n-gram language model on the device.
- Location: `core/third_party/kenlm/`
- Licence: GNU Lesser General Public License, version 2.1 or later. A few
  utility files carry BSD-style licences; see
  `core/third_party/kenlm/LICENSE`.
- Source: https://github.com/kpu/kenlm

### Expo and React Native

- Used for: the Android host and settings app in `mobile/`.
- Licence: MIT. See `mobile/LICENSE` and the licences of the packages listed
  in `mobile/package.json`.

## Data

Model and lexicon files are not stored in this repository. They are built by
the scripts in `eval/` and shipped inside the apps and the browser demo.

### wordfreq

- Used for: the word lists and frequencies in `lexicon_en.trie`,
  `lexicon_pt.trie` and `lexicon_de.trie`, built by `eval/build_trie.py`.
- Author: Robyn Speer and contributors.
- Licence: the wordfreq data is Creative Commons Attribution-ShareAlike 4.0.
  The compiled `.trie` files are derived from it and are distributed under the
  same licence. wordfreq draws on several upstream sources, credited at the
  link below.
- Source: https://github.com/rspeer/wordfreq (see its `NOTICE.md`)

### Language-model text

`lm_en.binary` is a table of word-sequence statistics built by
`eval/build_lm_en.py` from the sources below. It contains no passages of the
source text.

- **Tatoeba English sentences.** Sentences written by Tatoeba contributors,
  https://tatoeba.org. Licence: Creative Commons Attribution 2.0 France
  (CC BY 2.0 FR). Export used:
  https://downloads.tatoeba.org/exports/per_language/eng/eng_sentences.tsv.bz2
- **SODA** (Kim et al., Allen Institute for AI): machine-generated social
  dialogues, https://huggingface.co/datasets/allenai/soda. Licence: Creative
  Commons Attribution 4.0 (CC BY 4.0). One dialogue in eight is used.
- **Project Gutenberg selection** (the `gutenberg` corpus distributed with
  NLTK): public-domain books, https://www.gutenberg.org.
- A short list of everyday phrases written for this project, in
  `eval/build_lm_en.py`.

# DyadKeyboard

A free, open-source phone keyboard for typing with two thumbs at once, for Android and iPhone. Each thumb swipes or taps its own half of a QWERTY layout at the same time, and the decoder works out the word from the two paths together.

Everything runs on the phone. The Android build has no internet permission and the iPhone keyboard does not ask for Full Access, so nothing you type can leave the device. See [PRIVACY.md](PRIVACY.md).

The companion app has three tabs: Practice (swipe a few sentences so the keyboard learns where your thumbs land), Insights, and Settings. Version 1.0 ships English.

## Repository layout

- `core/` — the decoder, in C++17, behind a small C API (`core/include/keymonk_c.h`). Includes a vendored copy of KenLM for the language model.
- `mobile/` — the companion app (React Native / Expo, shared by both platforms) and, under `mobile/android/`, the Android keyboard (Kotlin).
- `ios/` — the iPhone keyboard extension and its tests (Swift, generated with XcodeGen).
- `mobile/ios/` — the iPhone build of the companion app, which embeds the keyboard extension.
- `eval/` — Python scripts that build the lexicon, language model and practice sentences, plus the simulator and accuracy evaluation.
- `scripts/` — build helpers.

Model, lexicon and practice-sentence files are not stored here. The scripts in `eval/` build them into `ios/GeneratedAssets/`, and both platform builds pick them up from there.

## Building

```bash
# Core library, unit tests and the KenLM model compiler
./core/build_macos.sh && ./build/test_core

# Lexicon, language model and practice sentences
# (needs Python with the wordfreq and pyarrow packages; downloads the corpora on first run)
python3 eval/build_trie.py --seed-en
python3 eval/build_lm_en.py
python3 eval/prompt_generator.py

# Evaluation harness tests
python3 -m unittest discover -s eval/tests -v

# Android (needs JDK 17 and the Android SDK)
cd mobile && npm install && cd android && ./gradlew assembleRelease

# iPhone (needs Xcode, XcodeGen and CocoaPods)
cd ios && xcodegen generate && cd ..
bash scripts/ios_integrate_keyboard.sh
cd mobile/ios && pod install && open DyadKeyboard.xcworkspace
```

Without a release keystore the Android build signs with the debug key. For iPhone, set your own development team in Xcode; `YOUR_TEAM_ID` in `scripts/ios_integrate_keyboard.rb` is a placeholder. Never run `expo prebuild --clean` in `mobile/`: the native projects are maintained by hand.

## Prior art

The interaction model, with an independent trace per thumb and taps and swipes mixed freely, follows Keymonk (2012) and its patent specification US8713464B2 (Dov Nir Aides and Alik Mokeichev). DyadKeyboard is an independent implementation and is not affiliated with Keymonk.

## Contributing

Bug reports and focused fixes are welcome. Pull requests need a signed contributor agreement; see [CONTRIBUTING.md](CONTRIBUTING.md) and [CLA.md](CLA.md).

## Brand

The DyadKeyboard name and app icon are reserved and are not granted under the code licence.

## License

Copyright (c) 2026 Corporate Shill LLC. Licensed under the GNU Affero General Public License v3.0 (`AGPL-3.0-only`). See [LICENSE](LICENSE) for full terms and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for bundled third-party code and data.

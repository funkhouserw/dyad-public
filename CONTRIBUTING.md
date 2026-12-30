# Contributing to DyadKeyboard

Bug reports and focused fixes are welcome. The project is small on purpose, so
please open an issue before starting on a new feature; unsolicited feature
pull requests may be declined.

## Contributor agreement

Every pull request needs a signed [Contributor License Agreement](CLA.md).
You keep your copyright. The agreement gives the maintainer permission to ship
your code through the Apple App Store and Google Play, whose terms conflict
with the AGPL, and commits the maintainer to keeping the project open source.

Signing takes one comment. When you open your first pull request, a bot asks
you to post:

> I have read the CLA Document and I hereby sign the CLA

That covers all your later pull requests.

## Ground rules

- Do not paste in code from other GPL or AGPL projects. The maintainer cannot
  get an app-store permission for code you did not write.
- Do not add typing traces, personal text or other user data to the repo.
- Do not add text corpora or word lists unless their licence allows
  redistribution in a commercial product. Name the licence in the pull request
  and add the source to [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- The keyboard has no network permission. Changes that add one will be
  declined.

## Running checks

```bash
./core/build_macos.sh && ./build/test_core    # build the core, run its unit tests
python3 -m unittest discover -s eval/tests -v  # evaluation harness tests
```

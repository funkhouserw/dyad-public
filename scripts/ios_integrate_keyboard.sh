#!/usr/bin/env bash
# Runs ios_integrate_keyboard.rb with the xcodeproj gem that ships inside CocoaPods.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
gem_home="$(sed -n 's/^GEM_HOME="\([^"]*\)".*/\1/p' "$(command -v pod)" | head -1)"
if [ -n "$gem_home" ]; then
  # Homebrew's CocoaPods: a wrapper script that points at its own gem directory.
  ruby_bin="$(sed -n '1s/^#!//p' "$gem_home/bin/pod")"
  GEM_HOME="$gem_home" exec "${ruby_bin:-ruby}" "$here/ios_integrate_keyboard.rb"
fi
exec ruby "$here/ios_integrate_keyboard.rb"

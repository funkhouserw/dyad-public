#!/usr/bin/env bash
# Runs the iOS keyboard tests on a simulator.
#   canvas  two-thumb touch handling, driven directly (fast, no app needed)
#   smoke   types on the real keyboard extension inside the installed app; needs a
#           simulator build of mobile/ios installed first. Screenshots go to /tmp/dyad_smoke.
set -euo pipefail
cd "$(dirname "$0")/../ios"
DEST="${DEST:-platform=iOS Simulator,name=iPhone 17}"
case "${1:-canvas}" in
  canvas) xcodebuild test -project DyadNative.xcodeproj -scheme CanvasTests -destination "$DEST" -derivedDataPath build/uitest ;;
  # Its own build folder: the runner puts its products ahead of the app's frameworks, so a
          # KeymonkUI.framework left there by the canvas tests would replace the installed one.
  smoke)  xcodebuild test -project DyadNative.xcodeproj -scheme KeyboardSmoke -destination "$DEST" -derivedDataPath build/uismoke ;;
  *) echo "usage: $0 [canvas|smoke]" >&2; exit 2 ;;
esac

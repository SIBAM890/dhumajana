#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SDK="${ANDROID_HOME:-$HOME/Android/Sdk}"
PLATFORM="$SDK/platforms/android-35/android.jar"
TOOLS="$SDK/build-tools/35.0.0"

if [[ ! -f "$PLATFORM" ]]; then
  echo "Missing $PLATFORM" >&2
  exit 1
fi

BUILD="$ROOT_DIR/build"
CLASSES="$BUILD/classes"
TESTS="$BUILD/tests"
rm -rf "$BUILD"
mkdir -p "$CLASSES" "$TESTS" "$BUILD/apk"

javac -encoding UTF-8 -source 11 -target 11 -cp "$PLATFORM" -d "$CLASSES" \
  "$ROOT_DIR/src/org/dhumajana/beaconfinder/"*.java

javac -encoding UTF-8 -source 11 -target 11 -cp "$CLASSES" -d "$TESTS" \
  "$ROOT_DIR/tests/"*.java
java -cp "$TESTS:$CLASSES" org.dhumajana.beaconfinder.BeaconPacketTest

"$TOOLS/d8" --min-api 31 --lib "$PLATFORM" --output "$BUILD/apk" "$CLASSES"/org/dhumajana/beaconfinder/*.class
"$TOOLS/aapt2" link -I "$PLATFORM" --manifest "$ROOT_DIR/AndroidManifest.xml" \
  --min-sdk-version 31 --target-sdk-version 35 -o "$BUILD/base.apk"

python3 -c "
import zipfile, pathlib
with zipfile.ZipFile('$BUILD/base.apk', 'a') as zf:
    zf.write('$BUILD/apk/classes.dex', 'classes.dex')
"

"$TOOLS/zipalign" -f 4 "$BUILD/base.apk" "$BUILD/aligned.apk"

KEYSTORE="$BUILD/debug.keystore"
keytool -genkeypair -v -keystore "$KEYSTORE" -storepass android -keypass android \
  -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 10000 \
  -dname "CN=Android Debug,O=Android,C=US" >/dev/null 2>&1

"$TOOLS/apksigner" sign --ks "$KEYSTORE" --ks-pass pass:android --key-pass pass:android \
  --out "$BUILD/DhumajanaFinder.apk" "$BUILD/aligned.apk"

echo "Built APK: $BUILD/DhumajanaFinder.apk"

{
  runCommand,
  androidenv,
  python3,
  unzip,
  uiautomator,
}:
let
  buildTools = "34.0.0";
  sdk =
    (androidenv.composeAndroidPackages {
      platformVersions = [ "34" ];
      buildToolsVersions = [ buildTools ];
      includeEmulator = false;
    }).androidsdk;
in
runCommand "puppetroid-uiautomator-contract"
  {
    nativeBuildInputs = [
      python3
      unzip
    ];
  }
  ''
    unzip -q ${uiautomator} 'classes*.dex'
    for dex in classes*.dex; do
      ${sdk}/libexec/android-sdk/build-tools/${buildTools}/dexdump -d "$dex"
    done > dump.txt
    python3 ${../../android/uiautomator/check_contract.py} ${../../contract/internal/uiautomator.json} dump.txt
    touch $out
  ''

{
  lib,
  stdenvNoCC,
  androidenv,
  jdk17_headless,
  zip,
  pname ? "puppetroid-companion",
  app ? ../../android/companion,
  testKeystore ? null,
}:
let
  buildTools = "34.0.0";
  sdk =
    (androidenv.composeAndroidPackages {
      platformVersions = [ "34" ];
      buildToolsVersions = [ buildTools ];
      includeEmulator = false;
    }).androidsdk;
  resources = builtins.pathExists (app + "/res");
in
stdenvNoCC.mkDerivation {
  name = "${pname}.apk";

  src = lib.fileset.toSource {
    root = app;
    fileset = lib.fileset.unions [
      (app + "/AndroidManifest.xml")
      (app + "/src")
      (lib.fileset.maybeMissing (app + "/res"))
      (lib.fileset.maybeMissing (app + "/test"))
    ];
  };

  nativeBuildInputs = [
    jdk17_headless
    zip
  ];

  buildPhase = ''
    runHook preBuild
    platform=${sdk}/libexec/android-sdk/platforms/android-34/android.jar
    tools=${sdk}/libexec/android-sdk/build-tools/${buildTools}
  ''
  + lib.optionalString resources ''
    $tools/aapt2 compile --dir res -o res.zip
  ''
  + ''
    $tools/aapt2 link --manifest AndroidManifest.xml -I $platform -o unsigned.apk \
      ${lib.optionalString resources "res.zip"}
    mkdir classes
    javac -source 8 -target 8 -bootclasspath $platform:$tools/core-lambda-stubs.jar -Xlint:-options -encoding UTF-8 \
      -d classes $(find src -name '*.java')
    $tools/d8 --release --min-api 30 --lib $platform --output . $(find classes -name '*.class')
    zip -j unsigned.apk classes.dex
    $tools/zipalign -p 4 unsigned.apk aligned.apk
  ''
  + lib.optionalString (testKeystore != null) ''
    $tools/apksigner sign --ks ${testKeystore} --ks-pass pass:android aligned.apk
  ''
  + ''
    runHook postBuild
  '';

  checkPhase = ''
    runHook preCheck
    mkdir test-classes
    javac -encoding UTF-8 -d test-classes $(find test -name '*.java') src/puppetroid/companion/{Calls,Fetched,LineReader}.java
    java -cp test-classes puppetroid.companion.Tests
    runHook postCheck
  '';

  installPhase = ''
    runHook preInstall
    cp aligned.apk $out
    runHook postInstall
  '';

  meta.license = lib.licenses.agpl3Plus;
}

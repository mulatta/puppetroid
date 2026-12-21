{
  lib,
  stdenv,
  fetchFromGitHub,
  androidenv,
  gradle_8,
  jdk17_headless,
}:
let
  buildTools = "34.0.0";
  sdk =
    (androidenv.composeAndroidPackages {
      platformVersions = [
        "34"
        "35"
      ];
      buildToolsVersions = [ buildTools ];
      includeEmulator = false;
    }).androidsdk;
  sdkRoot = "${sdk}/libexec/android-sdk";
in
stdenv.mkDerivation (finalAttrs: {
  pname = "puppetroid-uiautomator";
  version = "0.5.5";

  src = fetchFromGitHub {
    owner = "openatx";
    repo = "uiautomator2";
    tag = "u2-${finalAttrs.version}";
    hash = "sha256-QCbImarEOuLZ2qc99FYY/shJVJYoKZYLQ70tWmD5PKs=";
  };
  sourceRoot = "${finalAttrs.src.name}/server";
  # The unpack phase makes only sourceRoot writable, and the update script then cannot delete the rest.
  postUnpack = ''
    chmod -R u+w ${finalAttrs.src.name}
  '';

  postPatch = ''
    cp -r --no-preserve=mode ${../../../android/uiautomator/src}/. app/src/main/java/
    substituteInPlace app/src/main/java/com/github/uiautomator2/stub/AutomatorServiceImpl.java \
      --replace-fail "return scrollable.scrollIntoView(" "return scrollable.setMaxSearchSwipes(15).scrollIntoView("
  '';

  nativeBuildInputs = [
    gradle_8
    jdk17_headless
  ];

  mitmCache = gradle_8.fetchDeps {
    pkg = finalAttrs.finalPackage;
    data = ./deps.json;
  };
  __darwinAllowLocalNetworking = true;

  env = {
    ANDROID_HOME = sdkRoot;
    JAVA_HOME = jdk17_headless.home;
  };
  preConfigure = ''
    export ANDROID_USER_HOME=$TMPDIR/android
  '';

  gradleFlags = [
    "-Dorg.gradle.java.home=${jdk17_headless.home}"
    "-Dorg.gradle.project.android.aapt2FromMavenOverride=${sdkRoot}/build-tools/${buildTools}/aapt2"
  ];
  gradleBuildTask = ":app:assembleDebug";
  gradleCheckTask = ":app:testDebugUnitTest";
  gradleUpdateTask = "${finalAttrs.gradleBuildTask} ${finalAttrs.gradleCheckTask}";

  installPhase = ''
    runHook preInstall
    cp app/build/outputs/apk/debug/app-debug.apk $out
    runHook postInstall
  '';

  meta = {
    description = "uiautomator2's server on a socket that only adb can reach";
    homepage = "https://github.com/openatx/uiautomator2";
    changelog = "https://github.com/openatx/uiautomator2/blob/u2-${finalAttrs.version}/server/CHANGELOG.md";
    license = with lib.licenses; [
      asl20
      mit
    ];
  };
})

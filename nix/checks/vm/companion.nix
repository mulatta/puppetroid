{
  lib,
  testers,
  runCommand,
  android-tools,
  androidenv,
  python3,
  apksigner,
  module,
  companion-test,
  callApiLevel ? null,
}:
let
  apiLevel = if callApiLevel == null then "34" else toString callApiLevel;
  sdk =
    (androidenv.composeAndroidPackages {
      platformVersions = [ apiLevel ];
      includeEmulator = true;
      includeSystemImages = true;
      systemImageTypes = [ "default" ];
      abiVersions = [ "x86_64" ];
    }).androidsdk;

  adbkey = runCommand "test-adbkey" { nativeBuildInputs = [ android-tools ]; } ''
    mkdir $out
    HOME=$TMPDIR adb keygen $out/adbkey
  '';
in
testers.runNixOSTest {
  name = "puppetroid-companion";

  nodes.machine = {
    imports = [ module ];

    puppetroid = {
      enable = true;
      companion = {
        keystoreFile = "/run/companion.keystore";
        keystorePasswordFile = "/run/companion.password";
      };
    };
    systemd.services.puppetroid.wantedBy = lib.mkForce [ ];

    virtualisation = {
      memorySize = 6144;
      cores = 4;
      diskSize = 8192;
    };
    boot.kernelModules = [
      "kvm-amd"
      "kvm-intel"
    ];

    environment.systemPackages = [
      android-tools
      apksigner
      python3
    ];

    environment.variables = {
      ADB_VENDOR_KEYS = "${adbkey}/adbkey";
      ANDROID_SERIAL = "emulator-5554";
    };

    systemd.services.emulator = {
      environment = {
        ANDROID_SDK_ROOT = "${sdk}/libexec/android-sdk";
        ANDROID_USER_HOME = "/var/lib/emulator";
        ANDROID_AVD_HOME = "/var/lib/emulator/avd";
        HOME = "/var/lib/emulator";
      };
      serviceConfig.StateDirectory = "emulator";
      script = ''
        # An empty token lets adb emu use the console without authentication.
        : > $HOME/.emulator_console_auth_token
        mkdir -p $ANDROID_AVD_HOME/phone.avd
        cp ${adbkey}/adbkey.pub $ANDROID_USER_HOME/adbkey.pub
        cat > $ANDROID_AVD_HOME/phone.ini <<EOF
        avd.ini.encoding=UTF-8
        path=$ANDROID_AVD_HOME/phone.avd
        target=android-${apiLevel}
        EOF
        cat > $ANDROID_AVD_HOME/phone.avd/config.ini <<EOF
        abi.type=x86_64
        hw.cpu.arch=x86_64
        hw.ramSize=2048
        disk.dataPartition.size=2G
        image.sysdir.1=system-images/android-${apiLevel}/default/x86_64/
        target=android-${apiLevel}
        EOF
        exec $ANDROID_SDK_ROOT/emulator/emulator -avd phone -no-window -no-audio \
          -no-snapshot -no-boot-anim -gpu swiftshader_indirect
      '';
    };
  };

  testScript = { nodes, ... }: ''
    signed = "/var/lib/puppetroid/companion.apk"

    machine.wait_for_unit("multi-user.target")

    with subtest("the owner signs the companion with the keystore that only root reads"):
        machine.succeed("install -m 0400 ${../../../android/companion/test.keystore} /run/companion.keystore")
        machine.succeed("printf android | install -m 0400 /dev/stdin /run/companion.password")
        machine.succeed("systemctl start puppetroid.service")
        machine.succeed("systemctl stop puppetroid.service")
        machine.succeed(f"apksigner verify --print-certs {signed} | grep -q 'SHA-256 digest: 72f03d6cabd8394d3a77727c9df6e00297eed631763cdcfbf42f58ed7dd803ee'")

    machine.succeed("systemctl start emulator.service")
    machine.wait_for_console_text("Boot completed", timeout=900)
    machine.wait_until_succeeds("adb shell getprop sys.boot_completed | grep -x 1", timeout=300)
    machine.succeed(f"adb install {signed}")
    machine.succeed("adb install ${companion-test}")
    ${lib.optionalString (lib.toInt apiLevel >= 33) ''
      machine.succeed("adb shell pm grant puppetroid.testapp android.permission.POST_NOTIFICATIONS")
    ''}
    machine.succeed("adb shell cmd notification allow_listener puppetroid.companion/puppetroid.companion.Listener")
    machine.wait_until_succeeds("adb logcat -d -s puppetroid:I | grep -q 'listener connected'", timeout=60)
    print(machine.succeed("PYTHONPATH=${nodes.machine.puppetroid.package}/${python3.sitePackages} python3 ${../../../android/companion/host_check.py} ${../../../contract/internal/companion.json} ${toString callApiLevel} 2>&1"))
  '';
}

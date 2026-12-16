{
  testers,
  runCommand,
  android-tools,
  androidenv,
  python3,
  companion,
  companion-test,
}:
let
  sdk =
    (androidenv.composeAndroidPackages {
      platformVersions = [ "34" ];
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
      };
      serviceConfig.StateDirectory = "emulator";
      script = ''
        mkdir -p $ANDROID_AVD_HOME/phone.avd
        cp ${adbkey}/adbkey.pub $ANDROID_USER_HOME/adbkey.pub
        cat > $ANDROID_AVD_HOME/phone.ini <<EOF
        avd.ini.encoding=UTF-8
        path=$ANDROID_AVD_HOME/phone.avd
        target=android-34
        EOF
        cat > $ANDROID_AVD_HOME/phone.avd/config.ini <<EOF
        abi.type=x86_64
        hw.cpu.arch=x86_64
        hw.ramSize=2048
        disk.dataPartition.size=2G
        image.sysdir.1=system-images/android-34/default/x86_64/
        target=android-34
        EOF
        exec $ANDROID_SDK_ROOT/emulator/emulator -avd phone -no-window -no-audio \
          -no-snapshot -no-boot-anim -gpu swiftshader_indirect
      '';
    };
  };

  testScript = ''
    machine.wait_for_unit("multi-user.target")
    machine.succeed("systemctl start emulator.service")
    machine.wait_for_console_text("Boot completed", timeout=900)
    machine.wait_until_succeeds("adb shell getprop sys.boot_completed | grep -x 1", timeout=300)
    machine.succeed("adb install ${companion}")
    machine.succeed("adb install ${companion-test}")
    machine.succeed("adb shell pm grant puppetroid.testapp android.permission.POST_NOTIFICATIONS")
    machine.succeed("adb shell cmd notification allow_listener puppetroid.companion/puppetroid.companion.Listener")
    machine.wait_until_succeeds("adb logcat -d -s puppetroid:I | grep -q 'listener connected'", timeout=60)
    print(machine.succeed("python3 ${../companion/host_check.py} localabstract:puppetroid 2>&1"))
  '';
}

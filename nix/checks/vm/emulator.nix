{
  lib,
  runCommand,
  android-tools,
  androidenv,
  apiLevel ? "34",
}:
let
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
{
  inherit adbkey;

  phone = {
    virtualisation = {
      memorySize = 6144;
      cores = 4;
      diskSize = 8192;
    };
    boot.kernelModules = [
      "kvm-amd"
      "kvm-intel"
    ];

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

  owner = {
    puppetroid = {
      enable = true;
      adbKeyFile = "/etc/puppetroid-test/adbkey";
    };

    # adb scans emulator ports only when its server starts.
    systemd.services.puppetroid.wantedBy = lib.mkForce [ ];

    environment.etc = {
      "puppetroid-test/adbkey".source = "${adbkey}/adbkey";
      "puppetroid-test/serial-phone".text = "emulator-5554";
    };
  };

  boot = ''
    machine.succeed("systemctl start emulator.service")
    machine.wait_for_console_text("Boot completed", timeout=900)'';

  signing = {
    node.puppetroid.companion = {
      keystoreFile = "/run/companion.keystore";
      keystorePasswordFile = "/run/companion.password";
    };
    script = ''
      machine.succeed("install -m 0400 ${../../../android/companion/test.keystore} /run/companion.keystore")
      machine.succeed("printf android | install -m 0400 /dev/stdin /run/companion.password")'';
  };
}

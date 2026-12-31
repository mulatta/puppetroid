{
  lib,
  runCommand,
  writeText,
  android-tools,
  iproute2,
  util-linux,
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

  flags = "-avd phone -no-window -no-audio -no-boot-anim -no-snapshot-save -gpu swiftshader_indirect";

  boot = writeText "boot-android" ''
    ip link set lo up
    ip address add fd00::1/128 dev lo
    adb start-server
    $ANDROID_SDK_ROOT/emulator/emulator ${flags} -no-snapshot-load &
    timeout 300 adb wait-for-device
    timeout 300 sh -c 'until adb shell getprop sys.boot_completed | grep -x 1; do sleep 1; done'
    ${lib.optionalString (apiLevel == "34") ''
      timeout 60 sh -c "until adb shell dumpsys telecom | grep 'PhoneAccount: ComponentInfo{com.android.phone/[^ ]*}, [0-9]'; do sleep 1; done"
    ''}
    # A restored phone meets a bluetooth controller that forgot its state, so the radio starts anew after the restore.
    adb shell svc bluetooth disable
    timeout 60 sh -c "until adb shell dumpsys bluetooth_manager | grep 'state: OFF'; do sleep 1; done"
    adb emu avd snapshot save booted
    adb emu kill
    wait $! || true
  '';

  booted =
    runCommand "booted-android-${apiLevel}"
      {
        nativeBuildInputs = [
          android-tools
          iproute2
          util-linux
        ];
        requiredSystemFeatures = [ "kvm" ];
        env = {
          ANDROID_SDK_ROOT = "${sdk}/libexec/android-sdk";
          ANDROID_SERIAL = "emulator-5554";
          ANDROID_SNAPSHOT_COMPRESS = "1";
        };
      }
      ''
        mkdir $out
        adb keygen $out/adbkey
        export HOME=$TMPDIR ANDROID_USER_HOME=$TMPDIR ANDROID_AVD_HOME=$TMPDIR/avd ADB_VENDOR_KEYS=$out/adbkey
        cp $out/adbkey.pub .
        : > .emulator_console_auth_token

        mkdir -p $ANDROID_AVD_HOME/phone.avd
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

        # The emulator reaches its modem over ::1, which resolves only where another IPv6 address exists.
        unshare --map-root-user --net sh -e ${boot}
        sed -i s,$TMPDIR,/var/lib/emulator, avd/phone.ini
        mv avd/phone.avd/snapshots/booted/ram.bin $out
        cp -r avd $out
      '';
in
{
  adbkey = booted;

  phone = {
    virtualisation = {
      memorySize = 6144;
      cores = 4;
      diskSize = 8192;
    };
    networking = {
      useDHCP = false;
      interfaces.lo.ipv6.addresses = [
        {
          address = "fd00::1";
          prefixLength = 128;
        }
      ];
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
      path = [ android-tools ];
      serviceConfig = {
        StateDirectory = "emulator";
        TimeoutStartSec = 300;
      };
      script = ''
        cd $ANDROID_USER_HOME
        rm -rf avd
        cp ${booted}/adbkey.pub .
        cp -r --no-preserve=mode ${booted}/avd .
        ln -s ${booted}/ram.bin avd/phone.avd/snapshots/booted/
        exec $ANDROID_SDK_ROOT/emulator/emulator ${flags} -snapshot booted
      '';
      postStart = ''
        export HOME=$ANDROID_USER_HOME ADB_VENDOR_KEYS=${booted}/adbkey ADB_SERVER_SOCKET=localfilesystem:$ANDROID_USER_HOME/adb.sock
        export ANDROID_SERIAL=emulator-5554
        until adb shell true; do
          adb kill-server
          sleep 0.5
          adb start-server
        done
        adb shell svc bluetooth enable
        until adb shell dumpsys bluetooth_manager | grep 'state: ON'; do sleep 0.2; done
        adb kill-server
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
      "puppetroid-test/adbkey".source = "${booted}/adbkey";
      "puppetroid-test/serial-phone".text = "emulator-5554";
    };
  };

  boot = ''machine.succeed("systemctl start emulator.service")'';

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

{
  testers,
  callPackage,
  companion-test,
  uiautomator,
}:
let
  testPackage = "puppetroid.testapp";
  apk = "/data/local/tmp/uiautomator.apk";
  main = "puppetroid.uiautomator.Main";
  name = "puppetroid-test-5f1c";
  adbServer = "localfilesystem:/run/adb.sock";

  emulator = callPackage ./emulator.nix { };
in
testers.runNixOSTest {
  name = "puppetroid-uiautomator";

  nodes.machine =
    { pkgs, ... }:
    {
      imports = [ emulator.phone ];

      environment.systemPackages = [
        pkgs.android-tools
        pkgs.curl
        pkgs.netcat
      ];
      environment.variables = {
        ADB_VENDOR_KEYS = "${emulator.adbkey}/adbkey";
        ANDROID_SERIAL = "emulator-5554";
        ADB_SERVER_SOCKET = adbServer;
      };

      systemd.services.server = {
        path = [ pkgs.android-tools ];
        environment = {
          ADB_VENDOR_KEYS = "${emulator.adbkey}/adbkey";
          ANDROID_SERIAL = "emulator-5554";
          ADB_SERVER_SOCKET = adbServer;
          HOME = "/root";
        };
        script = ''
          exec adb shell CLASSPATH=${apk} exec app_process / ${main} ${name}
        '';
      };

      systemd.services.emulator.environment.ADB_SERVER_SOCKET = adbServer;
    };

  testScript = ''
    import json
    import shlex

    main = "${main}"
    name = "${name}"
    socket = "/run/uiautomator.sock"

    def shell(command):
        return f"adb shell {shlex.quote(command)} 2>&1"

    def serve(arguments):
        return shell(f"CLASSPATH=${apk} exec app_process / {main} {arguments}")

    def ports():
        table = machine.succeed(shell("cat /proc/net/tcp /proc/net/tcp6"))
        assert "local_address" in table, table
        return {row[1] for row in map(str.split, table.splitlines()) if row[3] == "0A"}

    def cpu_ticks():
        stat = machine.succeed(shell(f"cat /proc/{pid}/stat")).rsplit(")", 1)[1].split()
        return int(stat[11]) + int(stat[12])

    def ping():
        answer = machine.succeed(f"curl -sS --unix-socket {socket} -m 10 http://phone/ping")
        assert answer == "pong", answer

    def call(method, *params):
        request = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        return json.loads(machine.succeed(f"curl -sS --unix-socket {socket} -m 60 --data-binary {shlex.quote(request)} http://phone/jsonrpc/0"))

    def selector(mask, **fields):
        return {"mask": mask, "childOrSibling": [], "childOrSiblingSelector": [], **fields}

    machine.wait_for_unit("multi-user.target")
    ${emulator.boot}
    machine.wait_until_succeeds(shell("getprop sys.boot_completed | grep -x 1"), timeout=300)
    machine.succeed("adb install ${companion-test}")
    machine.succeed("adb push ${uiautomator} ${apk}")

    with subtest("without a name it prints its usage and fails"):
        status, output = machine.execute(serve(""))
        assert status == 2 and "usage" in output, (status, output)

    with subtest("it answers on the named socket and opens no port"):
        before = ports()
        machine.succeed(shell("am broadcast --include-stopped-packages -n ${testPackage}/.Announce --ei seconds 20 >/dev/null 2>&1 &"))
        machine.wait_until_succeeds(f"{shell('logcat -d -s PuppetroidTestApp')} | grep -q announcing", timeout=30)
        machine.succeed("systemctl start server.service")
        machine.wait_until_succeeds("journalctl -u server.service | grep -q listening", timeout=120)
        machine.succeed(f"adb forward localfilesystem:{socket} localabstract:{name}")
        ping()
        assert call("deviceInfo")["result"]["sdkInt"] == 34
        assert ports() <= before, ports() - before
        pid = machine.succeed(shell(f"pgrep -o -f {main}")).strip()

    with subtest("events without a class name, sent since before the start, do not end it"):
        machine.wait_until_succeeds(f"{shell('logcat -d -s PuppetroidTestApp')} | grep -q 'announced [1-9]'", timeout=60)
        machine.succeed(f"{shell('logcat -d -s puppetroid')} | grep -q 'dropped an event: java.lang.NullPointerException'")
        ping()
        assert machine.succeed(shell(f"pgrep -o -f {main}")).strip() == pid

    with subtest("an app cannot connect, take the name, or find it"):
        machine.succeed(shell(f"am broadcast --include-stopped-packages -n ${testPackage}/.Reach --es name {name} --es pid {pid}"))
        machine.wait_until_succeeds(shell("logcat -d -s PuppetroidTestApp | grep 'reach done'"), timeout=30)
        attempts = machine.succeed(shell("logcat -d -s PuppetroidTestApp"))
        for attempt in ("connect", "bind", "list sockets", "read arguments"):
            assert f"reach {attempt}: denied" in attempts, attempts
        ping()

    with subtest("the server itself refuses a uid that is neither shell nor root"):
        classpath = machine.succeed(shell("pm path ${testPackage}")).strip().removeprefix("package:")
        reach = f"CLASSPATH={classpath} app_process / ${testPackage}.Reach {name}"
        for prefix, uid in (("", 2000), ("su 0 ", 0)):
            output = machine.succeed(shell(f"{prefix}sh -c '{reach}'"))
            assert f"uid {uid} connect: allowed HTTP/1.1 200" in output and "pong" in output, output
        output = machine.succeed(shell(f"su 10123 sh -c '{reach}'"))
        assert "uid 10123 connect: allowed but refused" in output, output
        machine.succeed(shell("logcat -d -s puppetroid | grep 'refused uid 10123'"))
        ping()

    with subtest("a request with bad or endless headers is answered once"):
        endless = r"head -c 8169 /dev/zero | tr '\0' a"
        for request, answer in (
            (r"printf 'garbage\r\n\r\n'", "400 Bad Request"),
            (rf"printf 'garbage %015d' 0; {endless}", "400 Bad Request"),
            (rf"printf 'GET /ping HTTP/1.1\r\nX: '; {endless}", "pong"),
        ):
            output = machine.succeed(f"({request}) | nc -w 3 -U {socket} | head -c 100000")
            assert output.count(answer) == 1, output[:2000]
            ping()
        start = cpu_ticks()
        machine.succeed("sleep 3")
        used = cpu_ticks() - start
        assert used < 100, f"{used} ticks in 3 seconds"

    with subtest("an idle connection is closed, a reader that pauses is not"):
        machine.succeed(f"timeout 15 nc -d -U {socket}")
        request = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "executeShellCommand", "params": ["seq 1 700000", 30000]})
        output = machine.succeed(f"curl -sS --unix-socket {socket} --data-binary {shlex.quote(request)} http://phone/jsonrpc/0 | (sleep 10; tail -c 200)")
        assert "700000" in output, output
        ping()

    with subtest("a missing element is an error that names its cause"):
        error = call("click", selector(0x01, text="no such element"))["error"]
        assert "UiObjectNotFoundException" in json.dumps(error), error

    with subtest("setText types Korean"):
        machine.succeed(shell("input keyevent KEYCODE_WAKEUP; wm dismiss-keyguard"))
        machine.succeed(shell("am start -W -n ${testPackage}/.Type"))
        field = selector(0x10, className="android.widget.EditText")
        assert call("waitForExists", field, 20000)["result"] is True
        assert call("setText", field, "안녕하세요, 값 입력")["result"] is True
        assert call("getText", field)["result"] == "안녕하세요, 값 입력"
        machine.wait_until_succeeds(f"{shell('logcat -d -s PuppetroidTestApp')} | grep -q 'typed: 안녕하세요, 값 입력$'", timeout=10)

    with subtest("a second server with the same name fails and the first keeps running"):
        status, output = machine.execute(serve(name))
        assert status == 1 and "Address already in use" in output, (status, output)
        ping()

    with subtest("/stop ends the process"):
        machine.execute(f"curl -sS --unix-socket {socket} -m 10 http://phone/stop")
        machine.wait_until_fails(shell(f"pgrep -f {main}"), timeout=20)
        machine.wait_until_succeeds("systemctl show -P ActiveState server.service | grep -x inactive", timeout=20)
  '';
}

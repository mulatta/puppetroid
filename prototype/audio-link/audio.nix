{ sshKeys }:
''
  import json, re, shlex, time


  def ask(sock, *op):
      r = json.loads(host.succeed(f"{ASK} {sock} {shlex.quote(json.dumps(op))}", timeout=60))
      if "error" in r:
          raise Exception(f"{op}: {r}")
      return r["ok"]


  phone = lambda *op: ask("/run/phone/phone.sock", *op)
  owner = lambda *op: ask("/run/owner/ask.sock", *op)
  now = lambda: float(host.succeed("cut -d' ' -f1 /proc/uptime"))


  def until(what, f, timeout=40):
      end = time.monotonic() + timeout
      while not (v := f()):
          if time.monotonic() > end:
              raise Exception(f"never: {what}")
          time.sleep(0.2)
      return v


  def say(*a):
      print("##", *a)
      print(*a, file=RESULTS)


  def part(name, f):
      say("=====", name)
      try:
          f()
      except Exception as e:
          say("FAILED", name, repr(e))
      for l in log_since():
          say("   ", l)


  mark = [0.0]


  def log_since():
      out = host.succeed(
          "journalctl -b --no-pager -o short-monotonic -u helper -u owner -u phone -u stranger -u bluealsa -u bluetooth | grep -vE 'poll timeout|AT message|state transition|Exclud|FutureWarning|return function|coro: Any'"
      )
      keep = []
      for l in out.splitlines():
          m = re.match(r"\[ *([\d.]+)\]", l)
          if m and float(m[1]) > mark[0]:
              keep.append(l[:230])
      mark[0] = now()
      return keep[-60:]


  def last(what, src=owner):
      e = [e for e in src("events") if e["what"] == what]
      return e[-1]["t"] if e else 0


  def passkeys(after=0):
      return [e["passkey"] for e in owner("events") if "passkey" in e][after:]


  def bonds():
      return host.succeed("bluetoothctl devices Bonded").strip()


  def pair(yes=True, tap=True):
      until("acl down", lambda: not phone("state")["acl"], 30)
      time.sleep(1)
      p = len(passkeys())
      n = len([e for e in phone("events") if e["what"] in ("paired", "pairing failed")])
      owner("tell", {"window": True})
      time.sleep(0.5)
      phone("pair", addr)
      shown = until("dialog", lambda: phone("screen"))
      told = until("passkey", lambda: passkeys(p))[-1]
      say("phone shows", shown, "host shows", told)
      owner("tell", {"confirm" if shown == told and yes else "refuse": told})
      phone("tap", "yes" if tap else "no")
      r = until(
          "result",
          lambda: [e for e in phone("events") if e["what"] in ("paired", "pairing failed")][n:],
      )
      say("phone:", r)
      time.sleep(0.5)
      owner("tell", {"window": False})
      time.sleep(1)
      say("bonds host", bonds(), "| phone", phone("keys"))


  def is_ready(since):
      said = [e for e in owner("events") if e["t"] > since and "state" in e]
      return said and said[-1]["state"] == "idle"


  def up():
      t = now()
      owner("tell", {"link": "up"})
      until("ready", lambda: is_ready(t), 60)
      return t


  def down():
      owner("tell", {"link": "down"})
      until("down", lambda: not phone("state")["acl"])
      time.sleep(0.5)


  def rec(what, t, src=None):
      e = [x["t"] - t for x in (src or phone)("events") if x["what"] == what and x["t"] > t]
      return round(e[0], 2) if e else None


  def readied(t):
      e = [x["t"] - t for x in owner("events") if x.get("state") == "idle" and x["t"] > t]
      return round(e[0], 2) if e else None


  def powered():
      return "yes" in host.succeed("bluetoothctl show | grep Powered:")


  CALL = lambda *how: f"{ASK} /run/phone/phone.sock {shlex.quote(json.dumps(['call', *how]))}"
  RAW = "import socket; s=socket.socket(31,socket.{},{}); s.settimeout(8); s.connect((\"00:AA:01:01:00:42\",{})); {}"
  DIAL = RAW.format("SOCK_STREAM", 3, 1, 's.send(b"ATD5550100;\\r"); print(s.recv(99))')


  def other(code):
      return host.execute(
          f"setpriv --reuid other --clear-groups {PY} -c '{code}' 2>&1 | tail -1"
      )[1].strip()


  host.wait_for_unit("multi-user.target")
  host.wait_for_unit("helper.service")
  time.sleep(3)
  addr = host.succeed("bluetoothctl show | awk '/^Controller/{print $2}'").strip()


  def a():
      host.succeed("touch /run/btvirt/man-in-the-middle")
      pair()
      host.succeed("rm /run/btvirt/man-in-the-middle")


  part("A a man in the middle, so the passkeys differ", a)
  part("B the phone says no", lambda: pair(tap=False))


  def ask_stranger(*op):
      return ask("/run/stranger/phone.sock", *op)


  def stranger_pairs():
      try:
          ask_stranger("pair", addr)
      except Exception as x:
          say("the stranger's connection:", x)
      time.sleep(3)


  def late(again):
      n = len(passkeys())
      owner("tell", {"window": True})
      time.sleep(0.5)
      phone("pair", addr)
      shown = until("dialog", lambda: phone("screen"))
      first = until("passkey", lambda: passkeys(n))[0]
      say("phone shows", shown, "the owner was told", first, "so it decides yes")
      phone("drop")
      time.sleep(1)
      say("after the phone's drop, pairable:", state("Pairable"))
      if again:
          owner("tell", {"window": True})
          time.sleep(0.5)
      stranger_pairs()
      say("the stranger shows", ask_stranger("screen"), "the owner was told", passkeys(n))
      owner("tell", {"confirm": first})
      if ask_stranger("screen"):
          ask_stranger("tap", "yes")
      time.sleep(3)
      say("bonds of the host:", bonds(), "| the stranger's keys", ask_stranger("keys"))
      owner("tell", {"window": False})
      time.sleep(1)


  def state(name):
      return host.succeed(f"bluetoothctl show | grep '{name}:'").split()[-1]


  def s1():
      host.succeed("systemctl start stranger")
      time.sleep(3)
      late(False)


  part("S1 the phone gives up, a stranger asks, and the owner's yes for the phone comes late", s1)
  part("S2 the same, and the owner has opened a new window for the stranger", lambda: late(True))


  def sneaks(first=lambda: None):
      ask_stranger("io", 3)
      n = len(passkeys())
      owner("tell", {"window": True})
      time.sleep(0.5)
      first()
      t = now()
      try:
          ask_stranger("sneak", addr)
      except Exception as x:
          say("the stranger's channel:", str(x)[:200])
      time.sleep(4)
      say(
          "the stranger's keys",
          ask_stranger("keys"),
          "| the owner was told",
          passkeys(n),
          [e for e in owner("events") if e["t"] > t and e["what"] == "told"],
          "| bonds of the host",
          repr(bonds()),
      )


  def s4():
      sneaks()
      owner("tell", {"link": "up"})
      time.sleep(5)
      say("the owner wants the link:", [e for e in owner("events") if "state" in e][-1:], "phone of the link", ask_stranger("state"))
      owner("tell", {"link": "down"})
      owner("tell", {"window": False})
      ask_stranger("io", 1)
      time.sleep(1)


  part("S4 a stranger hides simple pairing, bonds unasked and opens the channel", s4)


  def s5():
      sneaks(lambda: host.succeed("systemctl kill -s STOP helper"))
      time.sleep(12)
      say("the helper hung meanwhile, and the next one has", repr(bonds()), "of", addr, "radio", powered())
      owner("tell", {"forget": True})
      ask_stranger("io", 1)
      time.sleep(3)
      say("after the cleaning", repr(bonds()))


  part("S5 the same while the helper hangs", s5)


  def s3():
      n = len(passkeys())
      owner("tell", {"window": True})
      time.sleep(0.5)
      phone("pair", addr)
      shown = until("dialog", lambda: phone("screen"))
      told = until("passkey", lambda: passkeys(n))[0]
      stranger_pairs()
      say("the stranger shows", ask_stranger("screen"), "the owner was told", passkeys(n))
      owner("tell", {"confirm": "000000"})
      time.sleep(1)
      say("after a yes for a passkey that nobody asked about:", bonds(), "keys", phone("keys"))
      owner("tell", {"confirm" if shown == told else "refuse": told})
      phone("tap", "yes")
      time.sleep(2)
      say("bonds of the host:", bonds(), "| keys phone", phone("keys"), "stranger", ask_stranger("keys"))
      owner("tell", {"window": False})
      time.sleep(2)


  part("S3 a stranger asks beside the phone in one window", s3)
  if not bonds():
      part("the pairing again", pair)


  def o():
      for want in ("down", "up"):
          up() if want == "up" else down()
          n = len(passkeys())
          say("link", want, "radio", powered(), "pairable", state("Pairable"), "connectable", host.execute("btmgmt info | grep -o 'current settings.*'")[1].strip())
          stranger_pairs()
          say("passkeys told", len(passkeys(n)), "bonds", bonds(), "stranger", ask_stranger("events")[-2:])


  part("O a stranger asks with no window", o)


  def c():
      say("AT", phone("said"))
      say("sdp of the host", host.execute("bluetoothctl show | grep UUID")[1])
      host.succeed("systemctl stop stranger")


  part("C what the phone heard", c)


  def p():
      for how in (["MSBC"], ["MSBC"], ["MSBC"], ["CVSD"], ["CVSD"], ["CVSD"], ["CVSD", "at once"]):
          down()
          time.sleep(1)
          say(how, "seconds from wanting the link", owner("take", CALL(*how)))
          time.sleep(2)
          say("after 2 s: bytes at the owner", owner("got"), "seconds of audio at the phone", round(phone("seconds"), 2))
          phone("hangup")
          time.sleep(1)


  part("P from wanting the link to a call with audio", p)


  def u():
      down()
      time.sleep(1)
      say("radio", powered(), "phone", phone("state"))
      for op in (["connect", addr], ["call", "MSBC"]):
          try:
              say(op[0], phone(*op))
          except Exception as x:
              say("the phone's", op[0], "with the link down:", str(x)[:300])
      say("events of audio", [e for e in owner("events")][-3:], "phone", phone("state"))


  part("U the phone tries to reach the host while the link is down", u)


  def v():
      t = now()
      for i in range(15):
          owner("tell", {"link": "up"})
          time.sleep(0.05 * (i % 6))
          owner("tell", {"link": "down"})
      took = round(now() - t, 1)
      time.sleep(1)
      say("30 changes in", took, "s, radio", powered(), phone("state")["acl"])
      t = up()
      say("ready after", readied(t))


  part("V the wish changes again and again", v)


  def x():
      down()
      phone("mute", True)
      owner("tell", {"link": "up"})
      time.sleep(20)
      say("a phone that does not answer, 20 s:", phone("state"), [e for e in owner("events") if "state" in e][-1:])
      down()
      phone("mute", False)
      say("ready after", readied(up()))


  part("X the phone stops answering in the handshake", x)


  def w():
      down()
      st = lambda: host.succeed("bluetoothctl show | grep -E 'Powered:|Discoverable:|Pairable:'").split()
      owner("tell", {"window": True})
      time.sleep(1)
      say("open", st())
      host.succeed("systemctl kill -s STOP helper")
      time.sleep(10)
      say("the helper hung, 11 s", st())
      time.sleep(5)
      owner("tell", {"window": True})
      time.sleep(1)
      say("open", st())
      host.succeed("systemctl stop helper")
      time.sleep(10)
      say("no helper, 11 s", st())
      time.sleep(12)
      say("no helper, 23 s", st())
      host.succeed("systemctl start helper")
      time.sleep(3)
      say("the next helper", st())
      owner("tell", {"window": True})
      time.sleep(1)
      say("open", st())
      host.succeed(
          "systemctl stop helper; systemctl restart bluetooth; sleep 2; systemctl stop helper"
      )
      say("bluetoothd restarted in the window", st())
      host.succeed("systemctl start helper")
      time.sleep(3)


  part("W the window", w)


  def d():
      up()
      dev = "/org/bluealsa/hci0/dev_00_AA_01_01_00_42/rfcomm"
      owner(
          "tell",
          {
              "raw": [
                  ["org.bluealsa", dev, "org.bluealsa.RFCOMM1", "Open", ""],
                  ["org.bluealsa", dev, None, "Open", ""],
                  [
                      "org.bluez",
                      "/org/bluez",
                      "org.bluez.ProfileManager1",
                      "RegisterProfile",
                      "osa{sv}",
                      "/x",
                      "0000111e-0000-1000-8000-00805f9b34fb",
                      {},
                  ],
                  [
                      "org.bluealsa",
                      "/org/bluealsa",
                      "org.freedesktop.DBus.ObjectManager",
                      "GetManagedObjects",
                      "",
                  ],
              ]
          },
      )
      time.sleep(2)
      for u in ("other", "helper", "bluealsa", "root"):
          for what in (
              "org.bluez / org.freedesktop.DBus.ObjectManager GetManagedObjects",
              f"org.bluealsa {dev} org.bluealsa.RFCOMM1 Open",
          ):
              say(
                  u,
                  what.split()[0],
                  what.split()[-1],
                  host.execute(
                      f"setpriv --reuid {u} --clear-groups busctl call {what} 2>&1 | cut -c1-90"
                  )[1].strip(),
              )
      sock = "import socket; s=socket.socket(31,socket.SOCK_STREAM,3); print(chr(111)+chr(107))"
      say(
          "helper's sandbox opens a bluetooth socket:",
          host.execute(
              f"systemd-run --wait --pipe -q -p User=helper -p RestrictAddressFamilies=AF_UNIX {PY} -c '{sock}' 2>&1 | tail -1"
          )[1].strip(),
      )
      say("link up, another user dials over a raw socket:", other(DIAL), "| phone heard", phone("said")[-1:])
      say("link up, another user's L2CAP to PSM 3:", other(RAW.format("SOCK_SEQPACKET", 0, 3, "print(chr(111)+chr(107))")))
      down()
      t = now()
      say("link down, another user dials over a raw socket:", other(DIAL), "| phone heard", phone("said")[-1:], "| acl", rec("acl up", t))
      say("link down, another user's L2CAP to PSM 3:", other(RAW.format("SOCK_SEQPACKET", 0, 3, "print(chr(111)+chr(107))")))
      say("another user powers the radio:", other("import fcntl, socket; fcntl.ioctl(socket.socket(31,socket.SOCK_RAW,1), 0x400448C9, 0)"), "| radio", powered())


  part("D who may reach it", d)


  def e():
      for codec, rate in (("MSBC", 16000), ("CVSD", 8000)) * 2:
          down()
          up()
          owner("play", True)
          phone("call", codec)
          time.sleep(4)
          t = owner("play", False)
          time.sleep(1.5)
          phone("heard", f"/tmp/{codec}")
          phone("hangup")
          time.sleep(1.5)
          say(codec, host.succeed(f"{LAG} /tmp/{codec} {codec} {t}").strip())
          say(
              codec,
              "at the owner, the phone's tone is 1000 Hz:",
              host.succeed(f"{HEARS} /run/owner/heard.raw {rate}").strip(),
          )
      say(
          "at the phone, the owner's tone is 440 Hz:",
          host.succeed(f"{HEARS} /tmp/CVSD 8000").strip(),
      )
      owner("play", True)


  part("E how fast silence reaches the phone", e)


  def e2():
      down()
      up()
      for codec in ("MSBC", "MSBC", "CVSD", "MSBC", "CVSD", "CVSD"):
          phone("call", codec)
          time.sleep(5)
          say(codec, "seconds of audio at the phone", round(phone("seconds"), 2), "bytes at the owner", owner("got"))
          phone("hangup")
          time.sleep(1)


  part("E2 calls one after another over one link", e2)


  def z():
      down()
      up()
      use = lambda: [
          int(host.succeed(f"systemctl show -p CPUUsageNSec --value {u}")) / 1e9
          for u in ("helper", "bluealsa")
      ]
      phone("call", "MSBC")
      time.sleep(1)
      u, g, p0, t0 = use(), owner("got"), phone("seconds"), now()
      time.sleep(60)
      v, h, p1, t1 = use(), owner("got"), phone("seconds"), now()
      phone("hangup")
      time.sleep(1)
      say(
          "60 s call: seconds of audio",
          round((h - g) / 32000, 2),
          "in",
          round(t1 - t0, 2),
          "s; seconds of audio at the phone",
          round(p1 - p0, 2),
          "; cpu seconds helper, bluealsa",
          [round(b - a, 2) for a, b in zip(u, v)],
          "missing packets",
          host.execute("journalctl -u bluealsa | grep -c Missing")[1].strip(),
      )


  part("Z a call of 60 s", z)


  def calling():
      down()
      up()
      phone("call", "MSBC")
      time.sleep(2)
      return now()


  def f():
      calling()
      a0 = owner("got")
      phone("speak", "off")
      time.sleep(3)
      a1 = owner("got")
      time.sleep(2)
      say("bytes", a0, a1, owner("got"), "state", phone("state"))
      phone("speak", "on")
      time.sleep(1)
      say("after", owner("got"))
      phone("hangup")
      time.sleep(1)


  part("F the phone's audio goes silent in mid-call", f)


  def h():
      for i in range(4):
          t = calling()
          owner("tell", {"link": "down"})
          time.sleep(3)
          say(
              "the owner takes the link down: sco closed after",
              rec("sco down", t),
              "owner's stop after",
              rec("stop", t, owner),
              "radio",
              powered(),
              "phone",
              phone("state")["acl"],
          )


  part("H the owner takes the link down in a call", h)


  def g():
      for i in range(3):
          t = calling()
          phone("drop")
          time.sleep(3)
          say("owner's stop after", rec("stop", t, owner), "ready again after", readied(t))


  part("G the link drops in mid-call", g)


  def broken(what, unit, signal, wait):
      for i in range(2):
          t = calling()
          host.succeed(f"systemctl kill -s {signal} {unit}")
          time.sleep(wait)
          until("ready again", lambda: readied(t), 60)
          say(
              what,
              "sco closed after",
              rec("sco down", t),
              "owner sees it after",
              rec("helper gone", t, owner),
              "ready again after",
              readied(t),
          )
          say("the next call", owner("got"), end(), owner("take", CALL("MSBC")))
          phone("hangup")


  def end():
      down()
      return "link down, then:"


  part("I the helper dies in mid-call", lambda: broken("killed", "helper", "KILL", 3))
  part("J the helper hangs in mid-call", lambda: broken("stopped", "helper", "STOP", 12))
  part("K bluealsa dies in mid-call", lambda: broken("killed", "bluealsa", "KILL", 3))
  part("L bluealsa hangs in mid-call", lambda: broken("stopped", "bluealsa", "STOP", 8))
  part("M bluetoothd dies in mid-call", lambda: broken("killed", "bluetooth", "KILL", 3))
  part("M2 bluetoothd hangs in mid-call", lambda: broken("stopped", "bluetooth", "STOP", 14))


  def owner_hangs():
      for i in range(2):
          t = calling()
          host.succeed("systemctl kill -s STOP owner")
          time.sleep(16)
          say(
              "the owner hung: sco closed after",
              rec("sco down", t),
              "radio",
              powered(),
              "phone",
              phone("state")["acl"],
          )
          host.succeed("systemctl kill -s CONT owner")
          t = now()
          until("idle again", lambda: readied(t), 60)
          say("the owner goes on and still wants the link, idle after", readied(t))
      time.sleep(25)
      say("25 s of a wish that is repeated: phone", phone("state")["acl"], "radio", powered())


  part("M3 the owner hangs in mid-call", owner_hangs)


  def no_owner():
      down()
      up()
      t = now()
      host.succeed("systemctl stop owner")
      for _ in range(4):
          time.sleep(4)
          say("no owner,", round(now() - t), "s: radio", powered(), "phone", phone("state")["acl"], "| another user dials:", other(DIAL))
      host.succeed("systemctl start owner")
      until("a helper", lambda: owner("events"))
      time.sleep(3)
      say("the owner is back, ready after", readied(up()), "| phone heard", [s for s in phone("said") if "ATD" in s])


  part("M4 the owner is gone", no_owner)


  def dials():
      return len([x for x in phone("said") if "ATD5550199" in x])


  def races(what, act, times, wanted=True):
      for _ in range(times):
          down()
          time.sleep(1)
          if wanted:
              up()
          before = dials()
          host.succeed(f"systemd-run -q --collect -u dialer -p User=other -p StandardOutput=truncate:/tmp/dialer {PY} ${./dial.py} socket 6")
          time.sleep(1)
          t = now()
          act()
          time.sleep(8)
          host.succeed("systemctl start helper")
          say(what, "| another user:", host.succeed("cat /tmp/dialer").strip(), "| the phone heard", dials() - before, "| ready after", readied(t))
          time.sleep(1)


  def dials_in_a_loop():
      races("the link comes up", lambda: owner("tell", {"link": "up"}), 4, False)
      races("the helper is killed", lambda: host.succeed("systemctl kill -s KILL helper"), 3)
      races("the helper is stopped", lambda: host.succeed("systemctl stop helper"), 2)
      races("bluealsa is killed", lambda: host.succeed("systemctl kill -s KILL bluealsa"), 2)
      races("the owner restarts", lambda: host.succeed("systemctl restart owner"), 2)
      races("the link goes down", lambda: owner("tell", {"link": "down"}), 3)


  part("M5 another user dials again and again", dials_in_a_loop)


  def in_the_sandbox():
      for unit in ("adapter@socket", "adapter@uring", "closed@uring"):
          down()
          before = dials()
          host.succeed(f"systemctl start --no-block {unit}")
          time.sleep(1)
          owner("tell", {"link": "up"})
          time.sleep(7)
          say(unit, host.succeed(f"journalctl -b -u {unit} -o cat | grep '^{{'").strip(), "| the phone heard", dials() - before)


  part("M6 a unit with the adapters' sandbox dials", in_the_sandbox)


  def login(command):
      return host.execute(f"ssh -i /root/key -o StrictHostKeyChecking=no person@localhost {shlex.quote(command)} 2>&1 | tail -1")[1].strip()


  def reach():
      for way in ("socket", "uring"):
          dial = f"{PY} ${./dial.py} {way} 0"
          say("  ", way, "| login", login(dial), "| user service", login(f"systemd-run --user --wait --pipe -q {dial}"))
      say("   ", "login", login("grep NoNewPrivs /proc/self/status"), "user service", login("systemd-run --user --wait --pipe -q grep NoNewPrivs /proc/self/status"))


  def restrict(unit):
      host.succeed(
          f"mkdir -p /run/systemd/system/{unit}.d; printf '[Service]\nRestrictAddressFamilies=~AF_BLUETOOTH\n' > /run/systemd/system/{unit}.d/no-bluetooth.conf; systemctl daemon-reload",
          "systemctl restart sshd; loginctl terminate-user person || true",
      )
      time.sleep(2)


  def closed_by_the_operator():
      down()
      host.succeed("install -m 600 ${sshKeys.snakeOilPrivateKey} /root/key")
      say("nothing set")
      reach()
      restrict("sshd.service")
      say("sshd.service has it")
      reach()
      restrict("user@.service")
      say("user@.service has it too")
      reach()
      host.succeed("sysctl kernel.io_uring_disabled=2")
      say("and io_uring is off")
      reach()
      before = dials()
      host.succeed(f"systemd-run -q --collect -u dialer -p StandardOutput=truncate:/tmp/dialer ssh -i /root/key -o StrictHostKeyChecking=no person@localhost {PY} ${./dial.py} socket 5")
      time.sleep(1)
      owner("tell", {"link": "up"})
      time.sleep(7)
      say("the link comes up:", host.succeed("cat /tmp/dialer").strip(), "| the phone heard", dials() - before)
      say("a unit with the adapters' sandbox:", host.succeed("systemctl start adapter@uring; journalctl -b -u adapter@uring -o cat | grep '^{' | tail -1").strip())


  part("M7 the operator closes the sockets", closed_by_the_operator)


  def n():
      down()
      host.succeed("systemctl stop phone")
      time.sleep(1)
      owner("tell", {"link": "up"})
      time.sleep(12)
      say("no phone, 12 s:", [e for e in owner("events") if "state" in e][-1:])
      owner("tell", {"link": "down"})
      host.succeed("systemctl start phone")
      time.sleep(3)
      say("the phone is back, ready after", readied(up()))


  part("N the phone is gone while the link is wanted", n)
  part("N2 again", n)


  def r():
      down()
      owner("tell", {"forget": True})
      phone("forget")
      time.sleep(2)
      for bondable in (False, True):
          ask_phone(bondable)
      say("ready after", readied(up()))


  def ask_phone(bondable):
      until("acl down", lambda: not phone("state")["acl"], 30)
      phone("visible")
      p = len(passkeys())
      owner("tell", {"pair": "00:AA:01:01:00:42", "bondable": bondable})
      shown = until("dialog", lambda: phone("screen"))
      told = until("passkey", lambda: passkeys(p))[-1]
      say(
          "the host asks, bondable",
          bondable,
          "phone shows",
          shown,
          "host shows",
          told,
          host.succeed("bluetoothctl show | grep -E 'Pairable|Discoverable:'").split(),
      )
      owner("tell", {"confirm" if shown == told else "refuse": told})
      phone("tap", "yes")
      time.sleep(3)
      say("bonds", bonds())
      owner("tell", {"window": False})


  part("R the host asks", r)
''

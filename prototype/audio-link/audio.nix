''
  import json, time, re


  def ask(sock, *op):
      r = json.loads(host.succeed(f"{ASK} {sock} '{json.dumps(op)}'", timeout=60))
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


  def pair(yes=True, tap=True):
      until("acl down", lambda: not phone("state")["acl"], 30)
      time.sleep(1)
      n = len([e for e in phone("events") if e["what"] in ("paired", "pairing failed")])
      owner("tell", {"window": True})
      time.sleep(0.5)
      phone("pair", addr)
      shown = until("dialog", lambda: phone("screen"))
      told = until("passkey", lambda: [e for e in owner("events") if "passkey" in e])[-1]["passkey"]
      say("phone shows", shown, "host shows", told)
      owner("tell", {"confirm": shown == told and yes})
      phone("tap", "yes" if tap else "no")
      r = until(
          "result",
          lambda: [e for e in phone("events") if e["what"] in ("paired", "pairing failed")][n:],
      )
      say("phone:", r)
      time.sleep(0.5)
      if r[0]["what"] == "paired":
          owner("tell", {"trust": True})
      owner("tell", {"window": False})
      time.sleep(1)
      say("bonds host", host.succeed("bluetoothctl devices Bonded").strip(), "| phone", phone("keys"))


  ready = lambda: phone("state")["slc"] and phone("state")["codec"] == 2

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


  def c():
      pair()
      until("ready", ready)
      say("AT", phone("said"))
      say("sdp of the host", host.execute("bluetoothctl show | grep UUID")[1])


  part("C pairing", c)


  def w():
      st = lambda: host.succeed("bluetoothctl show | grep -E 'Discoverable:|Pairable:'").split()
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
      say(
          "another user, no sandbox:",
          host.execute(f"setpriv --reuid other --clear-groups {PY} -c '{sock}' 2>&1 | tail -1")[
              1
          ].strip(),
      )
      dial = 'import socket,time; s=socket.socket(31,socket.SOCK_STREAM,3); s.settimeout(5); s.connect(("00:AA:01:01:00:42",1)); s.send(b"ATD5550100;\\r"); print(s.recv(99))'
      say(
          "another user dials over a raw socket:",
          host.execute(f"setpriv --reuid other --clear-groups {PY} -c '{dial}' 2>&1 | tail -1")[
              1
          ].strip(),
          "| phone heard",
          phone("said")[-1:],
      )


  part("D who may reach it", d)


  def d2():
      owner("tell", {"link": "down"})
      until("down", lambda: not phone("state")["slc"] or not phone("state")["acl"])
      time.sleep(4)
      dial = 'import socket,time; s=socket.socket(31,socket.SOCK_STREAM,3); s.settimeout(8); s.connect(("00:AA:01:01:00:42",1)); s.send(b"ATD5550100;\\r"); print(s.recv(99))'
      say(
          "while the link is down, another user dials over a raw socket:",
          host.execute(f"setpriv --reuid other --clear-groups {PY} -c '{dial}' 2>&1 | tail -1")[
              1
          ].strip(),
          "| phone heard",
          phone("said")[-1:],
      )
      owner("tell", {"link": "up"})
      until("ready", ready)


  part("D2 a raw socket while the link is down", d2)


  def e():
      for codec, rate in (("MSBC", 16000), ("CVSD", 8000)):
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


  def rec(what, t):
      e = [x["t"] - t for x in phone("events") if x["what"] == what and x["t"] > t]
      return round(e[0], 2) if e else None


  def orec(what, t):
      e = [x["t"] - t for x in owner("events") if x["what"] == what and x["t"] > t]
      return round(e[0], 2) if e else None


  def back(t, timeout=90):
      until("rfcomm up", lambda: rec("rfcomm up", t), timeout)
      until("ready", ready, timeout)
      return rec("rfcomm up", t)


  def z():
      use = lambda: [
          int(host.succeed(f"systemctl show -p CPUUsageNSec --value {u}")) / 1e9
          for u in ("helper", "bluealsa")
      ]
      phone("call", "MSBC")
      time.sleep(1)
      u, g, t0 = use(), owner("got"), now()
      time.sleep(60)
      v, h, t1 = use(), owner("got"), now()
      phone("hangup")
      time.sleep(1)
      say(
          "60 s call: seconds of audio",
          round((h - g) / 32000, 2),
          "in",
          round(t1 - t0, 2),
          "s; cpu seconds helper, bluealsa",
          [round(b - a, 2) for a, b in zip(u, v)],
          "missing packets",
          host.execute("journalctl -u bluealsa | grep -c Missing")[1].strip(),
      )


  part("Z a call of 60 s", z)


  def f():
      phone("call", "MSBC")
      time.sleep(2)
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


  def g():
      phone("call", "MSBC")
      time.sleep(2)
      t = now()
      phone("drop")
      say("link back after", back(t), "owner's stop after", orec("stop", t))


  part("G the link drops in mid-call", g)


  def h():
      phone("call", "MSBC")
      time.sleep(2)
      t = now()
      owner("tell", {"link": "down"})
      time.sleep(3)
      say(
          "sco closed after",
          rec("sco down", t),
          "owner's stop after",
          orec("stop", t),
          phone("state"),
      )
      time.sleep(5)
      say("still away", phone("state"))
      t = now()
      owner("tell", {"link": "up"})
      say("link back after", back(t))
      phone("call", "MSBC")
      time.sleep(2)
      say("the next call", phone("state"), owner("got"))
      phone("hangup")
      time.sleep(1)


  part("H the helper lets go of a call", h)


  def i():
      phone("call", "MSBC")
      time.sleep(2)
      t = now()
      host.succeed("systemctl kill -s KILL helper")
      time.sleep(3)
      say(
          "sco closed after",
          rec("sco down", t),
          "owner sees it after",
          orec("helper gone", t),
          "link back after",
          back(t),
      )
      time.sleep(1)


  part("I the helper dies in mid-call", i)


  def j():
      phone("call", "MSBC")
      time.sleep(2)
      t = now()
      host.succeed("systemctl kill -s STOP helper")
      time.sleep(2)
      a = owner("got")
      time.sleep(2)
      say("audio stands still", a == owner("got"))
      until("killed", lambda: orec("helper gone", t), 40)
      time.sleep(1)
      say(
          "helper gone after",
          orec("helper gone", t),
          "sco closed after",
          rec("sco down", t),
          "link back after",
          back(t),
      )


  part("J the helper hangs in mid-call", j)


  def k():
      phone("call", "MSBC")
      time.sleep(2)
      t = now()
      host.succeed("systemctl kill -s KILL bluealsa")
      time.sleep(3)
      say(
          "sco closed after",
          rec("sco down", t),
          "owner sees it after",
          orec("helper gone", t),
          "link back after",
          back(t),
      )


  part("K bluealsa dies in mid-call", k)


  def l():
      phone("call", "MSBC")
      time.sleep(2)
      t = now()
      host.succeed("systemctl kill -s STOP bluealsa")
      until("noticed", lambda: orec("helper gone", t), 60)
      say("helper exits after", orec("helper gone", t))
      say("link back after", back(t, 150), "sco closed after", rec("sco down", t))


  part("L bluealsa hangs in mid-call", l)


  def m():
      t = now()
      host.succeed("systemctl restart bluetooth")
      say("link back after", back(t))
      say(host.succeed("bluetoothctl show | grep -E 'Powered|Pairable|Discoverable:'").split())


  part("M bluetoothd restarts", m)


  def m2():
      phone("call", "MSBC")
      time.sleep(2)
      t = now()
      host.succeed("systemctl kill -s STOP bluetooth")
      time.sleep(4)
      say("audio goes on", phone("state")["sco"])
      say(
          host.execute("sleep 14; systemctl show -p NRestarts,ActiveState bluetooth helper bluealsa")[
              1
          ].split()
      )
      say("link back after", back(t))


  part("M2 bluetoothd hangs in mid-call", m2)


  def n():
      phone("drop")
      host.succeed("systemctl stop phone")
      time.sleep(12)
      host.succeed("systemctl start phone")
      time.sleep(3)
      t = now() - 3
      say("link back after", back(t, 120))


  part("N the phone restarts", n)


  def o():
      host.succeed("systemctl start stranger")
      time.sleep(3)
      s = lambda *op: ask("/run/stranger/phone.sock", *op)
      n = len([e for e in owner("events") if "passkey" in e])
      try:
          s("pair", addr)
          time.sleep(4)
          say(s("events"), "dialog", s("screen"))
      except Exception as x:
          say("stranger", x)
      say(
          "passkeys told",
          len([e for e in owner("events") if "passkey" in e]) - n,
          "bonds",
          host.succeed("bluetoothctl devices Bonded").split("\n"),
      )


  part("O a stranger tries to pair with no window", o)


  def q():
      until("ready", ready, 90)
      phone("forget")
      phone("drop")
      time.sleep(12)
      say(
          "the phone forgot the bond:",
          phone("state"),
          "host bonds",
          host.succeed("bluetoothctl devices Bonded").strip(),
          "| phone's dialog",
          phone("screen"),
          "| refused",
          [e for e in owner("events") if "refused" in e][-1:],
      )


  part("Q the phone forgets the bond", q)


  def r():
      owner("tell", {"forget": True})
      time.sleep(4)
      for bondable in (False, True):
          ask_phone(bondable)
      until("ready", ready, 60)


  def ask_phone(bondable):
      until("acl down", lambda: not phone("state")["acl"], 30)
      phone("visible")
      owner("tell", {"pair": "00:AA:01:01:00:42", "bondable": bondable})
      shown = until("dialog", lambda: phone("screen"))
      told = [e for e in owner("events") if "passkey" in e][-1]["passkey"]
      say(
          "the host asks, bondable",
          bondable,
          "phone shows",
          shown,
          "host shows",
          told,
          host.succeed("bluetoothctl show | grep -E 'Pairable|Discoverable:'").split(),
      )
      owner("tell", {"confirm": True})
      phone("tap", "yes")
      time.sleep(3)
      say("bonds", host.succeed("bluetoothctl devices Bonded").strip())


  part("R the host asks", r)
''

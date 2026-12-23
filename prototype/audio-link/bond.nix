{
  py,
  dialer,
  voip,
}:
''
  import json
  import time, re
  from xml.etree import ElementTree

  adb = f"ADB_VENDOR_KEYS={KEY} adb -s emulator-5554"


  def sh(c, t=60):
      s, o = host.execute(f"{adb} shell '{c}' 2>&1", timeout=t)
      return o


  def say(*a):
      print("##", *a)
      print(*a, file=RESULTS)


  def ui():
      x = ""
      for _ in range(5):
          said = sh("rm -f /data/local/tmp/ui.xml; uiautomator dump /data/local/tmp/ui.xml")
          x = sh("cat /data/local/tmp/ui.xml")
          if "<node" in x:
              break
          print("no dump:", said)
          time.sleep(1)
      return [
          a
          for n in ElementTree.fromstring(x[x.index("<hierarchy") :].strip()).iter("node")
          if (a := n.attrib)["text"] or a["content-desc"] or a["checkable"] == "true"
      ]


  def brief(screen):
      return [
          (n["text"] or n["content-desc"], n["resource-id"])
          + (("checked",) if n["checked"] == "true" else ())
          for n in screen
      ]


  def named(screen, text):
      return [n for n in screen if n["text"] == text]


  def by_id(screen, name):
      return [n for n in screen if n["resource-id"] == name]


  def tap(n):
      b = list(map(int, re.findall(r"\d+", n["bounds"])))
      sh(f"input tap {(b[0] + b[2]) // 2} {(b[1] + b[3]) // 2}")


  host.wait_for_unit("multi-user.target")
  host.wait_until_succeeds(f"{adb} shell getprop sys.boot_completed | grep -q 1", timeout=300)
  time.sleep(5)

  owner = lambda *op: json.loads(host.succeed(f"{ASK} /run/owner/ask.sock '{json.dumps(op)}'"))["ok"]
  import json

  sh("cmd bluetooth_manager enable; svc power stayon true; wm dismiss-keyguard")

  PH = "01:00:00:BB:BB:BB"


  def route():
      return sh(
          'dumpsys telecom | grep -E "Current state: Active|Current state: Quiescent|Current state: Ringing" | tail -1'
      ).strip()


  def calls():
      return sh("dumpsys telephony.registry | grep mCallState= | head -1").strip()


  def ring():
      host.succeed(f"{adb} emu gsm call 5550111")
      time.sleep(4)


  def telecom():
      return sh(
          'dumpsys telecom | grep -oE "Call id=TC@[0-9]+, state=[A-Z_]+" | sort -u'
      ).split("Call id=")[1:]


  def spans(since=0.0):
      return [
          (e["what"], round(e["t"] - since, 2))
          for e in owner("events")
          if e["what"] in ("start", "stop") and e["t"] > since
      ]


  def uptime():
      return float(host.succeed("cut -d' ' -f1 /proc/uptime"))


  def trial(name, f):
      say("=====", name)
      sh("input keyevent 224; wm dismiss-keyguard")
      try:
          f()
      except Exception as x:
          say("FAILED", repr(x)[:600])
      owner("tell", {"link": "down"})
      sh("input keyevent 6")
      host.execute(f"{adb} emu gsm cancel 5550111")
      host.execute(f"{adb} emu gsm cancel 5550333")
      sh("input keyevent 6")
      time.sleep(4)


  def bonded():
      return sh('dumpsys bluetooth_manager | grep -A3 -i "bonded dev"').strip()


  def up():
      t = uptime()
      owner("tell", {"link": "up"})
      for _ in range(150):
          e = [e["t"] - t for e in owner("events") if e.get("state") == "idle" and e["t"] > t]
          if e:
              return round(e[0], 2)
          time.sleep(0.2)
      return "never"


  def slc():
      return "Connected" in sh("dumpsys bluetooth_manager | grep mCurrentState")


  def told():
      return [e["passkey"] for e in owner("events") if "passkey" in e]


  def find(text, tries=8):
      for _ in range(tries):
          hit = [n for n in ui() if text in (n["text"], n["content-desc"])]
          if hit:
              return hit[0]
          time.sleep(2)
      raise Exception(f"no {text} on {brief(ui())}")


  NAME = "puppetroid"


  def judge(screen, asked):
      passkeys = [
          n["text"]
          for n in by_id(screen, "com.android.settings:id/pairing_subhead")
          if re.fullmatch("[0-9]{6}", n["text"])
      ]
      title = [n["text"] for n in screen if n["resource-id"].endswith("id/alertTitle")]
      if (
          title != [f"Pair with {NAME}?"]
          or len(passkeys) != 1
          or len(by_id(screen, "android:id/button1")) != 1
          or any(n["package"] != "com.android.settings" for n in screen)
      ):
          return "UNKNOWN_SCREEN"
      if any(n["checked"] == "true" for n in screen):
          return "the box for contacts is on"
      return "confirm" if passkeys[0] == asked else "the passkeys differ"


  def new_device_page():
      sh("input keyevent 3; am force-stop com.android.settings; am start -a android.settings.BLUETOOTH_SETTINGS")
      time.sleep(4)
      tap(find("Pair new device"))
      time.sleep(6)


  def dialog(tries=1):
      for _ in range(tries):
          screen = ui()
          if any(n["resource-id"].endswith("id/alertTitle") for n in screen):
              return screen
          time.sleep(1)
      return []


  def host_bonds():
      return host.succeed("bluetoothctl devices Bonded").strip()


  def pairing():
      n = len(told())
      known = HOST in bonded()
      owner("tell", {"window": True})
      new_device_page()
      tap(find(NAME))
      t = uptime()
      screen = []
      while not (screen and told()[n:]) and uptime() - t < 40:
          screen = dialog()
          if known and HOST not in bonded():
              known = False
              say("the phone dropped its old bond", round(uptime() - t, 1), "s after the tap", brief(ui()))
              time.sleep(2)
              tap(find(NAME))
      asked = (told()[n:] or [None])[-1]
      verdict = judge(screen, asked)
      say("SCREEN", brief(screen), "the owner was told", told()[n:], "| the owner decides:", verdict)
      if verdict == "confirm":
          owner("tell", {"confirm": asked})
          tap(by_id(screen, "android:id/button1")[0])
          time.sleep(4)
      owner("tell", {"window": False})
      say(repr(bonded()), "| the host has", repr(host_bonds()))
      time.sleep(2)


  HOST = host.succeed("bluetoothctl show | awk '/^Controller/{print $2}'").strip()
  say("the phone's own address:", sh("settings get secure bluetooth_address").strip(), "| dumpsys:", sh("dumpsys bluetooth_manager | grep -m1 -i address").strip())
  trial("pairing", pairing)


  def answered():
      for i in range(5):
          host.succeed(f"{adb} emu gsm call 5550111")
          time.sleep(4)
          say(
              "rings",
              calls(),
              "| seconds from wanting the link",
              owner("take", f"{adb} shell input keyevent 5"),
          )
          time.sleep(3)
          say(calls(), route(), telecom())
          owner("tell", {"link": "down"})
          time.sleep(1)
          sh("input keyevent 6")
          time.sleep(4)


  trial("the answer waits for the link", answered)


  def forgets():
      sh("input keyevent 3; am start -a android.settings.BLUETOOTH_SETTINGS")
      time.sleep(4)
      gear = [n for n in ui() if n["content-desc"] == "Settings"]
      tap(gear[0] if gear else find(NAME))
      time.sleep(3)
      say("details", brief(ui()))
      tap([n for n in ui() if n["text"].upper() == "FORGET"][0])
      time.sleep(2)
      tap(by_id(ui(), "android:id/button1")[0])
      time.sleep(3)
      n = len(told())
      say("the phone forgot:", repr(bonded()), "| the host has", host_bonds())
      say("the link is ready after", up())
      say("the phone shows", brief(ui())[:8], "passkeys told", told()[n:])
      owner("tell", {"link": "down"})
      pairing()


  trial("the phone forgets the bond", forgets)


  def host_forgets():
      owner("tell", {"forget": True})
      time.sleep(3)
      say("the host forgot and has", repr(host_bonds()), "the phone has", repr(bonded()))
      pairing()
      say("the link is ready after", up())


  trial("the host lost its bond and the phone asks", host_forgets)


  def host_asks():
      owner("tell", {"forget": True})
      time.sleep(3)
      new_device_page()
      n = len(told())
      owner("tell", {"pair": PH})
      screen = dialog(20)
      say("the host asks:", brief(screen), told()[n:], judge(screen, told()[-1]))
      owner("tell", {"confirm": told()[-1]})
      tap(by_id(screen, "android:id/button1")[0])
      time.sleep(6)
      say(repr(bonded()), "| the link is ready after", up())


  trial("the host forgets the bond and asks for the pairing", host_asks)
  trial("the answer waits for the link, again", answered)


  def ringing():
      host.succeed(f"{adb} emu gsm call 5550111")
      time.sleep(4)
      say("the link is ready after", up(), "while it rings")
      t = uptime()
      time.sleep(4)
      say("audio on the host while it rings:", spans(t), route())
      host.succeed(f"{adb} emu gsm cancel 5550111")
      time.sleep(3)
      say("the caller gave up:", calls(), spans(t))


  trial("the link is up and nobody answers", ringing)


  def persons():
      host.succeed(f"{adb} emu gsm call 5550111")
      time.sleep(4)
      t = uptime()
      sh("input keyevent 5")
      time.sleep(5)
      say("a person answers with the link down:", calls(), route(), "audio on the host", spans(t))


  trial("a person answers", persons)


  def dials():
      t = uptime()
      sh("am start -a android.intent.action.CALL -d tel:5550333")
      for _ in range(4):
          time.sleep(1.5)
          say(round(uptime() - t, 1), calls(), route(), telecom(), "audio on the host", spans(t))


  trial("a person dials with the link down", dials)


  def dials_in_a_test():
      for _ in range(3):
          say("the link is ready after", up())
          t = uptime()
          sh("am start -a android.intent.action.CALL -d tel:5550333")
          time.sleep(3)
          say("dialed in a test:", calls(), route(), telecom(), "audio on the host", spans(t))
          t = uptime()
          owner("tell", {"link": "down"})
          time.sleep(3)
          say("the link goes down:", calls(), route(), telecom(), spans(t))
          sh("input keyevent 6")
          time.sleep(4)


  trial("a person dials while the link is tested", dials_in_a_test)


  def dials_in_a_call():
      host.succeed(f"{adb} emu gsm call 5550111")
      time.sleep(4)
      say(owner("take", f"{adb} shell input keyevent 5"))
      time.sleep(2)
      say("the held call:", telecom(), route())
      t = uptime()
      sh("am start -a android.intent.action.CALL -d tel:5550333")
      time.sleep(4)
      say("a person dials:", telecom(), route(), "audio on the host", spans(t))
      t = uptime()
      owner("tell", {"link": "down"})
      time.sleep(3)
      say("the link goes down:", telecom(), route(), spans(t))
      sh("input keyevent 6")
      time.sleep(3)
      say("the dialed call is over:", telecom(), route())
      t = uptime()
      say("the link is ready after", up())
      time.sleep(8)
      say("the held call:", telecom(), route(), spans(t))


  trial("a person dials during a held call", dials_in_a_call)


  def off():
      say("on:", repr(bonded()), "bluetooth_on", sh("settings get global bluetooth_on").strip())
      sh("cmd bluetooth_manager disable")
      time.sleep(6)
      say("off:", repr(bonded()), "bluetooth_on", sh("settings get global bluetooth_on").strip())
      say("the link is", up(), "with the phone's bluetooth off")
      owner("tell", {"link": "down"})
      sh("cmd bluetooth_manager enable")
      time.sleep(5)
      say("on again:", repr(bonded()))
      say("the link is ready after", up())


  trial("the phone's bluetooth is off", off)


  def app(what):
      sh(f"am start -n test.voip/voip.Go --es do {what}")


  def heard(since=0.0):
      out = sh("logcat -d -v epoch -s dialertest:* voiptest:*")
      found = [re.match(r" *([0-9.]+) .*? I (\w+) *: (.*)", l) for l in out.splitlines()]
      return [(float(m[1]), m[2][:4], m[3].strip()) for m in found if m and float(m[1]) > since]


  def phone_time():
      return float(sh("date +%s.%N").strip())


  def told_since(t):
      return [f"{at - t:.2f} {who} {what[:60]}" for at, who, what in heard(t)]


  def routes(t):
      return sh("dumpsys audio | grep -m1 -A6 -i \"mode owner\"").split()[:12]


  def apps_ready():
      for apk in ("${dialer}", "${voip}"):
          say(host.succeed(f"{adb} install -r {apk} 2>&1").strip().splitlines()[-1])
      say(sh("cmd role add-role-holder android.app.role.DIALER test.dialer; cmd role get-role-holders android.app.role.DIALER"))
      sh("am start-foreground-service -n test.dialer/dialer.Ears")
      time.sleep(2)
      say(heard())


  trial("a dialer that takes the calls of apps", apps_ready)


  def an_apps_call(ring, answer, end, before, after):
      before()
      t, u = phone_time(), uptime()
      if ring:
          app(ring)
          time.sleep(4)
          say("it rings:", telecom(), route(), told_since(t))
          t = phone_time()
      app(answer)
      time.sleep(3)
      say("a person takes it:", telecom(), route(), told_since(t), "audio on the host", spans(u))
      t, u = phone_time(), uptime()
      owner("tell", {"link": "down"})
      time.sleep(3)
      say("the owner takes the link down:", telecom(), route(), told_since(t), spans(u))
      t = phone_time()
      app(end)
      time.sleep(5)
      say("the app's call is over:", telecom(), route(), told_since(t))
      after()


  def nothing():
      pass


  def tested():
      say("a test begins, ready after", up())


  def held():
      t = phone_time()
      ring()
      say(owner("take", f"{adb} shell input keyevent 5"))
      time.sleep(6)
      say("the held call:", telecom(), route(), told_since(t))


  def goes_on():
      u = uptime()
      say("the link is ready after", up())
      time.sleep(8)
      say("the held call:", telecom(), route(), spans(u))


  for how, (ring_by, answer_by, end_by) in {
      "that Telecom knows": ("ring", "answer", "end"),
      "that hides from dialers": ("ring_hidden", "answer", "end"),
      "that does not use Telecom": (None, "talk", "hush"),
  }.items():
      for when, (before, after) in {
          "with the link down": (nothing, nothing),
          "in a test": (tested, nothing),
          "beside a held call": (held, goes_on),
      }.items():
          trial(
              f"a call of an app {how}, {when}",
              lambda: an_apps_call(ring_by, answer_by, end_by, before, after),
          )


  def stays_on_hold():
      sh("am start-foreground-service -n test.dialer/dialer.Ears --ez resumes false")
      held()
      app("ring")
      time.sleep(3)
      app("answer")
      time.sleep(3)
      owner("tell", {"link": "down"})
      app("end")
      time.sleep(5)
      t, u = phone_time(), uptime()
      say("the app's call is over:", telecom(), route(), sh("dumpsys audio | grep -iE -m4 \"requested mode|actual mode|mode owner\"").split("\n"), "ready after", up())
      for _ in range(4):
          time.sleep(4)
          say(round(uptime() - u), "s:", telecom(), route(), spans(u), "bytes", owner("got"), told_since(t))
      sh("am start-foreground-service -n test.dialer/dialer.Ears --ez resumes true")


  trial("a held call that nobody takes off hold", stays_on_hold)
  trial("a person dials during a held call, beside this dialer", dials_in_a_call)


  def hangs_up():
      held()
      t = phone_time()
      host.succeed(f"{adb} emu gsm cancel 5550111")
      time.sleep(5)
      say("the caller hangs up:", told_since(t))


  trial("the caller hangs up", hangs_up)


  def ask_stranger(*op):
      return json.loads(host.succeed(f"{ASK} /run/stranger/phone.sock '{json.dumps(op)}'"))


  def stranger(name):
      owner("tell", {"forget": True})
      sh("cmd bluetooth_manager factory-reset")
      time.sleep(8)
      sh("cmd bluetooth_manager enable")
      time.sleep(5)
      say("before: the host has", repr(host_bonds()), "the phone", repr(bonded()))
      host.succeed(
          f"systemd-run --collect -u stranger -p RuntimeDirectory=stranger -E ME=stranger -E 'NAME={name}' -E VOICE_MSBC=/dev/null -E VOICE_CVSD=/dev/null -E XDG_RUNTIME_DIR=/run/emulator ${py}/bin/python ${./fake_phone.py} android-netsim"
      )
      time.sleep(4)
      n = len(told())
      owner("tell", {"window": True})
      time.sleep(1)
      ask_stranger("pair", HOST)
      time.sleep(3)
      asked = told()[-1]
      say("the owner was told", told()[n:], "the stranger shows", ask_stranger("screen"))
      ask_stranger("io", 3)
      new_device_page()
      page = ui()
      rows = [r for r in page if name in r["text"]]
      say("the page for a new device", brief(page), "| rows that the owner may tap:", len(named(page, NAME)))
      for i in range(len(rows)):
          tap([r for r in ui() if name in r["text"]][i])
          screen = dialog(8)
          say("a tap on row", i, "that the rules forbid:", brief(screen), "| the owner decides:", judge(screen, asked))
          if by_id(screen, "android:id/button2"):
              tap(by_id(screen, "android:id/button2")[0])
          time.sleep(2)
          new_device_page()
      owner("tell", {"refuse": asked})
      time.sleep(3)
      say("after: the host has", repr(host_bonds()), "the phone", repr(bonded()), "the stranger's keys", ask_stranger("keys"))
      owner("tell", {"window": False})
      host.succeed("systemctl stop stranger")
      time.sleep(2)


  trial("a stranger whose name holds the passkey", lambda: stranger(f"{NAME} 000027"))
  trial("a stranger with the host's name", lambda: stranger(NAME))
  trial("pairing again", pairing)


  say(
      host.execute("journalctl -b --no-pager -o short-monotonic -u helper | cut -c1-200 | tail -150")[
          1
      ]
  )
''

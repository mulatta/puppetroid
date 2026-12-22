''
  import json
  import time, re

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
      n = []
      for m in re.finditer(r"<node [^>]*>", x):
          a = dict(re.findall(r'([\w-]+)="([^"]*)"', m[0]))
          if a.get("text") or a.get("content-desc") or a.get("checkable") == "true":
              n.append(
                  (
                      a["text"] or a["content-desc"],
                      a["resource-id"].split("/")[-1],
                      a["bounds"],
                      a.get("checked"),
                      a.get("package"),
                  )
              )
      return n


  def tap(n):
      b = list(map(int, re.findall(r"\d+", n[2])))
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
          e = [e["t"] - t for e in owner("events") if e.get("state") == "ready" and e["t"] > t]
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
          hit = [n for n in ui() if text in n[0]]
          if hit:
              return hit[0]
          time.sleep(2)
      raise Exception(f"no {text} on {ui()}")


  def pairing():
      owner("tell", {"window": True})
      sh("input keyevent 3; am start -a android.settings.BLUETOOTH_SETTINGS")
      time.sleep(5)
      tap(find("Pair new"))
      tap(find("BlueZ"))
      time.sleep(5)
      screen = ui()
      say("SCREEN", screen, "the owner was told", told()[-1:])
      owner("tell", {"confirm": told()[-1]})
      tap([n for n in screen if n[1] == "button1"][0])
      time.sleep(4)
      owner("tell", {"window": False})
      say(bonded(), "| the host", host.succeed("bluetoothctl show | head -1").strip())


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
      row = [n for n in ui() if "BlueZ" in n[0]]
      if not row:
          tap(find("See all"))
          time.sleep(3)
      gear = [n for n in ui() if n[1] == "settings_button" or "Settings" in n[0]]
      say("list", ui()[:12])
      tap(gear[0] if gear else find("BlueZ"))
      time.sleep(3)
      say("details", ui())
      tap(find("FORGET"))
      time.sleep(2)
      tap([n for n in ui() if n[1] == "button1"][0])
      time.sleep(3)
      n = len(told())
      say("the phone forgot:", repr(bonded()), "| the host has", host.succeed("bluetoothctl devices Bonded").strip())
      say("the link is ready after", up())
      say("the phone shows", ui()[:8], "passkeys told", told()[n:])
      say("bonds", repr(bonded()), "| the host has", host.succeed("bluetoothctl devices Bonded").strip())
      owner("tell", {"link": "down"})
      if screen := [n for n in ui() if n[1] == "button2"]:
          tap(screen[0])
      if "BlueZ" not in bonded():
          pairing()


  trial("the phone forgets the bond", forgets)


  def host_forgets():
      owner("tell", {"forget": True})
      time.sleep(3)
      say("the host forgot, the phone has", repr(bonded()))
      sh("input keyevent 3; am start -a android.settings.BLUETOOTH_SETTINGS")
      time.sleep(4)
      tap(find("Pair new"))
      time.sleep(4)
      n = len(told())
      owner("tell", {"pair": PH})
      time.sleep(15)
      screen = ui()
      say("the host asks:", screen, told()[n:])
      owner("tell", {"confirm": told()[-1]})
      tap([n for n in screen if n[1] == "button1"][0])
      time.sleep(6)
      say(repr(bonded()), "| the link is ready after", up())


  trial("the host forgets the bond and asks for the pairing", host_forgets)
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




  say(
      host.execute("journalctl -b --no-pager -o short-monotonic -u helper | cut -c1-200 | tail -150")[
          1
      ]
  )
''

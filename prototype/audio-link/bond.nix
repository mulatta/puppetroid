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
      sh("uiautomator dump /data/local/tmp/ui.xml")
      x = sh("cat /data/local/tmp/ui.xml")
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


  def slc():
      return "Connected" in sh("dumpsys bluetooth_manager | grep mCurrentState")


  owner("tell", {"window": True})
  sh("am start -a android.settings.BLUETOOTH_SETTINGS")
  time.sleep(5)
  say("settings", ui())
  tap([n for n in ui() if "Pair new" in n[0]][0])
  for i in range(20):
      time.sleep(2)
      hit = [n for n in ui() if "BlueZ" in n[0]]
      if hit:
          break
  tap(hit[0])
  time.sleep(5)
  screen = ui()
  say("SCREEN", screen)
  say(sh('grep -o "class=[^ ]*CheckBox[^>]*" /data/local/tmp/ui.xml'))
  owner("tell", {"confirm": True})
  tap([n for n in screen if n[1] == "button1"][0])
  time.sleep(4)
  say(sh('dumpsys bluetooth_manager | grep -A3 -i "bonded dev"'))
  say("access", sh('dumpsys bluetooth_manager | grep -i -E "access|permission|pbap|map " | head -30'))
  say(
      "address on the phone",
      sh("settings get secure bluetooth_address"),
      sh("dumpsys bluetooth_manager | grep -i -m2 address"),
  )
  owner("tell", {"trust": True})
  time.sleep(8)
  say("slc", slc())
  ring()
  sh("input keyevent 5")
  time.sleep(4)
  say("A CALL", calls(), route(), owner("events")[-2:])
  t = float(host.succeed("cut -d' ' -f1 /proc/uptime"))
  owner("tell", {"link": "down"})
  time.sleep(4)
  say(
      "LET GO",
      calls(),
      route(),
      "slc",
      slc(),
      [(e["what"], round(e["t"] - t, 2)) for e in owner("events") if e["t"] > t],
  )
  time.sleep(10)
  say("LATER", calls(), route())
  sh("input keyevent 6")
  time.sleep(2)
  owner("tell", {"link": "up"})
  time.sleep(8)
  say("slc", slc(), calls())
  ring()
  sh("input keyevent 5")
  time.sleep(4)
  say("NEXT CALL", calls(), route(), owner("events")[-2:])
  sh("input keyevent 6")
  time.sleep(2)
  owner("tell", {"forget": True})
  time.sleep(3)
  say("host forgot; phone still has", sh('dumpsys bluetooth_manager | grep -A3 -i "bonded dev"'))
  sh("input keyevent 3; am start -a android.settings.BLUETOOTH_SETTINGS")
  time.sleep(4)
  hit = [n for n in ui() if "Pair new" in n[0]]
  tap(hit[0])
  time.sleep(4)
  owner("tell", {"window": False})
  owner("tell", {"pair": PH})
  time.sleep(12)
  screen = ui()
  say("HOST ASKS", screen, [e for e in owner("events") if "passkey" in e][-1:])
  if [n for n in screen if n[1] == "button1"]:
      owner("tell", {"confirm": True})
      tap([n for n in screen if n[1] == "button1"][0])
      time.sleep(8)
      say(ui(), sh('dumpsys bluetooth_manager | grep -A3 -i "bonded dev"'), "slc", slc())
  say(
      host.execute("journalctl -b --no-pager -o short-monotonic -u helper | cut -c1-200 | tail -60")[
          1
      ]
  )
''

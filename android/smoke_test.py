"""Drives the debug app on an emulator: python android/smoke_test.py APK SCREENSHOT_FOLDER

It uses the real Coinbase API, and prints counts only, never prices. The emulator needs root (no Play Store image).
"""
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from cryptonian.cli import main as cryptonian  # noqa: E402

APP = "ie.cybercorvus.cryptoniansignal"
SLOT = 600


def adb(*args, check=True, binary=False):
    r = subprocess.run(["adb", *args], capture_output=True, timeout=180)
    if check and r.returncode:
        raise SystemExit("adb %s failed: %s" % (" ".join(args), (r.stderr or r.stdout).decode()))
    return r.stdout if binary else r.stdout.decode()


def shell(command, **kw):
    return adb("shell", command, **kw)


def wait(what, test, seconds=90):
    end = time.time() + seconds
    while time.time() < end:
        found = test()
        if found:
            print("ok   " + what, flush=True)
            return found
        time.sleep(2)
    shot("failure")
    print(adb("logcat", "-d", "-s", "Recorder:*", "AndroidRuntime:E", "python.stderr:*", "ActivityManager:W")[-6000:])
    raise SystemExit("FAILED: " + what)


def root():
    """Restarting the phone's debug service cuts the connection for a moment, so ask until it has happened."""
    def is_root():
        adb("root", check=False)
        return shell("id -u", check=False).strip() == "0"
    wait("root access", is_root)


def screen():
    """Every visible text with the middle of its box."""
    shell("uiautomator dump /sdcard/ui.xml", check=False)
    try:
        nodes = ET.fromstring(shell("cat /sdcard/ui.xml", check=False)).iter("node")
    except ET.ParseError:
        return {}
    found = {}
    for n in nodes:
        a, b, c, d = map(int, re.findall(r"\d+", n.get("bounds")))
        if n.get("text"):
            found.setdefault(n.get("text"), ((a + c) // 2, (b + d) // 2))
    return found


def tap(text, scroll=False):
    def visible():
        at = {k.lower(): v for k, v in screen().items()}.get(text.lower())
        if at is None and scroll:
            shell("input swipe 500 1300 500 700 300")
        return at
    x, y = wait("see '%s'" % text, visible)
    shell("input tap %d %d" % (x, y))


def shot(name):
    (SHOTS / (name + ".png")).write_bytes(adb("exec-out", "screencap", "-p", binary=True))


def passes():
    """How many passes the phone has saved, and how many contracts the last one had."""
    with tempfile.TemporaryDirectory() as d:
        for f in ("market.sqlite", "market.sqlite-wal"):
            data = adb("exec-out", "cat /data/data/%s/databases/%s 2>/dev/null" % (APP, f), check=False, binary=True)
            (Path(d) / f).write_bytes(data)
        db = sqlite3.connect(str(Path(d) / "market.sqlite"))
        try:
            rows = db.execute("SELECT ts, count(*) FROM snapshots GROUP BY ts ORDER BY ts").fetchall()
        except sqlite3.Error:
            return 0, 0
        finally:
            db.close()
        return len(rows), rows[-1][1] if rows else 0


def grew(before):
    return lambda: passes()[0] > before


def pid():
    return shell("pidof " + APP, check=False).strip()


def next_alarm():
    """Move the clock to just before the next ten-minute slot, instead of waiting for it."""
    now = int(shell("date +%s"))
    target = (now - 60) // SLOT * SLOT + SLOT + 60 - 8
    if target > now:
        shell("cmd alarm set-time %d" % (target * 1000))


def run(apk):
    root()
    adb("uninstall", APP, check=False)
    adb("install", apk)
    shell("settings put global auto_time 0")
    shell("am start -W -n %s/.MainActivity" % APP)
    wait("first screen", lambda: "Not recording" in screen())
    time.sleep(3)
    shot("1-first-start")
    shell("pm grant %s android.permission.POST_NOTIFICATIONS" % APP)
    tap("Start recording")
    wait("the first pass saves all 24 contracts", lambda: passes()[1] == 24)
    wait("status shows the pass", lambda: any("24 coins" in t for t in screen()))
    shot("2-recording")
    tap("Allow background use")
    tap("Allow")
    wait("battery saving no longer applies", lambda: APP in shell("dumpsys deviceidle whitelist"))
    shell("input keyevent HOME")

    n = passes()[0]
    shell("dumpsys battery unplug")
    shell("input keyevent SLEEP")
    wait("deep sleep", lambda: "deep idle mode" in shell("dumpsys deviceidle force-idle deep"))
    next_alarm()
    wait("records during deep sleep", grew(n))
    shell("dumpsys deviceidle unforce")
    shell("dumpsys battery reset")
    shell("input keyevent WAKEUP")
    shell("wm dismiss-keyguard")

    n, old = passes()[0], pid()
    shell("kill -9 " + old)
    next_alarm()
    wait("records again after Android kills the app", grew(n))
    assert pid() != old

    n = passes()[0]
    adb("install", "-r", apk)
    wait("records again after an update, without opening the app", grew(n))

    n = passes()[0]
    boot = "cat /proc/sys/kernel/random/boot_id"
    before = shell(boot).strip()
    adb("reboot")  # returns before the phone goes down, so look for a new boot, not just a finished one
    wait("restarted", lambda: shell(boot, check=False).strip() not in ("", before)
         and shell("getprop sys.boot_completed", check=False).strip() == "1", 240)
    root()
    wait("records again after a restart, without opening the app", grew(n), 240)
    shell("input keyevent WAKEUP")
    shell("wm dismiss-keyguard")
    shell("cmd statusbar expand-notifications")
    time.sleep(3)
    shot("3-notification")
    shell("cmd statusbar collapse")

    shell("cmd uimode night yes")
    shell("am start -W -n %s/.MainActivity" % APP)
    time.sleep(3)
    shot("4-dark")
    tap("Save a copy", scroll=True)
    wait("Android asks where to save", lambda: any(t.startswith("recording-") for t in screen()))
    tap("Save")
    found = wait("the copy is saved", lambda: shell("ls /sdcard/Download/recording-*.gz", check=False).strip())
    time.sleep(3)
    n = passes()[0]
    with tempfile.TemporaryDirectory() as d:
        adb("pull", found, d + "/copy.gz")
        assert cryptonian(["--db", d + "/pc.sqlite", "import", d + "/copy.gz"]) == 0
        rows = sqlite3.connect(d + "/pc.sqlite").execute("SELECT count(*) FROM snapshots").fetchone()[0]
    assert rows in (24 * n, 24 * (n - 1)), (rows, n)
    print("ok   the copy imports on a computer: %d quotes" % rows)

    shell("cmd uimode night no")
    shell("cmd locale set-app-locales %s --locales ro" % APP)
    shell("am start -W -n %s/.MainActivity" % APP)
    wait("Romanian", lambda: "Se înregistrează" in screen())
    shot("5-romanian")
    shell("input swipe 500 1500 500 300 300")
    time.sleep(1)
    shot("6-romanian-bottom")
    shell("cmd locale set-app-locales %s --locales en" % APP)
    shell("am start -W -n %s/.MainActivity" % APP)
    wait("English", lambda: "Recording" in screen())
    shell("input swipe 500 700 500 1700 200")
    tap("Stop recording")
    wait("asks before stopping", lambda: "KEEP RECORDING" in screen())  # Android writes dialog buttons in capitals
    shot("7-stop")
    tap("Stop recording")
    wait("stops", lambda: "ServiceRecord" not in shell("dumpsys activity services " + APP))
    n = passes()[0]
    next_alarm()
    time.sleep(25)
    assert passes()[0] == n, "it kept recording after it was stopped"
    print("ok   stays stopped")
    assert "FATAL EXCEPTION" not in adb("logcat", "-d", "-b", "crash"), adb("logcat", "-d", "-b", "crash")


if __name__ == "__main__":
    SHOTS = Path(sys.argv[2])
    SHOTS.mkdir(parents=True, exist_ok=True)
    run(sys.argv[1])
    print("PASSED")

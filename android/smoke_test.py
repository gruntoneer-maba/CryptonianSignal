"""Drives the debug app on an emulator: python android/smoke_test.py OLD_APK APP_APK SCREENSHOT_FOLDER

OLD_APK is the version on the owner's phone. The new one is installed over it, and must keep the recording and the settings.

It uses the real Coinbase API. This repository is public and Coinbase's data is not ours to publish, so it prints counts
only, and its screenshots show only plain words: everything else is painted over, unless the prices are made up. It needs Pillow for that, and cryptography to open a backup. The emulator needs root (no Play Store image).
"""
import hashlib
import io
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from cryptonian.cli import main as cryptonian  # noqa: E402
from cryptonian.selfcheck import fingerprint  # noqa: E402

APP = "ie.cybercorvus.cryptoniansignal"
SLOT = 600
DATA = re.compile(r"\d|%|,.*:|candles|lumânări|chart|Grafic|Trending|Ranging|Stressed|În trend|Laterală|Tensionată|green|red|verde|roșu")  # may hold market data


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
    print(adb("logcat", "-d", "-s", "Recorder:*", "Fast:*", "AndroidRuntime:E", "Engine:*", "Capacitor*:W", "chromium:W", "python.stderr:*", "ActivityManager:W")[-6000:])
    raise SystemExit("FAILED: " + what)


def root():
    """Restarting the phone's debug service cuts the connection for a moment, so ask until it has happened."""
    def is_root():
        adb("root", check=False)
        return shell("id -u", check=False).strip() == "0"
    wait("root access", is_root)


def nodes():
    """Every visible text with its box."""
    said = shell("rm -f /sdcard/ui.xml; uiautomator dump /sdcard/ui.xml 2>&1", check=False)      # never read an older screen
    if "dumped to" not in said:
        print("     no reading of the screen: " + said.strip()[:120], flush=True)
    try:
        found = ET.fromstring(shell("cat /sdcard/ui.xml", check=False)).iter("node")
    except ET.ParseError:
        return []
    out = []
    for n in found:
        a, b, c, d = map(int, re.findall(r"\d+", n.get("bounds")))
        out += [(t, (a, b, c, d)) for t in (n.get("text"), n.get("content-desc")) if t and c > a and d > b]
    return out


def screen():
    """Every visible text with the middle of its box."""
    found = {}
    for t, (a, b, c, d) in nodes():
        found.setdefault(t, ((a + c) // 2, (b + d) // 2))
    if "System UI isn't responding" in found and "Wait" in found:       # the emulator's own bar at the top, not the app
        print("     the phone's System UI was busy, waiting for it", flush=True)
        shell("input tap %d %d" % found["Wait"])
        return {}
    return found


def shows(text):
    return lambda: any(text.lower() in t.lower() for t in screen())


def scroll(up=False):
    shell("input swipe 500 %d 500 %d 400" % ((800, 1500) if up else (1500, 800)))
    time.sleep(1)


def tap(text, scrolling=False):
    """Tap the text, or the first one that begins with it. What lies under the menu at the bottom doesn't count as visible."""
    def visible():
        at = {k.lower(): v for k, v in screen().items()}
        found = at.get(text.lower()) or next((v for k, v in at.items() if k.startswith(text.lower())), None)
        if scrolling and (found is None or not 200 < found[1] < 2050):
            scroll()
            return None
        return found
    x, y = wait("see '%s'" % text, visible)
    shell("input tap %d %d" % (x, y))


def menu(text, item):
    """Open a page from the menu at the bottom, then tap an item on it. A phone that is still busy can swallow the first tap,
    and tapping the menu again changes nothing."""
    tap(text)

    def there():
        if any(t.lower().startswith(item.lower()) for t in screen()):
            return True
        at = screen().get(text)
        if at:
            shell("input tap %d %d" % at)
        return False
    wait("'%s' opens" % text, there)
    tap(item)


def shot(name):
    """A screenshot without market data. Made-up prices may stay."""
    raw = adb("exec-out", "screencap", "-p", binary=True)
    boxes = nodes()
    image = Image.open(io.BytesIO(raw)).convert("RGB")
    if not any(mark in t for t, _ in boxes for mark in ("Random numbers", "Numere aleatorii")):
        hidden = Image.new("RGB", image.size, "#8899aa")
        words = [box for t, box in boxes if not DATA.search(t)]
        data = [box for t, box in boxes if DATA.search(t)]
        for box in sorted(words, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]), reverse=True):
            if (box[2] - box[0]) * (box[3] - box[1]) < 200_000:     # a larger box is a whole panel, not a word
                hidden.paste(image.crop(box), box[:2])
        for box in data:
            hidden.paste("#8899aa", box)
        image = hidden
    image.save(SHOTS / (name + ".png"))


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


def log(text):
    return lambda: text in adb("logcat", "-d", "-s", "Recorder:*", "Engine:*")


def desk(query):
    """Ask the app's own database, for counts only."""
    with tempfile.TemporaryDirectory() as d:
        for f in ("signals.sqlite", "signals.sqlite-wal"):
            (Path(d) / f).write_bytes(adb("exec-out", "cat /data/data/%s/databases/%s 2>/dev/null" % (APP, f), check=False, binary=True))
        db = sqlite3.connect(str(Path(d) / "signals.sqlite"))
        try:
            return (db.execute(query).fetchone() or [None])[0]
        except sqlite3.Error:
            return 0
        finally:
            db.close()


def watched(name):
    """One figure of the live watch on spot prices."""
    return json.loads(desk("SELECT value FROM kv WHERE key='%s'" % name) or "null") or {}


def received():
    """Bytes that reached the phone over any network."""
    return sum(int(line.split()[1]) for line in shell("cat /proc/net/dev").splitlines() if ":" in line and not line.strip().startswith("lo:"))


def practice_in_deep_sleep():
    """How long an alert takes when the phone sleeps as deeply as Android allows."""
    tap("Send a practice alert", scrolling=True)
    wait("a practice alert is planned", lambda: watched("fast.practice").get("at"))
    planned = watched("fast.practice")["at"]
    shell("input keyevent HOME")
    shell("dumpsys battery unplug")
    shell("input keyevent SLEEP")
    wait("deep sleep", lambda: "deep idle mode" in shell("dumpsys deviceidle force-idle deep"), 40)
    began, bytes_before = time.time(), received()
    wait("the practice alert arrives in deep sleep", lambda: watched("fast.practice").get("at") == planned and "delay" in watched("fast.practice"), 150)
    time.sleep(max(0, 60 - (time.time() - began)))
    p, used = watched("fast.practice"), (received() - bytes_before) / (time.time() - began) * 86_400 / 1e6
    print("     the alert took %.2f seconds, phone state %d (2 is deep sleep). Data for the whole phone: about %.0f MB a day" % (p["delay"], p["asleep"], used), flush=True)
    assert p["asleep"] == 2, p
    assert "Practice spike alert" in shell("dumpsys notification --noredact")


def keyboard():
    return "mInputShown=true" in shell("dumpsys input_method")


def write(label, text):
    """Type into the box under this label, then put the keyboard away."""
    tap(label, scrolling=True)
    time.sleep(1)
    shell("input keycombination 113 29; input keyevent 67")      # select all, delete
    for i in range(0, len(text), 60):
        shell("input text '%s'" % text[i:i + 60].replace(" ", "%s"))
    if keyboard():                                               # without a keyboard, "back" would leave the screen
        shell("input keyevent BACK")
        wait("the keyboard is gone", lambda: not keyboard())
    time.sleep(1)                                                # the menu moves back to the bottom


def kept():
    """The names and values that the app stores for its background work."""
    return shell("cat /data/data/%s/shared_prefs/settings.xml" % APP)


def random_key():
    """A key in the form that Coinbase gives. It belongs to nobody."""
    made = subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout"], capture_output=True, check=True).stdout.decode()
    return "organizations/%s/apiKeys/%s %s" % (uuid.uuid4(), uuid.uuid4(), made.strip().replace("\n", " "))


def opened(file, password):
    """What is inside a backup, worked out here without the app's own code."""
    assert file[:9] == b"CSBACKUP\x01", file[:9]
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), file[13:29], int.from_bytes(file[9:13], "big"))
    return json.loads(AESGCM(key).decrypt(file[29:41], file[41:], file[:41]))


def weekly_backup():
    password, folder = "parola-de-proba-27", "/sdcard/Documents"
    write("Choose a password", password)
    write("The same password again", password)
    tap("Choose folder and turn on", scrolling=True)
    tap("Use this folder")
    tap("Allow")
    found = wait("the first weekly backup is written at once", lambda: shell("ls %s/*weekly*.csbackup" % folder, check=False).strip())
    wait("the folder is shown", shows("Back up there now"))
    with tempfile.TemporaryDirectory() as d:
        adb("pull", found, d + "/weekly")
        inside = opened(Path(d + "/weekly").read_bytes(), password)
    assert inside["manifest"]["app"] == APP and json.loads(inside["text"])["schema"] == 1, inside["manifest"]
    assert password not in kept(), "the phone must not keep the password"
    print("ok   the weekly backup opens on a computer with the password")
    shell("rm -rf {0} && touch {0}".format(folder))
    tap("Back up there now", scrolling=True)
    wait("a lost folder is told, not hidden", shows("can't be reached any more"))
    shell("rm {0} && mkdir {0}".format(folder))


def start():
    shell("am start -W -n %s/.MainActivity" % APP)


def run(old_apk, apk):
    root()
    adb("uninstall", APP, check=False)
    adb("install", old_apk)
    shell("settings put global auto_time 0")
    start()
    wait("the old version starts", shows("It mostly says stand aside"))
    shell("pm grant %s android.permission.POST_NOTIFICATIONS" % APP)
    tap("Skip")
    menu("More", "Settings")
    tap("Start recording")
    wait("the old version saves all 24 contracts", lambda: passes()[1] == 24)
    shell("input keyevent HOME")

    n = passes()[0]
    adb("install", "-r", apk)
    wait("after the update it goes on recording by itself, and the old quotes are still there", grew(n))
    wait("it looks for signals after recording", log("look finished"), 240)
    wait("candles of all 24 coins are stored", lambda: desk("SELECT count(DISTINCT product) FROM candles") == 24, 60)

    start()
    wait("the settings survive the update, so there is no introduction", shows("No strategy has passed its test yet"))
    tap("Help")
    tap("Show the introduction again", scrolling=True)
    wait("the introduction", shows("It mostly says stand aside"))
    time.sleep(2)
    shot("01-welcome")
    tap("Next")
    tap("Next")
    tap("Allow background use")
    tap("Allow")
    wait("battery saving no longer applies", lambda: APP in shell("dumpsys deviceidle whitelist"))
    tap("Start")
    wait("the introduction ends where it was opened", shows("Search the manual"))
    tap("Today")
    wait("the Today screen stands aside", shows("No strategy has passed its test yet"))
    time.sleep(3)
    pace = re.findall(r"pace: [^\"]*pictures[^\"]*?(?:fine|moves)", adb("logcat", "-d"))
    print("     moving graphics, " + (pace[-1] if pace else "no pace measured"), flush=True)
    shot("02-today")
    assert desk("SELECT count(*) FROM signals") == 0, "there must be no signal before a strategy has passed"
    tap("Signals")
    wait("the futures tab stands aside", shows("Path to a signal"))
    tap("Spot")
    wait("the spot tab stands aside and names no spike as a signal", shows("No way of trading spot coins has passed a test yet"))
    shot("02-signals")
    tap("Spot coins and their costs")
    wait("a card on the spot tab opens the spot coins", shows("break even"))
    shell("input keyevent BACK")
    wait("the back button returns to the signals", shows("No way of trading spot coins has passed a test yet"))
    tap("Market")
    wait("the market screen lists coins", shows("ETH"))
    time.sleep(1)
    shot("03-market")
    tap("BTC")
    wait("a coin opens", shows("Open interest"))
    shot("04-coin")
    shell("input keyevent BACK")
    wait("the back button returns to the market", shows("Other coins"))

    tap("Spot")
    wait("spot coins are listed with their costs", shows("break even"))
    print("     %d spot coins, %d with a known cost" % (len(watched("spot.list")["coins"]), len(watched("spot.costs"))), flush=True)
    shot("04-spot")
    everything, listed = watched("spot.all")["coins"], {c["coin"] for c in watched("spot.list")["coins"]}
    thin = next(c for c in reversed(everything) if c[0] not in listed and len(c[0]) > 3)
    print("     %d coins trade in dollars, watched or not" % len(everything), flush=True)
    tap("Find a coin")
    wait("the search lists coins", shows("Most traded"))
    write("Name or short name", thin[0])
    shot("04-search")
    tap("Thinly traded")
    wait("a coin that is not watched opens, with a warning", shows("Thinly traded, not watched"))
    tap("Check before I buy", scrolling=True)
    wait("the check reads the order book from Coinbase and shows the costs", shows("What it costs"))
    wait("amounts are in euros, at a rate the phone read from Coinbase", lambda: any("€" in t for t in screen()) and not shows("There is no euro rate yet")())
    shot("04-check")
    shell("input keyevent BACK")
    wait("the back button returns to the coin", shows("Thinly traded, not watched"))
    tap("I'm tempted to buy", scrolling=True)
    wait("one tap notes an urge", lambda: shows("Urge noted")() and desk("SELECT count(*) FROM urges") == 1)
    shell("input keyevent BACK")
    wait("and to the search", shows("Most traded"))
    shell("input keyevent BACK")
    wait("and then to the spot coins", shows("break even"))
    tap("Ideas")
    wait("the ideas say that they are not signals", shows("Ideas, not signals"))
    wait("the picks are followed on paper from their first price", lambda: sum(p["start"] is not None and p["price"] is not None for p in watched("ideas.paper").values()) >= 5, 300)
    shot("04-ideas")
    tap("Starknet", scrolling=True)
    wait("an idea names the strongest argument against it", shows("The strongest argument against it"))
    shot("04-idea")
    shell("input keyevent BACK")
    wait("the back button returns to the ideas", shows("Ideas, not signals"))
    tap("Spot")
    tap("Unusual volume")
    began = time.time()
    wait("the volume screen says that it is news", shows("Volume on its own has not been tested"))
    wait("the last five minutes of every coin are read", lambda: watched("bursts").get("ts") and not shows("Asking Coinbase")())
    wait("the list appears by itself", shows("Unusually large now"))
    print("     coins read: %d, not read: %d, in %.0f seconds. %s" % (len(watched("bursts")["rows"]), watched("bursts")["missed"], time.time() - began,
                                                                  desk("SELECT product || ': ' || detail FROM incidents WHERE code='VOLUME_NOT_READ' ORDER BY ts DESC LIMIT 1") or "No error"), flush=True)
    assert len(watched("bursts")["rows"]) > 20 and watched("bursts")["missed"] < 5
    shell("input keyevent BACK")
    tap("Spike alerts")
    wait("the spike screen says that it is news", shows("not a buy signal"))
    tap("Tells you when", scrolling=True)
    wait("live prices arrive", lambda: watched("fast").get("coins", 0) > 20)
    wait("the screen shows by itself that they arrive, although the phone's clock is wrong", lambda: shows("Last live price")() and not shows("Connecting")(), 60)
    shot("04-spikes")
    practice_in_deep_sleep()
    n = passes()[0]
    next_alarm()
    wait("records during deep sleep, beside the live watch", grew(n))
    shell("dumpsys deviceidle unforce")
    shell("dumpsys battery reset")
    shell("input keyevent WAKEUP")
    shell("wm dismiss-keyguard")
    shell("cmd statusbar expand-notifications")
    tap("Practice spike alert")
    wait("a tapped alert opens the spike screen", shows("The phone was in deep sleep"))
    shot("04-practice")

    menu("More", "Settings")
    tap("Send a test notification", scrolling=True)
    wait("a test alert arrives", lambda: "Test alert" in shell("dumpsys notification --noredact"))
    write("Your email address", "nobody@example.com")
    write("API key, starts with re_", "re_smoketest")
    tap("Save and send a test email", scrolling=True)
    wait("the email key is saved and can be opened again", shows("A key is saved"))
    assert "mail_key" in kept() and "re_smoketest" not in kept(), "the email key must be stored encrypted"
    tap("Turn off email", scrolling=True)
    wait("the email key is deleted", lambda: "mail_key" not in kept())
    tap("Run the check", scrolling=True)
    wait("the engine check finishes", shows("Identical: "), 240)
    found = fingerprint()
    assert any(found["fingerprint"][:16] in t for t in screen()), "the phone's fingerprint differs from this computer's"
    print("ok   the phone and this computer agree on %d signals and %d trades" % (found["signals"], found["trades"]))
    shot("05-check")

    menu("More", "Coinbase account")
    write("Or paste the key name", "nonsense")
    tap("Check and use this key", scrolling=True)
    wait("nonsense is not a key", shows("no complete Coinbase key"))
    write("Or paste the key name", random_key())
    tap("Check and use this key", scrolling=True)
    wait("the phone signs with a key, and Coinbase itself says that it doesn't know it", shows("Coinbase does not accept this key"))
    shot("05-key-refused")
    assert "coinbase_key" not in kept() and desk("SELECT count(*) FROM kv WHERE key='account'") == 0, "a refused key must not be kept"
    shell("input keyevent HOME")

    n, old = passes()[0], pid()
    heard = watched("fast")["last"]
    shell("kill -9 " + old)
    next_alarm()
    wait("records again after Android kills the app", grew(n))
    assert pid() != old
    wait("and follows the spot prices again", lambda: watched("fast")["last"] > heard + 5)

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
    shot("06-notification")
    shell("cmd statusbar collapse")

    shell("cmd uimode night yes")
    shell("settings put global animator_duration_scale 0")      # "Remove animations" in the phone's settings: the first screen must stand still
    start()
    wait("the dark screen", shows("Stand aside"))
    shot("07-dark")
    menu("More", "Settings")
    tap("Save a copy of the recording", scrolling=True)
    wait("Android asks where to save", shows("recording-"))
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

    weekly_backup()

    shell("cmd uimode night no")
    for _ in range(10):
        scroll(up=True)
    tap("Română", scrolling=True)
    wait("Romanian", shows("Limbă și aspect"))
    tap("Prețuri inventate", scrolling=True)
    tap("Astăzi") if shows("Astăzi")() else None
    wait("made-up prices are labelled", shows("Numere aleatorii"), 120)
    time.sleep(5)
    shot("08-made-up")
    for part in range(1, 6):
        shell("input swipe 500 1800 500 400 700")
        time.sleep(2)
        shot("08-made-up-%d" % part)
    for _ in range(8):
        shell("input swipe 500 500 500 1900 200")
    tap("Înapoi la datele reale")
    wait("real data stands aside", shows("Nicio strategie"))
    shot("09-romanian")
    menu("Mai mult", "Setări")
    tap("Oprește înregistrarea", scrolling=True)
    wait("asks before stopping", shows("Continuă înregistrarea"))
    shot("10-stop")
    tap("Oprește înregistrarea")
    services = lambda: re.findall(r"ServiceRecord\{.*", shell("dumpsys activity services " + APP))
    time.sleep(5)
    print("services left: %s" % services(), flush=True)  # the browser inside the app may have its own
    wait("stops", lambda: not any("RecorderService" in s for s in services()))
    n = passes()[0]
    next_alarm()
    time.sleep(25)
    assert passes()[0] == n, "it kept recording after it was stopped"
    print("ok   stays stopped")
    heard = watched("fast")["last"]
    time.sleep(35)
    assert watched("fast")["last"] == heard, "the live watch went on after recording was stopped"
    assert "FATAL EXCEPTION" not in adb("logcat", "-d", "-b", "crash"), adb("logcat", "-d", "-b", "crash")


if __name__ == "__main__":
    SHOTS = Path(sys.argv[3])
    SHOTS.mkdir(parents=True, exist_ok=True)
    run(sys.argv[1], sys.argv[2])
    print("PASSED")

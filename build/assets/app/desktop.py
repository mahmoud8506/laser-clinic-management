# -*- coding: utf-8 -*-
"""مشغّل نسخة الويندوز: يشغّل البرنامج على الجهاز نفسه ويفتحه في نافذة كبيرة.

Windows launcher for the Candles Clinics desktop build: starts the Flask program
on 127.0.0.1 only, opens it in a Chromium app window (Edge, else Chrome, else the
default browser), and stops the server after a long idle period.
"""
import os, sys, time, socket, threading, subprocess, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR = os.path.join(HERE, "vendor")
for _p in (VENDOR, HERE):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)
os.chdir(HERE)

PORT = int(os.environ.get("CANDLES_PORT", "5055"))
HOST = "127.0.0.1"
IDLE_MINUTES = 45
LOG = os.path.join(HERE, "desktop.log")
LAST = [time.time()]


def _log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write("%s  %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def _fail(text):
    _log("FAIL " + text)
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "عيادات كاندلز", 0x10)
    except Exception:
        try:
            print(text)
        except Exception:
            pass


def port_open(host, port):
    s = socket.socket()
    s.settimeout(0.4)
    try:
        s.connect((host, port))
        return True
    except Exception:
        return False
    finally:
        s.close()


def open_window(url):
    size = "--window-size=1500,940"
    profile = os.path.join(os.environ.get("LOCALAPPDATA") or HERE, "CandlesClinics", "window")
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    lad = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(lad, "Google", "Chrome", "Application", "chrome.exe"),
    ]
    for exe in candidates:
        if exe and os.path.isfile(exe):
            try:
                subprocess.Popen([exe, "--app=" + url, size, "--user-data-dir=" + profile,
                                  "--no-first-run", "--no-default-browser-check",
                                  "--disable-features=Translate"])
                _log("opened app window with " + exe)
                return
            except Exception as exc:
                _log("app window failed with %s: %s" % (exe, exc))
    import webbrowser
    webbrowser.open(url)
    _log("opened default browser")


def main():
    if port_open(HOST, PORT):
        open_window("http://%s:%d/login" % (HOST, PORT))
        return

    try:
        import app as clinic
    except Exception:
        _fail("البرنامج مش قادر يبدأ.\n\n" + traceback.format_exc()[-1200:])
        return

    @clinic.app.after_request
    def _touch(response):
        LAST[0] = time.time()
        return response

    worker = getattr(clinic, "backup_worker", None)
    if callable(worker):
        threading.Thread(target=worker, daemon=True).start()

    def watchdog():
        while True:
            time.sleep(60)
            if time.time() - LAST[0] > IDLE_MINUTES * 60:
                _log("idle %d minutes, stopping" % IDLE_MINUTES)
                os._exit(0)

    threading.Thread(target=watchdog, daemon=True).start()

    def run():
        try:
            clinic.app.run(host=HOST, port=PORT, debug=False, threaded=True, use_reloader=False)
        except Exception:
            _fail("البرنامج وقف.\n\n" + traceback.format_exc()[-1200:])

    t = threading.Thread(target=run, daemon=True)
    t.start()

    url = "http://%s:%d/login" % (HOST, PORT)
    for _ in range(120):
        time.sleep(0.25)
        if port_open(HOST, PORT):
            break
    if not port_open(HOST, PORT):
        _fail("البرنامج مفتوح بالفعل في نافذة تانية، أو المنفذ %d محجوز على الجهاز." % PORT)
        return
    open_window(url)
    while t.is_alive():
        time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        _fail(traceback.format_exc()[-1200:])

# -*- coding: utf-8 -*-
"""مشغّل نسخة الويندوز (exe) — يشغّل البرنامج على الكمبيوتر ويفتحه في المتصفح.

- السيرفر بيشتغل على 127.0.0.1 بس، إلا لو «الوصول من الموبايل» متشغّل،
  ساعتها بيفتح على شبكة العيادة (0.0.0.0) كمان.
- قاعدة البيانات في مجلد instance جنب الملف التنفيذي.
- أول ما السيرفر يجهز، بيفتح المتصفح لوحده على البرنامج.
- لو البرنامج شغّال بالفعل، بيفتح المتصفح على النسخة الشغالة بدل ما يفتح نسخة تانية.
- أي خطأ بيتكتب في instance\\desktop.log، ولو مفيش نافذة أوامر بيظهر في رسالة.
"""
import os
import sys
import time
import socket
import threading
import traceback
import webbrowser

FROZEN = bool(getattr(sys, 'frozen', False))
HERE = os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__))
PORT = int(os.environ.get('CANDLES_PORT') or 5055)
URL = 'http://127.0.0.1:%d/' % PORT
_LOG = None


def instance_dir():
    d = os.path.join(HERE, 'instance')
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def log_path():
    return os.path.join(instance_dir(), 'desktop.log')


def _log(msg):
    try:
        with open(log_path(), 'a', encoding='utf-8') as fh:
            fh.write('%s  %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), msg))
    except Exception:
        pass


def _ensure_streams():
    """في نسخة --windowed مفيش stdout/stderr، وprint/flask بيكتبوا فيهم."""
    try:
        if sys.stdout is None or sys.stderr is None:
            fh = open(log_path(), 'a', encoding='utf-8', buffering=1)
            if sys.stdout is None:
                sys.stdout = fh
            if sys.stderr is None:
                sys.stderr = fh
    except Exception:
        pass


def _say(msg):
    try:
        print(msg)
    except Exception:
        _log(msg)


def _fail(msg):
    _log('FATAL: %s' % msg)
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror('عيادات كاندلز', msg + '\n\nالتفاصيل في:\n' + log_path())
        r.destroy()
    except Exception:
        pass


def mobile_on():
    return os.path.exists(os.path.join(instance_dir(), 'mobile.cfg'))


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('8.8.8.8', 80))
        return s.getsockname()[0]
    except Exception:
        return '127.0.0.1'
    finally:
        s.close()


def _port_busy():
    try:
        c = socket.create_connection(('127.0.0.1', PORT), timeout=0.5)
        c.close()
        return True
    except Exception:
        return False


def _open_when_ready(timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        if _port_busy():
            break
        time.sleep(0.4)
    try:
        webbrowser.open(URL)
    except Exception:
        _log('browser open failed: %s' % traceback.format_exc())


def main():
    os.chdir(HERE)
    _ensure_streams()
    os.environ.setdefault('CANDLES_DB_DIR', instance_dir())
    os.environ.setdefault('CANDLES_PORT', str(PORT))
    _log('start: frozen=%s here=%s' % (FROZEN, HERE))

    # البرنامج شغّال خلاص؟ افتح المتصفح عليه واطلع.
    if _port_busy():
        _log('already running on port %d' % PORT)
        webbrowser.open(URL)
        return

    import db as DB
    import app as APP

    DB.init()
    try:
        threading.Thread(target=APP.backup_worker, daemon=True).start()
    except Exception:
        _log('backup worker: %s' % traceback.format_exc())

    host = '0.0.0.0' if mobile_on() else '127.0.0.1'
    _say('Candles Clinics — %s' % URL)
    _say('db: %s' % DB.DB_PATH)
    if host == '0.0.0.0':
        _say('mobile: http://%s:%d/' % (lan_ip(), PORT))
    _log('serving on %s:%d, db=%s' % (host, PORT, DB.DB_PATH))

    threading.Thread(target=_open_when_ready, daemon=True).start()
    APP.app.run(host=host, port=PORT, debug=False, threaded=True, use_reloader=False)


if __name__ == '__main__':
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        _log('fatal: %s' % traceback.format_exc())
        _fail('البرنامج مش قادر يشتغل.')
        raise

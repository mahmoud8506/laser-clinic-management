# -*- coding: utf-8 -*-
"""ترحيل 7.15 — الصفحة التعريفية (إضافي بحت).

بيشتغل كده:
    python migrate_landing.py            # نسخة احتياطية + تنفيذ
    python migrate_landing.py --dry-run  # يقول هيعمل إيه من غير تنفيذ

مبيمسحش ومبيغيّرش أي جدول أو عمود موجود — بس بيعمل جدولين جداد لو مش موجودين،
وبيحط صفوف البداية لو الجداول فاضية (INSERT OR IGNORE).
"""
import os, shutil, sqlite3, sys, datetime

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, 'clinic.db')
SQL = os.path.join(BASE, 'migrations', 'landing_7.15.sql')
BACKUP_DIR = os.path.join(BASE, 'backups')


def main():
    dry = '--dry-run' in sys.argv
    if not os.path.exists(DB):
        print('مفيش قاعدة بيانات على المسار:', DB)
        return 1
    if not os.path.exists(SQL):
        print('مفيش ملف الترحيل:', SQL)
        return 1

    sql = open(SQL, encoding='utf-8').read()
    print('قاعدة البيانات:', DB)
    print('ملف الترحيل  :', SQL)

    if dry:
        con = sqlite3.connect(DB)
        have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for t in ('landing_templates', 'landing_images'):
            print(('موجود بالفعل: ' if t in have else 'هيتعمل جديد: ') + t)
        con.close()
        print('dry-run — مفيش أي تغيير اتنفذ.')
        return 0

    # 1) نسخة احتياطية قبل أي حاجة
    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    bak = os.path.join(BACKUP_DIR, 'clinic-before-landing-%s.db' % ts)
    shutil.copy2(DB, bak)
    print('نسخة احتياطية:', bak, '(', round(os.path.getsize(bak) / 1048576, 2), 'م.ب )')

    # 2) التنفيذ
    con = sqlite3.connect(DB)
    before = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.executescript(sql)
    con.commit()
    after = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    tpl = con.execute("SELECT COUNT(*) FROM landing_templates").fetchone()[0]
    img = con.execute("SELECT COUNT(*) FROM landing_images").fetchone()[0]
    con.close()

    print('جداول جديدة:', ', '.join(sorted(after - before)) or 'مفيش (كانت موجودة)')
    print('قوالب في المكتبة:', tpl, '· صور:', img)
    print('تم. مفيش أي جدول أو عمود قديم اتغيّر.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

# -*- coding: utf-8 -*-
"""زرع بيانات الصفحة التعريفية الحقيقية في جدول settings.

بيشتغل كده:
    python seed_landing_settings.py            # نسخة احتياطية + كتابة القيم
    python seed_landing_settings.py --dry-run  # يعرض القيم قبل/بعد من غير كتابة

مبيلمسش أي جدول تاني، ومبيمسحش أي إعداد. بيحدّث المفاتيح دي بس (INSERT أو UPDATE).
"""
import os, shutil, sqlite3, sys, datetime

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, 'clinic.db')
BACKUP_DIR = os.path.join(BASE, 'backups')

# القيم الحقيقية للعيادة
VALUES = [
    ('center_phones', '01556551107, 01015299694, 0502165111'),
    ('center_phone', '01556551107'),
    ('whatsapp', '01556551107'),
    ('center_address', 'المنصورة - حي الجامعة - أعلى وكالة أبو رية - الدور الثاني'),
    ('center_city', 'المنصورة'),
    ('landing_whatsapp', '01556551107'),
    ('landing_instagram', 'https://www.instagram.com/candlesclinics'),
    ('landing_facebook', 'https://www.facebook.com/profile.php?id=1236417479551204'),
    ('landing_brand', 'Candles Clinics'),
    ('landing_headline_pre', 'جمالك يبدأ من '),
    ('landing_stat_rating', '4.9'),
    ('landing_template', 'champagne'),
    ('landing_blurb', 'بشرتك تستاهل عناية حقيقية. ليزر وجلدية وتغذية علاجية بأحدث الأجهزة، '
                      'وفريق طبي بيسمعك قبل ما يوصف — في مكان هادي وخصوصية كاملة.'),
]

# مدة ظهور كل قالب مناسبات (تواريخ 2027 الفلكية لمصر — تتأكد من دار الإفتاء وتتحدث كل سنة)
# التاريخ بصيغة YYYY-MM-DD لسنة محددة، أو MM-DD لو ثابت كل سنة.
TEMPLATE_WINDOWS = [
    ('newyear', '12-25', '01-07', 'رأس السنة (ثابت كل سنة)'),
    ('ramadan', '2027-02-08', '2027-03-08', 'رمضان 1448'),
    ('fitr', '2027-03-09', '2027-03-11', 'عيد الفطر 1448'),
    ('sham', '2027-05-02', '2027-05-03', 'شم النسيم 2027'),
    ('adha', '2027-05-16', '2027-05-18', 'عيد الأضحى 1448'),
    ('mawlid', '2027-08-14', '2027-08-15', 'المولد النبوي 1449'),
    ('women', '03-08', '03-08', 'يوم المرأة (ثابت كل سنة)'),
    ('mother', '03-21', '03-21', 'عيد الأم (ثابت كل سنة)'),
]


def main():
    dry = '--dry-run' in sys.argv
    if not os.path.exists(DB):
        print('مفيش قاعدة بيانات على المسار:', DB)
        return 1
    con = sqlite3.connect(DB)
    print('قاعدة البيانات:', DB)
    print('')

    for key, val in VALUES:
        row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        old = row[0] if row else '(مش موجود)'
        if old == val:
            print('  = %-19s %s' % (key, val))
        else:
            print('  ~ %-19s %s  →  %s' % (key, old, val))

    # القالب الأساسي: شامبانيا
    try:
        has_tpl = con.execute("SELECT name FROM sqlite_master WHERE type='table' "
                              "AND name='landing_templates'").fetchone()
    except sqlite3.Error:
        has_tpl = None
    if has_tpl:
        rows = con.execute("SELECT code, kind, is_default, auto FROM landing_templates "
                           "ORDER BY kind, sort").fetchall()
        print('')
        print('قوالب اللاندنج قبل:')
        for c, k, d, a in rows:
            print('   %-10s %-7s افتراضي=%s تلقائي=%s' % (c, k, d, a))
    else:
        print('')
        print('تحذير: جدول landing_templates مش موجود — شغّل migrate_landing.py الأول.')

    if dry:
        print('')
        print('dry-run — مفيش أي تغيير اتنفذ.')
        return 0

    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    bak = os.path.join(BACKUP_DIR, 'clinic-before-landing-settings-%s.db' % ts)
    shutil.copy2(DB, bak)
    print('')
    print('نسخة احتياطية:', bak)

    for key, val in VALUES:
        con.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, val))

    if has_tpl:
        con.execute("INSERT OR IGNORE INTO landing_templates(code,name,kind,is_default,active,auto,sort,created_at) "
                    "VALUES('champagne','شامبانيا — كريمي وذهبي','base',1,1,0,0,datetime('now'))")
        con.execute("UPDATE landing_templates SET is_default = CASE WHEN code='champagne' THEN 1 ELSE 0 END "
                    "WHERE kind='base'")
        # القالب الأساسي دايم — مفيش له فترة
        con.execute("UPDATE landing_templates SET from_md=NULL, to_md=NULL WHERE kind='base'")
        # كل قالب مناسبات له مدة ظهور محددة، وبيظهر في فترته بس
        for code, frm, to, _lbl in TEMPLATE_WINDOWS:
            con.execute("UPDATE landing_templates SET from_md=?, to_md=?, auto=1 WHERE code=?",
                        (frm, to, code))
    con.commit()

    print('')
    print('القيم اللي اتكتبت:')
    for key, val in VALUES:
        got = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()[0]
        print('   %-20s %s' % (key, got))
    if has_tpl:
        base = con.execute("SELECT code FROM landing_templates WHERE kind='base' AND is_default=1").fetchall()
        print('القالب الأساسي:', ', '.join(r[0] for r in base) or '(مفيش)')
        n = con.execute("SELECT COUNT(*) FROM landing_templates WHERE kind='season' AND auto=1").fetchone()[0]
        print('قوالب مناسبات مفعّلة تلقائيًا:', n)
        print('')
        print('مدة ظهور كل قالب:')
        print('   %-10s %-24s %s' % ('القالب', 'الفترة', 'الوصف'))
        for code, name, kind, frm, to in con.execute(
                "SELECT code, name, kind, from_md, to_md FROM landing_templates ORDER BY kind, sort"):
            if kind == 'base' or not (frm and to):
                win = 'دايم — طول السنة'
            else:
                win = '%s → %s' % (frm, to)
            print('   %-10s %-24s %s' % (code, win, name))
    con.close()
    print('')
    print('تم. اعمل Reload وافتح /landing.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

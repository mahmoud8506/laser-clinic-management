# -*- coding: utf-8 -*-
"""إضافة د. شيماء الغندور كطبيبة في البرنامج (إضافة فقط).

بيشتغل كده:
    python seed_doctor_shimaa.py            # نسخة احتياطية + إضافة
    python seed_doctor_shimaa.py --dry-run  # يقول هيعمل إيه من غير تنفيذ

- لو فيه طبيبة اسمها فيه «شيماء» بالفعل: بيحدّث صورتها وتخصصها بس، ومبيكررش صف.
- بيربطها بخدمات قسم «جلدية» (لو القسم موجود).
- مبيلمسش أي طبيب تاني، ومبيمسحش أي حاجة.
"""
import os, shutil, sqlite3, sys, datetime

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, 'clinic.db')
BACKUP_DIR = os.path.join(BASE, 'backups')

NAME = 'د. شيماء الغندور'
SPECIALTY = 'أخصائية الجلدية والتجميل والليزر'
PHOTO_REL = '/static/photos/dr-shimaa.jpg'
PHOTO_FILE = os.path.join(BASE, 'static', 'photos', 'dr-shimaa.jpg')
DEPT_NAME = 'جلدية'


def main():
    dry = '--dry-run' in sys.argv
    if not os.path.exists(DB):
        print('مفيش قاعدة بيانات على المسار:', DB)
        return 1
    if not os.path.exists(PHOTO_FILE):
        print('مفيش صورة على المسار:', PHOTO_FILE)
        return 1

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    print('قاعدة البيانات:', DB)
    print('الصورة        :', PHOTO_REL)

    dep = con.execute("SELECT id, name FROM departments WHERE name=? LIMIT 1", (DEPT_NAME,)).fetchone()
    dep_id = dep['id'] if dep else None
    svcs = []
    if dep_id:
        svcs = con.execute("SELECT id, name FROM services WHERE department_id=? AND COALESCE(active,1)=1 "
                           "ORDER BY id", (dep_id,)).fetchall()
    print('القسم         :', ('%s (id=%s)' % (DEPT_NAME, dep_id)) if dep_id else 'مش موجود — هتتضاف من غير ربط خدمات')
    print('خدمات القسم   :', ', '.join(s['name'] for s in svcs) or '(مفيش)')

    row = con.execute("SELECT id, name, specialty, photo FROM doctors WHERE name LIKE '%شيماء%'").fetchone()
    if row:
        print('')
        print('موجودة بالفعل: id=%s · %s · صورة=%s' % (row['id'], row['name'], row['photo'] or '(مفيش)'))
        print('هيتحدّث: التخصص + الصورة بس.')
    else:
        print('')
        print('مش موجودة — هتتضاف كطبيبة جديدة.')

    if dry:
        print('')
        print('dry-run — مفيش أي تغيير اتنفذ.')
        return 0

    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    bak = os.path.join(BACKUP_DIR, 'clinic-before-doctor-shimaa-%s.db' % ts)
    shutil.copy2(DB, bak)
    print('')
    print('نسخة احتياطية:', bak)

    if row:
        did = row['id']
        con.execute("UPDATE doctors SET specialty=?, photo=? WHERE id=?", (SPECIALTY, PHOTO_REL, did))
    else:
        cur = con.execute("""INSERT INTO doctors(name, specialty, phone, share_type, share_value,
                             session_minutes, work_from, work_to, off_day, active, photo, staff_note, gender)
                             VALUES(?,?,'','percent',0,30,'11:00','21:00','الجمعة',1,?,?, 'female')""",
                          (NAME, SPECIALTY, PHOTO_REL, SPECIALTY))
        did = cur.lastrowid

    linked = 0
    for s in svcs:
        has = con.execute("SELECT 1 FROM doctor_services WHERE doctor_id=? AND service_id=?",
                          (did, s['id'])).fetchone()
        if not has:
            con.execute("INSERT INTO doctor_services(doctor_id, service_id) VALUES(?,?)", (did, s['id']))
            linked += 1
    con.commit()

    got = con.execute("SELECT id, name, specialty, photo, active FROM doctors WHERE id=?", (did,)).fetchone()
    n_svc = con.execute("SELECT COUNT(*) FROM doctor_services WHERE doctor_id=?", (did,)).fetchone()[0]
    print('')
    print('الطبيبة: id=%s · %s · %s' % (got['id'], got['name'], got['specialty']))
    print('الصورة : %s · مفعّلة: %s' % (got['photo'], got['active']))
    print('خدمات مربوطة: %s (اتضاف جديد: %s)' % (n_svc, linked))
    print('عدد الأطباء في القاعدة:', con.execute("SELECT COUNT(*) FROM doctors").fetchone()[0])
    con.close()
    print('')
    print('تم. اعمل Reload وافتح /landing و /doctors.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

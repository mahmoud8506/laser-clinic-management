# -*- coding: utf-8 -*-
"""عيادات كاندلز — قاعدة البيانات (SQLite) والبيانات التجريبية."""
import os, sys, sqlite3, random, datetime, secrets

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _data_dir():
    """مجلد قاعدة البيانات.

    - نسخة exe (PyInstaller): مجلد instance جنب الملف التنفيذي، عشان البيانات تفضل
      موجودة بعد أي تحديث للبرنامج وتكون قابلة للنسخ الاحتياطي لوحدها.
    - تشغيل عادي من السورس أو النسخة المحمولة: نفس مجلد البرنامج (زي ما هو).
    - CANDLES_DB_DIR يقدر يغيّر المكان لأي وضع.
    """
    env = os.environ.get('CANDLES_DB_DIR')
    if env:
        return env
    if getattr(sys, 'frozen', False):
        return os.path.join(os.path.dirname(os.path.abspath(sys.executable)), 'instance')
    return BASE_DIR


DATA_DIR = _data_dir()
try:
    os.makedirs(DATA_DIR, exist_ok=True)
except Exception:
    pass
DB_PATH = os.path.join(DATA_DIR, 'clinic.db')

WEEKDAYS = ['الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت', 'الأحد']
MONTHS = ['يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو', 'أغسطس',
          'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر']

SCHEMA = """
CREATE TABLE IF NOT EXISTS departments(id INTEGER PRIMARY KEY, name TEXT, note TEXT,
  sort INTEGER DEFAULT 0, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS permissions(id INTEGER PRIMARY KEY, user_id INTEGER, module TEXT,
  can_view INTEGER DEFAULT 0, can_add INTEGER DEFAULT 0, can_edit INTEGER DEFAULT 0, can_delete INTEGER DEFAULT 0,
  UNIQUE(user_id, module));
CREATE TABLE IF NOT EXISTS perm_parts(id INTEGER PRIMARY KEY, user_id INTEGER, module TEXT, part TEXT,
  can_view INTEGER DEFAULT 0, can_add INTEGER DEFAULT 0, can_edit INTEGER DEFAULT 0, can_delete INTEGER DEFAULT 0,
  UNIQUE(user_id, module, part));
CREATE TABLE IF NOT EXISTS expenses(id INTEGER PRIMARY KEY, date TEXT, category TEXT,
  amount REAL, note TEXT, paid_by TEXT, created_by TEXT, created_at TEXT, recurring INTEGER DEFAULT 0,
  recur_day INTEGER, receipt_file TEXT, recur_parent INTEGER);
CREATE TABLE rooms(id INTEGER PRIMARY KEY, name TEXT, kind TEXT, note TEXT, status TEXT DEFAULT 'نشط');
CREATE TABLE centers(id INTEGER PRIMARY KEY, name TEXT, address TEXT, phone TEXT, logo TEXT,
  open_from TEXT, open_to TEXT, off_day TEXT, status TEXT, is_main INTEGER DEFAULT 0);
CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT UNIQUE, password_hash TEXT, name TEXT,
  role TEXT, doctor_id INTEGER, center_id INTEGER, active INTEGER DEFAULT 1, pin TEXT);
CREATE TABLE doctors(id INTEGER PRIMARY KEY, name TEXT, specialty TEXT, phone TEXT,
  share_type TEXT, share_value REAL, session_minutes INTEGER, work_from TEXT, work_to TEXT,
  off_day TEXT, active INTEGER DEFAULT 1, photo TEXT, staff_note TEXT, gender TEXT DEFAULT 'female',
  work_from2 TEXT, work_to2 TEXT);
CREATE TABLE services(id INTEGER PRIMARY KEY, name TEXT, category TEXT, minutes INTEGER,
  price REAL, active INTEGER DEFAULT 1, prep TEXT, room_id INTEGER, department_id INTEGER);
CREATE TABLE consumables(id INTEGER PRIMARY KEY, name TEXT, category TEXT, unit TEXT,
  qty REAL, min_qty REAL, alert_sent INTEGER DEFAULT 0, unit_cost REAL);
CREATE TABLE service_items(service_id INTEGER, consumable_id INTEGER, qty REAL);
CREATE TABLE doctor_services(doctor_id INTEGER, service_id INTEGER, share_type TEXT, share_value REAL);
CREATE TABLE doctor_centers(id INTEGER PRIMARY KEY, doctor_id INTEGER, center_id INTEGER,
  work_from TEXT, work_to TEXT, off_day TEXT, work_from2 TEXT, work_to2 TEXT);
CREATE TABLE family_members(id INTEGER PRIMARY KEY, owner_id INTEGER, member_id INTEGER, relation TEXT);
CREATE TABLE ratings(id INTEGER PRIMARY KEY, session_id INTEGER, patient_id INTEGER, r_session INTEGER,
  r_staff INTEGER, r_place INTEGER, r_treatment INTEGER, note TEXT, created_at TEXT);
CREATE TABLE patients(id INTEGER PRIMARY KEY, code TEXT, name TEXT, phone TEXT, age INTEGER,
  birth_date TEXT, first_visit TEXT, category TEXT, allergies TEXT, notes TEXT,
  center_id INTEGER, created_at TEXT, token TEXT, email TEXT,
  username TEXT, password_hash TEXT);
CREATE TABLE waitlist(id INTEGER PRIMARY KEY, patient_id INTEGER, doctor_id INTEGER, service_id INTEGER,
  date TEXT, created_at TEXT, status TEXT, notified_at TEXT);
CREATE TABLE appointments(id INTEGER PRIMARY KEY, patient_id INTEGER, doctor_id INTEGER,
  service_id INTEGER, date TEXT, time TEXT, status TEXT, price REAL, notes TEXT,
  created_at TEXT, checked_in_at TEXT, channel TEXT, token TEXT, confirmed INTEGER DEFAULT 0,
  hold_until TEXT, room_id INTEGER);
CREATE TABLE sessions(id INTEGER PRIMARY KEY, appointment_id INTEGER, patient_id INTEGER,
  doctor_id INTEGER, service_id INTEGER, date TEXT, time TEXT, price REAL, discount REAL,
  payment_method TEXT, notes TEXT, items_cost REAL, created_at TEXT, package_use INTEGER DEFAULT 0, report TEXT, aftercare TEXT,
  treatment TEXT, next_appt_id INTEGER, next_visit_at TEXT, source TEXT, source_doctor TEXT, share_override REAL, ref_doctor_id INTEGER, presc_no INTEGER);
CREATE TABLE session_items(id INTEGER PRIMARY KEY, session_id INTEGER, consumable_id INTEGER,
  name TEXT, qty REAL, unit TEXT, cost REAL);
CREATE TABLE IF NOT EXISTS session_payments(id INTEGER PRIMARY KEY, session_id INTEGER, patient_id INTEGER,
  amount REAL, method TEXT, ts TEXT, by_name TEXT, note TEXT);
CREATE TABLE stock_moves(id INTEGER PRIMARY KEY, ts TEXT, kind TEXT, consumable_id INTEGER,
  qty REAL, ref TEXT);
CREATE TABLE packages(id INTEGER PRIMARY KEY, patient_id INTEGER, service_id INTEGER, name TEXT,
  total INTEGER, used INTEGER, price REAL, started_at TEXT, active INTEGER DEFAULT 1,
  interval_days INTEGER, next_date TEXT, doctor_id INTEGER);
CREATE TABLE patient_photos(id INTEGER PRIMARY KEY, patient_id INTEGER, kind TEXT, file TEXT, note TEXT,
  ts TEXT, session_id INTEGER);
CREATE TABLE consents(id INTEGER PRIMARY KEY, patient_id INTEGER, kind TEXT, note TEXT, signature_file TEXT,
  signed_by TEXT, ts TEXT);
CREATE TABLE alerts(id INTEGER PRIMARY KEY, ts TEXT, kind TEXT, severity TEXT, title TEXT, body TEXT,
  seen INTEGER DEFAULT 0, ref TEXT);
CREATE TABLE doctor_off(id INTEGER PRIMARY KEY, doctor_id INTEGER, date TEXT, reason TEXT, ts TEXT);
CREATE TABLE offer_batches(id INTEGER PRIMARY KEY, offer_id INTEGER, ts TEXT, audience TEXT, total INTEGER,
  email_sent INTEGER DEFAULT 0, wa_sent INTEGER DEFAULT 0, user TEXT);
CREATE TABLE offer_queue(id INTEGER PRIMARY KEY, batch_id INTEGER, patient_id INTEGER, phone TEXT, body TEXT,
  sent INTEGER DEFAULT 0, ts TEXT);
CREATE TABLE offers(id INTEGER PRIMARY KEY, title TEXT, service_id INTEGER, from_date TEXT,
  to_date TEXT, status TEXT, discount TEXT, note TEXT, percent INTEGER DEFAULT 0);
CREATE TABLE msg_templates(id INTEGER PRIMARY KEY, kind TEXT, title TEXT, timing TEXT,
  body TEXT, enabled INTEGER DEFAULT 1);
CREATE TABLE msg_log(id INTEGER PRIMARY KEY, ts TEXT, patient_id INTEGER, kind TEXT,
  phone TEXT, status TEXT, body TEXT, ref TEXT, channel TEXT);
CREATE TABLE backups(id INTEGER PRIMARY KEY, ts TEXT, size_mb REAL, status TEXT, target TEXT,
  kind TEXT, files INTEGER);
CREATE TABLE payouts(id INTEGER PRIMARY KEY, doctor_id INTEGER, ts TEXT, amount REAL, note TEXT,
  period_label TEXT, n_sessions INTEGER, total_due REAL, kind TEXT);
CREATE TABLE audit_log(id INTEGER PRIMARY KEY, ts TEXT, user_id INTEGER, user_name TEXT, role TEXT,
  action TEXT, detail TEXT, ip TEXT);
CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS landing_templates(id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL, kind TEXT DEFAULT 'base', is_default INTEGER DEFAULT 0, active INTEGER DEFAULT 1,
  auto INTEGER DEFAULT 1, from_md TEXT, to_md TEXT, sort INTEGER DEFAULT 0, created_at TEXT);
CREATE TABLE IF NOT EXISTS landing_images(id INTEGER PRIMARY KEY, slot TEXT UNIQUE NOT NULL, path TEXT,
  alt TEXT, service_id INTEGER, sort INTEGER DEFAULT 0, updated_at TEXT);

"""

def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

# ---------- helpers ----------
def today():
    return datetime.date.today()

def iso(d):
    return d.strftime('%Y-%m-%d')

def day_ar(d):
    if isinstance(d, str):
        d = datetime.date.fromisoformat(d)
    return '%s %d %s' % (WEEKDAYS[d.weekday()], d.day, MONTHS[d.month - 1])

def day_short_ar(d):
    if isinstance(d, str):
        d = datetime.date.fromisoformat(d)
    return '%s %d %s' % (WEEKDAYS[d.weekday()], d.day, MONTHS[d.month - 1])

def t12(t):
    if not t:
        return ''
    h, m = t.split(':')[:2]
    h = int(h)
    suf = 'ص' if h < 12 else 'م'
    h12 = h % 12 or 12
    return '%d:%s %s' % (h12, m, suf)

def fmt(n):
    try:
        n = float(n or 0)
    except Exception:
        return '0'
    if abs(n - round(n)) < 0.005:
        return '{:,}'.format(int(round(n)))
    return '{:,.2f}'.format(n)

def initials(name):
    name = (name or '').replace('د. ', '').replace('أ. ', '').replace('م. ', '').strip()
    parts = [p for p in name.split() if p]
    if not parts:
        return '؟'
    if len(parts) == 1:
        return parts[0][:2]
    return (parts[0][0] + parts[1][0])

# ---------- seed ----------
# ---- الإعدادات الافتراضية: بتتكتب لأي قاعدة بيانات (جديدة أو قديمة) من غير ما تلمس اللي موجود ----
SETTINGS_DEFAULTS = {
    'close_email': '',
    'center_name': 'عيادات كاندلز',
    'center_en': 'Candles Clinics',
    'center_address': 'أعلى وكالة أبو رية، المنصورة',
    'center_phone': '0100 555 0198',
    'center_phones': '0100 555 0198 · 0100 555 0211',
    'whatsapp': '0100 555 0198',
    'open_from': '12:00', 'open_to': '20:00', 'off_day': 'الجمعة',
    'session_minutes': '45',
    'reminder_hours': '24',
    'late_alert_minutes': '15',
    'aftercare_delay': '60',
    'backup_time': '02:00',
    'backup_target': 'Google Drive',
    'backup_email': 'noor.laser.center@gmail.com',
    'backup_keep_days': '90',
    'backup_dir': '',
    'usb_path': '',
    'usb_day': 'الجمعة',
    'usb_time': '03:00',
    'backup_last_auto': '',
    'currency': 'ج.م',
    'version': '7.15',
    'public_base': '',
    'logo_file': 'default.png',
    'report_email': '', 'report_time': '22:00', 'report_last': '',
    'smtp_host': 'smtp.gmail.com', 'smtp_port': '465', 'smtp_user': '', 'smtp_pass': '',
    'smtp_from': '', 'email_enabled': '0', 'smtp_tls': 'ssl',
    'alert_emails': '', 'stock_alert_on': '1',
    'presc_size': 'A4', 'presc_copies': '1',
    # ---- حزمة الموظفين ----
    'hr_grace_min': '10', 'hr_deduct_late': '1', 'hr_deduct_absence': '1',
    'hr_month_days': '30',
    # ---- الجلسة الجاية والتذكير ----
    'next_appt_auto': '1', 'next_visit_remind': '1',
    # ---- المرضى المنقطعين ----
    'lapsed_factor': '2',
}


def seed(conn):
    cur = conn.cursor()
    T = today()
    rnd = random.Random(7)

    cur.execute("INSERT INTO centers(id,name,address,phone,logo,open_from,open_to,off_day,status,is_main) VALUES(1,'عيادات كاندلز','أعلى وكالة أبو رية، المنصورة','0100 555 0198','default.png','12:00','20:00','الجمعة','نشط',1)")
    cur.execute("INSERT INTO centers(id,name,address,phone,logo,open_from,open_to,off_day,status,is_main) VALUES(2,'عيادات كاندلز — فرع طلخا','شارع الجيش، طلخا','0100 555 0211',NULL,'13:00','21:00','الجمعة','نشط',0)")
    cur.execute("INSERT INTO centers(id,name,address,phone,logo,open_from,open_to,off_day,status,is_main) VALUES(3,'عيادات كاندلز — المنصورة الجديدة','الحي الأول، المنصورة الجديدة','0100 555 0233',NULL,'12:00','20:00','الجمعة','موقوف',0)")

    doctors = [
        (1, 'د. هبة عبد الرحمن', 'ليزر وتجميل', '0100 123 4567', 'percent', 30, 45, '12:00', '20:00', 'الجمعة', 1, 'هع', 'طبيبة'),
        (2, 'د. أميرة سعد', 'جلدية', '0100 555 0177', 'percent', 25, 45, '13:00', '19:00', 'الجمعة', 1, 'أس', 'طبيبة'),
        (3, 'د. محمود صبري', 'تغذية علاجية', '0100 555 0163', 'fixed', 600, 30, '14:00', '20:00', 'الجمعة', 1, 'مص', 'طبيب'),
        (4, 'د. نهى الشافعي', 'تجميل', '0100 555 0144', 'percent', 20, 30, '12:00', '18:00', 'الجمعة', 0, 'نش', 'طبيبة'),
        (5, 'أ. منال حسن', 'مساعدة جلسات', '', 'fixed', 310, 0, '12:00', '20:00', 'الجمعة', 1, 'من', 'مساعدة'),
    ]
    cur.executemany("INSERT INTO doctors(id,name,specialty,phone,share_type,share_value,session_minutes,work_from,work_to,off_day,active,photo,staff_note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", doctors)
    cur.execute("UPDATE doctors SET gender='male' WHERE name LIKE '%محمود%'")

    services = [
        (1, 'ليزر جسم كامل', 'ليزر', 45, 1200),
        (2, 'ليزر وجه', 'ليزر', 30, 600),
        (3, 'فيلر شفاه', 'تجميل', 30, 2500),
        (4, 'تنظيف بشرة عميق', 'جلدية', 60, 750),
        (5, 'ميزوثيرابي للوجه', 'تجميل', 45, 900),
        (6, 'بوتوكس جبهة', 'تجميل', 30, 1800),
        (7, 'استشارة تغذية', 'تغذية', 30, 250),
    ]
    preps = {1: 'من فضلك اعملي حلاقة خفيفة للمنطقة قبل الجلسة بيوم، وامتنعي عن الكريمات المرطبة والزيوت 24 ساعة قبل الجلسة. ممنوع التعرض للشمس أو حمام ساونا قبلها بـ48 ساعة، وأرسلي لنا لو حصل حمل أو بدأتي دواء جديد.',
             2: 'اغسلي الوجه قبل الحضور، وامتنعي عن المقشرات أو الريتينول 5 أيام قبل الجلسة، وتجنبي التعرض للشمس المباشرة يوم الجلسة.',
             3: 'امتنعي عن مسيلات الدم (أسبرين/فولتارين) 3 أيام قبل الجلسة لو مسموح طبياً، وابعدي عن الكافيين والكحول 24 ساعة قبلها، واحضري بدون مكياج.',
             4: 'احضري بدون مكياج، وامتنعي عن المقشرات 5 أيام قبل الجلسة، وبلغي لو عندك حساسية من أي مادة أو التهاب جلدي حالي.',
             5: 'احضري بدون مكياج، وامتنعي عن الريتينول والمقشرات 5 أيام قبل الجلسة، واشربي مياه كافية قبلها.',
             6: 'امتنعي عن مسيلات الدم والكحول 3 أيام قبل الجلسة، وامتنعي عن ممارسة الرياضة العنيفة 24 ساعة قبلها، واحضري بدون مكياج.',
             7: 'جهزي قائمة بالأكل اليومي آخر 3 أيام ونتيجة أي تحاليل حديثة، واحضري صايمة 3 ساعات لو التحاليل مطلوبة.'}
    for s in services:
        cur.execute("INSERT INTO services(id,name,category,minutes,price,active,prep) VALUES(?,?,?,?,?,1,?)", tuple(s) + (preps.get(s[0], ''),))

    # --- القاعات + قاعة افتراضية لكل خدمة ---
    cur.executemany("INSERT INTO rooms(id,name,kind,note,status) VALUES(?,?,?,'','نشط')",
                    [(1, 'قاعة الليزر 1', 'ليزر'), (2, 'قاعة الليزر 2', 'ليزر'), (3, 'غرفة التجميل', 'تجميل')])
    cur.execute("UPDATE services SET room_id=1 WHERE category='ليزر'")
    cur.execute("UPDATE services SET room_id=3 WHERE category!='ليزر'")

    cons = [
        (1, 'كريم مخدر 5%', 'ليزر', 'عبوة', 2, 10, 42),
        (2, 'أمبول فيتامين سي', 'تجميل', 'أمبول', 5, 15, 38),
        (3, 'شاش معقم 10×10', 'عام', 'قطعة', 14, 40, 2.5),
        (4, 'قفازات لاتكس (M)', 'عام', 'قطعة', 86, 200, 1.2),
        (5, 'محلول موضعي للتنظيف', 'جلدية', 'زجاجة', 12, 10, 65),
        (6, 'فيلر شفاه (عبوة)', 'تجميل', 'عبوة', 9, 6, 620),
        (7, 'ميزوثيرابي أمبول', 'تجميل', 'أمبول', 4, 12, 180),
        (8, 'كريم مرطب بعد الجلسة', 'جلدية', 'عبوة', 38, 20, 55),
        (9, 'واقي شمس طبي', 'جلدية', 'عبوة', 52, 25, 95),
        (10, 'قناع تنظيف بشرة', 'جلدية', 'قطعة', 22, 15, 30),
    ]
    cur.executemany("INSERT INTO consumables(id,name,category,unit,qty,min_qty,unit_cost) VALUES(?,?,?,?,?,?,?)", cons)

    items = [(1, 1, 1), (1, 3, 6), (1, 4, 2),      # ليزر جسم كامل
             (2, 1, 1), (2, 3, 2),                 # ليزر وجه
             (3, 6, 1), (3, 4, 2),                 # فيلر شفاه
             (4, 5, 1), (4, 3, 4), (4, 10, 1),     # تنظيف بشرة
             (5, 7, 1), (5, 4, 2),                 # ميزوثيرابي
             (6, 2, 1), (6, 4, 2),                 # بوتوكس
             (7, 3, 1)]                            # استشارة تغذية
    cur.executemany("INSERT INTO service_items VALUES(?,?,?)", items)

    dsvc = [(1, 1), (1, 2), (1, 3), (1, 4), (1, 5), (1, 6),
            (2, 4), (2, 2), (2, 5),
            (3, 7),
            (4, 3), (4, 6)]
    cur.executemany("INSERT INTO doctor_services(doctor_id,service_id) VALUES(?,?)", dsvc)

    for doc in doctors:
        for cen in (1, 2):
            cur.execute("""INSERT INTO doctor_centers(doctor_id,center_id,work_from,work_to,off_day)
                           VALUES(?,?,?,?,?)""",
                        (doc[0], cen, doc[7], doc[8], 'الجمعة'))

    pats = [
        ('1042', 'سارة إبراهيم', '0100 123 4567', 29, '1997-03-12', 'ليزر', 'حساسية من البنسلين · حمل سابق · كلف'),
        ('0987', 'منى صلاح الدين', '0100 998 2231', 34, '1992-07-04', 'تجميل', 'لا توجد حساسية'),
        ('1103', 'نهى مصطفى', '0111 445 8890', 27, '1999-01-19', 'جلدية', 'بشرة حساسة'),
        ('0871', 'رشا فتحي', '0122 331 7745', 31, '1995-09-23', 'تجميل', ''),
        ('1150', 'هند الشرقاوي', '0109 887 1120', 38, '1988-05-11', 'ليزر', 'كلف · حساسية من الليدوكايين'),
        ('1091', 'أمل السيد', '0128 554 3312', 24, '2002-11-30', 'ليزر', ''),
        ('1118', 'ياسمين عادل', '0100 552 7712', 30, '1996-02-08', 'تجميل', 'حمل سابق'),
        ('1067', 'دعاء محمود', '0114 220 6631', 26, '2000-06-15', 'ليزر', ''),
        ('1132', 'شيرين مجدي', '0101 447 9920', 35, '1991-12-02', 'ليزر', ''),
        ('1145', 'لمياء رشاد', '0127 668 1145', 28, '1998-04-27', 'تجميل', ''),
    ]
    first_visit = ['2026-09-03', '2026-08-14', '2026-11-04', '2026-10-20', '2026-07-22',
                   '2026-12-08', '2026-09-27', '2026-11-16', '2026-06-30', '2026-10-02']
    for i, (code, name, phone, age, bd, cat, notes) in enumerate(pats):
        mail = 'patient%d@example.com' % (i + 1) if i < 4 else ''
        cur.execute("""INSERT INTO patients(id,code,name,phone,age,birth_date,first_visit,category,allergies,notes,center_id,created_at,email)
                       VALUES(?,?,?,?,?,?,?,?,?,?,1,?,?)""",
                    (i + 1, code, name, phone, age, bd, first_visit[i], cat, notes, '', first_visit[i], mail))

    import secrets
    from werkzeug.security import generate_password_hash as _ph
    for i in range(len(pats)):
        uname = ''.join(ch for ch in pats[i][2] if ch.isdigit()) or pats[i][0]
        cur.execute("UPDATE patients SET token=?, username=?, password_hash=? WHERE id=?",
                    (secrets.token_urlsafe(6).replace('-', '').replace('_', ''), uname, _ph('1234'), i + 1))

    # --- users (كلمة المرور التجريبية 1234) ---
    from werkzeug.security import generate_password_hash
    pw = generate_password_hash('1234')
    users = [('a.fathy', 'م. أحمد فتحي', 'manager', None, '1111'),
             ('m.hassan', 'أ. منال حسن', 'secretary', 5, '2222'),
             ('h.abdelrahman', 'د. هبة عبد الرحمن', 'doctor', 1, '3333'),
             ('a.saad', 'د. أميرة سعد', 'doctor', 2, '3334'),
             ('m.sabry', 'د. محمود صبري', 'doctor', 3, '3335')]
    for u, n, r, did, pin in users:
        cur.execute("INSERT INTO users(username,password_hash,name,role,doctor_id,center_id,active,pin) VALUES(?,?,?,?,?,1,1,?)",
                    (u, pw, n, r, did, pin))

    # --- today's appointments ---
    def _m(t):
        h, m = [int(x) for x in str(t).split(':')[:2]]
        return h * 60 + m

    def _room_slot(room, d, t, mins):
        """الحالات في نفس القاعة بترتيب ورا بعض — الجديدة تبدأ بعد نهاية السابقة."""
        if not room:
            return t
        start = _m(t)
        rows = cur.execute("""SELECT a.time, s.minutes FROM appointments a
                              JOIN services s ON s.id=a.service_id
                              WHERE a.room_id=? AND a.date=? AND a.status!='cancelled'""",
                           (room, iso(d))).fetchall()
        for _ in range(30):
            hit = None
            for tt, mm in rows:
                s1 = _m(tt)
                e1 = s1 + max(1, int(mm or 45))
                if start < e1 and s1 < start + max(1, int(mins or 45)):
                    hit = e1 if hit is None else max(hit, e1)
            if hit is None:
                break
            start = hit
        return '%02d:%02d' % (start // 60, start % 60)

    def appt(pid, did, sid, d, t, status, price=None, notes='', channel='استقبال', checked=None):
        s = next(x for x in services if x[0] == sid)
        _r = cur.execute("SELECT room_id, minutes FROM services WHERE id=?", (sid,)).fetchone()
        _room = _r[0] if _r else None
        _mins = int((_r[1] if _r else 45) or 45)
        if status != 'cancelled' and _room:
            # لو القاعة الافتراضية مشغولة: قاعة تانية من نفس النوع، وإلا الوقت اللي بعدها
            _kind = cur.execute("SELECT kind FROM rooms WHERE id=?", (_room,)).fetchone()[0]
            _cands = [x[0] for x in cur.execute(
                "SELECT id FROM rooms WHERE status='نشط' AND kind=? ORDER BY id", (_kind,)).fetchall()]
            _cands = [_room] + [c for c in _cands if c != _room]
            _hit = None
            for _c in _cands:
                if not cur.execute("""SELECT 1 FROM appointments a JOIN services s ON s.id=a.service_id
                                       WHERE a.room_id=? AND a.date=? AND a.status!='cancelled'
                                       AND ? < (CAST(substr(a.time,1,2) AS INTEGER)*60 + CAST(substr(a.time,4,2) AS INTEGER))
                                                     + s.minutes
                                       AND (CAST(substr(a.time,1,2) AS INTEGER)*60 + CAST(substr(a.time,4,2) AS INTEGER))
                                           < ? + ?""",
                                   (_c, iso(d), _m(t), _m(t), _mins)).fetchone():
                    _hit = _c
                    break
            if _hit:
                _room = _hit
            else:
                t = _room_slot(_room, d, t, _mins)
        cur.execute("""INSERT INTO appointments(patient_id,doctor_id,service_id,date,time,status,price,notes,created_at,checked_in_at,channel,room_id)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (pid, did, sid, iso(d), t, status, price if price is not None else s[4], notes, iso(T), checked, channel, _room))

    appt(1, 1, 1, T, '12:00', 'in_session', notes='جلسة 3 من 6', checked='11:52')
    appt(2, 1, 3, T, '12:45', 'arrived', notes='', checked='12:38')
    appt(6, 1, 2, T, '13:30', 'booked', notes='')
    appt(7, 1, 6, T, '14:15', 'arrived', notes='', checked='12:20')
    appt(8, 1, 1, T, '15:00', 'booked', notes='جلسة 5 من 6')
    appt(9, 1, 1, T, '15:45', 'booked', notes='جلسة 1 من 6')
    appt(3, 2, 4, T, '13:30', 'booked', notes='')
    appt(4, 2, 5, T, '14:15', 'booked', notes='باقة 4 من 6')
    appt(5, 2, 2, T, '15:00', 'cancelled', notes='اتصلت وألغت')
    appt(10, 3, 7, T, '14:00', 'booked', notes='')

    # upcoming
    up = [('2027-01-02', '12:00', 10, 1, 3, 'فيلر خدود'),
          ('2027-01-02', '13:30', 1, 1, 1, 'جلسة 4 من 6'),
          ('2027-01-02', '15:00', 6, 2, 2, ''),
          ('2027-01-03', '13:30', 5, 1, 2, ''),
          ('2027-01-03', '16:15', 3, 2, 4, ''),
          ('2027-01-04', '15:00', 8, 1, 1, 'جلسة 5 من 6')]
    for d, t, pid, did, sid, note in up:
        if datetime.date.fromisoformat(d) < T:
            continue
        appt(pid, did, sid, datetime.date.fromisoformat(d), t, 'booked', notes=note)

    for row in cur.execute("SELECT id FROM appointments").fetchall():
        cur.execute("UPDATE appointments SET token=? WHERE id=?",
                    (secrets.token_urlsafe(6).replace('-', '').replace('_', ''), row[0]))

    # --- packages ---
    pk = [(1, 1, 'باقة 6 جلسات', 6, 3, 6000, '2026-10-15', 1),
          (2, 3, 'باقة 4 جلسات', 4, 3, 8000, '2026-09-20', 1),
          (7, 2, 'باقة 6 جلسات', 6, 5, 3300, '2026-08-11', 1),
          (8, 1, 'باقة 6 جلسات', 6, 5, 6000, '2026-09-02', 1),
          (5, 2, 'باقة 4 جلسات', 4, 4, 2200, '2026-07-19', 1),
          (9, 1, 'باقة 6 جلسات', 6, 1, 6000, '2026-12-12', 1),
          (6, 2, 'باقة 3 جلسات', 3, 1, 1600, '2026-12-01', 1),
          (3, 4, 'باقة 4 جلسات', 4, 2, 2600, '2026-11-05', 1)]
    cur.executemany("INSERT INTO packages(patient_id,service_id,name,total,used,price,started_at,active) VALUES(?,?,?,?,?,?,?,?)", pk)
    # الجلسة القادمة محجوزة لمعظم الباقات، وفيه باقة أو اتنين لسه محتاجة حجز
    cur.execute("UPDATE packages SET interval_days=21, next_date=? WHERE id IN (1,2,3,5,9)",
                (iso(T + datetime.timedelta(days=21)),))

    # --- offers ---
    offs = [('عرض الليزر — 3 جلسات بسعر 2', 1, iso(T - datetime.timedelta(days=3)), iso(T + datetime.timedelta(days=20)), 'نشط', 'خصم 33%', '3 جلسات بسعر 2', 33),
            ('فيلر شفاه + جلسة تنظيف', 3, iso(T - datetime.timedelta(days=10)), iso(T + datetime.timedelta(days=5)), 'نشط', 'هدية', 'جلسة تنظيف مجاناً', 0),
            ('باقة العيد — 6 جلسات ليزر', 1, iso(T + datetime.timedelta(days=60)), iso(T + datetime.timedelta(days=80)), 'مسودة', 'خصم 20%', 'مسودة', 20),
            ('تنظيف بشرة عميق — خصم 20%', 4, iso(T - datetime.timedelta(days=5)), iso(T + datetime.timedelta(days=25)), 'نشط', 'خصم 20%', '', 20),
            ('استشارة تغذية أولى مجانًا', 7, iso(T - datetime.timedelta(days=40)), iso(T - datetime.timedelta(days=10)), 'منتهي', 'مجاناً', '', 100)]
    cur.executemany("INSERT INTO offers(title,service_id,from_date,to_date,status,discount,note,percent) VALUES(?,?,?,?,?,?,?,?)", offs)

    # --- المصاريف (تجريبية) ---
    _m0 = T.replace(day=1)
    exp_rows = [
        (iso(_m0.replace(day=3)), 'إيجار', 12000, 'إيجار المركز — شهري', 'م. أحمد فتحي', 1, 3),
        (iso(_m0.replace(day=5)), 'مرتبات', 22000, 'مرتبات الفريق', 'م. أحمد فتحي', 0, None),
        (iso(_m0.replace(day=8)), 'كهربا ومياه', 1850, 'فاتورة الكهربا', 'أ. منال حسن', 0, None),
        (iso(_m0.replace(day=8)), 'نت وتليفون', 600, 'خط النت + الموبايل', 'أ. منال حسن', 0, None),
        (iso(_m0.replace(day=12)), 'مستلزمات غير طبية', 2400, 'شاش وقفازات ومحاليل', 'أ. منال حسن', 0, None),
        (iso(_m0.replace(day=15)), 'تسويق', 3500, 'إعلانات سوشيال ميديا', 'م. أحمد فتحي', 0, None),
        (iso(_m0.replace(day=20)), 'صيانة', 900, 'صيانة جهاز الليزر', 'م. أحمد فتحي', 0, None),
        (iso(_m0.replace(day=22)), 'نظافة', 450, 'شركة النظافة', 'أ. منال حسن', 0, None),
    ]
    cur.executemany("""INSERT INTO expenses(date,category,amount,note,paid_by,created_by,created_at,recurring,recur_day)
                      VALUES(?,?,?,?,?,?,?,?,?)""",
                    [(d, c, a, n, pb, 'م. أحمد فتحي', iso(T), rc, rd) for d, c, a, n, pb, rc, rd in exp_rows])

    # --- message templates ---
    msgs = [('confirm', 'تأكيد الحجز', 'فوري بعد الحجز',
             'أهلاً {الاسم}، تم تأكيد حجزك: {الخدمة} — {اليوم} {التاريخ} الساعة {الوقت} مع {الطبيبة}. لو محتاجة تعديل أرسلي لنا.'),
            ('reminder', 'تذكير قبل الموعد', 'قبل الموعد بـ 24 ساعة',
             'فاكرة موعدك بكرة الساعة {الوقت} — {الخدمة} مع {الطبيبة}. ردّي 1 للتأكيد أو 2 للتأجيل.'),
            ('aftercare', 'رسالة بعد الجلسة', 'بعد الجلسة بساعة',
             'شكراً يا {الاسم}، {الجلسة} خلصت. تعليمات بعد الجلسة: واقي شمس + كريم مرطب 3 مرات يومياً. {الموعد_القادم}')]
    cur.executemany("INSERT INTO msg_templates(kind,title,timing,body,enabled) VALUES(?,?,?,?,1)", msgs)

    # --- stock moves (اليوم) ---
    moves = [('صرف', 1, -1, 'جلسة سارة إبراهيم'), ('صرف', 3, -6, 'جلسة سارة إبراهيم'),
             ('وارد', 2, 10, 'فاتورة 1182'), ('صرف', 2, -2, 'جلسة منى صلاح الدين'),
             ('صرف', 4, -4, 'جلسة رشا فتحي'), ('وارد', 6, 6, 'فاتورة 1183'),
             ('صرف', 8, -1, 'جلسة هند الشرقاوي'), ('صرف', 1, -1, 'جلسة دعاء محمود'),
             ('صرف', 3, -2, 'جلسة نهى مصطفى'), ('صرف', 10, -1, 'جلسة نهى مصطفى'),
             ('صرف', 4, -2, 'جلسة ياسمين عادل'), ('صرف', 9, -1, 'جلسة أمل السيد')]
    for k, cid, q, ref in moves:
        cur.execute("INSERT INTO stock_moves(ts,kind,consumable_id,qty,ref) VALUES(?,?,?,?,?)",
                    (iso(T) + 'T09:20', k, cid, q, ref))

    # --- historical sessions for the current month ---
    hist = []
    weights = [(1, 34), (2, 16), (3, 14), (4, 18), (5, 8), (6, 7), (7, 3)]
    pool = []
    for sid, w in weights:
        pool += [sid] * w
    doc_for = {1: [1, 1, 1, 2, 2], 2: [1, 2], 3: [1, 1, 2], 4: [2, 2], 5: [1], 6: [1, 2], 7: [3]}
    pays = ['كاش', 'كاش', 'فيزا', 'فيزا', 'تحويل / محفظة']

    def month_first(offset):
        y, mo = T.year, T.month - offset
        while mo <= 0:
            mo += 12
            y -= 1
        while mo > 12:
            mo -= 12
            y += 1
        return datetime.date(y, mo, 1)

    for offset in range(5, -1, -1):
        mstart = month_first(offset)
        mend = month_first(offset - 1)
        day = mstart
        lo, hi = (9, 12) if offset == 0 else (7, 11)
        while day < mend and day <= T:
            if day.weekday() != 4:
                n = rnd.randint(lo, hi)
                for _ in range(n):
                    sid = rnd.choice(pool)
                    did = rnd.choice(doc_for[sid])
                    price = next(x[4] for x in services if x[0] == sid)
                    disc = 0
                    if rnd.random() < 0.12:
                        disc = round(price * rnd.choice([0.1, 0.15, 0.2]))
                    cost = 0.0
                    for s_id, c_id, q in items:
                        if s_id == sid:
                            uc = next(c[6] for c in cons if c[0] == c_id)
                            cost += q * uc
                    h = 12 + rnd.randint(0, 7)
                    mi = rnd.choice(['00', '15', '30', '45'])
                    pid = rnd.randint(1, 10)
                    hist.append((pid, did, sid, iso(day), '%02d:%s' % (h, mi), price, disc,
                                 rnd.choice(pays), round(cost, 2),
                                 1 if sid in (1, 2, 3, 4, 5) and rnd.random() < 0.35 else 0))
            day += datetime.timedelta(days=1)
    cur.executemany("""INSERT INTO sessions(appointment_id,patient_id,doctor_id,service_id,date,time,price,discount,payment_method,notes,items_cost,created_at,package_use)
                       VALUES(NULL,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    [(pid, did, sid, dd, tm, pr, dc, pm, '', cst, dd + 'T12:00', pu)
                     for (pid, did, sid, dd, tm, pr, dc, pm, cst, pu) in hist])

    # اليوم: جلسة مغلقة للسكرتيرة (السعر النهائي فقط)
    cur.execute("""INSERT INTO sessions(appointment_id,patient_id,doctor_id,service_id,date,time,price,discount,payment_method,notes,items_cost,created_at,package_use)
                   VALUES(NULL,2,1,2,?, '12:45',600,0,'كاش','جلسة تنظيف ومتابعة',36.0,?,1)""",
                (iso(T), iso(T) + 'T12:50'))
    # دفعات الجلسات التجريبية: كل جلسة مسجلة = مدفوعة بقيمتها بعد الخصم
    cur.execute("""INSERT INTO session_payments(session_id, patient_id, amount, method, ts, by_name, note)
                   SELECT id, patient_id,
                          MAX(0, COALESCE(price,0) - COALESCE(discount,0)),
                          COALESCE(payment_method,''), COALESCE(date,''), 'بيانات تجريبية', 'دفعة الجلسة'
                   FROM sessions""")
    # notes for the in-session case (سارة) — used by doctor screens
    cur.execute("UPDATE appointments SET notes='جلسة 3 من 6' WHERE date=? AND time='12:00'", (iso(T),))

    rep = ('تقرير جلسة — تغطية الساقين والذراعين، شدة 16 جول، لا احمرار. '
           'تعليمات: واقي شمس + كريم مرطب 3 مرات يومياً. الجلسة القادمة بعد 4 أسابيع.')
    notes_pool = ['المنطقة: البطن والأرداف — إعداد 14 جول، 12 نبضة.',
                  'الوجه بالكامل — إعداد 12 جول، بدون احمرار.',
                  'تنظيف عميق + ترطيب، متابعة بعد أسبوعين.',
                  'شفاه — 1 مل، متابعة بعد 3 أسابيع.',
                  'ميزوثيرابي — 5 نقط، الجلسة القادمة بعد 3 أسابيع.',
                  'بوتوكس جبهة — 20 وحدة، متابعة بعد أسبوعين.']
    after_pool = ['واقي شمس + كريم مرطب 3 مرات يومياً، ممنوع المكياج 24 ساعة.',
                  'كمادات باردة عند اللزوم، وامتنعي عن الساونا 48 ساعة.',
                  'مرطب طبي فقط، وتجنبي الشمس المباشرة 3 أيام.',
                  'ممنوع الاستلقاء على الوجه 4 ساعات، وتجنبي الرياضة 24 ساعة.']
    for n, row in enumerate(cur.execute("SELECT id FROM sessions ORDER BY date DESC, time DESC LIMIT 60").fetchall()):
        cur.execute("UPDATE sessions SET report=?, notes=?, aftercare=? WHERE id=?",
                    (rep, notes_pool[n % len(notes_pool)], after_pool[n % len(after_pool)], row[0]))

    # session items for a couple of sessions
    for sid in [r[0] for r in cur.execute("SELECT id FROM sessions ORDER BY id DESC LIMIT 12")]:
        cur.execute("""INSERT INTO session_items(session_id,consumable_id,name,qty,unit,cost)
                       SELECT ?, c.id, c.name, si.qty, c.unit, si.qty*c.unit_cost
                       FROM sessions s JOIN service_items si ON si.service_id=s.service_id
                       JOIN consumables c ON c.id=si.consumable_id WHERE s.id=?""", (sid, sid))

    # --- message log (ديسمبر) ---
    log = []
    for i in range(214):
        kind = ['confirm', 'reminder', 'aftercare'][i % 3]
        status = 'sent' if i % 43 else 'failed'
        if i % 5 == 0 and status != 'failed':
            status = 'delivered'
        log.append((iso(T - datetime.timedelta(days=i % 28)) + 'T12:0%d' % (i % 9), (i % 10) + 1,
                    kind, '0100 000 0000', status, ''))
    cur.executemany("INSERT INTO msg_log(ts,patient_id,kind,phone,status,body) VALUES(?,?,?,?,?,?)", log)

    # --- backups ---
    bk = []
    for i in range(6):
        dd = T - datetime.timedelta(days=i)
        bk.append((iso(dd) + 'T02:00', round(84.2 - i * 0.55, 1),
                   'فشل — انقطاع النت' if i == 4 else 'ناجح', 'Google Drive', 'تلقائي', 1284 - i * 6))
    cur.executemany("INSERT INTO backups(ts,size_mb,status,target,kind,files) VALUES(?,?,?,?,?,?)", bk)

    # --- payouts ---
    cur.execute("INSERT INTO payouts(doctor_id,ts,amount,note) VALUES(3,?,600,'صرف مستحق نوفمبر')", (iso(T - datetime.timedelta(days=1)),))
    cur.execute("INSERT INTO payouts(doctor_id,ts,amount,note) VALUES(5,?,310,'صرف مساعدة')", (iso(T - datetime.timedelta(days=1)),))

    for k, v in SETTINGS_DEFAULTS.items():
        cur.execute("INSERT INTO settings(key,value) VALUES(?,?)", (k, v))
    conn.commit()

EXTRA_SCHEMA = """
CREATE TABLE IF NOT EXISTS patient_photos(id INTEGER PRIMARY KEY, patient_id INTEGER, kind TEXT, file TEXT,
  note TEXT, ts TEXT, session_id INTEGER);
CREATE TABLE IF NOT EXISTS consents(id INTEGER PRIMARY KEY, patient_id INTEGER, kind TEXT, note TEXT,
  signature_file TEXT, signed_by TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY, ts TEXT, kind TEXT, severity TEXT, title TEXT,
  body TEXT, seen INTEGER DEFAULT 0, ref TEXT);
CREATE TABLE IF NOT EXISTS doctor_off(id INTEGER PRIMARY KEY, doctor_id INTEGER, date TEXT, reason TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS offer_batches(id INTEGER PRIMARY KEY, offer_id INTEGER, ts TEXT, audience TEXT, total INTEGER,
  email_sent INTEGER DEFAULT 0, wa_sent INTEGER DEFAULT 0, user TEXT);
CREATE TABLE IF NOT EXISTS offer_queue(id INTEGER PRIMARY KEY, batch_id INTEGER, patient_id INTEGER, phone TEXT,
  body TEXT, sent INTEGER DEFAULT 0, ts TEXT);
CREATE TABLE IF NOT EXISTS departments(id INTEGER PRIMARY KEY, name TEXT, note TEXT,
  sort INTEGER DEFAULT 0, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS permissions(id INTEGER PRIMARY KEY, user_id INTEGER, module TEXT,
  can_view INTEGER DEFAULT 0, can_add INTEGER DEFAULT 0, can_edit INTEGER DEFAULT 0, can_delete INTEGER DEFAULT 0,
  UNIQUE(user_id, module));
CREATE TABLE IF NOT EXISTS perm_parts(id INTEGER PRIMARY KEY, user_id INTEGER, module TEXT, part TEXT,
  can_view INTEGER DEFAULT 0, can_add INTEGER DEFAULT 0, can_edit INTEGER DEFAULT 0, can_delete INTEGER DEFAULT 0,
  UNIQUE(user_id, module, part));
CREATE TABLE IF NOT EXISTS expenses(id INTEGER PRIMARY KEY, date TEXT, category TEXT, amount REAL, note TEXT,
  paid_by TEXT, created_by TEXT, created_at TEXT, recurring INTEGER DEFAULT 0, recur_day INTEGER,
  receipt_file TEXT, recur_parent INTEGER);
"""


def migrate(conn):
    """يضيف الجديد لقاعدة موجودة من غير ما يمسح أي بيانات."""
    try:
        # ---- أي مفتاح إعداد جديد لازم يتكتب في القاعدة القديمة بقيمته الافتراضية.
        # قبل كده كان seed() بيشتغل على قاعدة جديدة بس، فالمفاتيح الجديدة ماكانتش بتوصل
        # للقواعد القديمة والبرنامج كان بيرجع للقيمة الافتراضية في الكود من غير ما حد يعرف.
        for _k, _v in SETTINGS_DEFAULTS.items():
            conn.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                         "ON CONFLICT(key) DO NOTHING", (_k, _v))
        conn.execute("UPDATE settings SET value='7.15' WHERE key='version'")
        # ---- حزمة الموظفين: إجازة سنوية + جدول صرف المرتبات ----
        try:
            _ucols = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
            if 'leave_quota' not in _ucols:
                conn.execute("ALTER TABLE users ADD COLUMN leave_quota INTEGER DEFAULT 21")
        except Exception:
            pass
        conn.execute("""CREATE TABLE IF NOT EXISTS salary_paid(
                      id INTEGER PRIMARY KEY, user_id INTEGER, month TEXT, amount REAL,
                      paid_at TEXT, by_name TEXT, note TEXT)""")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_salary_paid ON salary_paid(user_id, month)")
        # فاتورة الصرف: تفاصيل الحساب وقت الصرف + طريقة الصرف
        _spcols = {r[1] for r in conn.execute("PRAGMA table_info(salary_paid)")}
        for _c, _t in (('method', 'TEXT'), ('salary', 'REAL'), ('deductions', 'REAL'),
                       ('advances', 'REAL'), ('net', 'REAL'), ('role_ar', 'TEXT')):
            if _c not in _spcols:
                conn.execute("ALTER TABLE salary_paid ADD COLUMN %s %s" % (_c, _t))
        # ---- الجلسة الجاية: مدة افتراضية لكل خدمة ----
        try:
            _svc = {r[1] for r in conn.execute("PRAGMA table_info(services)")}
            if 'next_days' not in _svc:
                conn.execute("ALTER TABLE services ADD COLUMN next_days INTEGER")
        except Exception:
            pass
        # تعليمات قبل الجلسة — بتتكتب في الجلسة نفسها (مش بس في الخدمة)
        try:
            _sscols = {r[1] for r in conn.execute("PRAGMA table_info(sessions)")}
            if 'beforecare' not in _sscols:
                conn.execute("ALTER TABLE sessions ADD COLUMN beforecare TEXT")
            if 'finished_at' not in _sscols:
                conn.execute("ALTER TABLE sessions ADD COLUMN finished_at TEXT")
            for _k in ('presc', 'before', 'after'):
                for _suf in ('_at', '_by'):
                    _c = 'send_%s%s' % (_k, _suf)
                    if _c not in _sscols:
                        conn.execute("ALTER TABLE sessions ADD COLUMN %s TEXT" % _c)
            if 'send_at' not in _sscols:
                conn.execute("ALTER TABLE sessions ADD COLUMN send_at TEXT")
            if 'send_by' not in _sscols:
                conn.execute("ALTER TABLE sessions ADD COLUMN send_by TEXT")
            if 'close_mail' not in _sscols:
                conn.execute("ALTER TABLE sessions ADD COLUMN close_mail TEXT")
            if 'finished_by' not in _sscols:
                conn.execute("ALTER TABLE sessions ADD COLUMN finished_by TEXT")
        except Exception:
            pass
        # 7.15: قالب الروشتة المرتبط بالخدمة
        try:
            _scols = {r[1] for r in conn.execute("PRAGMA table_info(services)")}
            if 'presc_tpl_id' not in _scols:
                conn.execute("ALTER TABLE services ADD COLUMN presc_tpl_id INTEGER")
        except Exception:
            pass
        try:
            if 'aftercare' not in _svc:
                conn.execute("ALTER TABLE services ADD COLUMN aftercare TEXT")
        except Exception:
            pass
        # إقرار المريضة: قالب نصي لكل خدمة، ونسخة قابلة للتعديل لكل جلسة
        try:
            if 'consent' not in _scols:
                conn.execute("ALTER TABLE services ADD COLUMN consent TEXT")
        except Exception:
            pass
        try:
            _sescols = {r[1] for r in conn.execute("PRAGMA table_info(sessions)")}
            if 'consent' not in _sescols:
                conn.execute("ALTER TABLE sessions ADD COLUMN consent TEXT")
        except Exception:
            pass
        cols = {r[1] for r in conn.execute("PRAGMA table_info(packages)")}
        for name, decl in (('interval_days', 'INTEGER'), ('next_date', 'TEXT'), ('doctor_id', 'INTEGER')):
            if name not in cols:
                conn.execute('ALTER TABLE packages ADD COLUMN %s %s' % (name, decl))
        dcols = {r[1] for r in conn.execute("PRAGMA table_info(doctors)")}
        if 'gender' not in dcols:
            conn.execute("ALTER TABLE doctors ADD COLUMN gender TEXT DEFAULT 'female'")
        for _c, _t in (('work_from2', 'TEXT'), ('work_to2', 'TEXT')):
            if _c not in dcols:
                conn.execute("ALTER TABLE doctors ADD COLUMN %s %s" % (_c, _t))
        # ---- أيام عمل الطبيب: يوم لكل صف مع سويتش ومواعيد ----
        conn.execute("""CREATE TABLE IF NOT EXISTS doctor_hours(
                      id INTEGER PRIMARY KEY, doctor_id INTEGER, dow INTEGER,
                      enabled INTEGER DEFAULT 1, from1 TEXT, to1 TEXT, from2 TEXT, to2 TEXT)""")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_doctor_hours ON doctor_hours(doctor_id, dow)")
        _days7 = ['السبت', 'الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة']
        for _d in conn.execute("SELECT id, work_from, work_to, work_from2, work_to2, off_day FROM doctors").fetchall():
            _did = _d[0]
            _has = conn.execute("SELECT COUNT(*) FROM doctor_hours WHERE doctor_id=?", (_did,)).fetchone()[0]
            if _has:
                continue
            _off = (_d[5] or '').strip()
            for _i, _nm in enumerate(_days7):
                conn.execute("""INSERT INTO doctor_hours(doctor_id,dow,enabled,from1,to1,from2,to2)
                                VALUES(?,?,?,?,?,?,?)""",
                             (_did, _i, 0 if _nm == _off else 1,
                              _d[1] or '12:00', _d[2] or '20:00', _d[3] or '', _d[4] or ''))
        # ---- اعتذار الطبيبة (بعد ما جدول الحضور يتعمل تحت) ----
        _acols = {r[1] for r in conn.execute("PRAGMA table_info(attendance)")}
        if _acols:
            for _c, _t in (('excused', 'INTEGER DEFAULT 0'), ('reason', 'TEXT')):
                if _c not in _acols:
                    conn.execute("ALTER TABLE attendance ADD COLUMN %s %s" % (_c, _t))
        # ---- فاتورة تسليم المستحقات ----
        _pcols = {r[1] for r in conn.execute("PRAGMA table_info(payouts)")}
        for _c, _t in (('period_label', 'TEXT'), ('n_sessions', 'INTEGER'), ('total_due', 'REAL'),
                       ('kind', 'TEXT')):
            if _c not in _pcols:
                conn.execute("ALTER TABLE payouts ADD COLUMN %s %s" % (_c, _t))
        # ---- نسبة/مبلغ الطبيبة لكل خدمة على حدة ----
        _dscols = {r[1] for r in conn.execute("PRAGMA table_info(doctor_services)")}
        for _c, _t in (('share_type', 'TEXT'), ('share_value', 'REAL')):
            if _c not in _dscols:
                conn.execute("ALTER TABLE doctor_services ADD COLUMN %s %s" % (_c, _t))
        ccols = {r[1] for r in conn.execute("PRAGMA table_info(doctor_centers)")}
        for _c in ('work_from2', 'work_to2'):
            if _c not in ccols:
                conn.execute("ALTER TABLE doctor_centers ADD COLUMN %s TEXT" % _c)
        conn.execute("""CREATE TABLE IF NOT EXISTS rooms(id INTEGER PRIMARY KEY, name TEXT, kind TEXT,
                      note TEXT, status TEXT DEFAULT 'نشط')""")
        pcols = {r[1] for r in conn.execute("PRAGMA table_info(patients)")}
        for _c, _t in (('account_active', 'INTEGER DEFAULT 1'), ('account_changed_by', 'TEXT'),
                       ('account_changed_at', 'TEXT')):
            if _c not in pcols:
                conn.execute("ALTER TABLE patients ADD COLUMN %s %s" % (_c, _t))
        ucols = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
        ccols3 = {r[1] for r in conn.execute("PRAGMA table_info(consumables)")}
        if 'consumer_price' not in ccols3:
            conn.execute("ALTER TABLE consumables ADD COLUMN consumer_price REAL DEFAULT 0")
        scols = {r[1] for r in conn.execute("PRAGMA table_info(sessions)")}
        if 'items_charge' not in scols:
            conn.execute("ALTER TABLE sessions ADD COLUMN items_charge REAL DEFAULT 0")
        mcols = {r[1] for r in conn.execute("PRAGMA table_info(stock_moves)")}
        for _c, _t in (('unit_cost', 'REAL'), ('total_cost', 'REAL'), ('supplier', 'TEXT')):
            if _c not in mcols:
                conn.execute("ALTER TABLE stock_moves ADD COLUMN %s %s" % (_c, _t))
        acols = {r[1] for r in conn.execute("PRAGMA table_info(appointments)")}
        if 'qorder' not in acols:
            conn.execute("ALTER TABLE appointments ADD COLUMN qorder INTEGER")
        for _c in ('work_days', 'work_from', 'work_to', 'work_from2', 'work_to2', 'phone', 'address'):
            if _c not in ucols:
                conn.execute("ALTER TABLE users ADD COLUMN %s TEXT" % _c)
        # ---- حزمة الموظفين: مرتب، حضور، إجازات، سلف ----
        ucols2 = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
        for _c, _t in (('salary', 'REAL DEFAULT 0'), ('salary_day', 'INTEGER DEFAULT 1'),
                       ('salary_note', 'TEXT'), ('salary_as_expense', 'INTEGER DEFAULT 1')):
            if _c not in ucols2:
                conn.execute("ALTER TABLE users ADD COLUMN %s %s" % (_c, _t))
        conn.execute("""CREATE TABLE IF NOT EXISTS attendance(
                      id INTEGER PRIMARY KEY, user_id INTEGER, day TEXT,
                      in_at TEXT, out_at TEXT, late_min INTEGER DEFAULT 0,
                      note TEXT, created_at TEXT)""")
        _acols2 = {r[1] for r in conn.execute("PRAGMA table_info(attendance)")}
        for _c, _t in (('excused', 'INTEGER DEFAULT 0'), ('reason', 'TEXT')):
            if _c not in _acols2:
                conn.execute("ALTER TABLE attendance ADD COLUMN %s %s" % (_c, _t))
        conn.execute("""CREATE TABLE IF NOT EXISTS presc_templates(
                      id INTEGER PRIMARY KEY, name TEXT, body TEXT, active INTEGER DEFAULT 1)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS session_laser(
                      id INTEGER PRIMARY KEY, session_id INTEGER, device TEXT, wavelength TEXT,
                      fluence TEXT, spot_size TEXT, pulse_ms TEXT, freq_hz TEXT, cooling TEXT,
                      passes TEXT, area TEXT, note TEXT, created_at TEXT)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS landing_blocks(
                      id INTEGER PRIMARY KEY, kind TEXT, ref_id INTEGER, title TEXT, body TEXT,
                      image TEXT, btn_text TEXT, btn_link TEXT, position INTEGER DEFAULT 0,
                      visible INTEGER DEFAULT 1, created_at TEXT)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS prescription_snapshots(
                      id INTEGER PRIMARY KEY, session_id INTEGER, ts TEXT, user_name TEXT,
                      pdf_file TEXT, data_json TEXT)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS ref_doctors(
                      id INTEGER PRIMARY KEY, name TEXT, active INTEGER DEFAULT 1, created_at TEXT)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS patient_history(
                      id INTEGER PRIMARY KEY, patient_id INTEGER, kind TEXT,
                      flag INTEGER DEFAULT 0, text TEXT, updated_at TEXT, updated_by TEXT)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS drugs(
                      id INTEGER PRIMARY KEY, name TEXT, dose TEXT, form TEXT, usage TEXT,
                      dur TEXT, in_clinic INTEGER DEFAULT 0, active INTEGER DEFAULT 1, created_at TEXT)""")
        _dcols = {r[1] for r in conn.execute("PRAGMA table_info(drugs)")}
        if _dcols:
            for _c, _t in (('usage', 'TEXT'), ('dur', 'TEXT'),
                           ('in_clinic', 'INTEGER DEFAULT 0')):
                if _c not in _dcols:
                    conn.execute("ALTER TABLE drugs ADD COLUMN %s %s" % (_c, _t))
        conn.execute("""CREATE TABLE IF NOT EXISTS session_meds(
                      id INTEGER PRIMARY KEY, session_id INTEGER, name TEXT, dose TEXT,
                      freq TEXT, dur TEXT, note TEXT, position INTEGER, usage TEXT,
                      dispensed INTEGER DEFAULT 0, consumable_id INTEGER)""")
        _mcols = {r[1] for r in conn.execute("PRAGMA table_info(session_meds)")}
        if _mcols:
            for _c, _t in (('usage', 'TEXT'), ('dispensed', 'INTEGER DEFAULT 0'),
                           ('consumable_id', 'INTEGER')):
                if _c not in _mcols:
                    conn.execute("ALTER TABLE session_meds ADD COLUMN %s %s" % (_c, _t))
        _scols = {r[1] for r in conn.execute("PRAGMA table_info(sessions)")}
        if _scols:
            for _c, _t in (('treatment', 'TEXT'), ('next_appt_id', 'INTEGER'), ('next_visit_at', 'TEXT'),
                           ('source', 'TEXT'), ('source_doctor', 'TEXT'),
                           ('share_override', 'REAL'), ('ref_doctor_id', 'INTEGER'),
                           ('presc_no', 'INTEGER')):
                if _c not in _scols:
                    conn.execute("ALTER TABLE sessions ADD COLUMN %s %s" % (_c, _t))
        conn.execute("""CREATE TABLE IF NOT EXISTS appt_log(
                      id INTEGER PRIMARY KEY, appt_id INTEGER, ts TEXT, action TEXT, note TEXT,
                      from_doctor TEXT, to_doctor TEXT, old_date TEXT, old_time TEXT,
                      new_date TEXT, new_time TEXT, user_name TEXT)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS leaves(
                      id INTEGER PRIMARY KEY, user_id INTEGER, kind TEXT,
                      from_date TEXT, to_date TEXT, note TEXT, created_by TEXT, created_at TEXT)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS advances(
                      id INTEGER PRIMARY KEY, user_id INTEGER, kind TEXT,
                      day TEXT, amount REAL, reason TEXT, created_by TEXT, created_at TEXT)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS patient_notes(
                      id INTEGER PRIMARY KEY, patient_id INTEGER, kind TEXT, body TEXT,
                      by_name TEXT, created_at TEXT)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS patient_alerts(
                      id INTEGER PRIMARY KEY, patient_id INTEGER, kind TEXT, title TEXT,
                      body TEXT, link TEXT, seen INTEGER DEFAULT 0, created_at TEXT)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS price_history(
                      id INTEGER PRIMARY KEY, service_id INTEGER, consumable_id INTEGER,
                      field TEXT, old_value TEXT, new_value TEXT, changed_by TEXT, changed_at TEXT)""")
        scols = {r[1] for r in conn.execute("PRAGMA table_info(services)")}
        if 'room_id' not in scols:
            conn.execute("ALTER TABLE services ADD COLUMN room_id INTEGER")
        if 'department_id' not in scols:
            conn.execute("ALTER TABLE services ADD COLUMN department_id INTEGER")
        # الأقسام: تحويل قيم category الحالية لأقسام فعلية (من غير فقدان أي خدمة)
        try:
            cats = [r[0] for r in conn.execute(
                "SELECT DISTINCT category FROM services WHERE COALESCE(category,'')<>''").fetchall()]
            for i, nm in enumerate(cats):
                row = conn.execute("SELECT id FROM departments WHERE name=?", (nm,)).fetchone()
                if row:
                    did = row[0]
                else:
                    cur2 = conn.execute("INSERT INTO departments(name,note,sort,active) VALUES(?,?,?,1)",
                                        (nm, '', i + 1))
                    did = cur2.lastrowid
                conn.execute("UPDATE services SET department_id=? WHERE category=? AND department_id IS NULL",
                             (did, nm))
        except Exception:
            pass
        acols = {r[1] for r in conn.execute("PRAGMA table_info(appointments)")}
        if 'hold_until' not in acols:
            conn.execute("ALTER TABLE appointments ADD COLUMN hold_until TEXT")
        if 'room_id' not in acols:
            conn.execute("ALTER TABLE appointments ADD COLUMN room_id INTEGER")
        # غرف افتراضية أول مرة
        try:
            if not conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0]:
                for nm, kd in (('قاعة الليزر 1', 'ليزر'), ('قاعة الليزر 2', 'ليزر'), ('غرفة التجميل', 'تجميل')):
                    conn.execute("INSERT INTO rooms(name,kind,note,status) VALUES(?,?,'','نشط')", (nm, kd))
                r1 = conn.execute("SELECT id FROM rooms WHERE name='قاعة الليزر 1'").fetchone()[0]
                r2 = conn.execute("SELECT id FROM rooms WHERE name='قاعة الليزر 2'").fetchone()[0]
                r3 = conn.execute("SELECT id FROM rooms WHERE name='غرفة التجميل'").fetchone()[0]
                conn.execute("UPDATE services SET room_id=? WHERE room_id IS NULL AND category='ليزر'", (r1,))
                conn.execute("UPDATE services SET room_id=? WHERE room_id IS NULL AND category!='ليزر'", (r3,))
        except Exception:
            pass
        # المواعيد القديمة اللي اتسجلت قبل القاعات: تاخد قاعة الخدمة الافتراضية (من غير أي تغيير في الوقت)
        try:
            conn.execute("""UPDATE appointments SET room_id=(SELECT s.room_id FROM services s
                            WHERE s.id=appointments.service_id)
                            WHERE room_id IS NULL AND EXISTS (SELECT 1 FROM services s
                            WHERE s.id=appointments.service_id AND s.room_id IS NOT NULL)""")
        except Exception:
            pass
        try:
            pcols = {r[1] for r in conn.execute("PRAGMA table_info(patients)")}
            if 'photo' not in pcols:
                conn.execute("ALTER TABLE patients ADD COLUMN photo TEXT")
        except Exception:
            pass
        for name, decl in (('guest_name', 'TEXT'), ('guest_phone', 'TEXT'), ('guest_age', 'INTEGER')):
            if name not in acols:
                conn.execute('ALTER TABLE appointments ADD COLUMN %s %s' % (name, decl))
        if 'queue_no' not in acols:
            conn.execute('ALTER TABLE appointments ADD COLUMN queue_no INTEGER')
            # ترقيم مواعيد النهارده اللي اتسجل وصولها قبل التحديث — بترتيب وقت الوصول
            try:
                _n = 0
                for (_aid,) in conn.execute(
                        """SELECT id FROM appointments WHERE date=? AND status IN ('arrived','in_session')
                           AND queue_no IS NULL ORDER BY COALESCE(checked_in_at, time), id""",
                        (datetime.date.today().isoformat(),)).fetchall():
                    _n += 1
                    conn.execute("UPDATE appointments SET queue_no=? WHERE id=?", (_n, _aid))
            except Exception:
                pass
        for name, decl in (('cancel_reason', 'TEXT'), ('cancel_by', 'TEXT')):
            if name not in acols:
                conn.execute('ALTER TABLE appointments ADD COLUMN %s %s' % (name, decl))
        conn.execute("""CREATE TABLE IF NOT EXISTS msg_queue(
                      id INTEGER PRIMARY KEY, created_at TEXT, send_at TEXT, audience TEXT,
                      title TEXT, body TEXT, status TEXT, sent_at TEXT, by_name TEXT)""")
        conn.executescript(EXTRA_SCHEMA)
        try:
            ccols2 = {r[1] for r in conn.execute("PRAGMA table_info(consumables)")}
            if 'alert_sent' not in ccols2:
                conn.execute("ALTER TABLE consumables ADD COLUMN alert_sent INTEGER DEFAULT 0")
        except Exception:
            pass
        try:
            ecols = {r[1] for r in conn.execute("PRAGMA table_info(expenses)")}
            for name, decl in (('recurring', 'INTEGER DEFAULT 0'), ('recur_day', 'INTEGER'),
                               ('receipt_file', 'TEXT'), ('recur_parent', 'INTEGER'),
                               ('paid_by', 'TEXT'), ('created_by', 'TEXT'), ('created_at', 'TEXT')):
                if name not in ecols:
                    conn.execute('ALTER TABLE expenses ADD COLUMN %s %s' % (name, decl))
        except Exception:
            pass
        conn.execute("INSERT INTO settings(key,value) VALUES('package_interval_days','21') "
                     "ON CONFLICT(key) DO NOTHING")
        # ---- 7.15: بيانات المريضة الإضافية + دفعات الجلسات ----
        try:
            _pcols = {r[1] for r in conn.execute("PRAGMA table_info(patients)")}
            for _n, _d in (('address', 'TEXT'), ('marital_status', 'TEXT'),
                           ('spouse', 'TEXT'), ('occupation', 'TEXT')):
                if _n not in _pcols:
                    conn.execute('ALTER TABLE patients ADD COLUMN %s %s' % (_n, _d))
        except Exception:
            pass
        # دفعات الجلسات: أول مرة بس بنرحّل قيمة كل جلسة قديمة كدفعة كاملة،
        # عشان أرقام كشف الحساب والفاتورة تفضل زي ما هي بالظبط بعد الترقية.
        try:
            _had_pay = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='session_payments'").fetchone()
            conn.execute("""CREATE TABLE IF NOT EXISTS session_payments(
                          id INTEGER PRIMARY KEY, session_id INTEGER, patient_id INTEGER,
                          amount REAL, method TEXT, ts TEXT, by_name TEXT, note TEXT)""")
            conn.execute("CREATE INDEX IF NOT EXISTS ix_sesspay_session ON session_payments(session_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS ix_sesspay_patient ON session_payments(patient_id)")
            if not _had_pay:
                conn.execute("""INSERT INTO session_payments(session_id, patient_id, amount, method, ts, by_name, note)
                                SELECT id, patient_id,
                                       MAX(0, COALESCE(price,0) - COALESCE(discount,0)) + COALESCE(items_charge,0),
                                       COALESCE(payment_method,''), COALESCE(date,''), 'ترحيل 7.15',
                                       'رصيد افتتاحي — الجلسة كانت محسوبة مدفوعة قبل نظام الدفعات'
                                FROM sessions""")
        except Exception:
            pass
        # لينك صفحة المريضة وتأكيد المواعيد لازم يكون لكل صف توكن
        for tbl in ('patients', 'appointments'):
            for (rid,) in conn.execute("SELECT id FROM %s WHERE token IS NULL OR token=''" % tbl).fetchall():
                conn.execute("UPDATE %s SET token=? WHERE id=?" % tbl,
                             (secrets.token_urlsafe(6).replace('-', '').replace('_', ''), rid))
        conn.commit()
    except Exception:
        pass


def init(reset=False):
    if reset and os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    fresh = not os.path.exists(DB_PATH)
    conn = connect()
    if fresh:
        conn.executescript(SCHEMA)
        seed(conn)
    migrate(conn)
    conn.close()
    return fresh

if __name__ == '__main__':
    print('seeded' if init(reset=True) or True else 'exists', DB_PATH)

# -*- coding: utf-8 -*-
"""عيادات كاندلز — تطبيق Flask (شاشات الويب)."""
import os, io, re, json, sys, sqlite3, datetime, shutil, functools, math, calendar, hmac, hashlib
from flask import (Flask, g, session, redirect, url_for, request, render_template,
                   flash, abort, jsonify, send_from_directory, make_response)
from markupsafe import Markup, escape as _esc
from werkzeug.security import check_password_hash, generate_password_hash
from urllib.parse import quote
import db as DB
import ui
import mailer
import card as CARD
try:
    import report_pdf
except Exception as _e:      # لو مكتبة الـPDF مش موجودة النظام يشتغل عادي
    report_pdf = None
    PDF_IMPORT_ERROR = str(_e) or type(_e).__name__

try:
    import report_xlsx
except Exception as _e:
    report_xlsx = None
    XLSX_IMPORT_ERROR = str(_e) or type(_e).__name__
import secrets

DB.init()   # ينشئ القاعدة أول مرة ويضيف أي جداول/أعمدة جديدة من غير ما يمسح بيانات

def _frozen_base():
    """مجلد ملفات البرنامج (قوالب/ستاتيك) — في نسخة exe بيكون داخل الحزمة."""
    if getattr(sys, 'frozen', False):
        return getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(sys.executable)))
    return os.path.dirname(os.path.abspath(__file__))


BASE = _frozen_base()
app = Flask(__name__, template_folder=os.path.join(BASE, 'templates'),
            static_folder=os.path.join(BASE, 'static'))
app.secret_key = 'noor-laser-center-local-secret'
# كوكي الجلسة: SameSite=Lax صريح (بعض المتصفحات بتتصرف غلط لو مش متحدد)، ومش Secure
# عشان البرنامج بيشتغل محليًا على http أيضًا.
app.config.setdefault('SESSION_COOKIE_SAMESITE', 'Lax')
app.config.setdefault('SESSION_COOKIE_HTTPONLY', True)
app.config['TEMPLATES_AUTO_RELOAD'] = True

ROLE_AR = {'manager': 'مدير النظام', 'secretary': 'سكرتيرة', 'doctor': 'طبيبة'}

# ---------------- db plumbing ----------------
def conn():
    if 'db' not in g:
        g.db = DB.connect()
    return g.db

@app.teardown_appcontext
def _close(exc):
    c = g.pop('db', None)
    if c is not None:
        c.close()

def q(sql, args=(), one=False):
    cur = conn().execute(sql, args)
    rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows

def ex(sql, args=()):
    c = conn()
    cur = c.execute(sql, args)
    c.commit()
    return cur.lastrowid

def fnum(v, default=0.0):
    """رقم آمن من الفورم — بيرجع الافتراضي لو النص مش رقم."""
    try:
        s = str(v).replace(',', '').strip()
        return float(s) if s else float(default)
    except Exception:
        return float(default)


def setting(key, default=''):
    r = q("SELECT value FROM settings WHERE key=?", (key,), one=True)
    return r['value'] if r else default

# الإعدادات متاحة للقوالب: {{ setting('center_name') }}
app.jinja_env.globals.setdefault('setting', setting)

def center():
    """المركز الحالي: اللي اتختار من الهيدر، وإلا الرئيسي."""
    try:
        from flask import session as _s
        cid = _s.get('center_id')
    except Exception:
        cid = None
    if cid:
        r = q("SELECT * FROM centers WHERE id=? AND status='نشط'", (cid,), one=True)
        if r:
            return r
    return q("SELECT * FROM centers WHERE is_main=1", one=True)


@app.route('/centers/<int:cid>/select', methods=['POST'])
def center_select(cid):
    """تبديل المركز الحالي من الهيدر — بيغيّر البيانات المعروضة."""
    r = q("SELECT * FROM centers WHERE id=?", (cid,), one=True)
    if not r:
        abort(404)
    if r['status'] != 'نشط':
        flash('المركز ده موقوف — مش ممكن التبديل ليه', 'err')
        return redirect('/centers')
    from flask import session as _s
    _s['center_id'] = cid
    flash('المركز الحالي بقى: %s' % r['name'], 'ok')
    return redirect(request.form.get('next') or '/centers')

def active_centers():
    return q("SELECT * FROM centers WHERE status='نشط' ORDER BY is_main DESC, id")


def single_center():
    """لو فيه مركز نشط واحد بس — هو المختار تلقائيًا في كل شيء."""
    cs = active_centers()
    return cs[0] if len(cs) == 1 else None


def centers_count():
    return q("SELECT COUNT(*) c FROM centers WHERE status='نشط'", one=True)['c']

# ---------------- auth ----------------
@app.before_request
def _landing_images():
    """صور اللاندنج: بنقدم WebP لو المتصفح بيقبلها + كاش طويل، على نفس المسار .jpg."""
    p = request.path or ''
    if not p.startswith('/static/landing/') or not p.lower().endswith(('.jpg', '.jpeg', '.png')):
        return
    name = p[len('/static/landing/'):]
    if not name or '/' in name or '..' in name:
        return
    folder = os.path.join(app.static_folder, 'landing')
    if 'image/webp' in (request.headers.get('Accept') or ''):
        wname = os.path.splitext(name)[0] + '.webp'
        wdir = os.path.join(folder, 'opt')
        if os.path.exists(os.path.join(wdir, wname)):
            resp = send_from_directory(wdir, wname, mimetype='image/webp', max_age=604800)
            resp.headers['Vary'] = 'Accept'
            return resp
    if os.path.exists(os.path.join(folder, name)):
        resp = send_from_directory(folder, name, max_age=604800)
        resp.headers['Vary'] = 'Accept'
        return resp


@app.before_request
def _recurring_once():
    global _RECUR_DONE
    if _RECUR_DONE:
        return
    _RECUR_DONE = True
    try:
        post_recurring_expenses()
    except Exception:
        pass
    try:
        for _u in q("SELECT id, role FROM users"):
            seed_user_perms(_u['id'], _u['role'])
    except Exception:
        pass


_RECUR_DONE = False


@app.before_request
def load_user():
    uid = session.get('uid')
    g.user = None
    if uid:
        u = q("SELECT * FROM users WHERE id=? AND active=1", (uid,), one=True)
        if u:
            g.user = {'id': u['id'], 'name': fname(u['name']), 'role': u['role'],
                      'username': u['username'], 'doctor_id': u['doctor_id'],
                      'role_ar': ROLE_AR.get(u['role'], u['role']),
                      'ini': DB.initials(fname(u['name']))}

def role_required(*roles):
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*a, **kw):
            if not g.user:
                return redirect(url_for('login', next=request.path))
            if roles and g.user['role'] not in roles:
                abort(403)
            return fn(*a, **kw)
        return wrapper
    return deco


# ---------------- الصلاحيات التفصيلية ----------------
MODULES = [
    ('patients', 'المرضى'), ('appointments', 'الحجوزات'), ('sessions', 'الجلسات'),
    ('services', 'الخدمات والأسعار'), ('packages', 'الباقات'), ('offers', 'العروض والمناسبات'),
    ('inventory', 'المخزون'), ('rooms', 'القاعات'), ('centers', 'المراكز'), ('doctors', 'الأطباء'),
    ('departments', 'الأقسام'), ('expenses', 'المصاريف'), ('dues', 'مستحقات الأطباء'), ('reports', 'الإيراد والتقارير'),
    ('ratings', 'تقييمات المرضى'), ('messages', 'الرسائل'), ('settings', 'الإعدادات'),
    ('backup', 'النسخ الاحتياطي'), ('users', 'الموظفون'),
]
MODULE_KEYS = [k for k, _ in MODULES]
MODULE_LABELS = dict(MODULES)
PERM_COLS = ('can_view', 'can_add', 'can_edit', 'can_delete')
PERM_LABELS = {'can_view': 'عرض', 'can_add': 'إضافة', 'can_edit': 'تعديل', 'can_delete': 'حذف'}

# القيم الافتراضية لكل دور — نفس سلوك البرنامج الحالي بالظبط
_ALL = {c: 1 for c in PERM_COLS}
_NO = {c: 0 for c in PERM_COLS}


def _p(**kw):
    d = {c: 0 for c in PERM_COLS}
    d.update(kw)
    return d


ROLE_DEFAULTS = {
    'manager': {m: dict(_ALL) for m in MODULE_KEYS},
    # القيم دي مستخرجة من صلاحيات الراوتس الحالية بالظبط (اتحاد الأدوار على كل راوت في الموديول)
    'secretary': {
        'patients': _p(can_view=1, can_add=1, can_edit=1),
        'appointments': _p(can_view=1, can_add=1, can_edit=1),
        'sessions': _p(can_view=1, can_add=1, can_edit=1),
        'services': _p(can_view=1),
        'departments': _p(can_view=1),
        'packages': _p(can_add=1, can_edit=1),
        'offers': _p(can_view=1, can_edit=1),
        'rooms': _p(can_view=1),
        'messages': _p(can_view=1),
    },
    'doctor': {
        'patients': _p(can_view=1),
        'appointments': _p(can_view=1),
        'sessions': _p(can_view=1, can_add=1, can_edit=1),
        'doctors': _p(can_view=1),
    },
}

# أجزاء جوه كل صفحة: (المفتاح، الاسم، العمليات المسموحة للجزء)
# التوجلز الفرعية بتظهر تحت كل موديول في صفحة المستخدمين والصلاحيات
PARTS = {
    'patients': [('info', 'بيانات المريضة', ('view', 'edit')),
                 ('clinical', 'الملف الطبي والتشخيص', ('view', 'edit')),
                 ('sessions', 'جلسات الحالة', ('view', 'add', 'edit', 'delete')),
                 ('payments', 'المدفوعات والدفعات', ('view', 'add', 'delete')),
                 ('print', 'الطباعة والكشف', ('view',))],
    'appointments': [('confirm', 'تأكيد المواعيد', ('edit',)),
                     ('edit', 'تعديل وتحريك الميعاد', ('edit',)),
                     ('cancel', 'إلغاء المواعيد', ('edit',))],
    'sessions': [('payment', 'تسجيل دفعة', ('add',)),
                 ('discount', 'عمل خصم', ('edit',)),
                 ('consumables', 'المستهلكات المستخدمة', ('add', 'edit')),
                 ('rating', 'تقييم الجلسة', ('add', 'edit'))],
    'services': [('price', 'تعديل السعر', ('edit',)),
                 ('archive', 'أرشيف الأسعار وسجل التغييرات', ('view',)),
                 ('consumables', 'مستهلكات الخدمة', ('view', 'add', 'edit', 'delete')),
                 ('delete', 'حذف خدمة', ('delete',))],
    'inventory': [('supply', 'توريد جديد', ('add',)),
                  ('prices', 'أسعار التوريد والتكلفة', ('view',)),
                  ('min', 'حد الطلب والتنبيهات', ('edit',))],
    'users': [('numbers', 'عرض أرقام المرتبات', ('view',)),
              ('pay', 'صرف المرتب', ('add',)),
              ('vouchers', 'فواتير الصرف', ('view',)),
              ('attendance', 'الحضور والانصراف', ('view', 'edit'))],
}
PART_ACTIONS = {m: {k: acts for k, _l, acts in rows} for m, rows in PARTS.items()}
PART_LABELS = {m: {k: l for k, l, _a in rows} for m, rows in PARTS.items()}


def part_rows(uid=None):
    """صلاحيات الأجزاء المخزنة لمستخدم: {(module, part): {can_view: ..}}"""
    u = g.get('user') or {}
    uid = uid or u.get('id')
    out = {}
    try:
        for r in q("SELECT * FROM perm_parts WHERE user_id=?", (uid,)):
            out[(r['module'], r['part'])] = {c: (1 if r[c] else 0) for c in PERM_COLS}
    except Exception:
        return {}
    return out


def can_part(module, part, action='view'):
    """صلاحية جزء جوه صفحة: المدير دايمًا، وغيره لازم يكون عنده الصلاحية على الصفحة الأول،
    وبعدها صلاحية الجزء لو متسجلة — ولو مش متسجلة بيورث صلاحية الصفحة."""
    u = g.get('user') or {}
    if not u:
        return False
    if u.get('role') == 'manager':
        return True
    mp = (user_perms() or {}).get(module) or {}
    if not mp.get('can_' + action):
        return False
    sp = part_rows().get((module, part))
    if not sp:
        return True
    return bool(sp.get('can_' + action))


def need_part(module, part, action='view'):
    """ديكوريتور: الراوت ده محتاج صلاحية الجزء — بيرجع 403 لو مش مسموح."""
    def deco(fn):
        @functools.wraps(fn)
        def w(*a, **kw):
            if not can_part(module, part, action):
                abort(403)
            return fn(*a, **kw)
        return w
    return deco


# كل راوت → (الموديول، العملية)
ENDPOINT_PERMS = {}


def _ep(module, action, *names):
    for n in names:
        ENDPOINT_PERMS[n] = (module, action)


_ep('patients', 'view', 'patients', 'patient_file', 'case_sessions', 'patient_card_page', 'patient_statement_pdf',
    'patient_card_png', 'patient_clinical', 'patient_file_pdf')
_ep('patients', 'add', 'patients_new', 'patient_photo_add', 'patient_consent', 'patient_quick_new')
_ep('patients', 'edit', 'patient_reset_password', 'patient_send_card', 'patient_account_toggle')
_ep('patients', 'delete', 'patient_photo_delete')
_ep('appointments', 'view', 'appointments', 'today_screen', 'upcoming', 'waitlist_page', 'doctor_off_page', 'missed_appts')
_ep('appointments', 'add', 'quick_booking', 'patient_booking', 'appt_confirm')
_ep('appointments', 'edit', 'appt_status', 'appointment_room', 'appt_reassign', 'appt_move', 'day_close')
_ep('sessions', 'view', 'queue', 'session_screen', 'session_report', 'my_sessions', 'doctor_dashboard',
    'session_invoice_pdf', 'session_aftercare_pdf', 'session_prescription_pdf', 'session_prescription_png',
    'session_report_pdf', 'session_record')
_ep('sessions', 'add', 'session_close', 'session_report_save')
_ep('sessions', 'edit', 'session_report_save', 'queue_reorder')
_ep('services', 'view', 'services_view', 'service_items_page', 'service_history')
_ep('services', 'add', 'service_new')
_ep('services', 'edit', 'service_save', 'service_toggle', 'service_prep')
_ep('services', 'delete', 'service_delete')
_ep('packages', 'view', 'packages')
_ep('packages', 'add', 'package_new', 'package_next_route')
_ep('packages', 'edit', 'package_save', 'package_renew')
_ep('packages', 'delete', 'package_delete')
_ep('offers', 'view', 'offers', 'offer_send', 'offer_bulk', 'offer_batch_page')
_ep('offers', 'add', 'offers_new')
_ep('offers', 'edit', 'offer_save', 'offers_status', 'offer_queue_sent')
_ep('offers', 'delete', 'offer_delete')
_ep('inventory', 'view', 'inventory', 'inventory_history')
_ep('inventory', 'add', 'inventory_add', 'inventory_item_new')
_ep('inventory', 'edit', 'inventory_item_save', 'inventory_min', 'inventory_alert_now')
_ep('inventory', 'delete', 'inventory_item_delete')
_ep('rooms', 'view', 'rooms')
_ep('rooms', 'add', 'room_new')
_ep('rooms', 'edit', 'room_save', 'room_services')
_ep('rooms', 'delete', 'room_delete')
_ep('centers', 'view', 'centers')
_ep('centers', 'add', 'centers_new')
_ep('centers', 'edit', 'centers_save', 'centers_toggle')
_ep('centers', 'delete', 'centers_delete')
_ep('doctors', 'view', 'doctors', 'doctor_file')
_ep('doctors', 'add', 'doctors_save')
_ep('doctors', 'edit', 'doctors_save', 'doctor_services_save', 'doctor_centers_save', 'doctor_toggle')
# doctor_attendance_mark: لا يوجد موديول — الراوت نفسه بيسمح للمدير والسكرتيرة بس
_ep('departments', 'view', 'departments_page')
_ep('departments', 'add', 'department_new')
_ep('departments', 'edit', 'department_save', 'department_toggle', 'department_move', 'department_assign')
_ep('departments', 'delete', 'department_delete')
_ep('expenses', 'view', 'expenses_page')
_ep('expenses', 'add', 'expense_new')
_ep('expenses', 'edit', 'expense_save')
_ep('expenses', 'delete', 'expense_delete')
_ep('dues', 'view', 'dues', 'doctor_self_pdf', 'dues_pdf_all', 'dues_xlsx',
    'doctor_dues_pdf', 'dues_handover_pdf', 'payout_voucher')
# dues_handover_pdf: لا يوجد موديول — الراوت نفسه بيسمح للمدير وللطبيبة على فواتيرها بس
_ep('dues', 'add', 'dues_pay', 'dues_handover')
_ep('reports', 'view', 'revenue', 'revenue_pdf', 'revenue_xlsx', 'revenue_profit_pdf', 'revenue_profit_xlsx',
    'consumables_report', 'consumables_report_xlsx', 'consumables_report_pdf',
    'monthly_report', 'daily_report_page', 'monthly_mail_page', 'custom_report_page', 'custom_report_pdf',
    'custom_report_xlsx', 'daily_report_pdf', 'daily_report_xlsx', 'daily_report_csv', 'monthly_report_pdf',
    'monthly_report_xlsx', 'monthly_report_csv', 'daily_report_chart', 'inactive_report', 'dashboard',
    'audit_page', 'revenue_by_xlsx', 'ref_doctor_report_pdf', 'ref_doctor_report_xlsx',
    'drugs_report_pdf', 'drugs_report_xlsx', 'visits_report_xlsx', 'drugs_xlsx', 'drugs_template_xlsx')
_ep('reports', 'edit', 'daily_report_settings')
_ep('ratings', 'view', 'ratings_page', 'ratings_dashboard')
_ep('messages', 'view', 'auto_messages', 'settings_messages')
_ep('messages', 'add', 'msg_new')
_ep('messages', 'edit', 'msg_save', 'msg_toggle', 'settings_message_save', 'settings_message_reset')
_ep('messages', 'delete', 'msg_delete')
_ep('settings', 'view', 'settings', 'landing_settings', 'landing_blocks_page')
_ep('settings', 'edit', 'landing_blocks_save', 'landing_blocks_delete', 'landing_blocks_move', 'landing_blocks_toggle', 'settings_landing_prices', 'landing_settings_save', 'landing_settings_templates', 'landing_settings_image', 'settings_save', 'settings_fonts', 'settings_fonts_upload', 'settings_theme',
    'settings_logo', 'settings_logo_remove', 'email_settings', 'email_test', 'settings_reset')
_ep('backup', 'view', 'backup', 'backup_download')
_ep('backup', 'add', 'backup_now')
_ep('backup', 'edit', 'backup_settings', 'backup_restore')
_ep('users', 'view', 'settings', 'user_page', 'hr_page', 'hr_pdf', 'hr_xlsx', 'hr_payslip_pdf',
    'hr_payslip_xlsx', 'hr_voucher_pdf')
_ep('users', 'add', 'user_new')
_ep('users', 'edit', 'user_save', 'hr_salary', 'hr_attendance', 'hr_leave', 'hr_advance')
_ep('users', 'delete', 'user_delete')


_ep('users', 'view', 'permissions_page')
_ep('users', 'edit', 'permissions_save')
_ep('reports', 'view', 'visits_report', 'visits_report_xlsx', 'ref_doctors_page',
    'ref_doctor_report', 'ref_doctor_report_pdf', 'ref_doctor_report_xlsx')
_ep('settings', 'view', 'drugs_page', 'drugs_xlsx', 'drugs_template_xlsx', 'drugs_usage_page',
    'drugs_usage_xlsx', 'drugs_usage_pdf')
_ep('settings', 'edit', 'drug_save', 'drug_delete', 'drugs_import')


_ep('patients', 'edit', 'patient_avatar_upload', 'patient_avatar_delete')
_ep('doctors', 'edit', 'doctor_photo_delete')


def user_perms(user_id=None):
    """صلاحيات مستخدم — المدير دايمًا كل شيء."""
    u = g.get('user') or {}
    uid = user_id or u.get('id')
    if u.get('role') == 'manager' and (user_id is None or user_id == u.get('id')):
        return {m: dict(_ALL) for m in MODULE_KEYS}
    rows = q("SELECT * FROM permissions WHERE user_id=?", (uid,))
    out = {}
    for m in MODULE_KEYS:
        out[m] = {c: 0 for c in PERM_COLS}
    for r in rows:
        if r['module'] in out:
            out[r['module']] = {c: (1 if r[c] else 0) for c in PERM_COLS}
    return out


def seed_user_perms(uid, role=None):
    """يكتب الصلاحيات الافتراضية للموظف لو مالوش صفوف،
    وأي موديول جديد بيتضاف للموظفين القدامى بالافتراضي الخاص بـ دوره —
    من غير ما يلمس أي موديول متسجل بالفعل (حتى لو متقفّل)."""
    if not role:
        r = q("SELECT role FROM users WHERE id=?", (uid,), one=True)
        role = r['role'] if r else 'secretary'
    defaults = ROLE_DEFAULTS.get(role, ROLE_DEFAULTS['secretary'])
    have = {r['module'] for r in q("SELECT module FROM permissions WHERE user_id=?", (uid,))}
    for m in MODULE_KEYS:
        if m in have:
            continue
        p = defaults.get(m, _NO)
        ex("""INSERT INTO permissions(user_id,module,can_view,can_add,can_edit,can_delete)
              VALUES(?,?,?,?,?,?) ON CONFLICT(user_id,module) DO NOTHING""",
           (uid, m, p['can_view'], p['can_add'], p['can_edit'], p['can_delete']))


DOC_AVATAR_SVG = (
    '<svg viewBox="0 0 48 48" width="%d" height="%d" role="img" aria-label="طبيب" class="dava-svg">'
    '<circle cx="24" cy="24" r="24" fill="var(--rose-l)"/>'
    '<circle cx="24" cy="18.6" r="7.1" fill="var(--rose)" opacity=".85"/>'
    '<path d="M9.6 41.2c1.5-7.4 7.2-11.8 14.4-11.8s12.9 4.4 14.4 11.8z" fill="var(--rose)" opacity=".85"/>'
    '<path d="M20.3 30.1 24 33.9l3.7-3.8" stroke="var(--rose-l)" stroke-width="1.7" fill="none" '
    'stroke-linecap="round" stroke-linejoin="round"/>'
    '</svg>')


PAT_AVATAR_SVG = (
    '<svg viewBox="0 0 48 48" width="%d" height="%d" role="img" aria-label="مريضة" class="dava-svg">'
    '<circle cx="24" cy="24" r="24" fill="var(--rose-l)"/>'
    '<path d="M24 11.4c4.6 0 8 3.5 8 8.2 0 2-.3 3.4-.8 4.6 1.6.9 2.6 2.2 2.6 3.4 0 2.2-2.4 3.6-6 3.6h-7.6c-3.6 0-6-1.4-6-3.6 0-1.2 1-2.5 2.6-3.4-.5-1.2-.8-2.6-.8-4.6 0-4.7 3.4-8.2 8-8.2z" '
    'fill="var(--rose)" opacity=".8"/>'
    '<path d="M10.6 41.4c1.6-6.6 6.9-10.6 13.4-10.6s11.8 4 13.4 10.6z" fill="var(--rose)" opacity=".8"/>'
    '</svg>')


@app.template_global()
def pat_ava(p, size=34):
    """صورة المريضة: المرفوعة لو موجودة، وإلا أفاتار SVG افتراضي بنفس ألوان البرنامج."""
    if p is None:
        ph = ''
    elif isinstance(p, dict):
        ph = p.get('photo') or ''
    else:
        try:
            ph = p['photo'] or ''
        except Exception:
            ph = ''
    if ph and (ph.startswith('/') or ph.startswith('http')):
        return Markup('<span class="dava" style="width:%dpx;height:%dpx"><img src="%s" alt=""></span>'
                      % (size, size, _esc(ph)))
    return Markup('<span class="dava" style="width:%dpx;height:%dpx">%s</span>'
                  % (size, size, PAT_AVATAR_SVG % (size, size)))


@app.route('/patients/<int:pid>/photo', methods=['POST'])
def patient_avatar_upload(pid):
    up = request.files.get('photo')
    if up and up.filename:
        try:
            os.makedirs(PHOTO_DIR, exist_ok=True)
            ext = os.path.splitext(up.filename)[1].lower()[:6] or '.jpg'
            fname = 'pat-%s%s' % (secrets.token_hex(6), ext)
            up.save(os.path.join(PHOTO_DIR, fname))
            ex("UPDATE patients SET photo=? WHERE id=?", ('/static/photos/' + fname, pid))
            flash('تم تحديث صورة المريضة', 'ok')
        except Exception:
            flash('مش قادر أحفظ الصورة', 'err')
    return redirect('/patients/%d' % pid)


@app.route('/patients/<int:pid>/photo/delete', methods=['POST'])
def patient_avatar_delete(pid):
    ex("UPDATE patients SET photo=NULL WHERE id=?", (pid,))
    flash('تم حذف صورة المريضة', 'ok')
    return redirect('/patients/%d' % pid)


@app.template_global()
def doc_ava(d, size=34):
    """صورة الطبيب: الصورة المرفوعة لو موجودة، وإلا أفاتار طبي SVG افتراضي (مش حروف)."""
    ph = (d.get('photo') if isinstance(d, dict) else (d['photo'] if d is not None else '')) or ''
    if ph and (ph.startswith('/') or ph.startswith('http')):
        return Markup('<span class="dava" style="width:%dpx;height:%dpx"><img src="%s" alt=""></span>'
                      % (size, size, _esc(ph)))
    return Markup('<span class="dava" style="width:%dpx;height:%dpx">%s</span>'
                  % (size, size, DOC_AVATAR_SVG % (size, size)))


@app.context_processor
def _inject_depts():
    try:
        return {'depts': q("SELECT id, name FROM departments WHERE COALESCE(active,1)=1 ORDER BY COALESCE(sort,99), name")}
    except Exception:
        return {'depts': []}


@app.template_global()
def ar_ts(v):
    """تاريخ ووقت عربي موحد: «31 ديسمبر 2026 · 3:35 م»."""
    try:
        dt = datetime.datetime.fromisoformat(str(v or '')[:19])
    except Exception:
        return v or ''
    return '%s %d %s · %s' % (DB.WEEKDAYS[dt.weekday()], dt.day,
                              DB.MONTHS[dt.month - 1], DB.t12(dt.strftime('%H:%M')))


@app.template_global()
def age_of(p):
    """السن بيتحسب من تاريخ الميلاد كل مرة — ولو لا يوجد تاريخ ميلاد نرجع السن المخزّن."""
    bd = ''
    try:
        bd = (p['birth_date'] if p is not None else '') or ''
    except Exception:
        bd = ''
    try:
        d = datetime.date.fromisoformat(str(bd)[:10])
        t = DB.today()
        a = t.year - d.year - ((t.month, t.day) < (d.month, d.day))
        if 0 <= a <= 120:
            return a
        return None
    except Exception:
        pass
    try:
        return int(p['age'] or 0) or None
    except Exception:
        return None


@app.template_global()
def time_opts(value=''):
    """خيارات الوقت بالعربي 12 ساعة (12:00 م / 8:00 م) بقيم 24 ساعة للسيرفر."""
    cur = str(value or '').strip()[:5]
    out = []
    for h in range(24):
        for m in (0, 30):
            v = '%02d:%02d' % (h, m)
            out.append('<option value="%s"%s>%s</option>'
                       % (v, ' selected' if cur == v else '', DB.t12(v)))
    return Markup(''.join(out))


@app.template_global()
def date_period(a, b):
    """فترة موحدة الشكل: «21 نوفمبر – 21 ديسمبر 2026» (السنة مرة واحدة لو نفس السنة)."""
    try:
        d1 = datetime.date.fromisoformat(str(a)[:10])
        d2 = datetime.date.fromisoformat(str(b)[:10])
    except Exception:
        return '%s – %s' % (a or '', b or '')
    left = '%d %s' % (d1.day, DB.MONTHS[d1.month - 1])
    right = '%d %s' % (d2.day, DB.MONTHS[d2.month - 1])
    if d1.year == d2.year:
        return '%s – %s %d' % (left, right, d2.year)
    return '%s %d – %s %d' % (left, d1.year, right, d2.year)


@app.template_global()
def tpl_parse(body):
    """تفكيك قالب الروشتة لسطور أدوية: اسم | جرعة | مرات | مدة | تعليمات"""
    out = []
    for ln in (body or '').split('\n'):
        if not ln.strip():
            continue
        parts = [x.strip() for x in ln.split('|')]
        while len(parts) < 5:
            parts.append('')
        out.append({'name': parts[0], 'dose': parts[1], 'freq': parts[2],
                    'dur': parts[3], 'usage': parts[4], 'raw': ln.strip()})
    return out


@app.template_global()
def date_ar(d):
    """تاريخ عربي بالشهر والسنة: «12 مارس 1997» — للتواريخ اللي محتاجة سنة (الميلاد)."""
    if not d:
        return ''
    try:
        if isinstance(d, str):
            d = datetime.date.fromisoformat(str(d)[:10])
        return '%d %s %d' % (d.day, DB.MONTHS[d.month - 1], d.year)
    except Exception:
        return str(d)


@app.template_global()
def day_ar_y(d):
    """زي day_ar بس بالسنة: «الأربعاء 31 ديسمبر 2025»."""
    try:
        return '%s %d' % (DB.day_ar(d), datetime.date.fromisoformat(str(d)[:10]).year)
    except Exception:
        return str(d or '')


@app.template_global()
def can_part_t(module, part, action='view'):
    """نسخة للقوالب: {{ can_part_t('patients','payments','add') }}"""
    return can_part(module, part, action)


@app.template_global()
def can(module, action='view'):
    """هل المستخدم الحالي عنده الصلاحية دي؟"""
    u = g.get('user') or {}
    if not u:
        return False
    if u.get('role') == 'manager':
        return True
    col = 'can_' + action
    p = user_perms().get(module) or {}
    return bool(p.get(col))


def dl_key(uid=None):
    """مفتاح تحميل للمستخدم الحالي — بيتحط في لينكات PDF/Excel عشان التنزيل يشتغل
    حتى لو المتصفح بعت الطلب من غير كوكيز (بيحصل في دوانلود مانجر الموبايل)."""
    u = uid or ((g.get('user') or {}).get('id'))
    if not u:
        return ''
    day = DB.iso(DB.today())
    sig = hmac.new(app.secret_key.encode('utf-8'), ('dl|%s|%s' % (u, day)).encode('utf-8'),
                   hashlib.sha256).hexdigest()[:24]
    return '%s.%s' % (u, sig)


def dl_user():
    """يقرا المفتاح من اللينك ويرجّع صاحب الحساب لو التوقيع صحيح (النهارده أو إمبارح)."""
    k = request.args.get('k') or ''
    if '.' not in k:
        return None
    uid, sig = k.split('.', 1)
    if not uid.isdigit():
        return None
    for day in (DB.iso(DB.today()), DB.iso(DB.today() - datetime.timedelta(days=1))):
        exp = hmac.new(app.secret_key.encode('utf-8'), ('dl|%s|%s' % (uid, day)).encode('utf-8'),
                       hashlib.sha256).hexdigest()[:24]
        if hmac.compare_digest(sig, exp):
            return int(uid)
    return None


_DL_EPS = None


def dl_endpoints():
    """كل راوت بيرجّع ملف (pdf/xlsx/csv/png) — بيتحسب تلقائي من خريطة الراوتس."""
    global _DL_EPS
    if _DL_EPS is None:
        _DL_EPS = {r.endpoint for r in app.url_map.iter_rules()
                   if re.search(r'\.(pdf|xlsx|csv|png)$', str(r))}
    return _DL_EPS


@app.template_global()
def dlk():
    return dl_key()


# صفحات مفتوحة من غير تسجيل دخول (للمريضة أو للدخول نفسه)
PUBLIC_ENDPOINTS = {'landing', 'landing_p',
                    'home', 'login', 'logout', 'static', 'font_css', 'theme_css', 'patient_booking',
                    'api_booking_options', 'appt_confirm_link', 'guest_account',
                    'patient_book', 'patient_family_add', 'patient_home', 'patient_login', 'appointment_ics', 'appointment_gcal',
                    'patient_logout', 'patient_password', 'patient_portal', 'patient_rate',
                    'patient_session', 'patient_care', 'patient_wait', 'patient_alerts_page', 'patient_alerts_read', 'waiting_screen'}


@app.before_request
def _check_perms():
    """التحقق الفعلي من الصلاحيات في كل راوت (مش إخفاء واجهة بس)."""
    ep = request.endpoint
    if not ep:
        return
    try:
        if g.get('user') and setting('last_daily_run') != DB.iso(DB.today()):
            ex("INSERT INTO settings(key,value) VALUES('last_daily_run',?) "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (DB.iso(DB.today()),))
            daily_jobs()
    except Exception:
        pass
    if session.get('pid') and ep not in ('patient_logout', 'static', 'font_css', 'theme_css'):
        _pp = q("SELECT account_active FROM patients WHERE id=?", (session.get('pid'),), one=True)
        if _pp is not None and _pp['account_active'] is not None and not _pp['account_active']:
            session.pop('pid', None)
            flash('حسابك موقوف — كلّمي استقبال العيادة لتفعيله.', 'err')
            return redirect('/patient/login')
    need = ENDPOINT_PERMS.get(ep)
    u = g.get('user')
    # لينك تحميل موقّع = صاحب التوقيع، حتى لو المتصفح شايل جلسة لحساب تاني
    # (جهاز الاستقبال مشترك: السكرتيرة داخلة والمدير باعت لينك، أو لينك اتفتح في متصفح فيه جلسة قديمة).
    if ep in dl_endpoints():
        _du = dl_user()
        if _du:
            _row = q("SELECT * FROM users WHERE id=? AND active=1", (_du,), one=True)
            if _row:
                g.user = {'id': _row['id'], 'name': fname(_row['name']), 'role': _row['role'],
                          'username': _row['username'], 'doctor_id': _row['doctor_id'],
                          'role_ar': ROLE_AR.get(_row['role'], _row['role']),
                          'ini': DB.initials(fname(_row['name']))}
                u = g.user
    if not u:
        if ep in PUBLIC_ENDPOINTS:
            return
        return redirect(url_for('login', next=request.path))
    if u.get('role') == 'manager':
        return
    if not need:
        return
    module, action = need
    p = (user_perms() or {}).get(module) or {}
    if p.get('can_' + action):
        return
    try:
        log_action('مرفوض', '%s → %s' % (ep, module))
    except Exception:
        pass
    abort(403)


ROLE_LABELS = {'manager': 'مدير', 'secretary': 'سكرتيرة', 'doctor': 'طبيب/طبيبة'}


MSG_KIND_AR = {'confirm': 'تأكيد حجز', 'reminder': 'تذكير بالموعد', 'aftercare': 'تعليمات بعد الجلسة',
               'pkg_alert': 'تنبيه باقة', 'email_prep': 'تجهيز إيميل', 'bulk': 'إرسال جماعي',
               'move': 'نقل موعد', 'season': 'عرض مناسبة', 'rate': 'طلب تقييم'}


_NAME_ABBR = re.compile(r'^\s*(?:(?:[أا]\s*\.\s*)?د\s*\.\s*|م\s*\.\s*|أ\s*\.\s*|ا\s*\.\s*)')


_ABBR_ANY = re.compile(r'(?<![\w\u0621-\u064A])(?:(?:[أا]\s*\.\s*)?د\s*\.\s*|م\s*\.\s*|أ\s*\.\s*)')


@app.template_filter('denabbr')
def denabbr(text):
    """بيشيل الاختصارات (م. / أ. / د.) من نص جاهز زي عناوين التنبيهات."""
    return _ABBR_ANY.sub('', str(text or '')).strip()


def fname(name):
    """اسم المستخدم كامل من غير اختصارات (م. / أ. / د.) — بنشيل اللقب المختصر بس."""
    raw = str(name or '')
    s = ' '.join(raw.split())
    for _ in range(3):
        t = _NAME_ABBR.sub('', s)
        if t == s:
            break
        s = t
    return s.strip() or raw


def role_ar(x):
    """اسم الدور بالعربي — أي مفتاح إنجليزي بيتحوّل، وأي شيء تانية بتفضل زي ما هي."""
    return ROLE_AR.get(x or '', x or '')


@app.template_global()
def msg_kind_ar(x):
    return MSG_KIND_AR.get(x or '', x or '')


def _perm_grid(uid, role):
    return {m: dict(_ALL) for m in MODULE_KEYS} if role == 'manager' else user_perms(uid)


def parts_json(uid):
    return {'%s|%s' % (m, p): v for (m, p), v in part_rows(uid).items()}


def _perm_counts(grid):
    """عدد الموديولات المفتوحة وعدد الصلاحيات — للعرض السريع في راس الكارت."""
    mods = sum(1 for m in grid if (grid[m].get('can_view') or 0))
    acts = sum(1 for m in grid for c in PERM_COLS if grid[m].get(c))
    return mods, acts


@app.route('/permissions')
def permissions_page():
    me = (g.get('user') or {})
    if me.get('role') != 'manager':
        flash('الصفحة دي للمديرين بس', 'err')
        return redirect('/dashboard')
    users_list = q("SELECT * FROM users ORDER BY active DESC, role, id")
    for u in users_list:
        seed_user_perms(u['id'], u['role'])
    grid, counts, parts = {}, {}, {}
    for u in users_list:
        grid[u['id']] = _perm_grid(u['id'], u['role'])
        counts[u['id']] = _perm_counts(grid[u['id']])
        parts[u['id']] = part_rows(u['id'])
    managers = [u for u in users_list if u['role'] == 'manager' and u['active']]
    return render_template('permissions.html', active='المستخدمون والصلاحيات', users_list=users_list, grid=grid,
                           modules=MODULES, cols=PERM_COLS, col_labels=PERM_LABELS, counts=counts,
                           me_id=me.get('id'), n_managers=len(managers), parts=parts, parts_def=PARTS,
                           part_actions=PART_ACTIONS,
                           role_labels=ROLE_LABELS, days=DB.WEEKDAYS,
                           centers_list=q("SELECT id,name,status,is_main FROM centers ORDER BY is_main DESC, id"),
                           doctors_list=q("SELECT id,name FROM doctors ORDER BY active DESC, name"))


@app.route('/permissions/<int:uid>/save', methods=['POST'])
def permissions_save(uid):
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not u:
        abort(404)
    if u['role'] == 'manager':
        flash('المدير عنده كل الصلاحيات دايمًا — مينفعش تتقفل عليه', 'err')
        return redirect('/permissions')
    f = request.form
    mode = f.get('mode') or 'custom'
    if mode == 'all':
        vals = {m: {c: 1 for c in PERM_COLS} for m in MODULE_KEYS}
    elif mode == 'role':
        vals = ROLE_DEFAULTS.get(u['role'], ROLE_DEFAULTS['secretary'])
        vals = {m: dict(vals.get(m, _NO)) for m in MODULE_KEYS}
    else:
        vals = {}
        for m in MODULE_KEYS:
            vals[m] = {c: 1 if f.get('%s_%s' % (m, c)) else 0 for c in PERM_COLS}
    for m in MODULE_KEYS:
        v = vals[m]
        ex("""INSERT INTO permissions(user_id,module,can_view,can_add,can_edit,can_delete) VALUES(?,?,?,?,?,?)
              ON CONFLICT(user_id,module) DO UPDATE SET can_view=excluded.can_view, can_add=excluded.can_add,
              can_edit=excluded.can_edit, can_delete=excluded.can_delete""",
           (uid, m, v['can_view'], v['can_add'], v['can_edit'], v['can_delete']))
    _n = sum(1 for m in MODULE_KEYS if vals[m]['can_view'])
    log_action('صلاحيات', '%s: %s · %d موديول بعرض' % (u['name'], {'all': 'الكل', 'role': 'زي الدور'}.get(mode, 'مخصص'), _n))
    flash('تم حفظ صلاحيات %s' % u['name'], 'ok')
    return redirect('/permissions')


def _perm_user(uid):
    return q("SELECT * FROM users WHERE id=?", (uid,), one=True)


def _last_active_manager(uid):
    """هل ده آخر حساب مدير نشط؟ (ما ينفعش يتقفل أو يتنزّل دوره)."""
    return _cnt('users', "role='manager' AND active=1 AND id<>?", (uid,)) == 0


@app.route('/permissions/<int:uid>/toggle', methods=['POST'])
def permissions_toggle(uid):
    """توجل واحد: صلاحية واحدة لمستخدم واحد — بتحفظ فورًا وبترجع الحالة الجديدة."""
    me = (g.get('user') or {})
    if me.get('role') != 'manager':
        return jsonify(ok=False, error='الصلاحيات دي للمديرين بس'), 403
    u = _perm_user(uid)
    if not u:
        return jsonify(ok=False, error='المستخدم مش موجود'), 404
    if u['role'] == 'manager':
        return jsonify(ok=False, error='المدير عنده كل الصلاحيات دايمًا'), 400
    module = (request.form.get('module') or '').strip()
    col = (request.form.get('col') or '').strip()
    val = 1 if str(request.form.get('value')) in ('1', 'true', 'on', 'True') else 0
    if module not in MODULE_KEYS or col not in PERM_COLS:
        return jsonify(ok=False, error='بند غير معروف'), 400
    seed_user_perms(uid, u['role'])
    row = user_perms(uid).get(module) or dict(_NO)
    row = {c: (1 if row.get(c) else 0) for c in PERM_COLS}
    row[col] = val
    if col == 'can_view' and not val:
        # من غير عرض بدون إضافة أو تعديل أو حذف — البند كله بيتقفل
        row = {c: 0 for c in PERM_COLS}
    elif col != 'can_view' and val:
        # أي عملية تفتح العرض معاها
        row['can_view'] = 1
    ex("""INSERT INTO permissions(user_id,module,can_view,can_add,can_edit,can_delete) VALUES(?,?,?,?,?,?)
          ON CONFLICT(user_id,module) DO UPDATE SET can_view=excluded.can_view, can_add=excluded.can_add,
          can_edit=excluded.can_edit, can_delete=excluded.can_delete""",
       (uid, module, row['can_view'], row['can_add'], row['can_edit'], row['can_delete']))
    log_action('صلاحيات', '%s: %s · %s = %s' % (u['name'], MODULE_LABELS.get(module, module),
                                                PERM_LABELS[col], 'مسموح' if val else 'مقفول'))
    grid = user_perms(uid)
    mods, acts = _perm_counts(grid)
    return jsonify(ok=True, row=row, module=module, mods=mods, acts=acts, parts=parts_json(uid),
                   msg='%s · %s: %s' % (MODULE_LABELS.get(module, module), PERM_LABELS[col],
                                        'مسموح' if row[col] else 'مقفول'))


@app.route('/permissions/<int:uid>/part', methods=['POST'])
def permissions_part(uid):
    """توجل جزء جوه صفحة — بتحفظ فورًا."""
    me = (g.get('user') or {})
    if me.get('role') != 'manager':
        return jsonify(ok=False, error='الصلاحيات دي للمديرين بس'), 403
    u = _perm_user(uid)
    if not u:
        return jsonify(ok=False, error='المستخدم مش موجود'), 404
    if u['role'] == 'manager':
        return jsonify(ok=False, error='المدير عنده كل الصلاحيات دايمًا'), 400
    module = (request.form.get('module') or '').strip()
    part = (request.form.get('part') or '').strip()
    col = (request.form.get('col') or '').strip()
    val = 1 if str(request.form.get('value')) in ('1', 'true', 'on', 'True') else 0
    acts = PART_ACTIONS.get(module) or {}
    if part not in acts or col not in PERM_COLS:
        return jsonify(ok=False, error='بند غير معروف'), 400
    if col.replace('can_', '') not in acts[part]:
        return jsonify(ok=False, error='العملية دي مش منطبقة على الجزء ده'), 400
    cur = part_rows(uid).get((module, part)) or dict(_NO)
    cur = {c: (1 if cur.get(c) else 0) for c in PERM_COLS}
    cur[col] = val
    if col == 'can_view' and not val:
        cur = {c: 0 for c in PERM_COLS}
    elif col != 'can_view' and val:
        cur['can_view'] = 1
    ex("""INSERT INTO perm_parts(user_id,module,part,can_view,can_add,can_edit,can_delete) VALUES(?,?,?,?,?,?,?)
          ON CONFLICT(user_id,module,part) DO UPDATE SET can_view=excluded.can_view, can_add=excluded.can_add,
          can_edit=excluded.can_edit, can_delete=excluded.can_delete""",
       (uid, module, part, cur['can_view'], cur['can_add'], cur['can_edit'], cur['can_delete']))
    log_action('صلاحيات', '%s: %s → %s · %s = %s' % (u['name'], MODULE_LABELS.get(module, module),
                                                     PART_LABELS[module][part], PERM_LABELS[col],
                                                     'مسموح' if val else 'مقفول'))
    return jsonify(ok=True, row=cur, module=module, part=part,
                   msg='%s · %s: %s' % (PART_LABELS[module][part], PERM_LABELS[col], 'مسموح' if val else 'مقفول'))


@app.route('/permissions/<int:uid>/preset', methods=['POST'])
def permissions_preset(uid):
    """«الكل» / «زي الدور» / «لا شيء» — بتتحفظ فورًا وبترجع الشبكة كلها."""
    me = (g.get('user') or {})
    if me.get('role') != 'manager':
        return jsonify(ok=False, error='الصلاحيات دي للمديرين بس'), 403
    u = _perm_user(uid)
    if not u:
        return jsonify(ok=False, error='المستخدم مش موجود'), 404
    if u['role'] == 'manager':
        return jsonify(ok=False, error='المدير عنده كل الصلاحيات دايمًا'), 400
    mode = request.form.get('mode') or 'role'
    if mode == 'all':
        vals = {m: dict(_ALL) for m in MODULE_KEYS}
    elif mode == 'none':
        vals = {m: dict(_NO) for m in MODULE_KEYS}
    else:
        d = ROLE_DEFAULTS.get(u['role'], ROLE_DEFAULTS['secretary'])
        vals = {m: {c: (1 if (d.get(m) or {}).get(c) else 0) for c in PERM_COLS} for m in MODULE_KEYS}
    for m in MODULE_KEYS:
        v = vals[m]
        ex("""INSERT INTO permissions(user_id,module,can_view,can_add,can_edit,can_delete) VALUES(?,?,?,?,?,?)
              ON CONFLICT(user_id,module) DO UPDATE SET can_view=excluded.can_view, can_add=excluded.can_add,
              can_edit=excluded.can_edit, can_delete=excluded.can_delete""",
           (uid, m, v['can_view'], v['can_add'], v['can_edit'], v['can_delete']))
    # الأجزاء بتتمشي مع الصفحة: الكل = كله مفتوح، لا شيء = كله مقفول، زي الدور = بتورث الصفحة
    if mode in ('all', 'none'):
        for m, rows in PARTS.items():
            for k, _l, acts in rows:
                v = 1 if mode == 'all' else 0
                ex("""INSERT INTO perm_parts(user_id,module,part,can_view,can_add,can_edit,can_delete)
                      VALUES(?,?,?,?,?,?,?) ON CONFLICT(user_id,module,part) DO UPDATE SET
                      can_view=excluded.can_view, can_add=excluded.can_add, can_edit=excluded.can_edit,
                      can_delete=excluded.can_delete""", (uid, m, k, v, v, v, v))
    else:
        ex("DELETE FROM perm_parts WHERE user_id=?", (uid,))
    label = {'all': 'الكل', 'none': 'لا شيء'}.get(mode, 'زي الدور')
    log_action('صلاحيات', '%s: %s (%s)' % (u['name'], label, ROLE_LABELS.get(u['role'], u['role'])))
    grid = user_perms(uid)
    mods, acts = _perm_counts(grid)
    return jsonify(ok=True, grid=grid, parts=parts_json(uid), mods=mods, acts=acts,
                   msg='اتحفظت صلاحيات %s: %s' % (u['name'], label))


@app.route('/permissions/<int:uid>/role', methods=['POST'])
def permissions_role(uid):
    """تغيير دور المستخدم — مع حماية من قفل النظام."""
    me = (g.get('user') or {})
    if me.get('role') != 'manager':
        return jsonify(ok=False, error='تغيير الأدوار للمديرين بس'), 403
    u = _perm_user(uid)
    if not u:
        return jsonify(ok=False, error='المستخدم مش موجود'), 404
    role = (request.form.get('role') or '').strip()
    if role not in ROLE_LABELS:
        return jsonify(ok=False, error='دور غير معروف'), 400
    if role == u['role']:
        return jsonify(ok=True, role=role, msg='الدور زي ما هو')
    if uid == me.get('id'):
        return jsonify(ok=False, error='مش ممكن تغيّر دورك انت — خلّي مدير تاني يعمله'), 400
    if u['role'] == 'manager' and role != 'manager' and _last_active_manager(uid):
        return jsonify(ok=False, error='ده آخر حساب مدير نشط — لازم يفضل مدير واحد على الأقل'), 400
    ex("UPDATE users SET role=? WHERE id=?", (role, uid))
    # الصلاحيات بتبدأ من افتراضي الدور الجديد
    ex("DELETE FROM permissions WHERE user_id=?", (uid,))
    seed_user_perms(uid, role)
    log_action('صلاحيات', 'تغيير دور %s من %s إلى %s' % (u['name'], ROLE_LABELS.get(u['role'], u['role']),
                                                        ROLE_LABELS[role]))
    return jsonify(ok=True, role=role, msg='%s بقى %s — الصلاحيات اتصفّرت على افتراضي الدور' % (u['name'], ROLE_LABELS[role]))


@app.route('/permissions/<int:uid>/active', methods=['POST'])
def permissions_active(uid):
    """تشغيل/إيقاف حساب — بحماية من إيقاف آخر مدير أو نفسك."""
    me = (g.get('user') or {})
    if me.get('role') != 'manager':
        return jsonify(ok=False, error='ده للمديرين بس'), 403
    u = _perm_user(uid)
    if not u:
        return jsonify(ok=False, error='المستخدم مش موجود'), 404
    val = 1 if str(request.form.get('value')) in ('1', 'true', 'on', 'True') else 0
    if not val and uid == me.get('id'):
        return jsonify(ok=False, error='مش ممكن توقف حسابك انت'), 400
    if not val and u['role'] == 'manager' and _last_active_manager(uid):
        return jsonify(ok=False, error='ده آخر حساب مدير نشط — مينفعش يتوقف'), 400
    ex("UPDATE users SET active=? WHERE id=?", (val, uid))
    log_action('مستخدمين', '%s: الحساب %s' % (u['name'], 'نشط' if val else 'موقوف'))
    return jsonify(ok=True, active=val, msg='%s: الحساب %s' % (u['name'], 'نشط' if val else 'موقوف'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        pin = (request.form.get('pin') or '').strip()
        uname = (request.form.get('username') or '').strip()
        u = None
        if pin:
            u = q("SELECT * FROM users WHERE pin=? AND active=1", (pin,), one=True)
        elif uname:
            cand = q("SELECT * FROM users WHERE username=? AND active=1", (uname,), one=True)
            if cand and check_password_hash(cand['password_hash'], request.form.get('password', '')):
                u = cand
        if u:
            session['uid'] = u['id']
            log_action('دخول', 'تسجيل دخول بالنظام', user=u)
            return redirect(url_for('home'))
        flash('الكود غير صحيح — حاول مرة أخرى', 'err')
    return render_template('login.html', brand=setting('center_name'), version=setting('version'),
                           phone=setting('center_phone'), logo_file=setting('logo_file'),
                           phones=[x.strip() for x in (setting('center_phones') or setting('center_phone') or '').replace('·', ',').replace('\n', ',').split(',') if x.strip()])

@app.route('/logout')
def logout():
    session.clear()
    # الخروج بيرجّع لصفحة البداية (landing) — مش لصفحة الدخول
    return redirect('/landing')

@app.route('/')
def home():
    """الصفحة الأولى: المريضة أولًا. الموظف الداخل يفضل على صفحته."""
    u = g.get('user')
    if u:
        return redirect({'manager': '/dashboard', 'secretary': '/today', 'doctor': '/doctor'}[u['role']])
    if session.get('pid'):
        return redirect('/patient')
    return redirect('/patient/login')

# ---------------- shared data helpers ----------------
def ensure_patient_for_appt(aid):
    """يتأكد إن الحجز مربوط بملف مريضة: يستخدم ملف بنفس الموبايل لو موجود،
    وإلا ينشئ ملف من البيانات اللي المريضة كتبتها في الحجز، ويحدّث الربط."""
    a = q("SELECT * FROM appointments WHERE id=?", (aid,), one=True)
    if not a:
        return None, ''
    gname = (a['guest_name'] or '').strip()
    gphone = (a['guest_phone'] or '').strip()
    try:
        gage = int(a['guest_age'] or 0)
    except Exception:
        gage = 0
    p = q("SELECT * FROM patients WHERE id=?", (a['patient_id'],), one=True) if a['patient_id'] else None
    if p:
        filled = []
        if gphone and not (p['phone'] or '').strip():
            ex("UPDATE patients SET phone=? WHERE id=?", (gphone, p['id']))
            filled.append('الموبايل')
        if gage and not (p['age'] or 0):
            ex("UPDATE patients SET age=? WHERE id=?", (gage, p['id']))
            filled.append('السن')
        if gname and not (p['name'] or '').strip():
            ex("UPDATE patients SET name=? WHERE id=?", (gname, p['id']))
            filled.append('الاسم')
        return p['id'], ('كمّلت بيانات ملف %s: %s' % (p['code'], '، '.join(filled))) if filled else ''
    if gphone:
        same = q("SELECT * FROM patients WHERE phone=? ORDER BY id LIMIT 1", (gphone,), one=True)
        if same:
            ex("UPDATE appointments SET patient_id=? WHERE id=?", (same['id'], aid))
            return same['id'], 'الحجز اتربط بملف موجود بنفس الموبايل — %s' % same['code']
    code = _next_code()
    pid = ex("""INSERT INTO patients(code,name,phone,age,first_visit,category,created_at,center_id,token,username,password_hash)
                VALUES(?,?,?,?,?,'ليزر',?,1,?,?,?)""",
             (code, gname or 'زائرة', gphone, gage, DB.iso(DB.today()), DB.iso(DB.today()), _ptok(),
              _uname(gphone, code), generate_password_hash(DEFAULT_PW)))
    ex("UPDATE appointments SET patient_id=? WHERE id=?", (pid, aid))
    return pid, 'اتعمل ملف مريضة جديد (%s) واتربط بالحجز' % code


def appt_wa_text(a):
    """نص رسالة التأكيد على واتساب: الاسم + الخدمة + اليوم والساعة + الطبيبة."""
    return ('أهلاً %s 🌸\nموعدك: %s\n%s الساعة %s\nمع %s\n%s'
            % (a.get('pname') or '', a.get('sname') or '', DB.day_ar(a.get('date') or ''),
               DB.t12(a.get('time') or ''), a.get('dname') or '', setting('center_name') or ''))


def appt_wa_link(a):
    num = wa_number(a.get('pphone') or '')
    if not num:
        return ''
    return 'https://wa.me/%s?text=%s' % (num, quote(appt_wa_text(a)))


def appt_rows(where, args=(), order='a.date, a.time'):
    rows = q("""SELECT a.*, p.name pname, p.code pcode, p.age page, p.phone pphone, p.photo pphoto,
                       s.name sname, s.minutes smin, d.name dname, d.id did, d.specialty dspec,
                       r.name rname
                FROM appointments a JOIN patients p ON p.id=a.patient_id
                JOIN services s ON s.id=a.service_id JOIN doctors d ON d.id=a.doctor_id
                LEFT JOIN rooms r ON r.id=a.room_id
                WHERE %s ORDER BY %s""" % (where, order), args)
    out = []
    for r in rows:
        d = dict(r)
        try:
            d['wa_text'] = appt_wa_text(d)
            d['wa_link'] = appt_wa_link(d)
        except Exception:
            d['wa_text'] = ''
            d['wa_link'] = ''
        out.append(d)
    return out

def _mins(t):
    """'14:30' → 870"""
    try:
        h, m = str(t or '0:0').split(':')[:2]
        return int(h) * 60 + int(m)
    except Exception:
        return 0


def _hhmm(v):
    v = max(0, int(v))
    return '%02d:%02d' % (v // 60, v % 60)


def service_room(service_id):
    r = q("SELECT room_id FROM services WHERE id=?", (service_id,), one=True)
    return r['room_id'] if r else None


def room_intervals(room_id, day, exclude_appt=None):
    """فترات انشغال القاعة في يوم — (بداية، نهاية) بالدقايق، مرتبة."""
    if not room_id:
        return []
    out = []
    for r in q("""SELECT a.id, a.time, s.minutes smin FROM appointments a
                  JOIN services s ON s.id=a.service_id
                  WHERE a.room_id=? AND a.date=? AND a.status NOT IN ('cancelled','expired')""",
               (room_id, day)):
        if exclude_appt and r['id'] == exclude_appt:
            continue
        s1 = _mins(r['time'])
        out.append((s1, s1 + max(1, int(r['smin'] or 45))))
    return sorted(out)


def room_conflict(room_id, day, time_str, minutes, exclude_appt=None):
    """أول حالة متعارضة في نفس القاعة، أو None."""
    if not room_id:
        return None
    s0 = _mins(time_str)
    e0 = s0 + max(1, int(minutes or 45))
    for s1, e1 in room_intervals(room_id, day, exclude_appt):
        if s0 < e1 and s1 < e0:
            return {'from': _hhmm(s1), 'to': _hhmm(e1)}
    return None


def room_free_start(room_id, day, time_str, minutes, exclude_appt=None, close_at='23:30'):
    """أول بداية فاضية في القاعة — الحالات بترتيب ورا بعض، والجديدة تبدأ بعد نهاية السابقة."""
    if not room_id:
        return time_str
    start = _mins(time_str)
    dur = max(1, int(minutes or 45))
    limit = _mins(close_at)
    for _ in range(40):
        hit = None
        for s1, e1 in room_intervals(room_id, day, exclude_appt):
            if start < e1 and s1 < start + dur:
                hit = e1 if hit is None else max(hit, e1)
        if hit is None:
            return _hhmm(start) if start <= limit else None
        start = hit
        if start > limit:
            return None
    return None


def rooms_busy_now(day=None, at=None):
    """القاعات المشغولة في اللحظة دي — بالاسم ووقت ما تفضى."""
    day = day or DB.iso(DB.today())
    _n = datetime.datetime.now()
    now_m = at if at is not None else (_n.hour * 60 + _n.minute)
    out = []
    for r in q("SELECT id, name FROM rooms WHERE status='نشط' ORDER BY id"):
        for s1, e1 in room_intervals(r['id'], day):
            if s1 <= now_m < e1:
                out.append({'id': r['id'], 'name': r['name'], 'until': _hhmm(e1)})
                break
    return out


def doctors_on_duty(day_iso=None):
    """الأطباء الشغالين يوم معيّن: اللي عندهم مواعيد/جلسات، أو اللي مش في يوم إجازتهم."""
    day = day_iso or DB.iso(DB.today())
    wd = DB.WEEKDAYS[datetime.date.fromisoformat(day).weekday()]
    busy = set()
    for r in q("SELECT DISTINCT doctor_id d FROM appointments WHERE date=?", (day,)):
        busy.add(r['d'])
    for r in q("SELECT DISTINCT doctor_id d FROM sessions WHERE date=?", (day,)):
        busy.add(r['d'])
    off = set(r['doctor_id'] for r in q("SELECT doctor_id FROM doctor_off WHERE date=?", (day,)))
    center_days = {}
    for r in q("SELECT doctor_id, off_day FROM doctor_centers"):
        center_days.setdefault(r['doctor_id'], []).append(r['off_day'] or '')
    out = []
    for d in q("SELECT id, name, off_day, active FROM doctors ORDER BY id"):
        did = d['id']
        if did in busy:
            out.append({'id': did, 'name': d['name']})
            continue
        if not d['active'] or did in off:
            continue
        if (d['off_day'] or '') == wd:
            continue
        days = center_days.get(did) or []
        if days and all(x == wd for x in days):
            continue
        out.append({'id': did, 'name': d['name']})
    return out


def today_appts(doctor_id=None):
    args = [DB.iso(DB.today())]
    extra = ''
    if doctor_id:
        extra = ' AND a.doctor_id=?'
        args.append(doctor_id)
    return appt_rows("a.date=?" + extra, args)

def upcoming_appts(doctor_id=None, limit_days=14):
    args = [DB.iso(DB.today()), DB.iso(DB.today() + datetime.timedelta(days=limit_days))]
    extra = ''
    if doctor_id:
        extra = ' AND a.doctor_id=?'
        args.append(doctor_id)
    return appt_rows("a.date>? AND a.date<=? AND a.status!='cancelled'" + extra, args)

def month_start(d, offset):
    y, mo = d.year, d.month - offset
    while mo <= 0:
        mo += 12
        y -= 1
    while mo > 12:
        mo -= 12
        y += 1
    return datetime.date(y, mo, 1)


def month_bounds(d=None):
    d = d or DB.today()
    start = d.replace(day=1)
    nxt = (start + datetime.timedelta(days=32)).replace(day=1)
    return DB.iso(start), DB.iso(nxt)

APPT_STATUSES = [('booked', 'محجوز'), ('arrived', 'وصلت'), ('in_session', 'في الجلسة'),
                 ('done', 'تمت'), ('no_show', 'لم تحضر'), ('cancelled', 'ملغي')]


def status_counts(rows):
    """عدّاد لكل حالة من صفوف المواعيد."""
    out = {k: 0 for k, _ in APPT_STATUSES}
    for r in rows:
        k = r['status'] if isinstance(r, dict) else r['status']
        if k in out:
            out[k] += 1
    return out


def filter_status(rows, st):
    """يفلتر المواعيد على حالة واحدة لو المستخدم داس على العدّاد."""
    if not st:
        return rows
    return [r for r in rows if (r['status'] if isinstance(r, dict) else r['status']) == st]


def doctors_attendance_today():
    """حضور/انصراف كل الأطباء اليوم + مواعيد كل واحدة اليوم."""
    out = []
    day = DB.iso(DB.today())
    try:
        _today = [dict(r) for r in today_appts()]
    except Exception:
        _today = []
    for d in q("SELECT id, name, work_from FROM doctors WHERE active=1 ORDER BY name"):
        u = q("SELECT id FROM users WHERE doctor_id=? AND active=1 ORDER BY id LIMIT 1", (d['id'],), one=True)
        row = q("SELECT * FROM attendance WHERE user_id=? AND day=?", (u['id'], day), one=True) if u else None
        _mine = sorted([r for r in _today if r['doctor_id'] == d['id']],
                       key=lambda x: (x.get('time') or '', x.get('id') or 0))
        _logs = appt_log_last([r['id'] for r in _mine])
        for _r in _mine:
            _r['log'] = _logs.get(_r['id'])
        _movable = len([r for r in _mine if r.get('status') in ('booked', 'arrived')])
        _in = ((row['in_at'] or '')[11:16] if row else '')
        _out = ((row['out_at'] or '')[11:16] if row else '')
        _wf = (d['work_from'] or '')[:5]
        _late = None
        if _in and _wf:
            try:
                _late = max(0, (int(_in[:2]) * 60 + int(_in[3:5])) - (int(_wf[:2]) * 60 + int(_wf[3:5])))
            except Exception:
                _late = None
        out.append({'id': d['id'], 'name': d['name'], 'has_user': bool(u),
                    'in': _in, 'out': _out, 'work_from': _wf, 'late': _late,
                    'excused': bool(row['excused']) if row else False,
                    'reason': (row['reason'] or '') if row else '',
                    'appts': _mine, 'movable': _movable})
    return out


def doctor_attendance(did, start, end):
    """حضور/انصراف الطبيبة: اليوم + إجمالي الساعات في الفترة."""
    uid = q("SELECT id FROM users WHERE doctor_id=? AND active=1 ORDER BY id LIMIT 1", (did,), one=True)
    out = {'has_user': bool(uid), 'today_in': '', 'today_out': '', 'days': 0, 'hours': 0.0,
           'excused_days': 0}
    if not uid:
        return out
    uid = uid['id']
    out['uid'] = uid
    t = q("SELECT * FROM attendance WHERE user_id=? AND day=?", (uid, DB.iso(DB.today())), one=True)
    if t:
        out['today_in'] = (t['in_at'] or '')[11:16]
        out['today_out'] = (t['out_at'] or '')[11:16]
    tot = 0.0
    out['excused_days'] = q("""SELECT COUNT(*) c FROM attendance WHERE user_id=? AND day>=? AND day<?
                               AND COALESCE(excused,0)=1""", (uid, start, end), one=True)['c']
    rows = q("""SELECT in_at, out_at FROM attendance WHERE user_id=? AND day>=? AND day<?
                AND in_at IS NOT NULL""", (uid, start, end))
    for r in rows:
        try:
            a = datetime.datetime.fromisoformat(r['in_at'])
            b = datetime.datetime.fromisoformat(r['out_at']) if r['out_at'] else None
            if b:
                tot += max(0.0, (b - a).total_seconds() / 3600.0)
        except Exception:
            continue
    out['days'] = len(rows)
    out['hours'] = round(tot, 1)
    return out


def doctor_perf(did, start, end):
    """أداء وتقييم الطبيبة في فترة: جلسات، حضور، غياب، إلغاء، تأجيل، وتقييم المريضات."""
    st = {r['status']: r['c'] for r in
          q("""SELECT status, COUNT(*) c FROM appointments WHERE doctor_id=? AND date>=? AND date<?
               GROUP BY status""", (did, start, end))}
    n_sess = q("SELECT COUNT(*) c FROM sessions WHERE doctor_id=? AND date>=? AND date<?",
               (did, start, end), one=True)['c']
    arrived = (st.get('done') or 0) + (st.get('arrived') or 0) + (st.get('in_session') or 0)
    noshow = st.get('no_show') or 0
    cancelled = st.get('cancelled') or 0
    try:
        moves = q("""SELECT COUNT(*) c FROM msg_log m JOIN appointments a ON CAST(m.ref AS INTEGER)=a.id
                     WHERE a.doctor_id=? AND m.kind='move' AND m.ts>=? AND m.ts<?""",
                  (did, start, end), one=True)['c']
    except Exception:
        moves = 0
    rt = q("""SELECT COUNT(*) n, COALESCE(AVG((r_session+r_staff+r_place+r_treatment)/4.0),0) a
              FROM ratings r JOIN sessions s ON s.id=r.session_id
              WHERE s.doctor_id=? AND s.date>=? AND s.date<?""", (did, start, end), one=True)
    latest = [dict(r) for r in q("""SELECT rt.*, p.name pname, sv.name sname, s.date sdate
                                    FROM ratings rt JOIN sessions s ON s.id=rt.session_id
                                    JOIN patients p ON p.id=rt.patient_id
                                    JOIN services sv ON sv.id=s.service_id
                                    WHERE s.doctor_id=? AND s.date>=? AND s.date<?
                                    ORDER BY rt.id DESC LIMIT 8""", (did, start, end))]
    for r in latest:
        r['avg'] = round(sum(r[k] for k, _ in RATING_FIELDS) / float(len(RATING_FIELDS)), 1)
    total_appts = arrived + noshow + cancelled
    return {'sessions': n_sess, 'appts': total_appts, 'arrived': arrived, 'noshow': noshow,
            'cancelled': cancelled, 'moves': moves,
            'rating_n': rt['n'] or 0, 'rating_avg': round(float(rt['a'] or 0), 1),
            'attend_pct': round(100.0 * arrived / total_appts) if total_appts else 0,
            'latest': latest}


def dsvc_map(did):
    """نسبة/مبلغ الطبيبة لكل خدمة: {service_id: (share_type, share_value)}."""
    out = {}
    try:
        for r in q("SELECT service_id, share_type, share_value FROM doctor_services WHERE doctor_id=?", (did,)):
            if r['share_type'] and r['share_value'] is not None:
                out[r['service_id']] = (r['share_type'], float(r['share_value']))
    except Exception:
        pass
    return out


def session_net(row):
    """قيمة الجلسة: (السعر − الخصم) + المستهلكات المحمّلة على المريضة."""
    try:
        return round(max(0.0, float(row['price'] or 0) - float(row['discount'] or 0))
                     + float(row['items_charge'] or 0), 2)
    except Exception:
        return 0.0


def session_paid(sid):
    """المحصّل من المريضة على الجلسة دي (مجموع الدفعات)."""
    try:
        return round(float(q("SELECT COALESCE(SUM(amount),0) v FROM session_payments WHERE session_id=?",
                             (sid,), one=True)['v'] or 0), 2)
    except Exception:
        return 0.0


def money_ok():
    """الأسعار والفلوس تظهر لمدير النظام بس."""
    return (g.get('user') or {}).get('role') == 'manager'


def session_ratings_map(pid):
    """تقييم كل جلسة (متوسط الأربع بنود) — {session_id: 4.5}."""
    try:
        return {r['session_id']: round((r['r_session'] + r['r_staff'] + r['r_place'] + r['r_treatment']) / 4.0, 1)
                for r in q("""SELECT session_id, r_session, r_staff, r_place, r_treatment FROM ratings
                              WHERE patient_id=? AND session_id IS NOT NULL""", (pid,))}
    except Exception:
        return {}


def session_meds_map(pid):
    """عدد أدوية الروشتة لكل جلسة — {session_id: 3}."""
    try:
        return {r['session_id']: r['n'] for r in q("""SELECT m.session_id, COUNT(*) n FROM session_meds m
                                                      JOIN sessions s ON s.id=m.session_id
                                                      WHERE s.patient_id=? AND COALESCE(m.name,'')!=''
                                                      GROUP BY m.session_id""", (pid,))}
    except Exception:
        return {}


def payments_map(pid):
    """{session_id: المدفوع} لكل جلسات مريضة — استعلام واحد."""
    out = {}
    try:
        for r in q("""SELECT session_id, COALESCE(SUM(amount),0) v FROM session_payments
                      WHERE patient_id=? GROUP BY session_id""", (pid,)):
            out[r['session_id']] = round(float(r['v'] or 0), 2)
    except Exception:
        pass
    return out


def add_session_payment(sid, amount, method='', by_name='', note=''):
    """تسجيل دفعة على جلسة."""
    srow = q("SELECT * FROM sessions WHERE id=?", (sid,), one=True)
    if not srow:
        return None
    return ex("""INSERT INTO session_payments(session_id,patient_id,amount,method,ts,by_name,note)
                 VALUES(?,?,?,?,?,?,?)""",
              (sid, srow['patient_id'], round(float(amount or 0), 2), method or '', _now(),
               by_name or '', note or ''))


def session_share(doc, sid, base, pcts=None):
    """نصيب الطبيبة في جلسة واحدة: نسبة/مبلغ الخدمة لو متحددين، وإلا نسبة/مبلغ الطبيبة العام."""
    base = float(base or 0)
    if pcts and sid in pcts:
        t, v = pcts[sid]
        if t == 'percent':
            return round(base * v / 100.0, 2)
        return round(float(v), 2)
    if (doc['share_type'] or 'percent') == 'percent':
        return round(base * float(doc['share_value'] or 0) / 100.0, 2)
    return round(float(doc['share_value'] or 0), 2)


def share_with_override(doc, row, base, pcts=None):
    """نصيب الطبيبة مع مراعاة نسبة خاصة للحالة (بتتحدد من المدير للحالات المحوّلة)."""
    try:
        ov = row['share_override']
    except Exception:
        ov = None
    if ov not in (None, ''):
        try:
            return round(float(base or 0) * float(ov) / 100.0, 2)
        except Exception:
            pass
    return session_share(doc, row['service_id'], base, pcts)


def share_label(doc, sid, pcts=None):
    if pcts and sid in pcts:
        t, v = pcts[sid]
        return ('نسبة %s%% (الخدمة)' % DB.fmt(v)) if t == 'percent' else ('مبلغ ثابت %s (الخدمة)' % DB.fmt(v))
    if (doc['share_type'] or 'percent') == 'percent':
        return 'نسبة %s%%' % DB.fmt(doc['share_value'])
    return 'مبلغ ثابت'


def _svc_cons_cost(sid, _cache={}):
    """تكلفة مستهلكات الخدمة بسعر المستهلك (لجلسة قديمة مفيهاش أصناف مسجلة)."""
    if sid in _cache:
        return _cache[sid]
    v = q("""SELECT COALESCE(SUM(si.qty * COALESCE(NULLIF(c.consumer_price,0), c.unit_cost, 0)),0) v
             FROM service_items si JOIN consumables c ON c.id=si.consumable_id
             WHERE si.service_id=?""", (sid,), one=True)
    _cache[sid] = float(v['v'] or 0) if v else 0.0
    return _cache[sid]


def session_cons_charge(row):
    """مستهلكات الجلسة بسعر المستهلك: المسجل على الجلسة، وإلا أصناف الجلسة، وإلا مستهلكات الخدمة."""
    try:
        ch = float(row['items_charge'] or 0)
    except Exception:
        ch = 0.0
    if ch:
        return ch
    _sid = row['id']
    _v = q("""SELECT COALESCE(SUM(si.qty * COALESCE(NULLIF(c.consumer_price,0), c.unit_cost, 0)),0) v
              FROM session_items si JOIN consumables c ON c.id=si.consumable_id
              WHERE si.session_id=?""", (_sid,), one=True)
    _v = float(_v['v'] or 0) if _v else 0.0
    if _v:
        return _v
    return _svc_cons_cost(row['service_id'])


def doctor_stats(did, start, end):
    """حسابات الطبيبة في فترة: عدد الجلسات، الإجمالي، مستهلكات (سعر المستهلك)، الأساس، المستحق."""
    doc = q("SELECT * FROM doctors WHERE id=?", (did,), one=True)
    pcts = dsvc_map(did)
    rows = q("""SELECT id, service_id, price, discount, items_charge FROM sessions
                WHERE doctor_id=? AND date>=? AND date<? AND ref_doctor_id IS NULL""",
             (did, start, end))
    n = 0
    gross = cost = base_sum = due = 0.0
    for r in rows:
        n += 1
        ch = session_cons_charge(r)
        price = float(r['price'] or 0) - float(r['discount'] or 0)
        # الإيراد بنفس تعريف إجمالي التقارير: المستهلكات المسجلة على الجلسة (items_charge)
        gross += price + float(r['items_charge'] or 0)
        cost += ch
        base_sum += price
        due += session_share(doc, r['service_id'], price, pcts)
    gross, cost, base_sum, due = round(gross, 2), round(cost, 2), round(base_sum, 2), round(due, 2)
    if pcts:
        method = 'نسبة/مبلغ لكل خدمة'
    elif (doc['share_type'] or 'percent') == 'percent':
        method = 'نسبة %s%%' % DB.fmt(doc['share_value'])
    else:
        method = 'مبلغ ثابت'
    return {'sessions': n, 'gross': gross, 'cost': cost, 'base': base_sum,
            'due': due, 'method': method, 'doc': doc}


def all_dues(start, end):
    out = []
    for d in q("SELECT * FROM doctors ORDER BY active DESC, id"):
        st = doctor_stats(d['id'], start, end)
        st['name'] = d['name']; st['specialty'] = d['specialty']; st['active'] = d['active']
        st['id'] = d['id']
        _p = q("SELECT COALESCE(SUM(amount),0) v FROM payouts WHERE doctor_id=? AND ts>=? AND ts<?",
               (d['id'], start, end), one=True)
        st['paid'] = round(float(_p['v'] or 0), 2)
        st['remain'] = round(st['due'] - st['paid'], 2)
        # الرصيد المترحّل: مستحقات كل الفترات اللي قبل بداية الفترة − المصروف قبلها
        _st_before = doctor_stats(d['id'], '2000-01-01', start)
        _paid_before = q("SELECT COALESCE(SUM(amount),0) v FROM payouts WHERE doctor_id=? AND ts<?",
                         (d['id'], start), one=True)
        st['opening'] = round(_st_before['due'] - float(_paid_before['v'] or 0), 2)
        st['balance'] = round(st['opening'] + st['due'] - st['paid'], 2)
        st['pct'] = ('%s%%' % DB.fmt(d['share_value'])) if (d['share_type'] or 'percent') == 'percent' \
            else ('ثابت %s' % DB.fmt(d['share_value']))
        out.append(st)
    return out

def revenue_today():
    """إيراد اليوم = صافي الجلسات المسجلة (نفس رقم التقرير اليومي)، والمواعيد اللي لسه ما اتحولتش لجلسة بتتحسب لوحدها."""
    t = DB.iso(DB.today())
    closed = q("""SELECT COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) v, COUNT(*) n FROM sessions WHERE date=?""", (t,), one=True)
    # المواعيد المفتوحة اللي لسه ما اتحولتش لجلسة — من غير ما نعدّ الجلسات مرتين
    open_ = q("""SELECT COALESCE(SUM(a.price),0) v, COUNT(*) n FROM appointments a
                 WHERE a.date=? AND a.status IN ('in_session','arrived','booked')
                   AND NOT EXISTS (SELECT 1 FROM sessions s WHERE s.appointment_id=a.id)""", (t,), one=True)
    cost = q("SELECT COALESCE(SUM(items_cost),0) v FROM sessions WHERE date=?", (t,), one=True)['v']
    collected = q("""SELECT COALESCE(SUM(p.amount),0) v FROM session_payments p JOIN sessions s ON s.id=p.session_id
                     WHERE s.date=?""", (t,), one=True)['v']
    return {'total': closed['v'], 'open_v': open_['v'], 'open_n': open_['n'],
            'collected': collected, 'remaining': closed['v'] - collected,
            'count': closed['n'], 'cost': cost}

def _last_supply_price(cid):
    """آخر سعر توريد للصنف — بنستخدمه لو سعر الوحدة مسجل صفر."""
    r = q("""SELECT unit_cost FROM stock_moves WHERE consumable_id=? AND kind='توريد'
             AND COALESCE(unit_cost,0)>0 ORDER BY id DESC LIMIT 1""", (cid,), one=True)
    return float(r['unit_cost'] or 0) if r else 0.0


def _suggest_supply_total():
    """قيمة طلب التوريد المقترح = (الحد الأدنى × 2 − الكمية الحالية) × سعر الوحدة.
    لو سعر الوحدة صفر بناخد آخر سعر توريد للصنف عشان الرقم ما يطلعش ناقص."""
    total = 0.0
    for c in q("SELECT id, qty, min_qty, unit_cost FROM consumables WHERE COALESCE(qty,0)<=COALESCE(min_qty,0)"):
        need = max(0.0, float(c['min_qty'] or 0) * 2 - float(c['qty'] or 0))
        price = float(c['unit_cost'] or 0) or _last_supply_price(c['id'])
        total += need * price
    return round(total, 2)


def stock_alerts():
    return q("SELECT * FROM consumables WHERE qty<=min_qty ORDER BY (qty*1.0/min_qty)")

def pkg_next_calc(pk):
    """الجلسة القادمة المتوقعة = تاريخ آخر جلسة (أو بداية الباقة) + «كل كام يوم»."""
    try:
        iv = int(pk['interval_days'] or setting('package_interval_days') or 21)
    except Exception:
        iv = 21
    last = q("""SELECT MAX(date) d FROM sessions WHERE patient_id=? AND service_id=?""",
             (pk['patient_id'], pk['service_id']), one=True)
    base = (last['d'] if last and last['d'] else '') or pk['started_at'] or DB.iso(DB.today())
    try:
        return DB.iso(datetime.date.fromisoformat(base) + datetime.timedelta(days=iv))
    except Exception:
        return ''


def open_packages():
    rows = []
    for r in q("""SELECT pk.*, p.name pname, p.phone pphone, s.name sname FROM packages pk
                  JOIN patients p ON p.id=pk.patient_id JOIN services s ON s.id=pk.service_id
                  WHERE pk.active=1 ORDER BY (pk.total-pk.used)"""):
        d = dict(r)
        d['next_calc'] = pkg_next_calc(d)
        d['iv'] = int(d['interval_days'] or setting('package_interval_days') or 21)
        rows.append(d)
    return rows

# ---------------- audit ----------------
def log_action(action, detail='', user=None):
    u = user or g.get('user')
    if not u:
        return
    try:
        ex("INSERT INTO audit_log(ts,user_id,user_name,role,action,detail,ip) VALUES(?,?,?,?,?,?,?)",
           (datetime.datetime.now().isoformat(timespec='minutes'), u['id'], u['name'], u['role'],
            action, detail, request.remote_addr or ''))
    except Exception:
        pass

@app.route('/log')
def audit_page():
    rows = q("SELECT * FROM audit_log ORDER BY id DESC LIMIT 200")
    return render_template('audit.html', active='الإعدادات', rows=rows,
                           total=q("SELECT COUNT(*) c FROM audit_log", one=True)['c'])

# ---------------- backup engine ----------------
def backup_dir():
    d = setting('backup_dir') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'backups')
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        d = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'backups')
        os.makedirs(d, exist_ok=True)
    return d

def run_backup(kind='تلقائي', target=None, folder=None):
    folder = folder or backup_dir()
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M')
    _pwd = setting('backup_password') or ''
    if _pwd:
        dest = os.path.join(folder, 'candles-clinic-%s.db.enc' % stamp)
        try:
            import secure
            with open(DB.DB_PATH, 'rb') as fh:
                _blob = fh.read()
            with open(dest, 'wb') as fh:
                fh.write(secure.encrypt(_blob, _pwd))
            size = round(os.path.getsize(dest) / 1024.0 / 1024.0, 2)
            status = 'ناجح (مشفّر)'
        except Exception as e:
            size = 0.0
            status = 'فشل — %s' % type(e).__name__
        with app.app_context():
            c = DB.connect()
            c.execute("INSERT INTO backups(ts,size_mb,status,target,kind,files) VALUES(?,?,?,?,?,?)",
                      (datetime.datetime.now().isoformat(timespec='minutes'), max(size, 0.1), status,
                       target or setting('backup_target'), kind,
                       c.execute("SELECT COUNT(*) FROM patients").fetchone()[0]))
            c.commit()
            c.close()
        return dest, status, size
    dest = os.path.join(folder, 'noor-clinic-%s.db' % stamp)
    try:
        shutil.copyfile(DB.DB_PATH, dest)
        size = round(os.path.getsize(dest) / 1024.0 / 1024.0, 2)
        status = 'ناجح'
    except Exception as e:
        size = 0.0
        status = 'فشل — %s' % type(e).__name__
    with app.app_context():
        c = DB.connect()
        c.execute("INSERT INTO backups(ts,size_mb,status,target,kind,files) VALUES(?,?,?,?,?,?)",
                  (datetime.datetime.now().isoformat(timespec='minutes'), max(size, 0.1), status,
                   target or setting('backup_target'), kind,
                   c.execute("SELECT COUNT(*) FROM patients").fetchone()[0]))
        c.execute("INSERT INTO settings(key,value) VALUES('backup_last_auto',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (datetime.datetime.now().isoformat(timespec='minutes'),))
        c.commit(); c.close()
    return dest, status, size

def backup_worker():
    import time
    while True:
        try:
            with app.app_context():
                now = datetime.datetime.now()
                bt = setting('backup_time') or '02:00'
                last = setting('backup_last_auto')
                due = now.strftime('%H:%M') >= bt and (not last or last[:10] != now.strftime('%Y-%m-%d'))
                if due:
                    run_backup('تلقائي')
                if setting('email_enabled') == '1':
                    tmr = DB.iso(DB.today() + datetime.timedelta(days=1))
                    cn = DB.connect()
                    for ap in cn.execute("""SELECT a.*, p.name pname, p.email pemail, p.id pid, s.name sname,
                                                   s.prep sprep, d.name dname
                                            FROM appointments a JOIN patients p ON p.id=a.patient_id
                                            JOIN services s ON s.id=a.service_id JOIN doctors d ON d.id=a.doctor_id
                                            WHERE a.date=? AND a.status IN ('booked','arrived')""", (tmr,)).fetchall():
                        if not ap['pemail']:
                            continue
                        sent = cn.execute("SELECT 1 FROM msg_log WHERE kind='email_prep' AND ref=? AND patient_id=?",
                                          (str(ap['id']), ap['pid'])).fetchone()
                        if sent:
                            continue
                        body = ('أهلاً %s،\n\nفاكرة موعدك بكرة %s الساعة %s — %s مع %s.\n' %
                                (ap['pname'], DB.day_ar(ap['date']), DB.t12(ap['time']), ap['sname'], ap['dname']))
                        if ap['token']:
                            body += '\nللتأكيد أو التأجيل من غير ما تكلمي حد:\n%s/c/%s\n' % (public_base(), ap['token'])
                        if ap['sprep']:
                            body += '\nتعليمات قبل الجلسة:\n' + ap['sprep'] + '\n'
                        body += '\n%s' % setting('center_name')
                        status, detail = mailer.send(cn, ap['pemail'],
                                                     'تذكير بموعدك بكرة — %s' % setting('center_name'), body)
                        cn.execute("""INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref,channel)
                                      VALUES(?,?,?,?,?,?,?,'email')""",
                                   (datetime.datetime.now().isoformat(timespec='minutes'), ap['pid'],
                                    'email_prep', ap['pemail'], status, body, str(ap['id'])))
                        cn.commit()
                    cn.close()
                cn2 = DB.connect()
                for pk in cn2.execute("""SELECT pk.*, p.name pname, p.email pemail, p.id pid, s.name sname
                                         FROM packages pk JOIN patients p ON p.id=pk.patient_id
                                         JOIN services s ON s.id=pk.service_id
                                         WHERE pk.active=1 AND (pk.total-pk.used)<=2 AND (pk.total-pk.used)>0""").fetchall():
                    done = cn2.execute("SELECT 1 FROM msg_log WHERE kind='pkg_alert' AND ref=? AND patient_id=?",
                                       (str(pk['id']), pk['pid'])).fetchone()
                    if done or not pk['pemail']:
                        continue
                    body = ('أهلاً %s،\n\nفاضل في باقتك (%s) جلستين بس.\nبنقدملك تجديد الباقة بنفس السعر قبل ما تخلص.\n%s'
                            % (pk['pname'], pk['sname'], setting('center_name')))
                    status, detail = mailer.send(cn2, pk['pemail'],
                                                 'باقتك قربت تخلص — %s' % setting('center_name'), body)
                    cn2.execute("""INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref,channel)
                                   VALUES(?,?,?,?,?,?,?,'email')""",
                                (datetime.datetime.now().isoformat(timespec='minutes'), pk['pid'],
                                 'pkg_alert', pk['pemail'], status, body, str(pk['id'])))
                    cn2.commit()
                cn2.close()
                # تذكير قبل الموعد بساعتين مع عنوان المركز ولينك الموقع
                try:
                    cn3 = DB.connect()
                    now_dt = datetime.datetime.now()
                    tday = DB.iso(now_dt.date())
                    addr = setting('center_address') or ''
                    maps = ('https://maps.google.com/?q=' + quote(addr)) if addr else ''
                    for ap in cn3.execute("""SELECT a.*, p.name pname, p.email pemail, p.id pid, p.phone pphone,
                                                   s.name sname, d.name dname
                                            FROM appointments a JOIN patients p ON p.id=a.patient_id
                                            JOIN services s ON s.id=a.service_id JOIN doctors d ON d.id=a.doctor_id
                                            WHERE a.date=? AND a.status IN ('booked','arrived')""", (tday,)).fetchall():
                        try:
                            ah, am = [int(x) for x in (ap['time'] or '00:00').split(':')[:2]]
                        except Exception:
                            continue
                        adt = now_dt.replace(hour=ah, minute=am, second=0, microsecond=0)
                        mins = (adt - now_dt).total_seconds() / 60.0
                        if not (100 <= mins <= 140):
                            continue
                        done2 = cn3.execute("SELECT 1 FROM msg_log WHERE kind='reminder2h' AND ref=? AND patient_id=?",
                                            (str(ap['id']), ap['pid'])).fetchone()
                        if done2:
                            continue
                        body = ('أهلاً %s،\n\nفاضل ساعتين على موعدك اليوم %s — %s مع %s.\n' %
                                (ap['pname'], DB.t12(ap['time']), ap['sname'], ap['dname']))
                        if addr:
                            body += '\nالعنوان: %s\n' % addr
                        if maps:
                            body += 'الموقع: %s\n' % maps
                        body += '\n%s' % setting('center_name')
                        st, _d = ('skipped', '')
                        if ap['pemail']:
                            st, _d = mailer.send(cn3, ap['pemail'],
                                                 'فاضل ساعتين على موعدك — %s' % setting('center_name'), body)
                        cn3.execute("""INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref,channel)
                                       VALUES(?,?,?,?,?,?,?,'wa')""",
                                    (now_dt.isoformat(timespec='minutes'), ap['pid'], 'reminder2h',
                                     ap['pphone'] or '', st, body, str(ap['id'])))
                        cn3.commit()
                    cn3.close()
                except Exception:
                    pass
                expire_holds()
                rt = setting('report_time') or '22:00'
                if setting('email_enabled') == '1' and now.strftime('%H:%M') >= rt and setting('report_last') != now.strftime('%Y-%m-%d'):
                    try:
                        send_daily_report()
                    except Exception:
                        pass
                last_day = (now + datetime.timedelta(days=1)).day == 1
                if (last_day and setting('email_enabled') == '1' and now.strftime('%H:%M') >= rt
                        and setting('report_last_month') != now.strftime('%Y-%m')):
                    try:
                        send_monthly_report()
                    except Exception:
                        pass
                usb = setting('usb_path')
                wd = setting('usb_day') or 'الجمعة'
                if usb and os.path.isdir(usb) and DB.WEEKDAYS[now.weekday()] == wd and now.strftime('%H:%M') >= (setting('usb_time') or '03:00'):
                    mark = os.path.join(usb, '.noor-last-weekly')
                    done = ''
                    if os.path.exists(mark):
                        done = open(mark).read().strip()
                    if done != now.strftime('%Y-%m-%d'):
                        run_backup('نسخة أسبوعية USB', 'USB', usb)
                        open(mark, 'w').write(now.strftime('%Y-%m-%d'))
        except Exception:
            pass
        time.sleep(300)

ACTION_NAMES = {
    '/book': 'حجز موعد', '/appointments': 'مواعيد', '/sessions': 'جلسة',
    '/inventory/add': 'حركة مخزون', '/dues/pay': 'صرف مستحقات', '/offers/new': 'عرض جديد',
    '/settings/save': 'حفظ إعدادات', '/centers/save': 'حفظ مركز', '/doctors/save': 'حفظ طبيب',
    '/services': 'تعديل خدمة', '/backup/now': 'نسخة احتياطية', '/backup/restore': 'استعادة نسخة',
    '/backup/settings': 'إعدادات النسخ', '/packages': 'تجديد باقة', '/messages': 'رسائل تلقائية',
    '/session/new': 'تسجيل جلسة', '/report/save': 'حفظ تقرير', '/patients': 'بيانات مريضة',
}

@app.after_request
def _audit(resp):
    if request.method == 'POST' and g.get('user') and not request.path.startswith('/login'):
        label = 'عملية'
        for k, v in ACTION_NAMES.items():
            if request.path.startswith(k):
                label = v
                break
        try:
            log_action(label, request.path)
        except Exception:
            pass
    # صفحات HTML ماتتخزّنش في المتصفح — عشان أي تحديث يوصل على طول
    if resp.mimetype == 'text/html':
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        resp.headers['Pragma'] = 'no-cache'
        resp.headers['Expires'] = '0'
    return resp

# ---------------- الخطوط ----------------
FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'fonts')
FONT_WEIGHTS = ['Regular', 'SemiBold', 'Bold']


def font_families():
    """كل عيلة خط متاحة (مبنية أو مرفوعة) → {weight: filename}."""
    fams = {}
    for d in (FONT_DIR, os.path.join(FONT_DIR, 'uploaded')):
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.lower().endswith(('.ttf', '.otf')):
                continue
            stem = os.path.splitext(fn)[0]
            weight = 'Regular'
            for w in FONT_WEIGHTS:
                if stem.endswith('-' + w):
                    weight = w
                    stem = stem[:-(len(w) + 1)]
                    break
            fams.setdefault(stem.replace('_', ' '), {})[weight] = ('uploaded/' if d.endswith('uploaded') else '') + fn
    return fams


def current_font():
    f = setting('app_font') or 'Cairo'
    fams = font_families()
    return f if f in fams else 'Cairo'


@app.route('/font.css')
def font_css():
    fam = current_font()
    files = font_families().get(fam, {})
    out = []
    for w, css_w in (('Regular', 400), ('SemiBold', 600), ('Bold', 700)):
        fn = files.get(w) or files.get('Regular')
        if not fn:
            continue
        out.append('@font-face{font-family:"%s";src:url("/static/fonts/%s") format("truetype");'
                   'font-weight:%d;font-style:normal;font-display:swap}' % (fam, fn, css_w))
    out.append('body,.kufi,.h1,.h2,.h3,.btn,.lbl,.badge,.tab,.stat-n,.name,h1,h2,h3,h4,'
               'input,select,textarea,button,.tname,.tsub,.time,.phone,.desk'
               '{font-family:"%s","Cairo","Segoe UI",sans-serif !important}' % fam)
    return app.response_class('\n'.join(out), mimetype='text/css')


@app.route('/settings/fonts', methods=['POST'])
def settings_fonts():
    fam = request.form.get('app_font', 'Cairo')
    if fam not in font_families():
        flash('الخط ده مش موجود', 'err')
        return redirect('/settings')
    ex("INSERT INTO settings(key,value) VALUES('app_font',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (fam,))
    log_action('تغيير الخط', fam)
    flash('تم تغيير خط البرنامج إلى %s' % fam, 'ok')
    return redirect('/settings')


@app.route('/settings/fonts/upload', methods=['POST'])
def settings_fonts_upload():
    f = request.files.get('file')
    name = (request.form.get('family') or '').strip()
    if not f or not f.filename.lower().endswith(('.ttf', '.otf')):
        flash('ارفع ملف خط بصيغة ttf أو otf', 'err')
        return redirect('/settings')
    data = f.read()
    if len(data) > 8 * 1024 * 1024:
        flash('الملف كبير — الحد 8 ميجا', 'err')
        return redirect('/settings')
    fam = name or os.path.splitext(os.path.basename(f.filename))[0].split('-')[0]
    fam = ''.join(ch for ch in fam if ch.isalnum() or ch in ' -_').strip() or 'CustomFont'
    weight = request.form.get('weight') or 'Regular'
    if weight not in FONT_WEIGHTS:
        weight = 'Regular'
    up = os.path.join(FONT_DIR, 'uploaded')
    os.makedirs(up, exist_ok=True)
    fn = '%s-%s.ttf' % (fam.replace(' ', '_'), weight)
    with open(os.path.join(up, fn), 'wb') as fh:
        fh.write(data)
    ex("INSERT INTO settings(key,value) VALUES('app_font',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (fam,))
    log_action('رفع خط', '%s (%s)' % (fam, weight))
    flash('تم رفع الخط %s وتطبيقه على البرنامج' % fam, 'ok')
    return redirect('/settings')


# ---------------- الثيمات ----------------
THEMES = {
    'rose':  {'name': 'وردي (الافتراضي)', 'bg': '#FAF6F2', 'card': '#FFFFFF', 'ink': '#2E2A2C',
              'ink2': '#5C5458', 'muted': '#948B90', 'line': '#EEE6DF', 'line2': '#F5EFE9',
              'rose': '#A05C6E', 'rose_d': '#7C4356', 'rose_l': '#F7E9EC', 'rose_ll': '#FCF5F6', 'gold': '#C2A15F'},
    'teal':  {'name': 'تركواز', 'bg': '#F4FAF9', 'card': '#FFFFFF', 'ink': '#25302F',
              'ink2': '#4E5C5A', 'muted': '#8A9795', 'line': '#E1EDEA', 'line2': '#EEF6F4',
              'rose': '#2F7D77', 'rose_d': '#1F5B57', 'rose_l': '#E4F1EF', 'rose_ll': '#F2F9F8', 'gold': '#C2A15F'},
    'blue':  {'name': 'أزرق', 'bg': '#F4F8FC', 'card': '#FFFFFF', 'ink': '#26303A',
              'ink2': '#4C5866', 'muted': '#8894A2', 'line': '#E1E9F1', 'line2': '#EEF3F8',
              'rose': '#3A6EA5', 'rose_d': '#274C74', 'rose_l': '#E7EFF7', 'rose_ll': '#F5F8FC', 'gold': '#C2A15F'},
    'gold':  {'name': 'ذهبي', 'bg': '#FBF7EE', 'card': '#FFFFFF', 'ink': '#2F2A20',
              'ink2': '#5A5344', 'muted': '#968D7A', 'line': '#EDE4D2', 'line2': '#F7F1E4',
              'rose': '#A67C2E', 'rose_d': '#7E5C1F', 'rose_l': '#F8F1E0', 'rose_ll': '#FDFAF2', 'gold': '#C2A15F'},
    'green': {'name': 'أخضر', 'bg': '#F4F9F6', 'card': '#FFFFFF', 'ink': '#243029',
              'ink2': '#4B5A50', 'muted': '#87958C', 'line': '#DFEBE3', 'line2': '#EDF5F0',
              'rose': '#3F7D62', 'rose_d': '#2B5B46', 'rose_l': '#E9F3ED', 'rose_ll': '#F4FAF6', 'gold': '#C2A15F'},
    'plum':  {'name': 'بنفسجي', 'bg': '#F8F5FA', 'card': '#FFFFFF', 'ink': '#2C2833',
              'ink2': '#544D5E', 'muted': '#918A9B', 'line': '#E9E2EF', 'line2': '#F3EEF7',
              'rose': '#7A4E8A', 'rose_d': '#5A3766', 'rose_l': '#F1E9F5', 'rose_ll': '#F9F5FB', 'gold': '#C2A15F'},
    'dark':  {'name': 'داكن', 'bg': '#22201F', 'card': '#2C2928', 'ink': '#F2EDEA',
              'ink2': '#D6CDCA', 'muted': '#9C928E', 'line': '#3A3635', 'line2': '#332F2E',
              'rose': '#C98A9B', 'rose_d': '#E7B4C1', 'rose_l': '#3B2F33', 'rose_ll': '#332B2E', 'gold': '#D9BC7A'},
}


def current_theme():
    t = setting('theme') or 'rose'
    return t if t in THEMES else 'rose'


@app.route('/theme.css')
def theme_css():
    key = current_theme()
    t = THEMES[key]
    css = [':root{--bg:%s;--card:%s;--ink:%s;--ink2:%s;--muted:%s;--line:%s;--line2:%s;'
           '--rose:%s;--rose-d:%s;--rose-l:%s;--rose-ll:%s;--gold:%s}' %
           (t['bg'], t['card'], t['ink'], t['ink2'], t['muted'], t['line'], t['line2'],
            t['rose'], t['rose_d'], t['rose_l'], t['rose_ll'], t['gold'])]
    if key == 'dark':
        css.append("body{background:var(--bg);color:var(--ink)}"
                   ".card,.panel,.hdr,.side,.top,.tabbar,.tile,.slot,.field,.search,"
                   "input,select,textarea,.stat,.kpi,.tbl th{background:var(--card)!important;color:var(--ink)!important}"
                   ".tbl th{background:#332F2E!important;color:var(--muted)!important}"
                   ".tbl tr:hover td{background:#332F2E!important}"
                   ".tab.on,.chip.on,.pill.on{background:var(--rose_l)!important;color:var(--rose_d)!important}"
                   ".tabs,.chips{background:#2A2726!important}"
                   ".btn.ghost,.btn.gray{background:var(--card)!important;color:var(--rose_d)!important;border-color:var(--line)!important}"
                   ".flash.ok{background:#24362E!important;color:#9BD0B4!important}"
                   ".flash.err{background:#3A2624!important;color:#E7A9A3!important}")
    else:
        css.append("body{background:var(--bg)}")
    return app.response_class('\n'.join(css), mimetype='text/css')


@app.route('/settings/theme', methods=['POST'])
def settings_theme():
    key = request.form.get('theme', 'rose')
    if key not in THEMES:
        flash('الثيم مش موجود', 'err')
        return redirect('/settings')
    ex("INSERT INTO settings(key,value) VALUES('theme',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key,))
    log_action('تغيير الثيم', THEMES[key]['name'])
    flash('تم تغيير ثيم البرنامج', 'ok')
    return redirect('/settings')


# ---------------- شعار المركز ----------------
LOGO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'logo')


def logo_mark():
    f = setting('logo_file')
    if f and os.path.exists(os.path.join(LOGO_DIR, f)):
        return Markup('<img class="brandmark" src="/static/logo/%s" alt="">' % _esc(f))
    return ui.LOGO_SPARK


@app.route('/settings/logo', methods=['POST'])
def settings_logo():
    f = request.files.get('logo')
    if not f or not f.filename.lower().endswith(('.png', '.jpg', '.jpeg', '.svg', '.webp')):
        flash('ارفع صورة شعار PNG أو JPG أو SVG', 'err')
        return redirect('/settings')
    data = f.read()
    if len(data) > 3 * 1024 * 1024:
        flash('حجم الشعار أكبر من 3 ميجا', 'err')
        return redirect('/settings')
    os.makedirs(LOGO_DIR, exist_ok=True)
    ext = os.path.splitext(f.filename)[1].lower()
    fn = 'logo%s' % ext
    for old in os.listdir(LOGO_DIR):
        try:
            os.remove(os.path.join(LOGO_DIR, old))
        except Exception:
            pass
    with open(os.path.join(LOGO_DIR, fn), 'wb') as fh:
        fh.write(data)
    ex("INSERT INTO settings(key,value) VALUES('logo_file',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (fn,))
    ex("UPDATE centers SET logo=? WHERE is_main=1", (fn,))
    log_action('تغيير الشعار', fn)
    flash('تم تحديث شعار المركز', 'ok')
    return redirect('/settings')


@app.route('/settings/prescription', methods=['POST'])
def settings_prescription():
    """إعدادات الروشتة: توقيع الطبيبة + تعليمات عامة + اللغة الافتراضية."""
    if (g.get('user') or {}).get('role') not in ('manager', 'secretary'):
        abort(403)
    _set = lambda k, v: ex("INSERT INTO settings(key,value) VALUES(?,?) "
                           "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
    if request.form.get('presc_notes') is not None:
        _set('presc_notes', (request.form.get('presc_notes') or '').strip())
    if request.form.get('presc_size') is not None:
        _set('presc_size', 'A5' if (request.form.get('presc_size') or '').upper() == 'A5' else 'A4')
    if request.form.get('presc_copies') is not None:
        _set('presc_copies', '2' if str(request.form.get('presc_copies')).strip() == '2' else '1')
    f = request.files.get('sign')
    if f and f.filename:
        if not f.filename.lower().endswith(('.png', '.jpg', '.jpeg')):
            flash('التوقيع لازم يكون صورة PNG أو JPG', 'err')
            return redirect('/settings')
        data = f.read()
        if len(data) > 2 * 1024 * 1024:
            flash('حجم صورة التوقيع أكبر من 2 ميجا', 'err')
            return redirect('/settings')
        _ensure_dir(PRESC_DIR)
        fn = 'sign.png'
        try:
            from PIL import Image
            im = Image.open(io.BytesIO(data)).convert('RGBA')
            im.save(os.path.join(PRESC_DIR, fn))
        except Exception:
            with open(os.path.join(PRESC_DIR, fn), 'wb') as fh:
                fh.write(data)
        _set('presc_sign', os.path.join(PRESC_DIR, fn))
    log_action('تعديل', 'إعدادات الروشتة')
    flash('تم حفظ إعدادات الروشتة', 'ok')
    return redirect('/settings')


@app.route('/settings/prescription/template/save', methods=['POST'])
def presc_template_save():
    if (g.get('user') or {}).get('role') not in ('manager', 'secretary'):
        abort(403)
    tid = request.form.get('id', type=int)
    name = (request.form.get('name') or '').strip()
    body = (request.form.get('body') or '').strip()
    if not name:
        flash('اكتب اسم القالب', 'err')
        return redirect('/settings')
    if tid:
        ex("UPDATE presc_templates SET name=?, body=? WHERE id=?", (name, body, tid))
        log_action('قوالب الروشتة', 'تعديل القالب: %s' % name)
    else:
        ex("INSERT INTO presc_templates(name,body,active) VALUES(?,?,1)", (name, body))
        log_action('قوالب الروشتة', 'قالب جديد: %s' % name)
    flash('اتحفظ القالب «%s»' % name, 'ok')
    return redirect(request.form.get('next') or '/settings')


@app.route('/settings/prescription/template/<int:tid>/delete', methods=['POST'])
def presc_template_delete(tid):
    if (g.get('user') or {}).get('role') not in ('manager', 'secretary'):
        abort(403)
    ex("DELETE FROM presc_templates WHERE id=?", (tid,))
    ex("UPDATE services SET presc_tpl_id=NULL WHERE presc_tpl_id=?", (tid,))
    log_action('قوالب الروشتة', 'حذف القالب رقم %d' % tid)
    flash('اتمسح القالب', 'ok')
    return redirect(request.form.get('next') or '/settings')


@app.route('/settings/prescription/sign/remove', methods=['POST'])
def settings_prescription_sign_remove():
    if (g.get('user') or {}).get('role') not in ('manager', 'secretary'):
        abort(403)
    ex("INSERT INTO settings(key,value) VALUES('presc_sign','') "
       "ON CONFLICT(key) DO UPDATE SET value=excluded.value", ())
    flash('اتمسح التوقيع', 'ok')
    return redirect('/settings')


@app.route('/settings/logo/remove', methods=['POST'])
def settings_logo_remove():
    ex("INSERT INTO settings(key,value) VALUES('logo_file','') ON CONFLICT(key) DO UPDATE SET value=excluded.value", ())
    ex("UPDATE centers SET logo=NULL WHERE is_main=1")
    flash('تم الرجوع للشعار الافتراضي', 'ok')
    return redirect('/settings')


# ---------------- helpers ----------------
DEFAULT_PW = '1234'


def is_female(d):
    try:
        g = d['gender'] if d is not None else 'female'
    except Exception:
        g = 'female'
    return (g or 'female') != 'male'


def dword(d):
    """الطبيب / الطبيبة حسب نوع الطبيب."""
    return 'الطبيبة' if is_female(d) else 'الطبيب'


def dsaid(d, fem, masc):
    return fem if is_female(d) else masc


def nearest_slot():
    """أقرب ميعاد فاضي في أقرب 5 أيام — بيتعرض فوق صفحة الحجز."""
    for i in range(1, 6):
        day = DB.iso(DB.today() + datetime.timedelta(days=i))
        best = None
        for d in q("SELECT * FROM doctors WHERE active=1 ORDER BY name"):
            svcs = q("""SELECT s.id FROM services s JOIN doctor_services ds ON ds.service_id=s.id
                          WHERE ds.doctor_id=? AND s.active=1""", (d['id'],))
            if not svcs:
                continue
            sl = free_slots(d['id'], day, None, take=1)
            if not sl:
                continue
            if not best or sl[0] < best['time']:
                best = {'date': day, 'time': sl[0], 'doctor_id': d['id'], 'doctor': d['name'],
                        'day_ar': DB.day_ar(day), 't12': DB.t12(sl[0])}
        if best:
            return best
    return None


def booking_limits(pid, day, slot=None):
    """حجز واحد للمريضة في اليوم + حد سعة المركز اليومي. يرجع نص الخطأ أو ''."""
    # المريضة مسموح لها أكتر من جلسة في نفس اليوم — بنمنع بس التعارض الحقيقي (نفس الميعاد)
    if pid and slot:
        dup = q("""SELECT id FROM appointments WHERE patient_id=? AND date=? AND time=?
                   AND status NOT IN ('cancelled','expired')""", (pid, day, slot), one=True)
        if dup:
            return 'عندك حجز في نفس الميعاد ده (%s) — اختاري ميعاد تاني.' % DB.t12(slot)
    try:
        cap = int(setting('day_capacity') or 40)
    except Exception:
        cap = 40
    n = q("""SELECT COUNT(*) c FROM appointments WHERE date=? AND status NOT IN ('cancelled','expired')""",
          (day,), one=True)['c']
    if n >= cap:
        return 'اليوم ده وصل للحد الأقصى (%d حجز) — اختاري يوم تاني أو كلمي المركز.' % cap
    return ''


def hold_until_text(minutes=None):
    try:
        m = int(minutes or setting('hold_minutes') or 10)
    except Exception:
        m = 10
    return (datetime.datetime.now() + datetime.timedelta(minutes=m)).strftime('%Y-%m-%dT%H:%M')


def expire_holds():
    """الحجز المؤقت اللي المركز ما أكدش عليه خلال المدة بيتمسح تلقائي."""
    try:
        ex("""UPDATE appointments SET status='expired'
              WHERE status='booked' AND COALESCE(confirmed,0)=0
                AND hold_until IS NOT NULL AND hold_until<>'' AND hold_until < ?""",
           (datetime.datetime.now().strftime('%Y-%m-%dT%H:%M'),))
    except Exception:
        pass


def _next_code():
    """رقم ملف جديد مش مستخدم."""
    n = 1200 + (q("SELECT COUNT(*) c FROM patients", one=True)['c'] or 0)
    while q("SELECT id FROM patients WHERE code=?", (str(n),), one=True):
        n += 1
    return str(n)


def _uname(phone, code):
    """اسم الدخول = رقم الموبايل، ولو لا يوجد موبايل نستخدم رقم الملف."""
    return ''.join(ch for ch in (phone or '') if ch.isdigit()) or (code or '')


def login_info(p):
    """بيانات دخول المريضة — بنعرض كلمة المرور لو لسه الافتراضية."""
    user = p['username'] or _uname(p['phone'], p['code'])
    is_default = bool(p['password_hash']) and check_password_hash(p['password_hash'], DEFAULT_PW)
    return {'user': user, 'pw': DEFAULT_PW if is_default else '', 'default': is_default,
            'link': '%s/patient/login' % public_base()}


def login_text(p):
    li = login_info(p)
    L = ['بيانات دخولك على صفحة المريضة:',
         'اسم المستخدم: %s' % li['user'],
         'كلمة المرور: %s' % (li['pw'] or 'اللي غيّرتيها'),
         'الرابط: %s' % li['link']]
    return '\n'.join(L)


def _ptok():
    return secrets.token_urlsafe(6).replace('-', '').replace('_', '')


SRC_LABELS = {'حجز المريضة': 'صفحة المريضة', 'حجز زائرة': 'زائرة', 'استقبال': 'الاستقبال',
              'الاستقبال': 'الاستقبال', 'باقة': 'باقة', 'المركز': 'المركز', 'حجز سريع': 'حجز سريع'}


def src_label(ch):
    ch = (ch or '').strip()
    if not ch:
        return 'الاستقبال'
    return SRC_LABELS.get(ch, ch)


def _alerts_unread():
    try:
        u = g.get('user') or {}
        if not u:
            return 0
        return len([r for r in alerts_for_user() if not r['seen']])
    except Exception:
        return 0


# ---------------- context ----------------
@app.context_processor
def inject():
    mark = logo_mark()
    ui.LOGO = mark
    try:
        _u = g.get('user')
        if _u:
            _p = user_perms()
            ui.ALLOWED_MODULES = ({m for m in MODULE_KEYS}
                                  if _u.get('role') == 'manager'
                                  else {m for m in MODULE_KEYS if (_p.get(m) or {}).get('can_view')})
        else:
            ui.ALLOWED_MODULES = None
    except Exception:
        ui.ALLOWED_MODULES = None
    return dict(ic=ui.ic, LOGO=mark, badge=ui.badge, statusbar=ui.statusbar,
                phone_header=ui.phone_header, tabbar=ui.tabbar, sidebar=ui.sidebar, topbar=ui.topbar,
                fmt=DB.fmt, t12=DB.t12, day_ar=DB.day_ar, user=g.get('user'), fname=fname,
                brand=(center()['name'] if center() else None) or setting('center_name'),
                brand_en=setting('center_en'),
                today_ar=DB.day_ar(DB.today()), n_centers=centers_count(),
                setting_phone=setting('center_phone'), app_font=current_font(), src=src_label,
                alerts_unread=_alerts_unread(),
                offer_calc=offer_calc, dword=dword, dsaid=dsaid,
                setting_address=setting('center_address'),
                setting_phones=[x.strip() for x in (setting('center_phones') or setting('center_phone') or '').replace('·', ',').replace('\n', ',').split(',') if x.strip()],
                theme_key=current_theme(), one_center=single_center(),
                logo_file=setting('logo_file') if setting('logo_file') and os.path.exists(os.path.join(LOGO_DIR, setting('logo_file'))) else '',
                currency=setting('currency'), now_time=datetime.datetime.now().strftime('%H:%M'))

# ---------------- manager ----------------
@app.route('/dashboard')
def dashboard():
    t = DB.iso(DB.today())
    rev = revenue_today()
    appts = today_appts()
    dues = all_dues(*month_bounds())
    dues_total = sum(d['due'] for d in dues)
    week = []
    for i in range(6, -1, -1):
        d = DB.today() - datetime.timedelta(days=i)
        v = q("SELECT COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) v FROM sessions WHERE date=?", (DB.iso(d),), one=True)['v']
        week.append({'label': DB.WEEKDAYS[d.weekday()], 'value': v, 'today': i == 0})
    week_total = sum(w['value'] for w in week) + rev['total'] - rev['collected']
    compute_alerts()
    try:
        notify_stock_alerts()
    except Exception:
        pass
    mgr_alerts = q("SELECT * FROM alerts WHERE seen=0 ORDER BY id DESC LIMIT 6")
    alerts_n = q("SELECT COUNT(*) c FROM alerts WHERE seen=0", one=True)['c']
    stock_low_n = q("""SELECT COUNT(*) c FROM consumables
                        WHERE COALESCE(qty,0)<=COALESCE(min_qty,0) AND COALESCE(min_qty,0)>0""", one=True)['c']
    _rooms_now = []
    for _r in appt_rows("a.date=? AND a.status='in_session'", (t,)):
        if _r['rname']:
            _rooms_now.append('%s (حتى %s)' % (_r['rname'], _hhmm(_mins(_r['time']) + int(_r['smin'] or 45))))
    _rooms_now = sorted(set(_rooms_now))
    return render_template('dashboard.html', mgr_alerts=mgr_alerts, alerts_n=alerts_n, stock_low_n=stock_low_n,
                           active='لوحة التحكم', rev=rev, appts=appts,
                           rooms_now=_rooms_now, duty_docs=doctors_on_duty(t), rooms_list=q("SELECT id,name FROM rooms WHERE status='نشط' ORDER BY id"),
                           dues=[d for d in dues if d['due'] > 0], dues_total=dues_total,
                           week=week, week_total=week_total, alerts=stock_alerts(),
                           new_patients=q("SELECT COUNT(*) c FROM patients WHERE first_visit>=?", (t,), one=True)['c'],
                           in_session=q("SELECT COUNT(*) c FROM appointments WHERE date=? AND status='in_session'", (t,), one=True)['c'])

@app.route('/inventory')
def inventory():
    reset_stock_alert_flags()
    low_only = request.args.get('low') == '1'
    try:
        edit_id = int(request.args.get('edit') or 0)
    except Exception:
        edit_id = 0
    rows = q("""SELECT * FROM consumables WHERE 1=1""" + (""" AND COALESCE(qty,0)<=COALESCE(min_qty,0)""" if low_only else '') +
             " ORDER BY (qty<=min_qty) DESC, name")
    moves = q("""SELECT m.*, c.name cname, c.unit cunit FROM stock_moves m JOIN consumables c ON c.id=m.consumable_id
                 ORDER BY m.ts DESC LIMIT 15""")
    value = q("SELECT COALESCE(SUM(qty*unit_cost),0) v FROM consumables", one=True)['v']
    _lc = last_changes()
    rows = [dict(r) for r in rows]
    _hist = {}
    for _h in q("SELECT * FROM price_history WHERE consumable_id IS NOT NULL ORDER BY id DESC"):
        _hist.setdefault(_h['consumable_id'], []).append(_h)
    for r in rows:
        r['last'] = _lc.get(('c', r['id']))
        r['hist'] = _hist.get(r['id'], [])[:8]
    low_rows = [dict(r) for r in q("""SELECT id, name, category, unit, qty, min_qty FROM consumables
                                       WHERE COALESCE(qty,0)<=COALESCE(min_qty,0) ORDER BY name""")]
    _mgr = q("SELECT phone, name FROM users WHERE role='manager' AND COALESCE(phone,'')!='' LIMIT 1", one=True)
    mgr_phone = (_mgr['phone'] if _mgr else '') or setting('whatsapp') or setting('center_phone') or ''
    _lines = ['• %s: متبقي %s %s (الحد %s)' % (x['name'], DB.fmt(x['qty']), x['unit'] or '', DB.fmt(x['min_qty']))
              for x in low_rows]
    _num = wa_number(mgr_phone)
    for x in low_rows:
        x['wa'] = ''
        if _num:
            _t = ('طلب توريد: %s — متبقي %s %s والحد الأدنى %s. (%s)'
                  % (x['name'], DB.fmt(x['qty']), x['unit'] or '', DB.fmt(x['min_qty']), setting('center_name') or ''))
            x['wa'] = 'https://wa.me/%s?text=%s' % (_num, quote(_t))
    wa_low = ''
    if low_rows and wa_number(mgr_phone):
        _txt = ('تنبيه مخزون — %s\nأصناف تحت الحد الأدنى (%d):\n%s\n\nمحتاجة طلب توريد.'
                % (setting('center_name') or '', len(low_rows), '\n'.join(_lines)))
        wa_low = 'https://wa.me/%s?text=%s' % (wa_number(mgr_phone), quote(_txt))
    cats = []
    for _c in q("SELECT name FROM departments ORDER BY sort, id"):
        if _c['name'] not in cats:
            cats.append(_c['name'])
    for _c in q("SELECT DISTINCT category FROM consumables WHERE COALESCE(category,'')!=''"):
        if _c['category'] not in cats:
            cats.append(_c['category'])
    today_moves = q("SELECT COUNT(*) c FROM stock_moves WHERE ts LIKE ?", (DB.iso(DB.today()) + '%',), one=True)['c']
    _ms, _me = month_bounds()
    _pr = q("""SELECT COALESCE(SUM(COALESCE(items_charge,0)),0) ch, COALESCE(SUM(COALESCE(items_cost,0)),0) co
               FROM sessions WHERE date>=? AND date<? AND COALESCE(items_charge,0)>0""", (_ms, _me), one=True)
    profit_month = float(_pr['ch'] or 0) - float(_pr['co'] or 0)
    return render_template('inventory.html', active='المخزون', rows=rows, moves=moves, value=value, edit_id=edit_id,
                           low_rows=low_rows, wa_low=wa_low, cats=cats, mgr_phone=mgr_phone,
                           items_list=q("SELECT id, name, unit FROM consumables ORDER BY name"),
                           today_iso=DB.iso(DB.today()), profit_month=profit_month,
                           today_moves=today_moves,
                           alert_ready=stock_alert_ready(), alert_emails=setting('alert_emails'),
                           alert_items=len(stock_alert_items()), low_only=low_only,
                           low=q("SELECT COUNT(*) c FROM consumables WHERE qty<=min_qty", one=True)['c'],
                           sections=q("SELECT COUNT(DISTINCT category) c FROM consumables", one=True)['c'],
                           suggest=_suggest_supply_total())

@app.route('/inventory/add', methods=['POST'])
def inventory_add():
    cid = int(request.form['consumable_id']); qty = float(request.form['qty'])
    ex("UPDATE consumables SET qty=qty+? WHERE id=?", (qty, cid))
    ex("INSERT INTO stock_moves(ts,kind,consumable_id,qty,ref) VALUES(?,?,?,?,?)",
       (datetime.datetime.now().isoformat(timespec='minutes'), 'وارد' if qty > 0 else 'صرف', cid, qty, request.form.get('ref', 'تسوية يدوية')))
    reset_stock_alert_flags()
    send_stock_alerts()
    flash('تم تسجيل حركة المخزون', 'ok')
    return redirect('/inventory')

@app.route('/revenue')
def revenue():
    period = request.args.get('p', 'today')
    frm = request.args.get('from') or ''
    to = request.args.get('to') or ''
    doc = request.args.get('doc') or ''
    doc_id = int(doc) if doc.isdigit() else None
    if period == 'week':
        start = DB.iso(DB.today() - datetime.timedelta(days=6))
        end = DB.iso(DB.today() + datetime.timedelta(days=1))
        label = 'الأسبوع'
    elif period == 'month':
        start, end = month_bounds()
        label = 'الشهر'
    elif period == 'custom':
        try:
            d1 = datetime.date.fromisoformat(frm)
        except Exception:
            d1 = DB.today() - datetime.timedelta(days=6)
        try:
            d2 = datetime.date.fromisoformat(to)
        except Exception:
            d2 = DB.today()
        if d2 < d1:
            d1, d2 = d2, d1
        start, end = DB.iso(d1), DB.iso(d2 + datetime.timedelta(days=1))
        label = '%s — %s' % (DB.day_ar(DB.iso(d1)), DB.day_ar(DB.iso(d2)))
    else:
        period = 'today'
        start = DB.iso(DB.today())
        end = DB.iso(DB.today() + datetime.timedelta(days=1))
        label = 'اليوم'
    dw, da = _doc_where(doc_id)
    doc_name = ''
    if doc_id:
        _dr = q("SELECT name FROM doctors WHERE id=?", (doc_id,), one=True)
        doc_name = _dr['name'] if _dr else ''
    rev = q("""SELECT COUNT(*) count, COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) total,
                      COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) collected, COALESCE(SUM(items_cost),0) cost
               FROM sessions WHERE date>=? AND date<?""" + dw, (start, end) + tuple(da), one=True)
    rev = dict(rev)
    rev['remaining'] = 0
    cats = q("""SELECT s.category cat, COUNT(*) n, COALESCE(SUM(s2.price-s2.discount+COALESCE(s2.items_charge,0)),0) rev,
                       COALESCE(SUM(s2.items_cost),0) cost
                FROM sessions s2 JOIN services s ON s.id=s2.service_id
                WHERE s2.date>=? AND s2.date<?""" + _doc_where(doc_id, 's2')[0] + """
                GROUP BY s.category ORDER BY rev DESC""", (start, end) + tuple(da))
    pays = q("""SELECT payment_method pm, COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) v FROM sessions
                WHERE date>=? AND date<?""" + dw + """ GROUP BY payment_method""", (start, end) + tuple(da))
    # رسم الإيراد اليومي على الفترة (أقصى 31 عمود)
    d1 = datetime.date.fromisoformat(start)
    d2 = datetime.date.fromisoformat(end) - datetime.timedelta(days=1)
    days_n = (d2 - d1).days + 1
    bars = []
    if days_n <= 31:
        for i in range(days_n):
            dd = d1 + datetime.timedelta(days=i)
            v = q("SELECT COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) v FROM sessions WHERE date=?" + dw,
                  (DB.iso(dd),) + tuple(da), one=True)['v']
            bars.append({'label': (DB.WEEKDAYS[dd.weekday()] if days_n <= 7 else str(dd.day)),
                         'value': v, 'today': dd == DB.today()})
    else:
        for i in range(11, -1, -1):
            dd = d2 - datetime.timedelta(days=i)
            v = q("SELECT COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) v FROM sessions WHERE date=?" + dw,
                  (DB.iso(dd),) + tuple(da), one=True)['v']
            bars.append({'label': str(dd.day), 'value': v, 'today': dd == DB.today()})
    dues = [d for d in all_dues(start, end) if not doc_id or d.get('id') == doc_id]
    dues_total = sum(d['due'] for d in dues)
    exp = expenses_total(start, end)
    exp_cats = expenses_by_cat(start, end)
    # مؤشرات الشهر (مستقلة عن الفترة المختارة)
    _ms, _me = month_bounds()
    m_rev = q("SELECT COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) v FROM sessions WHERE date>=? AND date<?", (_ms, _me), one=True)['v']
    m_exp = expenses_total(_ms, _me)['total']
    m_dues = sum(x['due'] for x in all_dues(_ms, _me))
    m_cost = q("SELECT COALESCE(SUM(items_cost),0) v FROM sessions WHERE date>=? AND date<?", (_ms, _me), one=True)['v']
    month = {'label': DB.MONTHS[DB.today().month - 1], 'rev': m_rev, 'exp': m_exp,
             'net': m_rev - m_cost - m_dues - m_exp}
    docs_list = q("SELECT id, name FROM doctors ORDER BY active DESC, id")
    by_doc = q("""SELECT d.id, d.name, COUNT(s.id) n, COALESCE(SUM(s.price - s.discount + COALESCE(s.items_charge,0)),0) gross,
                         COALESCE(SUM(s.items_cost),0) cost
                  FROM sessions s JOIN doctors d ON d.id=s.doctor_id
                  WHERE s.date>=? AND s.date<? GROUP BY d.id ORDER BY gross DESC""", (start, end))
    by_svc = q("""SELECT sv.id, sv.name, sv.category, COUNT(s.id) n,
                         COALESCE(SUM(s.price - s.discount + COALESCE(s.items_charge,0)),0) gross
                  FROM sessions s JOIN services sv ON sv.id=s.service_id
                  WHERE s.date>=? AND s.date<? GROUP BY sv.id ORDER BY gross DESC""", (start, end))
    return render_template('revenue.html', active='الإيراد والتقارير', rev=rev, cats=cats, pays=pays,
                           week=bars, dues=dues, dues_total=dues_total, label=label, period=period,
                           by_doc=by_doc, by_svc=by_svc,
                           frm=DB.iso(d1), to=DB.iso(d2), docs_list=docs_list, sel_doc=doc_id, doc_name=doc_name,
                           start=start, end=DB.iso(d2), is_mgr=True,
                           exp_total=exp['total'], exp_cats=exp_cats, month=month,
                           net=rev['total'] - rev['cost'] - dues_total - exp['total'])


def consumables_report_data(period='month', frm='', to='', dept=''):
    """تقرير المستهلكات: كل صنف استُخدم في الفترة — الكمية، سعر التوريد، سعر المستهلك، والربح."""
    start, end, label = _rev_range(period, frm, to)
    dw, da = (' AND COALESCE(c.category,\'\')=?', [dept]) if dept else ('', [])
    rows = q("""SELECT c.id, c.name, c.unit, COALESCE(c.category,'') cat,
                       COALESCE(c.unit_cost,0) unit_cost, COALESCE(c.consumer_price,0) consumer_price,
                       COALESCE(SUM(si.qty),0) qty_used, COALESCE(SUM(si.cost),0) supply_total
                FROM session_items si
                JOIN sessions s ON s.id=si.session_id
                JOIN consumables c ON c.id=si.consumable_id
                WHERE s.date>=? AND s.date<?""" + dw + """
                GROUP BY c.id ORDER BY supply_total DESC, c.name""", (start, end) + tuple(da))
    out = []
    for r in rows:
        r = dict(r)
        cpu = r['consumer_price'] or r['unit_cost'] or 0
        r['consumer_unit'] = cpu
        r['consumer_total'] = round((r['qty_used'] or 0) * cpu, 2)
        r['supply_unit'] = r['unit_cost'] or 0
        r['profit'] = round(r['consumer_total'] - (r['supply_total'] or 0), 2)
        out.append(r)
    tot = {'qty': round(sum(x['qty_used'] for x in out), 2),
           'supply': round(sum(x['supply_total'] for x in out), 2),
           'consumer': round(sum(x['consumer_total'] for x in out), 2),
           'profit': round(sum(x['profit'] for x in out), 2)}
    depts = []
    for r in q("SELECT DISTINCT category FROM consumables WHERE COALESCE(category,'')!='' ORDER BY category"):
        depts.append(r['category'])
    return {'rows': out, 'tot': tot, 'label': label, 'start': start, 'end': end, 'dept': dept,
            'depts': depts, 'period': period, 'frm': frm, 'to': to}


@app.route('/reports/consumables')
def consumables_report():
    if not g.get('user') or g.user['role'] != 'manager':
        abort(403)
    d = consumables_report_data(request.args.get('p', 'month'), request.args.get('from') or '',
                                request.args.get('to') or '', request.args.get('dept') or '')
    return render_template('report_consumables.html', active='الإيراد والتقارير', d=d,
                           currency=setting('currency') or 'ج.م', today_iso=DB.iso(DB.today()))


@app.route('/reports/consumables.xlsx')
def consumables_report_xlsx():
    if not g.get('user') or g.user['role'] != 'manager':
        abort(403)
    d = consumables_report_data(request.args.get('p', 'month'), request.args.get('from') or '',
                                request.args.get('to') or '', request.args.get('dept') or '')
    if not report_xlsx.XLSX_OK:
        flash('تصدير Excel مش متاح على الجهاز ده', 'err')
        return redirect('/reports/consumables')
    try:
        from openpyxl import Workbook
        wb = Workbook()
        wb.remove(wb.active)
        rows = [[r['name'], r['cat'] or '', '%s %s' % (DB.fmt(r['qty_used']), r['unit'] or ''),
                 float(r['supply_unit']), float(r['consumer_unit']), float(r['supply_total']),
                 float(r['consumer_total']), float(r['profit'])] for r in d['rows']]
        rows.append(['الإجمالي', '', DB.fmt(d['tot']['qty']), '', '', float(d['tot']['supply']),
                     float(d['tot']['consumer']), float(d['tot']['profit'])])
        report_xlsx._sheet(wb, 'المستهلكات',
                           ['الصنف', 'القسم', 'الكمية المستخدمة', 'سعر التوريد', 'سعر المستهلك',
                            'إجمالي التوريد', 'إجمالي المستهلك', 'الربح'],
                           rows, [30, 16, 18, 14, 14, 16, 16, 14], total_rows=1, money_cols=(4, 5, 6, 7, 8))
        data = report_xlsx._save(wb)
    except Exception as e:
        flash('ملف Excel مش متاح: %s' % type(e).__name__, 'err')
        return redirect('/reports/consumables')
    resp = make_response(data)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="consumables-%s.xlsx"' % d['start']
    return resp


@app.route('/reports/consumables.pdf')
def consumables_report_pdf():
    if not g.get('user') or g.user['role'] != 'manager':
        abort(403)
    d = consumables_report_data(request.args.get('p', 'month'), request.args.get('from') or '',
                                request.args.get('to') or '', request.args.get('dept') or '')
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/reports/consumables')
    pdf_bytes = report_pdf.build_consumables(d, center_name=setting('center_name') or '',
                                             currency=setting('currency') or 'ج.م',
                                             logo_path=report_logo(),
                                             )
    return _pdf_resp(pdf_bytes, 'consumables-%s.pdf' % d['start'])


@app.route('/revenue/by.xlsx')
def revenue_by_xlsx():
    """إيراد لكل طبيبة ولكل خدمة — Excel."""
    period = request.args.get('p', 'today')
    frm, to = request.args.get('from') or '', request.args.get('to') or ''
    start, end, label = _rev_range(period, frm, to)
    by_doc = q("""SELECT d.name, COUNT(s.id) n, COALESCE(SUM(s.price - s.discount + COALESCE(s.items_charge,0)),0) gross,
                         COALESCE(SUM(s.items_cost),0) cost
                  FROM sessions s JOIN doctors d ON d.id=s.doctor_id
                  WHERE s.date>=? AND s.date<? GROUP BY d.id ORDER BY gross DESC""", (start, end))
    by_svc = q("""SELECT sv.name, sv.category, COUNT(s.id) n, COALESCE(SUM(s.price - s.discount + COALESCE(s.items_charge,0)),0) gross
                  FROM sessions s JOIN services sv ON sv.id=s.service_id
                  WHERE s.date>=? AND s.date<? GROUP BY sv.id ORDER BY gross DESC""", (start, end))
    if not report_xlsx.XLSX_OK:
        flash('تصدير Excel مش متاح على الجهاز ده', 'err')
        return redirect('/revenue')
    try:
        from openpyxl import Workbook
        wb = Workbook()
        wb.remove(wb.active)
        report_xlsx._sheet(wb, 'بالطبيبة', ['الطبيبة', 'عدد الجلسات', 'الإيراد', 'المستهلكات'],
                           [[r['name'], r['n'], float(r['gross'] or 0), float(r['cost'] or 0)] for r in by_doc],
                           [26, 14, 16, 16], total_rows=1, money_cols=(3, 4))
        report_xlsx._sheet(wb, 'بالخدمة', ['الخدمة', 'القسم', 'عدد الجلسات', 'الإيراد'],
                           [[r['name'], r['category'] or '', r['n'], float(r['gross'] or 0)] for r in by_svc],
                           [30, 16, 14, 16], total_rows=1, money_cols=(4,))
        data = report_xlsx._save(wb)
    except Exception as e:
        flash('ملف Excel مش متاح: %s' % type(e).__name__, 'err')
        return redirect('/revenue')
    resp = make_response(data)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="revenue-by-%s.xlsx"' % start
    return resp


@app.route('/revenue.pdf')
def revenue_pdf():
    period = request.args.get('p', 'today')
    frm, to = request.args.get('from') or '', request.args.get('to') or ''
    doc = request.args.get('doc') or ''
    doc_id = int(doc) if doc.isdigit() else None
    start, end, label = _rev_range(period, frm, to)
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/revenue')
    d = range_report_data(start, end, doc_id)
    try:
        _ch = daily_charts(d)
        d['charts'] = {k: v for k, v in _ch.items() if k != '_note'}
        d['charts_note'] = _ch.get('_note', '')
    except Exception:
        d['charts'] = {}
        d['charts_note'] = 'الرسوم اتخطت'
    _dn = ''
    if doc_id:
        _r = q("SELECT name FROM doctors WHERE id=?", (doc_id,), one=True)
        _dn = _r['name'] if _r else ''
    pdf = report_pdf.build(d, day_label=label + ((' · ' + _dn) if _dn else ''), logo_path=report_logo(),
                           title='تقرير الإيراد', sessions_label='جلسات الفترة', **report_builders())
    resp = make_response(pdf)
    resp.headers['Content-Type'] = 'application/pdf'
    resp.headers['Content-Disposition'] = 'attachment; filename="revenue-%s-%s.pdf"' % (start, end)
    return resp


@app.route('/revenue.xlsx')
def revenue_xlsx():
    period = request.args.get('p', 'today')
    frm, to = request.args.get('from') or '', request.args.get('to') or ''
    doc = request.args.get('doc') or ''
    doc_id = int(doc) if doc.isdigit() else None
    start, end, label = _rev_range(period, frm, to)
    d = range_report_data(start, end, doc_id)
    try:
        data = report_xlsx_bytes(d)
    except Exception as e:
        flash('ملف Excel مش متاح: %s' % type(e).__name__, 'err')
        return redirect('/revenue')
    resp = make_response(data)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="revenue-%s-%s.xlsx"' % (start, end)
    return resp


def _rev_range(period, frm, to):
    """(start, end, label) لفترة صفحة الإيراد — end مش شامل، والليبل دايمًا مدى تواريخ بالعربي."""
    def _lbl(a, b):
        return '%s — %s' % (DB.day_ar(a), DB.day_ar(b))

    if period == 'week':
        a = DB.today() - datetime.timedelta(days=6)
        b = DB.today()
        return DB.iso(a), DB.iso(b + datetime.timedelta(days=1)), _lbl(a, b)
    if period == 'month':
        s1, e1 = month_bounds()
        a = datetime.date.fromisoformat(s1)
        b = datetime.date.fromisoformat(e1) - datetime.timedelta(days=1)
        return s1, e1, _lbl(a, b)
    if period == 'custom':
        try:
            d1 = datetime.date.fromisoformat(frm)
        except Exception:
            d1 = DB.today() - datetime.timedelta(days=6)
        try:
            d2 = datetime.date.fromisoformat(to)
        except Exception:
            d2 = DB.today()
        if d2 < d1:
            d1, d2 = d2, d1
        return DB.iso(d1), DB.iso(d2 + datetime.timedelta(days=1)), _lbl(d1, d2)
    a = DB.today()
    return DB.iso(a), DB.iso(a + datetime.timedelta(days=1)), _lbl(a, a)



EXPENSE_CATS = ['إيجار', 'مرتبات', 'كهربا ومياه', 'نت وتليفون', 'صيانة', 'نظافة',
                'مستلزمات غير طبية', 'تسويق', 'متنوعة']
RECEIPT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'receipts')


def expenses_total(start, end):
    r = q("SELECT COALESCE(SUM(amount),0) v, COUNT(*) n FROM expenses WHERE date>=? AND date<?",
          (start, end), one=True)
    return {'total': r['v'], 'count': r['n']}


def expenses_by_cat(start, end):
    return q("""SELECT category cat, COUNT(*) n, COALESCE(SUM(amount),0) v FROM expenses
                WHERE date>=? AND date<? GROUP BY category ORDER BY v DESC""", (start, end))


def post_recurring_expenses():
    """بيسجل المصاريف المتكررة شهريًا — من غير تكرار مزدوج لو اتسجلت يدوي."""
    try:
        today = DB.today()
        for tpl in q("SELECT * FROM expenses WHERE COALESCE(recurring,0)=1 AND recur_parent IS NULL"):
            day = int(tpl['recur_day'] or 1)
            try:
                start_m = datetime.date.fromisoformat(tpl['date']).replace(day=1)
            except Exception:
                start_m = today.replace(day=1)
            m = start_m
            guard = 0
            while m <= today.replace(day=1) and guard < 36:
                guard += 1
                nxt = (m + datetime.timedelta(days=32)).replace(day=1)
                last_day = (nxt - datetime.timedelta(days=1)).day
                dd = m.replace(day=min(day, last_day))
                ds = DB.iso(dd)
                if ds > DB.iso(today):
                    break
                dup = q("""SELECT 1 FROM expenses WHERE recur_parent=? AND date=?""", (tpl['id'], ds), one=True)
                if not dup:
                    dup2 = q("""SELECT 1 FROM expenses WHERE date>=? AND date<? AND category=?
                                AND ABS(amount-?)<0.01""", (DB.iso(m), DB.iso(nxt), tpl['category'],
                                                            tpl['amount']), one=True)
                    if not dup2:
                        ex("""INSERT INTO expenses(date,category,amount,note,paid_by,created_by,created_at,
                              recurring,recur_day,recur_parent) VALUES(?,?,?,?,?,?,?,0,?,?)""",
                           (ds, tpl['category'], tpl['amount'], (tpl['note'] or '') + ' (متكرر)',
                            tpl['paid_by'], 'النظام', _now(), day, tpl['id']))
                m = nxt
    except Exception:
        pass


@app.route('/departments')
def departments_page():
    rows = []
    for d in q("SELECT * FROM departments ORDER BY sort, id"):
        rows.append({'d': d,
                     'n': q("SELECT COUNT(*) c FROM services WHERE department_id=?", (d['id'],), one=True)['c'],
                     'svcs': q("""SELECT id, name, minutes, price, active FROM services
                                  WHERE department_id=? ORDER BY id""", (d['id'],))})
    free = q("SELECT id, name FROM services WHERE department_id IS NULL ORDER BY name")
    return render_template('departments.html', active='الأقسام', rows=rows, free=free,
                           all_services=q("SELECT id, name, department_id FROM services ORDER BY name"),
                           max_sort=(max([r['d']['sort'] or 0 for r in rows]) if rows else 0))


@app.route('/departments/new', methods=['POST'])
def department_new():
    f = request.form
    name = (f.get('name') or '').strip()
    if not name:
        flash('اكتبي اسم القسم', 'err')
        return redirect('/departments')
    if q("SELECT id FROM departments WHERE name=?", (name,), one=True):
        flash('فيه قسم بنفس الاسم', 'err')
        return redirect('/departments')
    nxt = q("SELECT COALESCE(MAX(sort),0) m FROM departments", one=True)['m'] + 1
    ex("INSERT INTO departments(name,note,sort,active) VALUES(?,?,?,1)", (name, f.get('note', ''), nxt))
    flash('تم إضافة القسم', 'ok')
    return redirect('/departments')


@app.route('/departments/<int:did>/save', methods=['POST'])
def department_save(did):
    f = request.form
    ex("UPDATE departments SET name=?, note=?, active=? WHERE id=?",
       ((f.get('name') or '').strip(), f.get('note', ''), 1 if f.get('active') else 0, did))
    flash('تم حفظ القسم', 'ok')
    return redirect('/departments')


@app.route('/departments/<int:did>/delete', methods=['POST'])
def department_delete(did):
    n = q("SELECT COUNT(*) c FROM services WHERE department_id=?", (did,), one=True)['c']
    if n:
        flash('مش ممكن يتحذف: عليه %d خدمة — اعمليه «موقوف» أو انقلي الخدمات لقسم تاني' % n, 'err')
        return redirect('/departments')
    ex("DELETE FROM departments WHERE id=?", (did,))
    flash('تم حذف القسم', 'ok')
    return redirect('/departments')


@app.route('/departments/<int:did>/toggle', methods=['POST'])
def department_toggle(did):
    r = q("SELECT active FROM departments WHERE id=?", (did,), one=True)
    ex("UPDATE departments SET active=? WHERE id=?", (0 if r['active'] else 1, did))
    return redirect('/departments')


@app.route('/departments/<int:did>/move', methods=['POST'])
def department_move(did):
    d = q("SELECT * FROM departments WHERE id=?", (did,), one=True)
    up = request.form.get('dir') == 'up'
    other = q("""SELECT * FROM departments WHERE sort %s ? ORDER BY sort %s LIMIT 1"""
              % ('<' if up else '>', 'DESC' if up else 'ASC'), (d['sort'] or 0,), one=True)
    if other:
        ex("UPDATE departments SET sort=? WHERE id=?", (other['sort'], did))
        ex("UPDATE departments SET sort=? WHERE id=?", (d['sort'], other['id']))
    return redirect('/departments')


@app.route('/departments/<int:did>/assign', methods=['POST'])
def department_assign(did):
    for sid in request.form.getlist('service_id'):
        ex("UPDATE services SET department_id=? WHERE id=?", (did, int(sid)))
    flash('تم تحديث خدمات القسم', 'ok')
    return redirect('/departments')


@app.route('/expenses')
def expenses_page():
    post_recurring_expenses()
    period = request.args.get('p', 'month')
    cat = request.args.get('cat') or ''
    frm = request.args.get('from') or ''
    to = request.args.get('to') or ''
    start, end, label = _rev_range(period, frm, to)
    args = [start, end]
    cw = ''
    if cat:
        cw = ' AND category=?'
        args.append(cat)
    rows = q("""SELECT * FROM expenses WHERE date>=? AND date<?""" + cw + " ORDER BY date DESC, id DESC",
             tuple(args))
    total = sum(r['amount'] for r in rows)
    by_cat = q("""SELECT category cat, COUNT(*) n, COALESCE(SUM(amount),0) v FROM expenses
                  WHERE date>=? AND date<?""" + cw + " GROUP BY category ORDER BY v DESC", tuple(args))
    cats_all = [r['category'] for r in q("SELECT DISTINCT category FROM expenses ORDER BY category")]
    for c in EXPENSE_CATS:
        if c not in cats_all:
            cats_all.append(c)
    return render_template('expenses.html', active='المصاريف', rows=rows, total=total, by_cat=by_cat,
                           label=label, period=period, frm=DB.iso(datetime.date.fromisoformat(start)),
                           to=DB.iso(datetime.date.fromisoformat(end) - datetime.timedelta(days=1)),
                           sel_cat=cat, cats=cats_all, preset=EXPENSE_CATS, count=len(rows))


@app.route('/expenses/new', methods=['POST'])
def expense_new():
    f = request.form
    try:
        amount = float(f.get('amount') or 0)
    except Exception:
        amount = 0
    if amount <= 0:
        flash('اكتبي مبلغ المصروف', 'err')
        return redirect('/expenses')
    receipt = ''
    up = request.files.get('receipt')
    if up and up.filename:
        try:
            os.makedirs(RECEIPT_DIR, exist_ok=True)
            ext = os.path.splitext(up.filename)[1].lower()[:6] or '.jpg'
            fname = 'rcpt-%s%s' % (secrets.token_hex(6), ext)
            up.save(os.path.join(RECEIPT_DIR, fname))
            receipt = fname
        except Exception:
            receipt = ''
    ex("""INSERT INTO expenses(date,category,amount,note,paid_by,created_by,created_at,recurring,recur_day,receipt_file)
          VALUES(?,?,?,?,?,?,?,?,?,?)""",
       (f.get('date') or DB.iso(DB.today()), (f.get('category') or '').strip() or 'متنوعة', amount,
        f.get('note', ''), f.get('paid_by', ''), g.user['name'], _now(),
        1 if f.get('recurring') else 0, int(f.get('recur_day') or 1) if f.get('recurring') else None, receipt))
    flash('تم تسجيل المصروف', 'ok')
    return redirect('/expenses?p=' + (f.get('back_p') or 'month'))


@app.route('/expenses/<int:eid>/save', methods=['POST'])
def expense_save(eid):
    e = q("SELECT * FROM expenses WHERE id=?", (eid,), one=True)
    if not e:
        abort(404)
    f = request.form
    try:
        amount = float(f.get('amount') or e['amount'])
    except Exception:
        amount = e['amount']
    receipt = e['receipt_file'] or ''
    up = request.files.get('receipt')
    if up and up.filename:
        try:
            os.makedirs(RECEIPT_DIR, exist_ok=True)
            ext = os.path.splitext(up.filename)[1].lower()[:6] or '.jpg'
            fname = 'rcpt-%s%s' % (secrets.token_hex(6), ext)
            up.save(os.path.join(RECEIPT_DIR, fname))
            receipt = fname
        except Exception:
            pass
    ex("""UPDATE expenses SET date=?, category=?, amount=?, note=?, paid_by=?, recurring=?, recur_day=?,
          receipt_file=? WHERE id=?""",
       (f.get('date') or e['date'], (f.get('category') or e['category']).strip(), amount,
        f.get('note', ''), f.get('paid_by', ''), 1 if f.get('recurring') else 0,
        int(f.get('recur_day') or 1) if f.get('recurring') else None, receipt, eid))
    flash('تم تعديل المصروف', 'ok')
    return redirect('/expenses')


@app.route('/expenses/<int:eid>/delete', methods=['POST'])
def expense_delete(eid):
    ex("DELETE FROM expenses WHERE id=?", (eid,))
    flash('تم حذف المصروف', 'ok')
    return redirect('/expenses')



@app.route('/revenue/profit.pdf')
def revenue_profit_pdf():
    start, end, label = _rev_range(request.args.get('p', 'today'), request.args.get('from') or '',
                                   request.args.get('to') or '')
    doc = request.args.get('doc') or ''
    doc_id = int(doc) if doc.isdigit() else None
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/revenue')
    d = range_report_data(start, end, doc_id)
    try:
        _ch = daily_charts(d)
        d['charts'] = {k: v for k, v in _ch.items() if k != '_note'}
        d['charts_note'] = _ch.get('_note', '')
    except Exception:
        d['charts'] = {}
        d['charts_note'] = 'الرسوم اتخطت'
    lbl = label + ((' · ' + d['doc_name']) if d.get('doc_name') else '')
    pdf = report_pdf.build(d, day_label=lbl, logo_path=report_logo(), title='تقرير الأرباح',
                           sessions_label='جلسات الفترة', profit=True, **report_builders())
    resp = make_response(pdf)
    resp.headers['Content-Type'] = 'application/pdf'
    resp.headers['Content-Disposition'] = 'attachment; filename="profit-%s-%s.pdf"' % (start, end)
    return resp


@app.route('/revenue/profit.xlsx')
def revenue_profit_xlsx():
    start, end, label = _rev_range(request.args.get('p', 'today'), request.args.get('from') or '',
                                   request.args.get('to') or '')
    doc = request.args.get('doc') or ''
    doc_id = int(doc) if doc.isdigit() else None
    d = range_report_data(start, end, doc_id)
    try:
        data = report_xlsx_bytes(d)
    except Exception as e:
        flash('ملف Excel مش متاح: %s' % type(e).__name__, 'err')
        return redirect('/revenue')
    resp = make_response(data)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="profit-%s-%s.xlsx"' % (start, end)
    return resp


@app.route('/dues')
def dues():
    period = request.args.get('p', 'month')
    if period == 'today':
        start = end = DB.iso(DB.today()); end = DB.iso(DB.today() + datetime.timedelta(days=1)); label = 'اليوم'
    elif period == 'week':
        start = DB.iso(DB.today() - datetime.timedelta(days=6)); end = DB.iso(DB.today() + datetime.timedelta(days=1)); label = 'الأسبوع'
    else:
        start, end = month_bounds()
        label = 'شهر %s %d' % (DB.MONTHS[DB.today().month - 1], DB.today().year)
    rows = all_dues(start, end)
    _did = request.args.get('d', type=int)
    if _did:
        rows = [r for r in rows if r['id'] == _did]
    _sort = request.args.get('sort') or 'due'
    rows.sort(key={'sessions': lambda r: -r['sessions'], 'paid': lambda r: -r['paid'],
                   'name': lambda r: r['name']}.get(_sort, lambda r: -r['due']))
    paid = q("SELECT COALESCE(SUM(amount),0) v FROM payouts WHERE ts>=? AND ts<?", (start, end), one=True)['v']
    last = q("""SELECT po.*, d.name dname FROM payouts po JOIN doctors d ON d.id=po.doctor_id ORDER BY po.ts DESC LIMIT 3""")
    total = sum(r['due'] for r in rows)
    handovers = q("""SELECT po.*, d.name dname FROM payouts po JOIN doctors d ON d.id=po.doctor_id
                     WHERE COALESCE(po.kind,'')='handover' ORDER BY po.id DESC LIMIT 8""")
    return render_template('doctor_dues.html', active='مستحقات الطبيب', rows=rows, total=total,
                           tot={'sessions': sum(r['sessions'] for r in rows),
                                'gross': sum(r['gross'] for r in rows),
                                'cost': sum(r['cost'] for r in rows),
                                'base': sum(r['base'] for r in rows),
                                'due': sum(r['due'] for r in rows),
                                'paid': sum(r['paid'] for r in rows),
                                'remain': sum(r['remain'] for r in rows),
                                'opening': sum(r['opening'] for r in rows),
                                'balance': sum(r['balance'] for r in rows)},
                           sel_doc=_did, sort=_sort,
                           paid=paid, unpaid=total - paid, label=label, period=period,
                           sessions=sum(r['sessions'] for r in rows), last=last,
                           handovers=handovers, docs_all=q("SELECT id, name FROM doctors WHERE active=1 ORDER BY name"),
                           currency=setting('currency') or 'ج.م', today_iso=DB.iso(DB.today()),
                           detail=rows[0] if rows else None)

def _dues_rows_export():
    """نفس فلتر صفحة المستحقات — للتصدير Excel/PDF."""
    period = request.args.get('p', 'month')
    if period == 'today':
        start = DB.iso(DB.today()); end = DB.iso(DB.today() + datetime.timedelta(days=1)); label = 'اليوم'
    elif period == 'week':
        start = DB.iso(DB.today() - datetime.timedelta(days=6)); end = DB.iso(DB.today() + datetime.timedelta(days=1)); label = 'الأسبوع'
    else:
        start, end = month_bounds()
        label = 'شهر %s %d' % (DB.MONTHS[DB.today().month - 1], DB.today().year)
    rows = all_dues(start, end)
    _did = request.args.get('d', type=int)
    if _did:
        rows = [r for r in rows if r['id'] == _did]
    _sort = request.args.get('sort') or 'due'
    rows.sort(key={'sessions': lambda r: -r['sessions'], 'paid': lambda r: -r['paid'],
                   'name': lambda r: r['name']}.get(_sort, lambda r: -r['due']))
    return rows, label


@app.route('/dues.xlsx')
def dues_xlsx():
    rows, label = _dues_rows_export()
    data = [[r['name'], r['specialty'] or '', r['sessions'], r['gross'], r['cost'], r['base'],
             r['pct'], r['due'], r['paid'], r['opening'], r['balance']] for r in rows]
    data.append(['الإجمالي', '', sum(r['sessions'] for r in rows), sum(r['gross'] for r in rows),
                 sum(r['cost'] for r in rows), sum(r['base'] for r in rows), '',
                 sum(r['due'] for r in rows), sum(r['paid'] for r in rows),
                 sum(r['opening'] for r in rows), sum(r['balance'] for r in rows)])
    body = report_xlsx.grid_xlsx('مستحقات الأطباء — %s' % label,
                                 ['الطبيب', 'التخصص', 'جلسات', 'إجمالي الجلسات', 'المستهلكات',
                                  'الأساس', 'النسبة', 'المستحق', 'المصروف', 'رصيد سابق', 'الباقي'],
                                 data, center=setting('center_name'))
    resp = make_response(body)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="dues.xlsx"'
    return resp


@app.route('/dues.pdf')
def dues_pdf_all():
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/dues')
    rows, label = _dues_rows_export()
    data = [{'name': r['name'], 'sessions': r['sessions'], 'gross': r['gross'], 'cost': r['cost'],
             'base': r['base'], 'pct': r['pct'], 'due': r['due'], 'paid': r['paid'],
             'opening': r['opening'], 'balance': r['balance']} for r in rows]
    return _pdf_resp(report_pdf.build_dues_table(data, label=label,
                                                 center_name=setting('center_name'),
                                                 currency=setting('currency'),
                                                 logo_path=report_logo()),
                     'dues-%s.pdf' % request.args.get('p', 'month'))


@app.route('/payouts/<int:pid>/voucher.pdf')
def payout_voucher(pid):
    """سند صرف مستحقات الطبيبة (فاتورة صرف) برقم مسلسل."""
    po = q("""SELECT po.*, d.name dname, d.specialty dspec FROM payouts po
              LEFT JOIN doctors d ON d.id=po.doctor_id WHERE po.id=?""", (pid,), one=True)
    if not po:
        abort(404)
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/dues')
    _d = po['doctor_id']
    _ts = (po['ts'] or '')[:10]
    try:
        _st = doctor_stats(_d, '2000-01-01', DB.iso(datetime.date.fromisoformat(_ts) + datetime.timedelta(days=1)))
    except Exception:
        _st = {'due': 0, 'sessions': 0}
    _paid_all = q("SELECT COALESCE(SUM(amount),0) v FROM payouts WHERE doctor_id=? AND ts<=?",
                  (_d, po['ts']), one=True)['v']
    data = {'no': po['id'], 'doctor': po['dname'] or '', 'spec': po['dspec'] or '',
            'date': day_ar_y((po['ts'] or '')[:10]) + (' · ' + DB.t12((po['ts'] or '')[11:16]) if len(po['ts'] or '') > 10 else ''), 'amount': po['amount'] or 0,
            'note': po['note'] or '', 'period': po['period_label'] or _month_label(_ts[:7]),
            'sessions': _st.get('sessions') or 0, 'due_total': _st.get('due') or 0,
            'paid_total': _paid_all or 0,
            'balance': round((_st.get('due') or 0) - (_paid_all or 0), 2),
            'by': (g.get('user') or {}).get('name') or ''}
    return _pdf_resp(report_pdf.build_payout_voucher(data, center_name=setting('center_name'),
                                                     currency=setting('currency'),
                                                     logo_path=report_logo()),
                     'voucher-%d.pdf' % po['id'])


@app.route('/doctors/<int:did>/attendance', methods=['POST'])
def doctor_attendance_mark(did):
    """تسجيل حضور/انصراف الطبيبة من صفحتها أو من الطابور."""
    u = g.get('user') or {}
    if u.get('role') not in ('manager', 'secretary'):
        abort(403)
    row = q("SELECT id FROM users WHERE doctor_id=? AND active=1 ORDER BY id LIMIT 1", (did,), one=True)
    if not row:
        flash('الطبيبة دي ملهاش حساب مستخدم — اعملها حساب الأول', 'err')
        return redirect(request.form.get('next') or ('/doctors/%d' % did))
    uid = row['id']
    now = datetime.datetime.now()
    day = DB.iso(DB.today())
    act = request.form.get('act') or 'in'
    cur = q("SELECT * FROM attendance WHERE user_id=? AND day=?", (uid, day), one=True)
    if act == 'excuse':
        reason = (request.form.get('reason') or '').strip()
        if not reason:
            flash('لازم تكتب سبب الاعتذار', 'err')
            return redirect(request.form.get('next') or ('/doctors/%d' % did))
        if cur:
            ex("UPDATE attendance SET excused=1, reason=?, in_at=NULL, out_at=NULL WHERE id=?",
               (reason, cur['id']))
        else:
            ex("""INSERT INTO attendance(user_id,day,excused,reason,late_min,created_at) VALUES(?,?,?,?,0,?)""",
               (uid, day, 1, reason, now.isoformat(timespec='minutes')))
        log_action('إضافة', 'اعتذار الطبيبة #%d — %s' % (did, reason))
        flash('تم تسجيل الاعتذار', 'ok')
        return redirect(request.form.get('next') or ('/doctors/%d' % did))
    if act == 'in':
        if cur:
            ex("UPDATE attendance SET in_at=?, excused=0, reason='' WHERE id=?",
               (now.isoformat(timespec='minutes'), cur['id']))
        else:
            ex("""INSERT INTO attendance(user_id,day,in_at,late_min,created_at) VALUES(?,?,?,?,?)""",
               (uid, day, now.isoformat(timespec='minutes'), 0, now.isoformat(timespec='minutes')))
        log_action('إضافة', 'حضور الطبيبة #%d' % did)
        flash('تم تسجيل الحضور', 'ok')
    else:
        if cur:
            ex("UPDATE attendance SET out_at=? WHERE id=?", (now.isoformat(timespec='minutes'), cur['id']))
            log_action('تعديل', 'انصراف الطبيبة #%d' % did)
            flash('تم تسجيل الانصراف', 'ok')
        else:
            flash('لا يوجد حضور مسجل اليوم', 'err')
    return redirect(request.form.get('next') or ('/doctors/%d' % did))


@app.route('/doctors/<int:did>/dues.pdf')
def doctor_dues_pdf(did):
    """تقرير PDF بمستحقات الطبيبة عن فترة."""
    if not g.get('user') or g.user['role'] != 'manager':
        abort(403)
    doc = q("SELECT * FROM doctors WHERE id=?", (did,), one=True)
    if not doc:
        abort(404)
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/doctors/%d' % did)
    p = request.args.get('p', 'month')
    today = DB.today()
    if p == 'today':
        start, end = DB.iso(today), DB.iso(today + datetime.timedelta(days=1))
        label = 'اليوم — %s' % DB.day_ar(DB.iso(today))
    elif p == 'range':
        try:
            fs = datetime.date.fromisoformat(request.args.get('from') or '')
            ts = datetime.date.fromisoformat(request.args.get('to') or '')
        except Exception:
            fs, ts = today.replace(day=1), today
        if ts < fs:
            fs, ts = ts, fs
        start, end = DB.iso(fs), DB.iso(ts + datetime.timedelta(days=1))
        label = 'من %s إلى %s' % (DB.day_ar(DB.iso(fs)), DB.day_ar(DB.iso(ts)))
    else:
        start, end = month_bounds()
        label = 'شهر %s' % DB.MONTHS[today.month - 1]
    st = doctor_stats(did, start, end)
    sess = q("""SELECT s.id, s.date, s.time, s.price, s.discount, s.items_cost, s.items_charge, s.service_id,
                       s.share_override, p.name pname, sv.name sname
                FROM sessions s LEFT JOIN patients p ON p.id=s.patient_id
                LEFT JOIN services sv ON sv.id=s.service_id
                WHERE s.doctor_id=? AND s.date>=? AND s.date<? AND s.ref_doctor_id IS NULL
                ORDER BY s.date, s.time""", (did, start, end))
    pct = float(doc['share_value'] or 0)
    _pcts = dsvc_map(did)
    rows = []
    for r in sess:
        _cons = session_cons_charge(r)
        _amt = (r['price'] or 0) - (r['discount'] or 0) + _cons
        _base = _amt - _cons
        share = share_with_override(doc, r, _base, _pcts)
        rows.append({'date': DB.day_ar(r['date']), 'patient': r['pname'] or '', 'service': r['sname'] or '',
                     'price': _amt, 'cost': _cons, 'share': share,
                     'how': share_label(doc, r['service_id'], _pcts)})
    pays = q("SELECT * FROM payouts WHERE doctor_id=? AND ts>=? AND ts<? ORDER BY ts", (did, start, end))
    paid = sum((x['amount'] or 0) for x in pays)
    all_st = doctor_stats(did, '2000-01-01', end)
    all_paid = q("SELECT COALESCE(SUM(amount),0) v FROM payouts WHERE doctor_id=? AND ts<?",
                 (did, end), one=True)['v']
    data = {'name': doc['name'], 'specialty': doc['specialty'] or '', 'method': st['method'],
            'period_label': label, 'n': st['sessions'], 'gross': st['gross'], 'cost': st['cost'],
            'base': st['base'], 'due': st['due'], 'rows': rows,
            'perf': dict(doctor_perf(did, start, end), att=doctor_attendance(did, start, end)),
            'payouts': [{'date': (x['ts'] or '')[:16].replace('T', ' '), 'amount': x['amount'],
                         'note': x['note'] or ''} for x in pays],
            'paid': paid, 'balance': st['due'] - paid,
            'all_balance': all_st['due'] - all_paid}
    pdf_bytes = report_pdf.build_doctor_dues(data, center_name=setting('center_name') or '',
                                             currency=setting('currency') or 'ج.م',
                                             logo_path=report_logo(),
                                             )
    return _pdf_resp(pdf_bytes, 'doctor-dues-admin-%d.pdf' % did)


@app.route('/doctors/<int:did>/mydues.pdf')
def doctor_self_pdf(did):
    """تقرير الطبيبة عن نفسها: جلساتها ونصيبها بس — من غير أي أرقام داخلية للعيادة."""
    if not g.get('user') or g.user['role'] != 'manager':
        abort(403)
    doc = q("SELECT * FROM doctors WHERE id=?", (did,), one=True)
    if not doc:
        abort(404)
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/doctors/%d' % did)
    p = request.args.get('p', 'month')
    today = DB.today()
    if p == 'today':
        start, end = DB.iso(today), DB.iso(today + datetime.timedelta(days=1))
        label = 'اليوم — %s' % DB.day_ar(DB.iso(today))
    elif p == 'range':
        try:
            fs = datetime.date.fromisoformat(request.args.get('from') or '')
            ts = datetime.date.fromisoformat(request.args.get('to') or '')
        except Exception:
            fs, ts = today.replace(day=1), today
        if ts < fs:
            fs, ts = ts, fs
        start, end = DB.iso(fs), DB.iso(ts + datetime.timedelta(days=1))
        label = 'من %s إلى %s' % (DB.day_ar(DB.iso(fs)), DB.day_ar(DB.iso(ts)))
    else:
        start, end = month_bounds()
        label = 'شهر %s' % DB.MONTHS[today.month - 1]
    st = doctor_stats(did, start, end)
    _pcts = dsvc_map(did)
    rows = []
    for r in q("""SELECT s.id, s.date, s.price, s.discount, s.items_charge, s.service_id, s.share_override, sv.name sname,
                         p.name pname
                  FROM sessions s LEFT JOIN services sv ON sv.id=s.service_id
                  LEFT JOIN patients p ON p.id=s.patient_id
                  WHERE s.doctor_id=? AND s.date>=? AND s.date<? AND s.ref_doctor_id IS NULL
                  ORDER BY s.date, s.time""",
               (did, start, end)):
        _cons = session_cons_charge(r)
        _amt = (r['price'] or 0) - (r['discount'] or 0) + _cons
        _base = _amt - _cons
        rows.append({'date': DB.day_ar(r['date']), 'service': r['sname'] or '',
                     'patient': r['pname'] or '', 'price': _amt, 'cost': _cons, 'base': _base,
                     'share': share_with_override(doc, r, _base, _pcts)})
    pays = q("SELECT * FROM payouts WHERE doctor_id=? AND ts>=? AND ts<? ORDER BY ts", (did, start, end))
    paid = sum((x['amount'] or 0) for x in pays)
    all_paid = q("SELECT COALESCE(SUM(amount),0) v FROM payouts WHERE doctor_id=? AND ts<?",
                 (did, end), one=True)['v']
    all_st = doctor_stats(did, '2000-01-01', end)
    data = {'name': doc['name'], 'specialty': doc['specialty'] or '', 'method': st['method'],
            'period_label': label, 'n': st['sessions'], 'gross': st['gross'], 'cost': st['cost'],
            'base': st['base'], 'due': st['due'], 'rows': rows,
            'paid': paid, 'balance': st['due'] - paid,
            'all_balance': all_st['due'] - all_paid,
            'show_names': request.args.get('names') == '1'}
    pdf_bytes = report_pdf.build_doctor_self(data, center_name=setting('center_name') or '',
                                             currency=setting('currency') or 'ج.م',
                                             logo_path=report_logo(),
                                             )
    return _pdf_resp(pdf_bytes, 'doctor-report-%d.pdf' % did)


@app.route('/qr.png')
def clinic_qr():
    """QR بيفتح صفحة حجز المريضة — يتطبع ويتحط على الاستقبال."""
    try:
        import qrcode
    except Exception:
        abort(503)
    base = (setting('public_base') or request.url_root or '').rstrip('/')
    url = base + '/booking'
    img = qrcode.make(url, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    resp = make_response(buf.getvalue())
    resp.headers['Content-Type'] = 'image/png'
    resp.headers['Cache-Control'] = 'no-store'
    return resp


def _dues_period():
    """(start, end, label, period) من باراميترات الطلب."""
    period = request.args.get('p', request.form.get('p', 'month') if request.method == 'POST' else 'month')
    today = DB.today()
    if period == 'today':
        return DB.iso(today), DB.iso(today + datetime.timedelta(days=1)), 'اليوم — %s' % DB.day_ar(DB.iso(today)), period
    if period == 'week':
        return (DB.iso(today - datetime.timedelta(days=6)), DB.iso(today + datetime.timedelta(days=1)),
                'آخر 7 أيام', period)
    if period == 'range':
        src = request.form if request.method == 'POST' else request.args
        try:
            fs = datetime.date.fromisoformat(src.get('from') or '')
            ts = datetime.date.fromisoformat(src.get('to') or '')
        except Exception:
            fs, ts = today.replace(day=1), today
        if ts < fs:
            fs, ts = ts, fs
        return (DB.iso(fs), DB.iso(ts + datetime.timedelta(days=1)),
                'من %s إلى %s' % (DB.day_ar(DB.iso(fs)), DB.day_ar(DB.iso(ts))), period)
    start, end = month_bounds()
    return start, end, 'شهر %s' % DB.MONTHS[today.month - 1], 'month'


def _handover_payload(pid):
    po = q("""SELECT po.*, d.name dname, d.specialty dspec, d.share_type, d.share_value
              FROM payouts po JOIN doctors d ON d.id=po.doctor_id WHERE po.id=?""", (pid,), one=True)
    if not po:
        return None
    doc = po
    did = po['doctor_id']
    _hday = (po['ts'] or '')[:10] or DB.iso(DB.today())
    try:
        _hend = DB.iso(datetime.date.fromisoformat(_hday) + datetime.timedelta(days=1))
    except Exception:
        _hend = DB.iso(DB.today() + datetime.timedelta(days=1))
    all_due = doctor_stats(did, '2000-01-01', _hend)['due']
    all_paid = q("SELECT COALESCE(SUM(amount),0) v FROM payouts WHERE doctor_id=? AND ts<=?",
                 (did, po['ts'] or ''), one=True)['v']
    return {'name': po['dname'], 'specialty': po['dspec'] or '', 'period_label': po['period_label'] or '',
            'n': po['n_sessions'] or 0, 'total_due': po['total_due'] or 0,
            'amount': po['amount'] or 0, 'date': day_ar_y((po['ts'] or '')[:10]),
            'note': po['note'] or '', 'balance': round(all_due - all_paid, 2),
            'id': po['id']}


@app.route('/dues/handover', methods=['POST'])
def dues_handover():
    """فاتورة تسليم مستحقات: بتسجل المبلغ المدفوع وبتطلع PDF."""
    if not g.get('user') or g.user['role'] != 'manager':
        abort(403)
    try:
        did = int(request.form.get('doctor_id') or 0)
    except Exception:
        did = 0
    doc = q("SELECT * FROM doctors WHERE id=?", (did,), one=True)
    if not doc:
        abort(404)
    start, end, label, period = _dues_period()
    st = doctor_stats(did, start, end)
    try:
        amount = float(request.form.get('amount') or 0)
    except Exception:
        amount = 0
    if amount <= 0:
        flash('اكتب المبلغ اللي اتسلّم', 'err')
        return redirect('/dues?p=%s' % period)
    ts = request.form.get('date') or DB.iso(DB.today())
    ts = (ts[:10] + 'T' + datetime.datetime.now().strftime('%H:%M'))
    pid = ex("""INSERT INTO payouts(doctor_id,ts,amount,note,period_label,n_sessions,total_due,kind)
                VALUES(?,?,?,?,?,?,?,?)""",
             (did, ts, amount, request.form.get('note', ''), label, st['sessions'], st['due'], 'handover'))
    log_action('تسليم مستحقات', '%s — %s · %s ج.م · %s' % (doc['name'], label, DB.fmt(amount), ts[:10]))
    flash('تم تسجيل التسليم وإصدار الفاتورة', 'ok')
    return redirect('/dues/handover/%d.pdf' % pid)


@app.route('/dues/handover/<int:pid>.pdf')
def dues_handover_pdf(pid):
    """فاتورة تسليم مستحقات الطبيبة — للمدير، وللطبيبة على فواتيرها هي بس."""
    u = g.get('user') or {}
    po = q("SELECT * FROM payouts WHERE id=?", (pid,), one=True)
    if not po:
        abort(404)
    if u.get('role') == 'doctor':
        if po['doctor_id'] != u.get('doctor_id'):
            abort(403)
    elif u.get('role') != 'manager':
        abort(403)
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/dues')
    data = _handover_payload(pid)
    pdf_bytes = report_pdf.build_handover(data, center_name=setting('center_name') or '',
                                          currency=setting('currency') or 'ج.م',
                                          logo_path=report_logo(),
                                          )
    return _pdf_resp(pdf_bytes, 'handover-%d.pdf' % pid)


@app.route('/dues/pay', methods=['POST'])
def dues_pay():
    did = int(request.form['doctor_id']); amount = float(request.form['amount'])
    pid = ex("INSERT INTO payouts(doctor_id,ts,amount,note) VALUES(?,?,?,?)",
             (did, datetime.datetime.now().isoformat(timespec='minutes'), amount, request.form.get('note', '')))
    log_action('صرف', 'صرف مستحقات طبيبة #%d بمبلغ %s (سند #%s)' % (did, amount, pid))
    flash('تم تسجيل الصرف — سند رقم #%d (ينفع تطبعه من «آخر الصرف»)' % pid, 'ok')
    return redirect('/dues')

STOCK_ALERT_MIN_GAP_HOURS = 12


def stock_alert_ready():
    """هل إعدادات الإيميل جاهزة لتنبيهات المخزون؟"""
    return (setting('email_enabled') == '1' and bool(setting('smtp_user')) and bool(setting('smtp_pass'))
            and bool((setting('alert_emails') or setting('smtp_user') or '').strip()))


def stock_alert_items():
    return q("""SELECT * FROM consumables WHERE COALESCE(qty,0)<=COALESCE(min_qty,0) AND COALESCE(min_qty,0)>0
                ORDER BY (COALESCE(qty,0)*1.0/NULLIF(min_qty,0))""")


def stock_alert_body(items):
    lines = ['تنبيه مخزون — %s' % setting('center_name'), DB.day_ar(DB.iso(DB.today())), '']
    for c in items:
        lines.append('• %s: الكمية الحالية %s %s · حد التنبيه %s %s' %
                     (c['name'], DB.fmt(c['qty']), c['unit'] or '', DB.fmt(c['min_qty']), c['unit'] or ''))
    lines += ['', 'التاريخ: %s' % DB.iso(DB.today()), '— نظام %s' % setting('center_name')]
    return '\n'.join(lines)


def notify_stock_alerts(force=False):
    """إشعار جوه البرنامج (جرس الإشعارات) لكل صنف نزل للحد — مرة واحدة لكل نزول."""
    n = 0
    for c in stock_alert_items():
        if c['alert_sent'] and not force:
            continue
        ex("""INSERT INTO alerts(ts,kind,severity,title,body,seen,ref) VALUES(?,?,?,?,?,0,?)""",
           (_now(), 'stock', 'mid', 'مخزون: %s' % c['name'],
            'الكمية الحالية %s %s · حد التنبيه %s %s' % (DB.fmt(c['qty']), c['unit'] or '',
                                                          DB.fmt(c['min_qty']), c['unit'] or ''),
            str(c['id'])))
        ex("UPDATE consumables SET alert_sent=1 WHERE id=?", (c['id'],))
        n += 1
    return n


def send_stock_alerts(force=False):
    """تنبيه مخزون: إشعار جوه البرنامج + إيميل — مرة واحدة لكل صنف لحد ما يرجع فوق الحد."""
    if setting('stock_alert_on') != '1' and not force:
        return (0, 'تنبيهات المخزون متقفلة من الإعدادات')
    items = [c for c in stock_alert_items() if force or not c['alert_sent']]
    notify_stock_alerts(force)
    if not items:
        return (0, 'لا توجد أصناف محتاجة تنبيه')
    if not stock_alert_ready():
        return (0, 'الإشعار اتسجل جوه البرنامج — إعدادات الإيميل مش مكتملة')
    conn = DB.connect()
    try:
        status, detail = mailer.send(conn, (setting('alert_emails') or setting('smtp_user') or ''),
                                     'تنبيه مخزون — %d صنف' % len(items), stock_alert_body(items))
    finally:
        conn.close()
    if status == 'sent':
        try:
            log_action('تنبيه مخزون', 'إيميل لـ %d صنف' % len(items))
        except Exception:
            pass
    return (len(items) if status == 'sent' else 0, status + ' ' + detail)


def reset_stock_alert_flags():
    """لو الكمية رجعت فوق الحد، نشيل العلامة عشان ينبه تاني لما ينزل."""
    try:
        ex("""UPDATE consumables SET alert_sent=0
              WHERE COALESCE(alert_sent,0)=1 AND COALESCE(qty,0)>COALESCE(min_qty,0)""")
    except Exception:
        pass


@app.route('/inventory/<int:iid>/min', methods=['POST'])
@need_part('inventory', 'min', 'edit')
def inventory_min(iid):
    try:
        v = float(request.form.get('min_qty') or 0)
    except Exception:
        v = 0
    _old = q("SELECT min_qty FROM consumables WHERE id=?", (iid,), one=True)
    log_price(consumable_id=iid, field='حد التنبيه', old=(_old['min_qty'] if _old else ''), new=v)
    ex("UPDATE consumables SET min_qty=?, alert_sent=CASE WHEN COALESCE(qty,0)>? THEN 0 ELSE alert_sent END WHERE id=?",
       (v, v, iid))
    flash('تم تحديث حد التنبيه', 'ok')
    send_stock_alerts()
    return redirect('/inventory')


@app.route('/inventory/<int:iid>/history')
def inventory_history(iid):
    """حركة صنف واحد: كل توريد وصرف بالتاريخ والكمية والرصيد بعد كل حركة."""
    item = q("SELECT * FROM consumables WHERE id=?", (iid,), one=True)
    if not item:
        abort(404)
    rows = [dict(r) for r in q("""SELECT * FROM stock_moves WHERE consumable_id=? ORDER BY ts DESC, id DESC""", (iid,))]
    # الرصيد بعد كل حركة: بنمشي بالعكس من الكمية الحالية
    run = float(item['qty'] or 0)
    for r in rows:
        r['bal'] = run
        run -= float(r['qty'] or 0)
    total_in = sum(float(r['qty'] or 0) for r in rows if float(r['qty'] or 0) > 0)
    total_out = sum(-float(r['qty'] or 0) for r in rows if float(r['qty'] or 0) < 0)
    spend = sum(float(r['total_cost'] or 0) for r in rows if float(r['total_cost'] or 0) > 0)
    return render_template('inventory_item.html', active='المخزون', c=item, rows=rows,
                           total_in=total_in, total_out=total_out, spend=spend,
                           last_price=_last_supply_price(item['id']),
                           today_iso=DB.iso(DB.today()))


@app.route('/inventory/supply', methods=['POST'])
@need_part('inventory', 'supply', 'add')
def inventory_supply():
    """توريد جديد: الصنف + التاريخ + الكمية + سعر الوحدة — بيحدّث الكمية ومتوسط التكلفة."""
    try:
        cid = int(request.form.get('consumable_id') or 0)
    except Exception:
        cid = 0
    item = q("SELECT * FROM consumables WHERE id=?", (cid,), one=True)
    if not item:
        flash('اختار الصنف الأول', 'err')
        return redirect('/inventory')
    try:
        qty = float(request.form.get('qty') or 0)
    except Exception:
        qty = 0
    try:
        price = float(request.form.get('unit_price') or 0)
    except Exception:
        price = 0
    if qty <= 0:
        flash('الكمية لازم تكون أكبر من صفر', 'err')
        return redirect('/inventory')
    day = (request.form.get('date') or '').strip() or DB.iso(DB.today())
    try:
        datetime.date.fromisoformat(day)
    except Exception:
        day = DB.iso(DB.today())
    old_qty = float(item['qty'] or 0)
    old_cost = float(item['unit_cost'] or 0)
    # سعر الوحدة بيتنسخ من آخر توريد لو الحقل سايب أو صفر — عشان متوسط التكلفة ما ينهارش
    if price <= 0:
        price = old_cost or _last_supply_price(cid)
    if old_cost <= 0:
        old_cost = _last_supply_price(cid)
    new_qty = old_qty + qty
    new_cost = round(((old_qty * old_cost) + (qty * price)) / new_qty, 2) if new_qty > 0 else price
    ex("UPDATE consumables SET qty=?, unit_cost=? WHERE id=?", (new_qty, new_cost, cid))
    ex("""INSERT INTO stock_moves(ts,kind,consumable_id,qty,ref,unit_cost,total_cost,supplier)
          VALUES(?,?,?,?,?,?,?,?)""",
       (day + 'T' + datetime.datetime.now().strftime('%H:%M'), 'توريد', cid, qty,
        request.form.get('supplier') or 'توريد', price, round(qty * price, 2),
        request.form.get('supplier') or ''))
    log_action('توريد مخزون', '%s × %s بسعر %s' % (item['name'], DB.fmt(qty), DB.fmt(price)))
    reset_stock_alert_flags()
    flash('تم تسجيل التوريد: %s × %s — الكمية بقت %s' % (item['name'], DB.fmt(qty), DB.fmt(new_qty)), 'ok')
    return redirect('/inventory')


@app.route('/inventory/alert-now', methods=['POST'])
def inventory_alert_now():
    n, msg = send_stock_alerts(force=True)
    flash('تم إرسال تنبيه لـ %d صنف (%s)' % (n, msg) if n else 'لا يوجد تنبيه اتبعت: %s' % msg,
          'ok' if n else 'err')
    return redirect('/inventory')


@app.route('/services')
def services_view():
    rows = [dict(r) for r in q("""SELECT s.*, COALESCE(d.name, s.category, 'بدون قسم') dept_name
                                   FROM services s LEFT JOIN departments d ON d.id=s.department_id
                                   ORDER BY COALESCE(d.sort, 99), dept_name, s.id""")]
    for s in rows:
        items = q("""SELECT si.qty use_qty, c.name, c.unit, c.unit_cost
                      FROM service_items si JOIN consumables c ON c.id=si.consumable_id
                      WHERE si.service_id=? ORDER BY c.name""", (s['id'],))
        s['items'] = [dict(r) for r in items]
        s['cost'] = sum((r['use_qty'] or 0) * (r['unit_cost'] or 0) for r in items)
    _lc = last_changes()
    _hist = {}
    for _h in q("SELECT * FROM price_history WHERE service_id IS NOT NULL ORDER BY id DESC"):
        _hist.setdefault(_h['service_id'], []).append(_h)
    _tpls = {t['id']: t for t in presc_templates_all()}
    for s_ in rows:
        s_['last'] = _lc.get(('s', s_['id']))
        s_['hist'] = _hist.get(s_['id'], [])[:8]
        s_['tpl'] = _tpls.get(s_.get('presc_tpl_id') or 0)
        s_['tpl_drugs'] = tpl_parse(s_['tpl']['body']) if s_['tpl'] else []
    cats = []
    for s in rows:
        if not cats or cats[-1]['name'] != s['dept_name']:
            cats.append({'name': s['dept_name'], 'rows': []})
        cats[-1]['rows'].append(s)
    return render_template('services_view.html', active='الخدمات والأسعار', cats=cats, total=len(rows),
                           depts=q("SELECT id, name FROM departments ORDER BY COALESCE(sort,99), name"),
                           consumables=q("SELECT * FROM consumables ORDER BY name"))


@app.route('/schedules')
@role_required('manager', 'secretary')
def schedules_view():
    docs = []
    allc = q("SELECT id, name FROM centers ORDER BY id")
    for d in q("SELECT * FROM doctors WHERE active=1 ORDER BY id"):
        svcs = q("""SELECT s.name FROM doctor_services ds JOIN services s ON s.id=ds.service_id
                    WHERE ds.doctor_id=? ORDER BY s.name""", (d['id'],))
        centers = q("""SELECT dc.*, c.name cname FROM doctor_centers dc JOIN centers c ON c.id=dc.center_id
                       WHERE dc.doctor_id=?""", (d['id'],))
        hours = {h['dow']: h for h in q("SELECT * FROM doctor_hours WHERE doctor_id=?", (d['id'],))}
        used = {c['center_id'] for c in centers}
        docs.append({'d': d, 'svcs': [s['name'] for s in svcs], 'centers': centers,
                     'hours': hours, 'free_centers': [c for c in allc if c['id'] not in used]})
    # ---- ملخص اليوم: كل طبيبة شغالة ولا في إجازة، ومواعيدها ----
    _td = DB.today()
    _today = DB.iso(_td)
    _dow = DAYS7.index(DB.WEEKDAYS[_td.weekday()])
    _now = datetime.datetime.now()
    _now_min = _now.hour * 60 + _now.minute
    today_rows = []
    for d in q("SELECT * FROM doctors WHERE active=1 ORDER BY id"):
        _h = q("SELECT * FROM doctor_hours WHERE doctor_id=? AND dow=?", (d['id'], _dow), one=True)
        _on = bool(_h['enabled']) if _h else (d['off_day'] != DB.WEEKDAYS[_td.weekday()])
        _from = (_h['from1'] if _h else d['work_from'])
        _to = (_h['to1'] if _h else d['work_to'])
        appts = q("""SELECT a.time, a.status, p.name pname, sv.name sname
                      FROM appointments a LEFT JOIN patients p ON p.id=a.patient_id
                      LEFT JOIN services sv ON sv.id=a.service_id
                      WHERE a.doctor_id=? AND a.date=? AND a.status!='cancelled'
                      ORDER BY a.time""", (d['id'], _today))
        state = 'off'
        if _on:
            state = 'work'
            try:
                _f = _hm(_from)
                _t = _hm(_to)
                if _f is not None and _now_min < _f:
                    state = 'soon'
                elif _t is not None and _now_min > _t:
                    state = 'done'
            except Exception:
                pass
        today_rows.append({'d': d, 'on': _on, 'from': _from, 'to': _to, 'appts': appts,
                           'state': state, 'n': len(appts)})
    return render_template('schedules.html', active='جداول الأطباء', docs=docs,
                           weekdays=DAYS7, can_edit=((g.get('user') or {}).get('role') == 'manager'),
                           today_rows=today_rows, today_ar=DB.day_ar(_today))


@app.route('/schedules/<int:did>/save', methods=['POST'])
def schedule_save(did):
    """تعديل جدول الطبيب من صفحة الجداول مباشرة (مدير بس)."""
    if (g.get('user') or {}).get('role') != 'manager':
        abort(403)
    d = q("SELECT * FROM doctors WHERE id=?", (did,), one=True)
    if not d:
        abort(404)
    f = request.form
    days = {str(x) for x in f.getlist('dow')}
    _from = (f.get('from1') or '').strip() or '12:00'
    _to = (f.get('to1') or '').strip() or '20:00'
    for i in range(7):
        en = 1 if str(i) in days else 0
        row = q("SELECT * FROM doctor_hours WHERE doctor_id=? AND dow=?", (did, i), one=True)
        if row:
            ex("UPDATE doctor_hours SET enabled=?, from1=?, to1=? WHERE id=?",
               (en, _from, _to, row['id']))
        else:
            ex("""INSERT INTO doctor_hours(doctor_id,dow,enabled,from1,to1,from2,to2)
                  VALUES(?,?,?,?,?,'','')""", (did, i, en, _from, _to))
    ex("UPDATE doctors SET work_from=?, work_to=?, off_day=? WHERE id=?",
       (_from, _to, (f.get('off_day') or '').strip(), did))
    for c in q("SELECT * FROM doctor_centers WHERE doctor_id=?", (did,)):
        k = str(c['id'])
        if ('c_from_' + k) in f:
            ex("UPDATE doctor_centers SET work_from=?, work_to=?, off_day=? WHERE id=?",
               ((f.get('c_from_' + k) or '').strip() or _from, (f.get('c_to_' + k) or '').strip() or _to,
                (f.get('c_off_' + k) or '').strip(), c['id']))
    nc = (f.get('add_center') or '').strip()
    if nc.isdigit() and not q("SELECT 1 FROM doctor_centers WHERE doctor_id=? AND center_id=?",
                              (did, int(nc)), one=True):
        ex("""INSERT INTO doctor_centers(doctor_id,center_id,work_from,work_to,off_day)
              VALUES(?,?,?,?,?)""", (did, int(nc), _from, _to, (f.get('off_day') or '').strip()))
    log_action('تعديل', 'جدول الطبيب: %s' % d['name'])
    flash('تم حفظ جدول %s' % d['name'], 'ok')
    return redirect('/schedules')


@app.route('/offers')
def offers():
    rows = q("""SELECT o.*, s.name sname, s.price sprice FROM offers o LEFT JOIN services s ON s.id=o.service_id ORDER BY o.id""")
    return render_template('offers.html', active='العروض والمناسبات', rows=rows,
                           show_prices=(setting('landing_show_prices', '0') == '1'),
                           services=q("SELECT * FROM services ORDER BY id"))

@app.route('/settings/landing-prices', methods=['POST'])
def settings_landing_prices():
    """إظهار/إخفاء أسعار الجلسات على الصفحة التعريفية (landing) — مقفول افتراضيًا."""
    v = '1' if (request.form.get('landing_show_prices') or '') in ('1', 'on', 'true') else '0'
    ex("INSERT INTO settings(key,value) VALUES('landing_show_prices',?) "
       "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (v,))
    try:
        log_action('أسعار الصفحة التعريفية', 'ظاهرة' if v == '1' else 'مخفية')
    except Exception:
        pass
    flash('اتحفظ — الصفحة التعريفية بقت تعرض الأسعار' if v == '1' else 'اتحفظ — الأسعار مش بتظهر على الصفحة التعريفية', 'ok')
    return redirect('/settings')


@app.route('/offers/new', methods=['POST'])
def offers_new():
    ex("""INSERT INTO offers(title,service_id,from_date,to_date,status,discount,note,percent)
          VALUES(?,?,?,?,?,?,?,?)""",
       (request.form['title'], request.form.get('service_id') or None, request.form['from_date'],
        request.form['to_date'], request.form.get('status', 'نشط'), request.form.get('discount', ''),
        request.form.get('note', ''), int(request.form.get('percent') or 0)))
    flash('تم إضافة العرض', 'ok')
    return redirect('/offers')

RATING_FIELDS = [('r_session', 'الجلسة'), ('r_staff', 'الطاقم'), ('r_place', 'المكان'), ('r_treatment', 'المعاملة')]


@app.route('/patient/rate/<int:sid>', methods=['GET', 'POST'])
def patient_rate(sid):
    pid = session.get('pid')
    tok = request.args.get('t')
    if pid:
        s = q("SELECT s.*, sv.name sname, p.name pname, p.token ptoken FROM sessions s "
              "JOIN services sv ON sv.id=s.service_id JOIN patients p ON p.id=s.patient_id "
              "WHERE s.id=? AND s.patient_id=?", (sid, pid), one=True)
    elif tok:
        s = q("SELECT s.*, sv.name sname, p.name pname, p.token ptoken FROM sessions s "
              "JOIN services sv ON sv.id=s.service_id JOIN patients p ON p.id=s.patient_id "
              "WHERE s.id=? AND p.token=?", (sid, tok), one=True)
    else:
        s = None
    if not s:
        abort(404)
    if request.method == 'POST':
        f = request.form
        ex("""INSERT INTO ratings(session_id,patient_id,r_session,r_staff,r_place,r_treatment,note,created_at)
              VALUES(?,?,?,?,?,?,?,?)""",
           (sid, s['patient_id'], int(f.get('r_session', 5)), int(f.get('r_staff', 5)),
            int(f.get('r_place', 5)), int(f.get('r_treatment', 5)), f.get('note', ''),
            datetime.datetime.now().isoformat(timespec='minutes')))
        flash('شكراً لتقييمك', 'ok')
        return redirect('/patient' if pid else '/p/%s' % s['ptoken'])
    return render_template('rate.html', s=s, fields=RATING_FIELDS, tok=tok, logged=bool(pid))


@app.route('/ratings')
def ratings_page():
    _frm = (request.args.get('from') or '').strip()
    _to = (request.args.get('to') or '').strip()
    d = ratings_data(_frm, _to)
    return render_template('ratings.html', active='الإيراد والتقارير', rows=d['rows'], avg=d['avg'],
                           overall=d['overall'], fields=RATING_FIELDS, frm=_frm, to=_to)

def ratings_data(frm='', to=''):
    """تقييمات المرضى في فترة — للعرض والتصدير."""
    where, args = ['1=1'], []
    if frm:
        where.append("substr(r.created_at,1,10) >= ?")
        args.append(frm)
    if to:
        where.append("substr(r.created_at,1,10) <= ?")
        args.append(to)
    rows = q("""SELECT r.*, p.name pname, p.phone pphone, s.date sdate, sv.name sname
                FROM ratings r JOIN patients p ON p.id=r.patient_id
                JOIN sessions s ON s.id=r.session_id JOIN services sv ON sv.id=s.service_id
                WHERE %s ORDER BY r.id DESC""" % ' AND '.join(where), tuple(args))
    n = len(rows) or 1
    avg = {k: round(sum(r[k] or 0 for r in rows) / n, 1) if rows else 0 for k, _ in RATING_FIELDS}
    overall = round(sum(avg.values()) / len(avg), 1) if rows else 0
    return {'rows': rows, 'avg': avg, 'overall': overall, 'n': len(rows), 'frm': frm, 'to': to}


@app.route('/ratings.xlsx')
def ratings_xlsx():
    if not g.get('user') or g.user['role'] not in ('manager', 'doctor'):
        abort(403)
    d = ratings_data(request.args.get('from') or '', request.args.get('to') or '')
    if not report_xlsx.XLSX_OK:
        flash('تصدير Excel مش متاح على الجهاز ده', 'err')
        return redirect('/ratings')
    try:
        from openpyxl import Workbook
        wb = Workbook(); wb.remove(wb.active)
        rows = [[r['pname'], r['sname'], r['sdate']] + [r[k] for k, _ in RATING_FIELDS] +
                [(r['note'] or ''), (r['created_at'] or '')[:10]] for r in d['rows']]
        rows.append(['المتوسط', '', ''] + [d['avg'][k] for k, _ in RATING_FIELDS] + ['', ''])
        report_xlsx._sheet(wb, 'تقييمات المرضى',
                           ['المريضة', 'الخدمة', 'تاريخ الجلسة'] + [l for _, l in RATING_FIELDS] +
                           ['ملاحظة', 'تاريخ التقييم'], rows,
                           [26, 22, 14] + [12] * len(RATING_FIELDS) + [40, 14], total_rows=1)
        data = report_xlsx._save(wb)
    except Exception as e:
        flash('ملف Excel مش متاح: %s' % type(e).__name__, 'err')
        return redirect('/ratings')
    resp = make_response(data)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="ratings.xlsx"'
    return resp


@app.route('/ratings.pdf')
def ratings_pdf():
    if not g.get('user') or g.user['role'] not in ('manager', 'doctor'):
        abort(403)
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/ratings')
    d = ratings_data(request.args.get('from') or '', request.args.get('to') or '')
    b = report_pdf.build_ratings(d, center_name=setting('center_name') or '', logo_path=report_logo())
    return _pdf_resp(b, 'ratings.pdf')


def presc_report_data(frm='', to='', drug=''):
    """الروشتات المكتوبة في فترة، مع فلترة اختيارية باسم الدواء."""
    where, args = ["1=1"], []
    if frm:
        where.append("s.date >= ?"); args.append(frm)
    if to:
        where.append("s.date <= ?"); args.append(to)
    if drug:
        where.append("EXISTS (SELECT 1 FROM session_meds mm WHERE mm.session_id=s.id AND lower(mm.name) LIKE ?)")
        args.append('%' + drug.strip().lower() + '%')
    rows = q("""SELECT s.id, s.date, s.time, s.presc_no, p.name pname, p.code pcode,
                       sv.name sname, d.name dname,
                       (SELECT COUNT(*) FROM session_meds m WHERE m.session_id=s.id) nmeds,
                       (SELECT GROUP_CONCAT(m.name, ' · ') FROM session_meds m WHERE m.session_id=s.id) meds
                FROM sessions s JOIN patients p ON p.id=s.patient_id
                JOIN services sv ON sv.id=s.service_id JOIN doctors d ON d.id=s.doctor_id
                WHERE %s AND EXISTS (SELECT 1 FROM session_meds m WHERE m.session_id=s.id)
                ORDER BY s.date DESC, s.id DESC""" % ' AND '.join(where), tuple(args))
    drugs = [r['name'] for r in q("""SELECT DISTINCT m.name FROM session_meds m
                                     JOIN sessions s ON s.id=m.session_id
                                     WHERE TRIM(COALESCE(m.name,'')) <> '' ORDER BY m.name""")]
    return {'rows': rows, 'drugs': drugs, 'frm': frm, 'to': to, 'drug': drug,
            'n': len(rows), 'label': (('من %s إلى %s' % (frm, to)) if (frm or to) else 'كل الفترات')}


@app.route('/reports/prescriptions')
def presc_report():
    if not g.get('user') or g.user['role'] not in ('manager', 'doctor'):
        abort(403)
    d = presc_report_data(request.args.get('from') or '', request.args.get('to') or '',
                          request.args.get('drug') or '')
    return render_template('report_prescriptions.html', active='الإيراد والتقارير', d=d)


@app.route('/reports/prescriptions.xlsx')
def presc_report_xlsx():
    if not g.get('user') or g.user['role'] not in ('manager', 'doctor'):
        abort(403)
    d = presc_report_data(request.args.get('from') or '', request.args.get('to') or '',
                          request.args.get('drug') or '')
    if not report_xlsx.XLSX_OK:
        flash('تصدير Excel مش متاح على الجهاز ده', 'err')
        return redirect('/reports/prescriptions')
    try:
        from openpyxl import Workbook
        wb = Workbook(); wb.remove(wb.active)
        rows = [[r['date'] or '', r['pname'], r['pcode'] or '', r['sname'] or '', r['dname'] or '',
                 r['meds'] or '', r['nmeds'] or 0] for r in d['rows']]
        report_xlsx._sheet(wb, 'الروشتات',
                           ['التاريخ', 'المريضة', 'ملف', 'الخدمة', 'الطبيبة', 'الأدوية', 'عدد الأدوية'],
                           rows, [14, 28, 12, 24, 24, 60, 12])
        data = report_xlsx._save(wb)
    except Exception as e:
        flash('ملف Excel مش متاح: %s' % type(e).__name__, 'err')
        return redirect('/reports/prescriptions')
    resp = make_response(data)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="prescriptions.xlsx"'
    return resp


@app.route('/reports/prescriptions.pdf')
def presc_report_pdf():
    if not g.get('user') or g.user['role'] not in ('manager', 'doctor'):
        abort(403)
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/reports/prescriptions')
    d = presc_report_data(request.args.get('from') or '', request.args.get('to') or '',
                          request.args.get('drug') or '')
    b = report_pdf.build_presc_report(d, center_name=setting('center_name') or '', logo_path=report_logo())
    return _pdf_resp(b, 'prescriptions.pdf')


@app.route('/ratings/dashboard')
def ratings_dashboard():
    mk = request.args.get('month') or ''
    did = request.args.get('doctor') or ''
    where, args = ['1=1'], []
    if mk:
        where.append("substr(r.created_at,1,7)=?")
        args.append(mk)
    if did:
        where.append("s.doctor_id=?")
        args.append(did)
    rows = q("""SELECT r.*, p.name pname, s.date sdate, s.doctor_id did, d.name dname
                FROM ratings r JOIN patients p ON p.id=r.patient_id
                LEFT JOIN sessions s ON s.id=r.session_id LEFT JOIN doctors d ON d.id=s.doctor_id
                WHERE %s ORDER BY r.id DESC""" % ' AND '.join(where), args)
    n = len(rows)

    def axis(key):
        return round(sum(r[key] for r in rows) / float(n), 2) if n else 0
    overall = round(sum((r['r_session'] + r['r_staff'] + r['r_place'] + r['r_treatment']) / 4.0
                        for r in rows) / float(n), 2) if n else 0
    axes = [{'key': k, 'label': lbl, 'value': axis(k)} for k, lbl in RATING_FIELDS]
    best = max(axes, key=lambda x: x['value']) if n else None
    worst = min(axes, key=lambda x: x['value']) if n else None
    dist = {i: 0 for i in range(1, 6)}
    for r in rows:
        v = int(math.floor((r['r_session'] + r['r_staff'] + r['r_place'] + r['r_treatment']) / 4.0 + 0.5))
        dist[max(1, min(5, v))] += 1
    dmax = max(list(dist.values()) + [1])
    # لكل طبيب
    groups = {}
    for r in rows:
        k = r['dname'] or '—'
        groups.setdefault(k, []).append(r)
    docs = []
    for k, rs in groups.items():
        docs.append({'name': k, 'n': len(rs),
                     'avg': round(sum((x['r_session'] + x['r_staff'] + x['r_place'] + x['r_treatment']) / 4.0
                                      for x in rs) / len(rs), 2),
                     'a_session': round(sum(x['r_session'] for x in rs) / float(len(rs)), 1),
                     'a_staff': round(sum(x['r_staff'] for x in rs) / float(len(rs)), 1),
                     'a_place': round(sum(x['r_place'] for x in rs) / float(len(rs)), 1),
                     'a_treatment': round(sum(x['r_treatment'] for x in rs) / float(len(rs)), 1)})
    docs.sort(key=lambda x: -x['avg'])
    # اتجاه آخر 6 شهور
    trend = []
    base = DB.today().replace(day=1)
    for i in range(6):
        m = base
        a = DB.iso(m)
        b = DB.iso((m + datetime.timedelta(days=32)).replace(day=1))
        rs = q("""SELECT r.* FROM ratings r LEFT JOIN sessions s ON s.id=r.session_id
                  WHERE substr(r.created_at,1,10)>=? AND substr(r.created_at,1,10)<?""", (a, b))
        v = round(sum((x['r_session'] + x['r_staff'] + x['r_place'] + x['r_treatment']) / 4.0
                      for x in rs) / len(rs), 2) if rs else 0
        trend.append({'label': DB.MONTHS[m.month - 1], 'value': v, 'n': len(rs), 'now': i == 0})
        base = (m - datetime.timedelta(days=1)).replace(day=1)
    trend = list(reversed(trend))
    peak = max([t['value'] for t in trend] + [5])
    notes = [r for r in rows if (r['note'] or '').strip()][:25]
    months = []
    base = DB.today().replace(day=1)
    for i in range(12):
        months.append(base.strftime('%Y-%m'))
        base = (base - datetime.timedelta(days=1)).replace(day=1)
    doctors = q("SELECT id, name FROM doctors ORDER BY active DESC, id")
    return render_template('ratings_dash.html', active='الإيراد والتقارير', rows=rows, n=n,
                           overall=overall, axes=axes, best=best, worst=worst, dist=dist, dmax=dmax,
                           docs=docs, trend=trend, peak=peak, notes=notes, months=months,
                           doctors=doctors, mk=mk, did=did)


@app.route('/offers/<int:oid>/send', methods=['GET', 'POST'])
def offer_send(oid):
    o = q("""SELECT o.*, s.name sname, s.price sprice FROM offers o LEFT JOIN services s ON s.id=o.service_id
             WHERE o.id=?""", (oid,), one=True)
    if not o:
        abort(404)
    group = request.args.get('g', 'all')
    sql = "SELECT * FROM patients WHERE 1=1"
    args = []
    if group in ('ليزر', 'جلدية', 'تجميل', 'تغذية'):
        sql += " AND category=?"
        args.append(group)
    sql += " ORDER BY name"
    people = q(sql, args)
    if request.method == 'POST':
        chosen = request.form.getlist('pid')
        sent = 0
        for pidv in chosen:
            p = q("SELECT * FROM patients WHERE id=?", (int(pidv),), one=True)
            if not p:
                continue
            body = ('أهلاً %s،\n\nعرض من %s: %s\n%s\nصالح من %s إلى %s.\n'
                    'تحبي تحجزي؟ ردّي على الرسالة أو احجزي من حسابك.\n'
                    % (p['name'], setting('center_name'), o['title'], o['note'] or '',
                       o['from_date'], o['to_date']))
            email_patient(p['id'], 'عرض خاص — %s' % o['title'], body, 'email_offer', str(o['id']))
            sent += 1
        flash('تم إرسال العرض على إيميل %d مريضة' % sent, 'ok')
        return redirect('/offers/%d/send?g=%s' % (oid, group))
    wa_text = 'عرض من %s: %s — %s' % (setting('center_name'), o['title'], o['note'] or '')
    return render_template('offer_send.html', active='العروض والمناسبات', o=o, people=people, group=group,
                           wa_text=wa_text, wa_number=wa_number)

def offer_audience(group, chosen=None):
    if group == 'selected' and chosen:
        out = []
        for i in chosen:
            p = q("SELECT * FROM patients WHERE id=?", (int(i),), one=True)
            if p:
                out.append(p)
        return out
    sql = "SELECT p.* FROM patients p WHERE 1=1"
    args = []
    if group in ('ليزر', 'جلدية', 'تجميل', 'تغذية'):
        sql += " AND p.category=?"
        args.append(group)
    elif group == 'inactive':
        cutoff = DB.iso(DB.today() - datetime.timedelta(days=90))
        sql += (" AND NOT EXISTS (SELECT 1 FROM sessions s WHERE s.patient_id=p.id AND s.date>=?)")
        args.append(cutoff)
    elif group == 'packages':
        sql += " AND EXISTS (SELECT 1 FROM packages pk WHERE pk.patient_id=p.id AND pk.active=1)"
    elif group == 'email':
        sql += " AND COALESCE(p.email,'')<>''"
    sql += " ORDER BY p.name"
    return q(sql, args)


def offer_message(o, p):
    link = '%s/p/%s' % (public_base(), p['token'] or '')
    offer_txt = o['title'] + ((' — ' + o['note']) if o['note'] else '')
    if o['discount']:
        offer_txt += ' (' + o['discount'] + ')'
    body = msg_render('offer', {'patient_name': p['name'], 'offer': offer_txt, 'link': link})
    if o['to_date']:
        body += '\nالعرض ساري لحد %s.' % o['to_date']
    return body


@app.route('/offers/<int:oid>/bulk', methods=['GET', 'POST'])
def offer_bulk(oid):
    o = q("""SELECT o.*, s.name sname FROM offers o LEFT JOIN services s ON s.id=o.service_id
             WHERE o.id=?""", (oid,), one=True)
    if not o:
        abort(404)
    group = request.values.get('g', 'all')
    chosen = request.form.getlist('pid') if request.method == 'POST' else []
    people = offer_audience(group, chosen)
    if request.method == 'POST':
        action = request.form.get('action', 'email')
        who = (g.get('user') or {}).get('name') or ''
        bid = ex("""INSERT INTO offer_batches(offer_id,ts,audience,total,email_sent,wa_sent,user)
                    VALUES(?,?,?,?,0,0,?)""", (oid, _now(), group, len(people), who))
        if action == 'queue':
            n = 0
            for p in people:
                body = offer_message(o, p)
                ex("""INSERT INTO offer_queue(batch_id,patient_id,phone,body,sent,ts) VALUES(?,?,?,?,0,?)""",
                   (bid, p['id'], p['phone'] or '', body, _now()))
                n += 1
            flash('تم تجهيز %d رسالة واتساب في الطابور — أرسليها واحدة واحدة' % n, 'ok')
            return redirect('/offers/batch/%d' % bid)
        sent = 0
        for p in people:
            if not (p['email'] or '').strip():
                continue
            body = offer_message(o, p)
            email_patient(p['id'], 'عرض خاص — %s' % o['title'], body, 'email_offer', str(o['id']))
            ex("INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref,channel) VALUES(?,?,?,?,?,?,?,'email')",
               (_now(), p['id'], 'offer_bulk', p['email'], 'sent', body, str(bid)))
            sent += 1
        ex("UPDATE offer_batches SET email_sent=? WHERE id=?", (sent, bid))
        flash('تم إرسال العرض على إيميل %d مريضة (من %d في المجموعة)' % (sent, len(people)), 'ok')
        return redirect('/offers/batch/%d' % bid)
    batches = q("""SELECT b.*, o.title FROM offer_batches b JOIN offers o ON o.id=b.offer_id
                   WHERE b.offer_id=? ORDER BY b.id DESC LIMIT 8""", (oid,))
    counts = {'all': len(offer_audience('all')), 'email': len(offer_audience('email')),
              'inactive': len(offer_audience('inactive')), 'packages': len(offer_audience('packages'))}
    for c in ('ليزر', 'جلدية', 'تجميل', 'تغذية'):
        counts[c] = len(offer_audience(c))
    return render_template('offer_bulk.html', active='العروض والمناسبات', o=o, people=people,
                           group=group, counts=counts, batches=batches)


@app.route('/offers/batch/<int:bid>')
def offer_batch_page(bid):
    b = q("""SELECT b.*, o.title, o.note, o.discount, o.to_date FROM offer_batches b
             JOIN offers o ON o.id=b.offer_id WHERE b.id=?""", (bid,), one=True)
    if not b:
        abort(404)
    rows = q("""SELECT q.*, p.name pname FROM offer_queue q LEFT JOIN patients p ON p.id=q.patient_id
                WHERE q.batch_id=? ORDER BY q.id""", (bid,))
    done = len([r for r in rows if r['sent']])
    return render_template('offer_batch.html', active='العروض والمناسبات', b=b, rows=rows,
                           done=done, wa_number=wa_number)


@app.route('/offers/queue/<int:qid>/sent', methods=['POST'])
def offer_queue_sent(qid):
    ex("UPDATE offer_queue SET sent=1 WHERE id=?", (qid,))
    b = q("SELECT batch_id FROM offer_queue WHERE id=?", (qid,), one=True)
    if b:
        ex("""UPDATE offer_batches SET wa_sent=(SELECT COUNT(*) FROM offer_queue WHERE batch_id=? AND sent=1)
              WHERE id=?""", (b['batch_id'], b['batch_id']))
        return redirect('/offers/batch/%d' % b['batch_id'])
    return redirect('/offers')


@app.route('/offers/<int:oid>/status', methods=['POST'])
def offers_status(oid):
    ex("UPDATE offers SET status=? WHERE id=?", (request.form['status'], oid))
    return redirect('/offers')

# ======================= الوصول من الموبايل (شبكة العيادة) =======================
# البرنامج بيشتغل افتراضيًا على 127.0.0.1 بس. لو المدير شغّل "الوصول من الموبايل"،
# المشغّل بيقرأ ملف mobile.cfg ويفتح السيرفر على الشبكة المحلية (0.0.0.0) بدل كده.
MOBILE_FLAG = os.path.join(DB.DATA_DIR, 'mobile.cfg')
MOBILE_PORT = int(os.environ.get('CANDLES_PORT') or 5055)


def mobile_enabled():
    return os.path.exists(MOBILE_FLAG)


def mobile_url():
    return 'http://%s:%d/' % (lan_ip(), MOBILE_PORT)


@app.route('/mobile-access')
def mobile_access():
    if not (g.get('user') or {}).get('id'):
        return redirect('/login')
    if (g.user or {}).get('role') != 'manager':
        abort(403)
    return render_template('mobile_access.html', on=mobile_enabled(), url=mobile_url(),
                           ip=lan_ip(), port=MOBILE_PORT, active='الإعدادات')


@app.route('/mobile-access/toggle', methods=['POST'])
def mobile_access_toggle():
    if (g.get('user') or {}).get('role') != 'manager':
        abort(403)
    try:
        if request.form.get('on') == '1':
            with open(MOBILE_FLAG, 'w', encoding='utf-8') as fh:
                fh.write('on\n')
            flash('الوصول من الموبايل اتشغّل — اقفل البرنامج وافتحه تاني عشان يشتغل.', 'ok')
        else:
            if os.path.exists(MOBILE_FLAG):
                os.remove(MOBILE_FLAG)
            flash('الوصول من الموبايل اتقفل — اقفل البرنامج وافتحه تاني.', 'ok')
    except Exception as e:
        flash('مش قادر أعدّل الإعداد: %s' % e, 'err')
    return redirect('/mobile-access')


@app.route('/mobile-access/qr.png')
def mobile_access_qr():
    if (g.get('user') or {}).get('role') != 'manager':
        abort(403)
    try:
        import qrcode
    except Exception:
        abort(503)
    img = qrcode.make(mobile_url(), box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    resp = make_response(buf.getvalue())
    resp.headers['Content-Type'] = 'image/png'
    resp.headers['Cache-Control'] = 'no-store'
    return resp

@app.route('/settings')
def settings():
    svc = q("SELECT * FROM services ORDER BY id")
    users = q("SELECT u.*, d.name dname FROM users u LEFT JOIN doctors d ON d.id=u.doctor_id ORDER BY u.role DESC")
    return render_template('settings.html', show_prices=(setting('landing_show_prices', '0') == '1'), active='الإعدادات', services=svc, users=users,
                           presc_notes=setting('presc_notes') or '',
                           presc_sign=setting('presc_sign') or '',
                           presc_size=(setting('presc_size') or 'A4'),
                           presc_copies=(setting('presc_copies') or '1'),
                           presc_tpls=presc_templates_all(),
                           doctors_list=q("SELECT id,name FROM doctors ORDER BY active DESC, name"),
                           s={k: setting(k) for k in ('center_name', 'center_address', 'center_phone', 'whatsapp',
                                                      'day_capacity', 'hold_minutes', 'backup_time',
                                                      'backup_target', 'reminder_hours', 'session_minutes', 'confirm_hours',
                                                      'public_base', 'smtp_host', 'smtp_port', 'smtp_user',
                                                      'smtp_from', 'email_enabled', 'center_phones',
                                                      'aftercare_general', 'alert_emails', 'smtp_tls',
                                                      'late_alert_minutes', 'secretary_max_discount',
                                                      'stock_alert_on')},
                           fonts=font_families(), app_font=current_font(),
                           themes=THEMES, theme_key=current_theme(), days=DB.WEEKDAYS)

@app.route('/settings/reset', methods=['POST'])
def settings_reset():
    if (request.form.get('word') or '').strip() != 'امسح' or not request.form.get('sure'):
        flash('لازم تكتب كلمة «امسح» وتعلّم على التأكيد الأول', 'err')
        return redirect('/settings')
    dest, status, size = run_backup('قبل المسح')
    full = bool(request.form.get('full'))
    cn = DB.connect()
    op_tables = ['ratings', 'family_members', 'waitlist', 'msg_log', 'payouts', 'session_items', 'sessions',
                 'packages', 'appointments', 'stock_moves', 'offers', 'patients', 'audit_log', 'backups']
    cfg_tables = ['doctor_services', 'service_items', 'doctors', 'services', 'consumables', 'centers']
    for t in (op_tables + (cfg_tables if full else [])):
        cn.execute("DELETE FROM %s" % t)
    cn.execute("DELETE FROM users")
    cn.execute("DELETE FROM settings")
    cn.commit()
    cn.close()
    ex("INSERT INTO users(username,password_hash,name,role,doctor_id,center_id,active,pin) VALUES(?,?,?,?,?,1,1,?)",
       ('a.fathy', generate_password_hash('1234'), 'مدير النظام', 'manager', None, '1111'))
    defaults = {
        'center_name': setting('center_name') if full is False else 'عيادات كاندلز',
    }
    base = {'center_name': 'عيادات كاندلز', 'center_en': 'Candles Clinics',
            'center_address': '', 'center_phone': '', 'whatsapp': '',
            'open_from': '12:00', 'open_to': '20:00', 'off_day': 'الجمعة', 'session_minutes': '45',
            'reminder_hours': '24', 'aftercare_delay': '60', 'backup_time': '02:00',
            'day_capacity': '40', 'hold_minutes': '10',
            'backup_target': 'Google Drive', 'backup_email': '', 'backup_keep_days': '90',
            'backup_dir': '', 'usb_path': '', 'usb_day': 'الجمعة', 'usb_time': '03:00',
            'backup_last_auto': '', 'public_base': '', 'smtp_host': 'smtp.gmail.com', 'smtp_port': '465',
            'smtp_user': '', 'smtp_pass': '', 'smtp_from': '', 'email_enabled': '0',
            'currency': 'ج.م', 'version': '2.5'}
    for k, v in base.items():
        ex("INSERT INTO settings(key,value) VALUES(?,?)", (k, v))
    session['uid'] = q("SELECT id FROM users WHERE role='manager' LIMIT 1", one=True)['id']
    log_action('مسح قاعدة البيانات', 'نسخة أمان: ' + os.path.basename(dest))
    flash('تم مسح البيانات. نسخة الأمان: %s' % dest, 'ok')
    return redirect('/settings')

@app.route('/settings/save', methods=['POST'])
def settings_save():
    for k, v in request.form.items():
        if k.startswith('s_'):
            ex("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k[2:], v))
    # أول رقم في قائمة التليفونات بيتخزن أيضًا في center_phone (رسائل المريضات وبيانات الفوتر بتقرأه)
    if 's_center_phones' in request.form:
        first = [x.strip() for x in (request.form.get('s_center_phones') or '').replace('·', ',').replace('\n', ',').split(',') if x.strip()]
        if first:
            ex("INSERT INTO settings(key,value) VALUES('center_phone',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (first[0],))
    flash('تم حفظ الإعدادات', 'ok')
    return redirect('/settings')

def hist_val(v, money=False):
    """تنسيق قيم سجل الأسعار: 1,350 ج.م للسعر، ورقم عادي للكميات."""
    try:
        f = float(v)
    except Exception:
        return v or '—'
    out = DB.fmt(f)
    return ('%s %s' % (out, setting('currency') or 'ج.م')) if money else out


def log_price(service_id=None, consumable_id=None, field='', old=None, new=None):
    """تسجيل أي تغيير في سعر/مكونات خدمة أو سعر/كمية صنف مخزون."""
    try:
        if str(old) == str(new):
            return
        u = (g.get('user') or {}).get('name') or 'النظام'
        ex("""INSERT INTO price_history(service_id,consumable_id,field,old_value,new_value,changed_by,changed_at)
              VALUES(?,?,?,?,?,?,?)""",
           (service_id, consumable_id, field, '' if old is None else str(old),
            '' if new is None else str(new), u,
            datetime.datetime.now().isoformat(timespec='minutes')))
        log_action('تعديل', 'سعر/مكونات: %s من %s إلى %s' % (field, old, new))
    except Exception:
        pass


def last_changes():
    """آخر تغيير لكل خدمة/صنف: {('s',id)|('c',id): row}."""
    out = {}
    try:
        for r in q("SELECT * FROM price_history ORDER BY id DESC"):
            k = ('s', r['service_id']) if r['service_id'] else ('c', r['consumable_id'])
            if k not in out:
                out[k] = r
    except Exception:
        pass
    return out


@app.route('/services/price-archive')
@need_part('services', 'archive', 'view')
def price_archive():
    """أرشيف الأسعار المركزي — كل تغييرات الأسعار والمستهلكات (للمدير بس)."""
    if not money_ok():
        abort(403)
    sid = request.args.get('service_id', type=int) or 0
    frm = (request.args.get('from') or '').strip()
    to = (request.args.get('to') or '').strip()
    where, args = [], []
    if sid:
        where.append('h.service_id=?')
        args.append(sid)
    if frm:
        where.append("substr(h.changed_at,1,10)>=?")
        args.append(frm)
    if to:
        where.append("substr(h.changed_at,1,10)<=?")
        args.append(to)
    wsql = ('WHERE ' + ' AND '.join(where)) if where else ''
    rows = q("""SELECT h.*, s.name sname, c.name cname FROM price_history h
                LEFT JOIN services s ON s.id=h.service_id
                LEFT JOIN consumables c ON c.id=h.consumable_id
                %s ORDER BY h.changed_at DESC, h.id DESC LIMIT 500""" % wsql, tuple(args))
    out = [{'at': ar_ts(r['changed_at']), 'service': r['sname'] or '—',
            'target': r['cname'] or '', 'field': r['field'] or '',
            'old': hist_val(r['old_value'], (r['field'] or '').startswith('سعر')),
            'new': hist_val(r['new_value'], (r['field'] or '').startswith('سعر')),
            'by': r['changed_by'] or '—'} for r in rows]
    return render_template('price_archive.html', active='الخدمات والأسعار', rows=out, n=len(out),
                           services=q("SELECT id, name FROM services ORDER BY name"),
                           sid=sid, frm=frm, to=to, capped=(len(out) >= 500))


@app.route('/services/<int:sid>/history')
@need_part('services', 'archive', 'view')
def service_history(sid):
    if not money_ok():
        abort(403)
    srow = q("SELECT * FROM services WHERE id=?", (sid,), one=True)
    if not srow:
        abort(404)
    rows = [{'at': ar_ts(r['changed_at']), 'field': r['field'] or '',
             'old': hist_val(r['old_value'], (r['field'] or '').startswith('سعر')),
             'new': hist_val(r['new_value'], (r['field'] or '').startswith('سعر')),
             'by': r['changed_by'] or '—'}
            for r in q("SELECT * FROM price_history WHERE service_id=? ORDER BY id DESC", (sid,))]
    return render_template('price_history.html', active='الخدمات والأسعار', s=srow, rows=rows)


@app.route('/services/<int:sid>/items', methods=['GET', 'POST'])
def service_items_page(sid):
    s = q("SELECT * FROM services WHERE id=?", (sid,), one=True)
    if not s:
        abort(404)
    if request.method == 'POST':
        act = request.form.get('act')
        try:
            cid = int(request.form.get('consumable_id') or 0)
        except Exception:
            cid = 0
        try:
            qty = float(request.form.get('qty') or 1)
        except Exception:
            qty = 1.0
        _cn = q("SELECT name FROM consumables WHERE id=?", (cid,), one=True)
        _cname = (_cn['name'] if _cn else str(cid))
        _prev = q("SELECT qty FROM service_items WHERE service_id=? AND consumable_id=?", (sid, cid), one=True)
        _oldq = (_prev['qty'] if _prev else 0)
        if act == 'add' and cid:
            ex("DELETE FROM service_items WHERE service_id=? AND consumable_id=?", (sid, cid))
            ex("INSERT INTO service_items(service_id,consumable_id,qty) VALUES(?,?,?)", (sid, cid, qty))
            log_price(service_id=sid, field='مكونات: ' + _cname, old=_oldq, new=qty)
        elif act == 'del' and cid:
            ex("DELETE FROM service_items WHERE service_id=? AND consumable_id=?", (sid, cid))
            log_price(service_id=sid, field='حذف مكوّن: ' + _cname, old=_oldq, new=0)
        elif act == 'qty' and cid:
            ex("UPDATE service_items SET qty=? WHERE service_id=? AND consumable_id=?", (qty, sid, cid))
            log_price(service_id=sid, field='مكونات: ' + _cname, old=_oldq, new=qty)
        flash('تم حفظ مستهلكات الخدمة', 'ok')
        return redirect('/services/%d/items' % sid)
    items = q("""SELECT si.consumable_id, si.qty use_qty, c.name, c.unit, c.unit_cost, c.qty stock
                 FROM service_items si JOIN consumables c ON c.id=si.consumable_id
                 WHERE si.service_id=? ORDER BY c.name""", (sid,))
    cost = sum((r['use_qty'] or 0) * (r['unit_cost'] or 0) for r in items)
    cons = q("SELECT * FROM consumables ORDER BY name")
    return render_template('service_items.html', active='الخدمات والأسعار', s=s, items=items,
                           cost=cost, cons=cons)


@app.route('/services/<int:sid>/save', methods=['POST'])
@need_part('services', 'price', 'edit')
def service_save(sid):
    _old = q("SELECT * FROM services WHERE id=?", (sid,), one=True)
    _new_price = fnum(request.form.get('price'), 0)
    if _old:
        log_price(service_id=sid, field='سعر الخدمة', old=_old['price'], new=_new_price)
    _nd = None
    if (request.form.get('next_days') or '').strip() != '':
        try:
            _nd = max(0, min(365, int(fnum(request.form.get('next_days'), 0))))
        except Exception:
            _nd = None
    _f = request.form
    _dep = _f.get('department_id', type=int)
    _dep_name = ''
    if _dep:
        _dr = q("SELECT name FROM departments WHERE id=?", (_dep,), one=True)
        _dep_name = _dr['name'] if _dr else ''
    _x = _svc_extra(_f)
    if 'presc_tpl_id' in _f:
        _tid = _f.get('presc_tpl_id', type=int) or None
        if _tid and not q("SELECT id FROM presc_templates WHERE id=?", (_tid,), one=True):
            _tid = None
        ex("UPDATE services SET presc_tpl_id=? WHERE id=?", (_tid, sid))
    ex("""UPDATE services SET name=?, category=?, minutes=?, price=?, next_days=?, prep=?, aftercare=?,
              consent=?, department_id=COALESCE(?, department_id) WHERE id=?""",
       ((_f.get('name') or '').strip() or 'خدمة', _dep_name or _f.get('category') or 'ليزر',
        int(fnum(_f.get('minutes'), 30)), fnum(_f.get('price'), 0), _nd, _x['prep'], _x['aftercare'],
        _x.get('consent') or '', _dep, sid))
    if _f.get('c_id'):
        _svc_items_apply(sid, _f)
    if _f.get('active') is not None:
        ex("UPDATE services SET active=? WHERE id=?", (1 if _f.get('active') else 0, sid))
    flash('تم تحديث الخدمة', 'ok')
    return redirect(_f.get('next') or '/services')

@app.route('/rooms')
def rooms():
    rows = []
    for r in q("SELECT * FROM rooms ORDER BY id"):
        svcs = q("SELECT id, name FROM services WHERE room_id=? ORDER BY name", (r['id'],))
        rows.append({'r': r, 'svcs': svcs})
    return render_template('rooms.html', active='الغرف / القاعات', rows=rows,
                           all_services=q("SELECT * FROM services ORDER BY category, name"),
                           appts_n={r['r']['id']: _cnt('appointments', 'room_id=?', (r['r']['id'],)) for r in rows})


@app.route('/rooms/new', methods=['POST'])
def room_new():
    f = request.form
    nm = (f.get('name') or '').strip()
    if not nm:
        flash('اسم الغرفة مطلوب', 'err')
        return redirect('/rooms')
    ex("INSERT INTO rooms(name,kind,note,status) VALUES(?,?,?,?)",
       (nm, f.get('kind', ''), f.get('note', ''), f.get('status') or 'نشط'))
    flash('تم إضافة الغرفة', 'ok')
    return redirect('/rooms')


@app.route('/rooms/<int:rid>/save', methods=['POST'])
def room_save(rid):
    r = q("SELECT * FROM rooms WHERE id=?", (rid,), one=True)
    if not r:
        abort(404)
    f = request.form
    ex("UPDATE rooms SET name=?, kind=?, note=?, status=? WHERE id=?",
       (f.get('name') or r['name'], f.get('kind', ''), f.get('note', ''), f.get('status') or 'نشط', rid))
    flash('تم تحديث الغرفة', 'ok')
    return redirect('/rooms')


@app.route('/rooms/<int:rid>/delete', methods=['POST'])
def room_delete(rid):
    r = q("SELECT * FROM rooms WHERE id=?", (rid,), one=True)
    if not r:
        abort(404)
    used = _cnt('appointments', 'room_id=?', (rid,))
    if used:
        flash('مش ممكن تتحذف: عليها %d حجز — غيّر غرفة الحجوزات الأول أو أوقفها' % used, 'err')
        return redirect('/rooms')
    ex("UPDATE services SET room_id=NULL WHERE room_id=?", (rid,))
    ex("DELETE FROM rooms WHERE id=?", (rid,))
    flash('تم حذف الغرفة', 'ok')
    return redirect('/rooms')


@app.route('/rooms/<int:rid>/services', methods=['POST'])
def room_services(rid):
    chosen = set(request.form.getlist('service_id'))
    for sv in q("SELECT id FROM services"):
        sid = str(sv['id'])
        if sid in chosen and not q("SELECT 1 FROM services WHERE id=? AND room_id=?", (sv['id'], rid), one=True):
            ex("UPDATE services SET room_id=? WHERE id=?", (rid, sv['id']))
        elif sid not in chosen and q("SELECT 1 FROM services WHERE id=? AND room_id=?", (sv['id'], rid), one=True):
            ex("UPDATE services SET room_id=NULL WHERE id=?", (sv['id'],))
    flash('تم تحديث خدمات الغرفة', 'ok')
    return redirect('/rooms')


@app.route('/appointments/<int:aid>/room', methods=['POST'])
def appointment_room(aid):
    rid = request.form.get('room_id', type=int)
    a = q("""SELECT a.*, s.minutes smin, s.name sname, p.name pname FROM appointments a
                  JOIN services s ON s.id=a.service_id JOIN patients p ON p.id=a.patient_id
                  WHERE a.id=?""", (aid,), one=True)
    if not a:
        abort(404)
    if rid:
        hit = room_conflict(rid, a['date'], a['time'], a['smin'], exclude_appt=aid)
        if hit:
            rn = (q("SELECT name FROM rooms WHERE id=?", (rid,), one=True) or {'name': ''})['name']
            nxt = room_free_start(rid, a['date'], a['time'], a['smin'], exclude_appt=aid)
            flash('مش ممكن: «%s» مشغولة من %s لـ %s (حالة تانية في نفس الوقت). %s'
                  % (rn, DB.t12(hit['from']), DB.t12(hit['to']),
                     ('أقرب وقت فاضي %s.' % DB.t12(nxt)) if nxt else 'لا يوجد وقت فاضي في القاعة دي اليوم.'), 'err')
            return redirect(request.form.get('next') or '/appointments')
    ex("UPDATE appointments SET room_id=? WHERE id=?", (rid, aid))
    flash('تم تغيير غرفة الموعد', 'ok')
    return redirect(request.form.get('next') or '/appointments')


@app.route('/centers')
def centers():
    rows = q("SELECT * FROM centers ORDER BY is_main DESC, id")
    cur = center()
    eid = request.args.get('edit', type=int)
    e = q("SELECT * FROM centers WHERE id=?", (eid,), one=True) if eid else cur
    return render_template('centers.html', active='المراكز', rows=rows, c=cur, e=e or cur)

@app.route('/centers/save', methods=['POST'])
def centers_save():
    cid = request.form.get('id')
    vals = (request.form['name'], request.form['address'], request.form['phone'],
            request.form.get('open_from', '12:00'), request.form.get('open_to', '20:00'), request.form.get('off_day', 'الجمعة'))
    if cid:
        ex("UPDATE centers SET name=?,address=?,phone=?,open_from=?,open_to=?,off_day=? WHERE id=?", vals + (int(cid),))
        _row = q("SELECT is_main FROM centers WHERE id=?", (int(cid),), one=True)
        if _row and _row['is_main']:
            ex("INSERT INTO settings(key,value) VALUES('center_name',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (vals[0],))
    else:
        ex("INSERT INTO centers(name,address,phone,open_from,open_to,off_day,status,is_main) VALUES(?,?,?,?,?,?,'نشط',0)", vals)
    flash('تم حفظ بيانات المركز', 'ok')
    return redirect('/centers')

@app.route('/centers/<int:cid>/toggle', methods=['POST'])
def centers_toggle(cid):
    r = q("SELECT * FROM centers WHERE id=?", (cid,), one=True)
    if r['is_main']:
        flash('المركز الرئيسي مش بيتم وقفه', 'err')
    else:
        ex("UPDATE centers SET status=? WHERE id=?", ('موقوف' if r['status'] == 'نشط' else 'نشط', cid))
    return redirect('/centers')

@app.route('/doctors')
def doctors():
    start, end = month_bounds()
    rows = []
    for d in q("SELECT * FROM doctors ORDER BY active DESC, id"):
        st = doctor_stats(d['id'], start, end)
        svc = q("""SELECT COUNT(DISTINCT service_id) c FROM sessions WHERE doctor_id=? AND date>=? AND date<?""",
                (d['id'], start, end), one=True)['c']
        hs = hours_summary(d['id'])
        names = [r['name'] for r in q("""SELECT s.name FROM services s JOIN doctor_services ds ON ds.service_id=s.id
                                          WHERE ds.doctor_id=? ORDER BY s.id""", (d['id'],))]
        rows.append({'d': d, 'st': st, 'services': svc, 'hs': hs, 'svc_names': names})
    edit_id = request.args.get('edit', type=int)
    edit_row = q("SELECT * FROM doctors WHERE id=?", (edit_id,), one=True) if edit_id else None
    edit_svcs = []
    edit_hours = {}
    edit_share = {}
    if edit_row:
        edit_svcs = [r['service_id'] for r in q("SELECT service_id FROM doctor_services WHERE doctor_id=?", (edit_id,))]
        edit_share = dsvc_map(edit_id)
        edit_hours = {int(r['dow']): r for r in doctor_hours_rows(edit_id)}
    depts_list = q("SELECT * FROM departments ORDER BY sort, id")
    services_all = q("SELECT * FROM services WHERE active=1 ORDER BY department_id, id")
    svc_groups = []
    for dp in depts_list:
        items = [x for x in services_all if x['department_id'] == dp['id']]
        if items:
            svc_groups.append({'id': dp['id'], 'name': dp['name'], 'items': items})
    _rest = [x for x in services_all if not x['department_id']]
    if _rest:
        svc_groups.append({'id': 0, 'name': 'بدون قسم', 'items': _rest})
    return render_template('doctors.html', active='الأطباء', rows=rows, edit_row=edit_row,
                           is_mgr=((g.get('user') or {}).get('role') == 'manager'),
                           edit_svcs=edit_svcs, edit_hours=edit_hours, svc_groups=svc_groups, edit_share=edit_share,
                           depts_list=depts_list, services_all=services_all, days7=DAYS7)

@app.route('/doctors/<int:did>')
def doctor_file(did):
    d = q("SELECT * FROM doctors WHERE id=?", (did,), one=True)
    if not d:
        abort(404)
    if g.user['role'] == 'doctor' and g.user.get('doctor_id') != did:
        abort(403)
    is_mgr = g.user['role'] == 'manager'
    start, end = month_bounds()
    st = doctor_stats(did, start, end) if is_mgr else None
    due_rows = []
    if is_mgr:
        _pcts = dsvc_map(did)
        for _r in q("""SELECT s.*, sv.name sname, p.name pname FROM sessions s JOIN services sv ON sv.id=s.service_id
                       JOIN patients p ON p.id=s.patient_id WHERE s.doctor_id=? AND s.date>=? AND s.date<?
                       ORDER BY s.date DESC, s.time DESC LIMIT 30""", (did, start, end)):
            _d = dict(_r)
            _cons = (_d['items_charge'] or 0)
            _amt = (_d['price'] or 0) - (_d['discount'] or 0) + _cons
            _d['base_calc'] = _amt - _cons
            _d['share'] = share_with_override(d, _d, _d['base_calc'], _pcts)
            _d['how'] = share_label(d, _d['service_id'], _pcts)
            due_rows.append(_d)
    hist = q("""SELECT s.*, sv.name sname, p.name pname, p.phone pphone FROM sessions s
                  JOIN services sv ON sv.id=s.service_id JOIN patients p ON p.id=s.patient_id
                  WHERE s.doctor_id=? ORDER BY s.date DESC, s.time DESC LIMIT 30""", (did,))
    mine = [r['service_id'] for r in q("SELECT service_id FROM doctor_services WHERE doctor_id=?", (did,))]
    sched = {r['center_id']: r for r in q("SELECT * FROM doctor_centers WHERE doctor_id=?", (did,))}
    svc_list = q("""SELECT s.*, r.name rname FROM services s JOIN doctor_services ds ON ds.service_id=s.id
                     LEFT JOIN rooms r ON r.id=s.room_id WHERE ds.doctor_id=? ORDER BY s.id""", (did,))
    rooms = q("""SELECT DISTINCT r.id, r.name, r.kind FROM rooms r JOIN services s ON s.room_id=r.id
                  JOIN doctor_services ds ON ds.service_id=s.id WHERE ds.doctor_id=? ORDER BY r.id""", (did,))
    rate_rows = q("""SELECT rt.*, p.name pname, sv.name sname, s.date sdate FROM ratings rt
                     JOIN sessions s ON s.id=rt.session_id JOIN patients p ON p.id=rt.patient_id
                     JOIN services sv ON sv.id=s.service_id WHERE s.doctor_id=? ORDER BY rt.id DESC LIMIT 20""", (did,))
    _n = len(rate_rows) or 1
    rate_avg = round(sum(sum(r[k] for k, _ in RATING_FIELDS) / float(len(RATING_FIELDS)) for r in rate_rows) / _n, 1) if rate_rows else 0
    hs = hours_summary(did)
    _perf_p = request.args.get('perf', 'month')
    if _perf_p == 'today':
        _ps, _pe, _plabel = DB.iso(DB.today()), DB.iso(DB.today() + datetime.timedelta(days=1)), 'اليوم'
    elif _perf_p == 'week':
        _ps, _pe, _plabel = (DB.iso(DB.today() - datetime.timedelta(days=6)),
                             DB.iso(DB.today() + datetime.timedelta(days=1)), 'آخر 7 أيام')
    else:
        _perf_p = 'month'
        _ps, _pe = month_bounds()
        _plabel = 'شهر %s' % DB.MONTHS[DB.today().month - 1]
    perf = doctor_perf(did, _ps, _pe)
    perf['att'] = doctor_attendance(did, _ps, _pe)
    perf['label'] = _plabel
    perf['period'] = _perf_p
    hours_map = {int(r['dow']): r for r in doctor_hours_rows(did)}
    _all_svcs = q("SELECT * FROM services WHERE active=1 ORDER BY department_id, id")
    _depts = q("SELECT * FROM departments ORDER BY sort, id")
    svc_groups = []
    for _dp in _depts:
        _items = [x for x in _all_svcs if x['department_id'] == _dp['id']]
        if _items:
            svc_groups.append({'id': _dp['id'], 'name': _dp['name'], 'items': _items})
    _rest = [x for x in _all_svcs if not x['department_id']]
    if _rest:
        svc_groups.append({'id': 0, 'name': 'بدون قسم', 'items': _rest})
    _hand = q("""SELECT * FROM payouts WHERE doctor_id=? AND COALESCE(kind,'')='handover'
                 ORDER BY id DESC LIMIT 12""", (did,))
    return render_template('doctor_page.html', active=('ملفي' if not is_mgr else 'الأطباء'), d=d, st=st, hs=hs, hours_map=hours_map, svc_groups=svc_groups, days7=DAYS7,
                           handovers=_hand, perf=perf,
                           due_rows=due_rows, hist=hist, all_services=q("SELECT * FROM services ORDER BY id"),
                           mine=mine, svc_list=svc_list, rooms=rooms, centers_list=active_centers(),
                           sched=sched, one_center=single_center(), today_rows=today_appts(did),
                           up_rows=upcoming_appts(did), today_ar=DB.day_ar(DB.iso(DB.today())),
                           rate_rows=rate_rows, rate_avg=rate_avg, rate_fields=RATING_FIELDS,
                           period_label='%d – %d %s' % (DB.today().replace(day=1).day,
                                                        (DB.today() + datetime.timedelta(days=1)).day - 1 if DB.today().day == DB.today().replace(day=1).day else DB.today().day,
                                                        DB.MONTHS[DB.today().month - 1]))

@app.route('/doctors/<int:did>/services', methods=['POST'])
def doctor_services_save(did):
    ex("DELETE FROM doctor_services WHERE doctor_id=?", (did,))
    for sid in request.form.getlist('service_id'):
        sid = int(sid)
        _t = (request.form.get('share_type_%d' % sid) or '').strip()
        _v = request.form.get('share_value_%d' % sid)
        try:
            _v = float(_v) if str(_v or '').strip() != '' else None
        except Exception:
            _v = None
        if _t not in ('percent', 'amount') or _v is None:
            _t, _v = None, None
        ex("INSERT INTO doctor_services(doctor_id,service_id,share_type,share_value) VALUES(?,?,?,?)",
           (did, sid, _t, _v))
    flash('تم حفظ خدمات الطبيب', 'ok')
    return redirect('/doctors/%d' % did)

@app.route('/doctors/<int:did>/centers', methods=['POST'])
def doctor_centers_save(did):
    for cid in request.form.getlist('center_id'):
        cid = int(cid)
        wf = request.form.get('from_%d' % cid) or '12:00'
        wt = request.form.get('to_%d' % cid) or '20:00'
        off = request.form.get('off_%d' % cid) or 'الجمعة'
        ex("DELETE FROM doctor_centers WHERE doctor_id=? AND center_id=?", (did, cid))
        wf2 = request.form.get('from2_%d' % cid) or ''
        wt2 = request.form.get('to2_%d' % cid) or ''
        ex("INSERT INTO doctor_centers(doctor_id,center_id,work_from,work_to,off_day,work_from2,work_to2) VALUES(?,?,?,?,?,?,?)",
           (did, cid, wf, wt, off, wf2, wt2))
    flash('تم حفظ مواعيد الطبيب لكل مركز', 'ok')
    return redirect('/doctors/%d' % did)

@app.route('/services/quick-add', methods=['POST'])
def service_quick_add():
    """إضافة خدمة جديدة من فورم الطبيب من غير ما تسيبه."""
    if not g.get('user') or g.user['role'] != 'manager':
        return jsonify({'ok': False, 'err': 'الإضافة للمدير بس'}), 403
    name = (request.form.get('name') or '').strip()
    if not name:
        return jsonify({'ok': False, 'err': 'اكتب اسم الخدمة'})
    dept_id = request.form.get('department_id', type=int)
    dept = q("SELECT * FROM departments WHERE id=?", (dept_id,), one=True) if dept_id else None
    price = fnum(request.form.get('price'), 0)
    try:
        minutes = int(request.form.get('minutes') or 30)
    except Exception:
        minutes = 30
    if minutes <= 0:
        minutes = 30
    sid = ex("""INSERT INTO services(name,category,minutes,price,active,prep,room_id,department_id)
                VALUES(?,?,?,?,1,'',NULL,?)""",
             (name, (dept['name'] if dept else 'عام'), minutes, price, dept_id or None))
    return jsonify({'ok': True, 'id': sid, 'name': name, 'minutes': minutes, 'price': price,
                    'dept_id': dept_id or 0, 'dept_name': (dept['name'] if dept else 'بدون قسم')})


def save_doctor_hours(did, f):
    """حفظ أيام العمل السبعة لطبيب (سويتش + مواعيد لكل يوم)."""
    first = None
    for i in range(7):
        on = 1 if f.get('dow_on_%d' % i) else 0
        f1 = hhmm(f.get('dow_from_%d' % i), '12:00')
        t1 = hhmm(f.get('dow_to_%d' % i), '20:00')
        f2 = hhmm(f.get('dow_from2_%d' % i), '')
        t2 = hhmm(f.get('dow_to2_%d' % i), '')
        ex("DELETE FROM doctor_hours WHERE doctor_id=? AND dow=?", (did, i))
        ex("""INSERT INTO doctor_hours(doctor_id,dow,enabled,from1,to1,from2,to2)
              VALUES(?,?,?,?,?,?,?)""", (did, i, on, f1, t1, f2, t2))
        if on and first is None:
            first = (f1, t1, f2, t2)
    if first:
        ex("UPDATE doctors SET work_from=?,work_to=?,work_from2=?,work_to2=? WHERE id=?", first + (did,))
    _off = ''
    for i in range(7):
        if not f.get('dow_on_%d' % i):
            _off = DAYS7[i]
            break
    ex("UPDATE doctors SET off_day=? WHERE id=?", (_off, did))


@app.route('/doctors/<int:did>/hours', methods=['POST'])
def doctor_hours_save(did):
    """تعديل أيام العمل من ملف الطبيبة مباشرة."""
    if not g.get('user') or g.user['role'] != 'manager':
        abort(403)
    if not q("SELECT id FROM doctors WHERE id=?", (did,), one=True):
        abort(404)
    save_doctor_hours(did, request.form)
    flash('تم حفظ أيام العمل', 'ok')
    return redirect('/doctors/%d' % did)


@app.route('/doctors/save', methods=['POST'])
def doctors_save():
    f = request.form
    photo = ''
    up = request.files.get('photo')
    if up and up.filename:
        try:
            os.makedirs(PHOTO_DIR, exist_ok=True)
            ext = os.path.splitext(up.filename)[1].lower()[:6] or '.jpg'
            fname = 'doc-%s%s' % (secrets.token_hex(6), ext)
            up.save(os.path.join(PHOTO_DIR, fname))
            photo = '/static/photos/' + fname
        except Exception:
            photo = ''
    if f.get('id'):
        did = int(f['id'])
        ex("""UPDATE doctors SET name=?,specialty=?,phone=?,share_type=?,share_value=?,session_minutes=?,
              work_from=?,work_to=?,work_from2=?,work_to2=?,active=?,gender=? WHERE id=?""",
           (f['name'], f['specialty'], f['phone'], f['share_type'], float(f['share_value']),
            int(f['session_minutes']), f['work_from'], f['work_to'], f.get('work_from2', ''), f.get('work_to2', ''),
            1 if f.get('active') else 0, f.get('gender', 'female'), did))
        if photo:
            ex("UPDATE doctors SET photo=? WHERE id=?", (photo, did))
    else:
        did = ex("""INSERT INTO doctors(name,specialty,phone,share_type,share_value,session_minutes,work_from,work_to,off_day,active,gender,work_from2,work_to2,photo)
              VALUES(?,?,?,?,?,?,?,?,'الجمعة',1,?,?,?,?)""",
           (f['name'], f['specialty'], f['phone'], f['share_type'], float(f['share_value']),
            int(f['session_minutes']), f['work_from'], f['work_to'], f.get('gender', 'female'),
            f.get('work_from2', ''), f.get('work_to2', ''), photo or None))
    # ---- أيام العمل (سويتش + مواعيد لكل يوم) ----
    if 'dow_from_0' in f:
        save_doctor_hours(did, f)
    # ---- خدمات الطبيب ----
    if f.get('services_present'):
        ex("DELETE FROM doctor_services WHERE doctor_id=?", (did,))
        for sid in f.getlist('service_id'):
            try:
                ex("INSERT INTO doctor_services(doctor_id,service_id) VALUES(?,?)", (did, int(sid)))
            except Exception:
                pass
    flash('تم حفظ بيانات الطبيب', 'ok')
    return redirect('/doctors')


@app.route('/doctors/<int:did>/photo/delete', methods=['POST'])
def doctor_photo_delete(did):
    ex("UPDATE doctors SET photo=NULL WHERE id=?", (did,))
    flash('تم حذف صورة الطبيب', 'ok')
    return redirect(request.form.get('next') or '/doctors')


# ================= إضافة / تعديل / حذف لكل صفحات الإدارة =================
def _cnt(table, where, args):
    try:
        return q("SELECT COUNT(*) c FROM %s WHERE %s" % (table, where), args, one=True)['c']
    except Exception:
        return 0


@app.route('/centers/new', methods=['POST'])
def centers_new():
    f = request.form
    name = (f.get('name') or '').strip()
    if not name:
        flash('اسم المركز مطلوب', 'err')
        return redirect('/centers')
    ex("""INSERT INTO centers(name,address,phone,open_from,open_to,off_day,status,is_main)
          VALUES(?,?,?,?,?,?,'نشط',0)""",
       (name, f.get('address', ''), f.get('phone', ''), f.get('open_from', '12:00'),
        f.get('open_to', '20:00'), f.get('off_day', 'الجمعة')))
    flash('تم إضافة المركز', 'ok')
    return redirect('/centers')


@app.route('/centers/<int:cid>/delete', methods=['POST'])
def centers_delete(cid):
    c = q("SELECT * FROM centers WHERE id=?", (cid,), one=True)
    if not c:
        abort(404)
    if c['is_main']:
        flash('المركز الرئيسي مش بيتمسح — خلي مركز تاني رئيسي الأول', 'err')
        return redirect('/centers')
    used = _cnt('patients', 'center_id=?', (cid,)) + _cnt('users', 'center_id=?', (cid,)) + \
        _cnt('doctor_centers', 'center_id=?', (cid,))
    if used:
        flash('مش ممكن يتحذف: عليه %d مريضة/حساب/جدول طبيب — استخدم «إيقاف» بدل الحذف' % used, 'err')
        return redirect('/centers')
    ex("DELETE FROM centers WHERE id=?", (cid,))
    flash('تم حذف المركز', 'ok')
    return redirect('/centers')


def _svc_items_apply(sid, f):
    """يحفظ مستهلكات الخدمة من الفورم (c_id[] + c_qty[]) — وبيسجل أي تغيير في سجل الأسعار."""
    ids = f.getlist('c_id')
    qtys = f.getlist('c_qty')
    if not ids:
        return
    old = {r['consumable_id']: float(r['qty'] or 0)
           for r in q("SELECT consumable_id, qty FROM service_items WHERE service_id=?", (sid,))}
    new = {}
    for i, cid in enumerate(ids):
        cid = (cid or '').strip()
        if not cid.isdigit():
            continue
        try:
            qy = float((qtys[i] if i < len(qtys) else '1') or 1)
        except Exception:
            qy = 1.0
        if qy > 0:
            new[int(cid)] = new.get(int(cid), 0.0) + qy
    if old != new:
        names = {r['id']: r['name'] for r in q("SELECT id, name FROM consumables")}
        for cid in sorted(set(old) | set(new)):
            _o, _n = old.get(cid, 0.0), new.get(cid, 0.0)
            if abs(_o - _n) > 1e-9:
                log_price(service_id=sid, consumable_id=cid,
                          field='مستهلكات — %s' % (names.get(cid) or ('صنف %s' % cid)),
                          old=('%g' % _o), new=('%g' % _n))
    ex("DELETE FROM service_items WHERE service_id=?", (sid,))
    for cid, qy in new.items():
        ex("INSERT INTO service_items(service_id,consumable_id,qty) VALUES(?,?,?)", (sid, cid, qy))


def _svc_extra(f):
    """القيم الإضافية للخدمة: تعليمات + مدة الجلسة الجاية."""
    nd = None
    if (f.get('next_days') or '').strip() != '':
        try:
            nd = max(0, min(365, int(fnum(f.get('next_days'), 0))))
        except Exception:
            nd = None
    return {'prep': (f.get('prep') or '').strip(), 'next_days': nd,
            'aftercare': (f.get('aftercare') or '').strip(),
            'consent': (f.get('consent') or '').strip()}


@app.route('/services/new', methods=['POST'])
def service_new():
    f = request.form
    name = (f.get('name') or '').strip()
    if not name:
        flash('اسم الخدمة مطلوب', 'err')
        return redirect('/services')
    dep = f.get('department_id', type=int)
    dep_name = ''
    if dep:
        _dr = q("SELECT name FROM departments WHERE id=?", (dep,), one=True)
        dep_name = _dr['name'] if _dr else ''
    _x = _svc_extra(f)
    nid = ex("""INSERT INTO services(name,category,minutes,price,active,department_id,prep,next_days,aftercare,consent)
                 VALUES(?,?,?,?,1,?,?,?,?)""",
             (name, dep_name or (f.get('category') or 'ليزر'), int(fnum(f.get('minutes'), 30)),
              fnum(f.get('price'), 0), dep, _x['prep'], _x['next_days'], _x['aftercare']))
    _svc_items_apply(nid, f)
    log_action('إضافة', 'خدمة جديدة: %s' % name)
    flash('تم إضافة الخدمة «%s»' % name, 'ok')
    return redirect('/services')


@app.route('/services/<int:sid>')
def service_detail(sid):
    """عرض الخدمة كامل: كل الحقول + المستهلكات + إحصائيات + تعديل."""
    s = q("SELECT * FROM services WHERE id=?", (sid,), one=True)
    if not s:
        abort(404)
    items = q("""SELECT si.consumable_id, si.qty use_qty, c.name, c.unit, c.unit_cost
                  FROM service_items si JOIN consumables c ON c.id=si.consumable_id
                  WHERE si.service_id=? ORDER BY c.name""", (sid,))
    cost = sum((r['use_qty'] or 0) * (r['unit_cost'] or 0) for r in items)
    st = q("""SELECT COUNT(*) n, COALESCE(SUM(COALESCE(price,0)-COALESCE(discount,0)),0) rev
                FROM sessions WHERE service_id=?""", (sid,), one=True)
    ap = q("SELECT COUNT(*) n FROM appointments WHERE service_id=?", (sid,), one=True)
    depts = q("SELECT id, name FROM departments ORDER BY COALESCE(sort,99), name")
    return render_template('service_detail.html', active='الخدمات والأسعار', s=s, items=items,
                           presc_tpls=presc_templates_all(),
                           cost=cost, n_sessions=st['n'], rev=st['rev'], n_appts=ap['n'],
                           depts=depts, consumables=q("SELECT * FROM consumables ORDER BY name"),
                           currency=setting('currency'),
                           can_edit=((g.get('user') or {}).get('role') == 'manager'))


@app.route('/services/<int:sid>/delete', methods=['POST'])
def service_delete(sid):
    sv = q("SELECT * FROM services WHERE id=?", (sid,), one=True)
    if not sv:
        abort(404)
    used = (_cnt('sessions', 'service_id=?', (sid,)) + _cnt('appointments', 'service_id=?', (sid,)) +
            _cnt('packages', 'service_id=?', (sid,)) + _cnt('offers', 'service_id=?', (sid,)))
    if used:
        flash('مش ممكن تتحذف: عليها %d حجز/جلسة/باقة — اعمليها «موقوفة» بدل الحذف' % used, 'err')
        return redirect('/services')
    ex("DELETE FROM service_items WHERE service_id=?", (sid,))
    ex("DELETE FROM doctor_services WHERE service_id=?", (sid,))
    ex("DELETE FROM services WHERE id=?", (sid,))
    flash('تم حذف الخدمة', 'ok')
    return redirect('/services')


@app.route('/services/<int:sid>/toggle', methods=['POST'])
def service_toggle(sid):
    r = q("SELECT active FROM services WHERE id=?", (sid,), one=True)
    if r:
        ex("UPDATE services SET active=? WHERE id=?", (0 if r['active'] else 1, sid))
        flash('تم تغيير حالة الخدمة', 'ok')
    return redirect('/settings')


@app.template_global()
def work_label(u):
    """«السبت–الخميس 9:00 ص – 5:00 م» — مختصر لأوقات عمل الموظف."""
    try:
        days = [d for d in str((u['work_days'] if u is not None else '') or '').split(',') if d.strip()]
        days = [int(d) for d in days if d.strip().isdigit()]
    except Exception:
        days = []
    out = ''
    if days:
        ORDER = [5, 6, 0, 1, 2, 3, 4]
        pos = sorted({ORDER.index(d) for d in days if d in ORDER})
        if len(pos) > 1 and pos == list(range(pos[0], pos[-1] + 1)):
            out = '%s–%s' % (DB.WEEKDAYS[ORDER[pos[0]]], DB.WEEKDAYS[ORDER[pos[-1]]])
        elif pos:
            out = '، '.join(DB.WEEKDAYS[ORDER[i]] for i in pos)
    if u is not None and (u['work_from'] or ''):
        t = '%s – %s' % (DB.t12(u['work_from']), DB.t12(u['work_to']))
        if (u['work_from2'] or '') and (u['work_to2'] or ''):
            t += ' و%s – %s' % (DB.t12(u['work_from2']), DB.t12(u['work_to2']))
        out = (out + ' ' + t).strip()
    return out or '—'


def save_work(u, f):
    days = [d for d in f.getlist('work_days') if str(d).strip().isdigit()]
    ex("""UPDATE users SET work_days=?, work_from=?, work_to=?, work_from2=?, work_to2=? WHERE id=?""",
       (','.join(days), f.get('work_from') or '', f.get('work_to') or '',
        f.get('work_from2') or '', f.get('work_to2') or '', u))


@app.route('/users/<int:uid>')
def user_page(uid):
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not u:
        abort(404)
    d = q("SELECT name FROM doctors WHERE id=?", (u['doctor_id'],), one=True) if u['doctor_id'] else None
    c = q("SELECT name FROM centers WHERE id=?", (u['center_id'],), one=True) if u['center_id'] else None
    logs = q("SELECT ts, ip, detail FROM audit_log WHERE action='دخول' AND (user_id=? OR user_name=?) ORDER BY id DESC LIMIT 60", (uid, u['name']))
    _act = request.args.get('act') or ''
    _frm = request.args.get('from') or ''
    _to = request.args.get('to') or ''
    _sql = 'SELECT * FROM audit_log WHERE (user_id=? OR user_name=?)'
    _args = [uid, u['name']]
    if _act:
        _sql += ' AND action=?'
        _args.append(_act)
    if _frm:
        _sql += ' AND substr(ts,1,10)>=?'
        _args.append(_frm)
    if _to:
        _sql += ' AND substr(ts,1,10)<=?'
        _args.append(_to)
    acts = q('SELECT action, COUNT(*) c FROM audit_log WHERE (user_id=? OR user_name=?)'
             ' GROUP BY action ORDER BY c DESC', (uid, u['name']))
    work = q(_sql + ' ORDER BY id DESC LIMIT 300', tuple(_args))
    _sum = {r['action']: r['c'] for r in acts}
    _total = sum(_sum.values())
    _sess = q("SELECT COUNT(*) c FROM audit_log WHERE (user_id=? OR user_name=?) AND detail LIKE '%جلسة%'",
              (uid, u['name']), one=True)['c']
    _book = q("SELECT COUNT(*) c FROM audit_log WHERE (user_id=? OR user_name=?) AND detail LIKE '%حجز%'",
              (uid, u['name']), one=True)['c']
    n_log = len(logs)
    last = logs[0]['ts'] if logs else ''
    _rng = request.args.get('range') or 'month'
    _td = DB.today()
    if _rng == 'day':
        _s = _e = DB.iso(_td)
    elif _rng == 'week':
        _s = DB.iso(_td - datetime.timedelta(days=_td.weekday()))
        _e = DB.iso(_td)
    else:
        _rng = 'month'
        _s = _td.replace(day=1).isoformat()
        _e = DB.iso(_td)
    uatt = user_attendance(uid, _s, _e)
    att = q("SELECT * FROM attendance WHERE user_id=? ORDER BY day DESC LIMIT 30", (uid,))
    leaves = q("SELECT * FROM leaves WHERE user_id=? ORDER BY from_date DESC LIMIT 20", (uid,))
    advances = q("SELECT * FROM advances WHERE user_id=? ORDER BY day DESC LIMIT 20", (uid,))
    return render_template('user_page.html', active='الإعدادات', u=u, doc=d, center=c, logins=n_log,
                           logs=logs, last_login=last, days=DB.WEEKDAYS,
                           att=att, leaves=leaves, advances=advances, today=DB.today(),
                           work=work, acts=acts, wsum=_sum, wtotal=_total, wsess=_sess, wbook=_book,
                           sel_act=_act, wfrom=_frm, wto=_to, uatt=uatt, rng=_rng,
                           rng_from=_s, rng_to=_e, u_days=user_work_days(u),
                           u_day_hours=user_day_hours(u))


# ---------------- شغل يومي تلقائي: نسخة احتياطية + مصروف المرتبات + تنبيه ----------------

def queue_no_assign(aid):
    """رقم دور واحد لليوم كله — بيتحدد أول ما المريضة توصل، ويفضل ثابت، وميتعادش استخدامه."""
    a = q("SELECT id, date, queue_no FROM appointments WHERE id=?", (aid,), one=True)
    if not a or a['queue_no']:
        return a['queue_no'] if a else None
    _mx = q("SELECT COALESCE(MAX(queue_no),0) m FROM appointments WHERE date=?", (a['date'],), one=True)['m']
    ex("UPDATE appointments SET queue_no=? WHERE id=?", (int(_mx or 0) + 1, aid))
    return int(_mx or 0) + 1


def late_arrival_scan():
    """تنبيه واحد لكل موعد عدّى وقته (المدة من الإعدادات) والمريضة لسه ما وصلتش.

    بيشتغل على أقصى تقدير مرة كل 5 دقايق، وبيتنده من شاشة الطابور.
    """
    try:
        mins = int(setting('late_alert_minutes') or 15)
    except Exception:
        mins = 15
    if mins <= 0:
        return
    now = datetime.datetime.now()
    try:
        last = setting('late_scan_at') or ''
        if last and (now - datetime.datetime.fromisoformat(last)).total_seconds() < 300:
            return
    except Exception:
        pass
    try:
        ex("INSERT INTO settings(key,value) VALUES('late_scan_at',?) "
           "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (now.isoformat(timespec='minutes'),))
    except Exception:
        pass
    for a in q("""SELECT a.id, a.time, p.name pname, sv.name sname FROM appointments a
                  JOIN patients p ON p.id=a.patient_id LEFT JOIN services sv ON sv.id=a.service_id
                  WHERE a.date=? AND a.status='booked'""", (DB.iso(DB.today()),)):
        try:
            hh, mm = [int(x) for x in str(a['time']).split(':')[:2]]
            due = datetime.datetime.combine(DB.today(), datetime.time(hh, mm)) + datetime.timedelta(minutes=mins)
        except Exception:
            continue
        if now < due:
            continue
        if q("SELECT id FROM alerts WHERE kind='late_arrival' AND ref=?", (str(a['id']),), one=True):
            continue
        ex("""INSERT INTO alerts(ts,kind,severity,title,body,seen,ref) VALUES(?,?,?,?,?,0,?)""",
           (_now(), 'late_arrival', 'mid', 'لم تصل: %s' % a['pname'],
            'الموعد كان %s — عدّى %d دقيقة ولا يوجد تسجيل وصول (%s).' % (DB.t12(a['time']), mins, a['sname'] or ''),
            str(a['id'])))


def daily_jobs():
    """بيتشغل مرة واحدة في اليوم أول ما حد يفتح البرنامج."""
    today = DB.iso(DB.today())
    try:
        if setting('backup_auto') != '0' and setting('last_auto_backup') != today:
            dest, status, size = run_backup('تلقائي')
            ex("INSERT INTO settings(key,value) VALUES('last_auto_backup',?) "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (today,))
            if status == 'ok':
                log_action('نسخة احتياطية', 'تلقائي: %s' % os.path.basename(dest or ''))
    except Exception:
        pass
    try:
        if setting('salary_auto_expense') != '0':
            day = DB.today().day
            for u in q("SELECT * FROM users WHERE active=1 AND COALESCE(salary,0)>0"):
                if int(u['salary_day'] or 1) != day:
                    continue
                if u['salary_as_expense'] is not None and not u['salary_as_expense']:
                    continue
                mark = '[salary:%d:%s]' % (u['id'], _mkey())
                if q("SELECT id FROM expenses WHERE note LIKE ?", ('%' + mark + '%',), one=True):
                    continue
                ex("""INSERT INTO expenses(date,category,amount,note,paid_by,created_by,created_at)
                      VALUES(?,?,?,?,?,?,?)""",
                   (today, 'مرتبات', float(u['salary'] or 0),
                    'مرتب %s — %s %s' % (u['name'], _month_label(_mkey()), mark),
                    'النظام', 'النظام', datetime.datetime.now().isoformat(timespec='minutes')))
                log_action('إضافة', 'مصروف مرتب تلقائي: %s' % u['name'])
    except Exception:
        pass
    try:
        tomorrow = DB.today() + datetime.timedelta(days=1)
        for u in q("SELECT * FROM users WHERE active=1 AND COALESCE(salary,0)>0 AND salary_day=?", (tomorrow.day,)):
            mark = 'مرتب بكرة: %s' % u['name']
            if q("SELECT id FROM alerts WHERE title=? AND substr(ts,1,10)=?", (mark, today), one=True):
                continue
            ex("""INSERT INTO alerts(ts,kind,severity,title,body,seen,ref)
                  VALUES(?,?,?,?,?,0,?)""",
               (_now(), 'expense', 'mid', mark,
                'مرتب %s — %s %s' % (u['name'], _month_label(_mkey()), setting('currency') or 'ج.م'),
                str(u['id'])))
    except Exception:
        pass
    try:
        md = DB.today().strftime('%m-%d')
        for _p in q("SELECT id, name FROM patients WHERE substr(COALESCE(birth_date,''),6,5)=?", (md,)):
            mark = 'عيد ميلاد: %s' % _p['name']
            if q("SELECT id FROM alerts WHERE title=? AND substr(ts,1,10)=?", (mark, today), one=True):
                continue
            ex("""INSERT INTO alerts(ts,kind,severity,title,body,seen,ref) VALUES(?,?,?,?,?,0,?)""",
               (_now(), 'birthday', 'low', mark, 'عيد ميلاد المريضة اليوم — أرسلي لها رسالة', str(_p['id'])))
    except Exception:
        pass
    try:
        _y = DB.iso(DB.today() - datetime.timedelta(days=1))
        for _s in q("""SELECT s.id, p.name pname FROM sessions s JOIN patients p ON p.id=s.patient_id
                        WHERE s.date=? AND NOT EXISTS (SELECT 1 FROM ratings r WHERE r.session_id=s.id)""", (_y,)):
            mark = 'شكر وتقييم: %s' % _s['pname']
            if q("SELECT id FROM alerts WHERE title=? AND substr(ts,1,10)=?", (mark, today), one=True):
                continue
            ex("""INSERT INTO alerts(ts,kind,severity,title,body,seen,ref) VALUES(?,?,?,?,?,0,?)""",
               (_now(), 'rate', 'low', mark, 'أرسلي لها شكر واطلبي تقييم الجلسة', str(_s['id'])))
    except Exception:
        pass


    # ---- تنبيهات حزمة الموظفين: غياب اليوم + مرتب متأخر + الجلسة الجاية بكرة ----
    try:
        _td = DB.today()
        for _u in q("SELECT * FROM users WHERE active=1"):
            _wd = user_work_days(_u)
            if _wd and _td.weekday() not in _wd:
                continue
            _has = q("SELECT 1 FROM attendance WHERE user_id=? AND day=?", (_u['id'], today), one=True)
            _lv = q("""SELECT 1 FROM leaves WHERE user_id=? AND from_date<=?
                       AND COALESCE(to_date,from_date)>=?""", (_u['id'], today, today), one=True)
            if _has or _lv:
                continue
            _mark = 'غياب: %s' % _u['name']
            if not q("SELECT id FROM alerts WHERE title=? AND substr(ts,1,10)=?", (_mark, today), one=True):
                ex("""INSERT INTO alerts(ts,kind,severity,title,body,seen,ref) VALUES(?,?,?,?,?,0,?)""",
                   (_now(), 'staff_absent', 'mid', _mark,
                    'الموظف ما سجلش حضور اليوم — سجّل حضوره أو اعتذاره من لوحة الحضور',
                    str(_u['id'])))
    except Exception:
        pass
    try:
        _prev = DB.today().replace(day=1) - datetime.timedelta(days=1)
        _mk = _prev.strftime('%Y-%m')
        for _u in q("SELECT * FROM users WHERE active=1 AND COALESCE(salary,0)>0"):
            if q("SELECT 1 FROM salary_paid WHERE user_id=? AND month=?", (_u['id'], _mk), one=True):
                continue
            try:
                _due = datetime.date(_prev.year, _prev.month, min(28, int(_u['salary_day'] or 1)))
            except Exception:
                _due = _prev
            if (DB.today() - _due).days < 3:
                continue
            _mark = 'مرتب متأخر: %s' % _u['name']
            if not q("SELECT id FROM alerts WHERE title=? AND substr(ts,1,10)=?", (_mark, today), one=True):
                ex("""INSERT INTO alerts(ts,kind,severity,title,body,seen,ref) VALUES(?,?,?,?,?,0,?)""",
                   (_now(), 'salary_due', 'mid', _mark,
                    'مرتب %s لشهر %s لسه ما اتسجلش صرف — افتح كشف المرتب واعتمده'
                    % (_u['name'], _month_label(_mk)), str(_u['id'])))
    except Exception:
        pass
    try:
        if setting('next_visit_remind') != '0':
            _tom = DB.iso(DB.today() + datetime.timedelta(days=1))
            for _r in q("""SELECT s.id, s.time, p.name pname, p.phone pphone, sv.name sname
                           FROM sessions s JOIN patients p ON p.id=s.patient_id
                           LEFT JOIN services sv ON sv.id=s.service_id
                           WHERE s.next_visit_at=?""", (_tom,)):
                _mark = 'موعد بكرة: %s' % _r['pname']
                if q("SELECT id FROM alerts WHERE title=? AND substr(ts,1,10)=?", (_mark, today), one=True):
                    continue
                ex("""INSERT INTO alerts(ts,kind,severity,title,body,seen,ref) VALUES(?,?,?,?,?,0,?)""",
                   (_now(), 'next_visit', 'mid', _mark,
                    '%s — الجلسة الجاية بكرة. أرسلي واتساب تذكير على %s'
                    % (_r['sname'] or '', _r['pphone'] or ''), str(_r['id'])))
    except Exception:
        pass


# ---------------- حزمة الموظفين: مرتب / حضور / إجازات / سلف ----------------

def _mkey(d=None):
    d = d or DB.today()
    return d.strftime('%Y-%m')


def _hm(t):
    try:
        h, m = [int(x) for x in (t or '').split(':')[:2]]
        return h * 60 + m
    except Exception:
        return None


def user_day_hours(u):
    """ساعات يوم العمل الرسمية للموظف (من كام لكام، بفترة تانية لو موجودة)."""
    a, b = _hm(u['work_from']), _hm(u['work_to'])
    tot = (b - a) if (a is not None and b is not None and b > a) else 0
    a2, b2 = _hm(u['work_from2']), _hm(u['work_to2'])
    if a2 is not None and b2 is not None and b2 > a2:
        tot += b2 - a2
    return tot / 60.0


def user_work_days(u):
    try:
        return [int(d) for d in (u['work_days'] or '').split(',') if str(d).strip().isdigit()]
    except Exception:
        return []


def user_attendance(uid, start, end):
    """حضور الموظف في فترة: أيام + ساعات فعلية + أيام اعتذار + الساعات الرسمية المتوقعة."""
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    out = {'rows': [], 'days': 0, 'hours': 0.0, 'excused': 0, 'expected': 0.0, 'late': 0}
    if not u:
        return out
    rows = q("SELECT * FROM attendance WHERE user_id=? AND day>=? AND day<=? ORDER BY day DESC",
             (uid, start, end))
    for a in rows:
        h = 0.0
        try:
            if a['in_at'] and a['out_at']:
                d1 = datetime.datetime.fromisoformat(a['in_at'][:16])
                d2 = datetime.datetime.fromisoformat(a['out_at'][:16])
                h = max(0.0, (d2 - d1).total_seconds() / 3600.0)
        except Exception:
            h = 0.0
        d = dict(a)
        d['hours'] = round(h, 2)
        out['rows'].append(d)
        if a['excused']:
            out['excused'] += 1
        else:
            out['days'] += 1
            out['hours'] += h
        out['late'] += int(a['late_min'] or 0)
    wd, dh = user_work_days(u), user_day_hours(u)
    if wd and dh:
        try:
            d0 = datetime.date.fromisoformat(start)
            d1 = datetime.date.fromisoformat(end)
            n = 0
            while d0 <= d1:
                if d0.weekday() in wd:
                    n += 1
                d0 += datetime.timedelta(days=1)
            out['expected'] = round(n * dh, 2)
        except Exception:
            pass
    out['hours'] = round(out['hours'], 2)
    return out


@app.route('/hr/<int:uid>/hours', methods=['POST'])
def user_hours_save(uid):
    """ساعات عمل الموظف: الأيام + من كام لكام."""
    me = g.get('user') or {}
    if me.get('role') not in ('manager', 'secretary'):
        abort(403)
    row = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not row:
        abort(404)
    save_work(uid, request.form)
    log_action('تعديل', 'ساعات عمل %s' % row['name'])
    flash('تم حفظ ساعات العمل', 'ok')
    return redirect(request.form.get('next') or ('/users/%d' % uid))


def _leave_days_in(month, lv):
    """عدد أيام الإجازة الفعلية اللي واقعة جوه شهر معيّن."""
    n = 0
    for l in lv:
        try:
            d0 = datetime.date.fromisoformat(l['from_date'])
            d1 = datetime.date.fromisoformat(l['to_date'] or l['from_date'])
        except Exception:
            continue
        if d1 < d0:
            d0, d1 = d1, d0
        while d0 <= d1:
            if d0.strftime('%Y-%m') == month:
                n += 1
            d0 += datetime.timedelta(days=1)
    return n


def _expected_days(u, month):
    """أيام العمل المتوقعة في الشهر حسب أيام عمل الموظف."""
    try:
        y, mm = [int(x) for x in month.split('-')]
    except Exception:
        return 0
    wd = user_work_days(u)
    if not wd:
        return 0
    n = 0
    d = datetime.date(y, mm, 1)
    while d.month == mm:
        if d.weekday() in wd:
            n += 1
        d += datetime.timedelta(days=1)
    return n


def hr_calc(u, month):
    """كل حسابات مرتب شهر واحد لموظف: حضور، تأخير، غياب، إجازات، سلف، خصومات، الصافي."""
    _ua = user_attendance(u['id'], month + '-01', month + '-31')
    att = q("SELECT * FROM attendance WHERE user_id=? AND substr(day,1,7)=?", (u['id'], month))
    late = sum(int(a['late_min'] or 0) for a in att)
    days = len({a['day'] for a in att if not a['excused']})
    excused = len({a['day'] for a in att if a['excused']})
    lv = q("""SELECT * FROM leaves WHERE user_id=?
              AND (substr(from_date,1,7)=? OR substr(to_date,1,7)=?)""", (u['id'], month, month))
    leave_days = _leave_days_in(month, lv)
    adv = float(q("""SELECT COALESCE(SUM(amount),0) v FROM advances
                     WHERE user_id=? AND kind='سلفة' AND substr(day,1,7)=?""",
                  (u['id'], month), one=True)['v'] or 0)
    ded = float(q("""SELECT COALESCE(SUM(amount),0) v FROM advances
                     WHERE user_id=? AND kind='خصم' AND substr(day,1,7)=?""",
                  (u['id'], month), one=True)['v'] or 0)
    salary = float(u['salary'] or 0)
    grace = int(fnum(setting('hr_grace_min'), 10) or 0)
    month_days = float(fnum(setting('hr_month_days'), 30) or 30)
    work_min = (user_day_hours(u) or 8) * 60
    day_value = (salary / month_days) if salary else 0.0
    late_charged = sum(max(0, int(a['late_min'] or 0) - grace) for a in att if not a['excused'])
    late_ded = round(late_charged / work_min * day_value, 2) if setting('hr_deduct_late') != '0' else 0.0
    expected_days = _expected_days(u, month)
    absent_days = max(0, expected_days - days - leave_days - excused) if expected_days else 0
    absence_ded = round(absent_days * day_value, 2) if setting('hr_deduct_absence') != '0' else 0.0
    if salary:
        late_ded = min(late_ded, salary)
        absence_ded = min(absence_ded, salary)
    net = round(salary - adv - ded - late_ded - absence_ded, 2)
    try:
        quota = int(u['leave_quota'] or 21)
    except Exception:
        quota = 21
    year = (month or '')[:4]
    yl = q("""SELECT * FROM leaves WHERE user_id=?
              AND (substr(from_date,1,4)=? OR substr(to_date,1,4)=?)""", (u['id'], year, year))
    leave_used = 0
    for l in yl:
        try:
            d0 = datetime.date.fromisoformat(l['from_date'])
            d1 = datetime.date.fromisoformat(l['to_date'] or l['from_date'])
        except Exception:
            continue
        if d1 < d0:
            d0, d1 = d1, d0
        leave_used += (d1 - d0).days + 1
    paid_row = q("SELECT * FROM salary_paid WHERE user_id=? AND month=?", (u['id'], month), one=True)
    return {'u': u, 'days': days, 'late': late, 'leaves': lv, 'adv': adv, 'ded': ded,
            'salary': salary, 'net': net, 'hours': _ua['hours'], 'expected': _ua['expected'],
            'excused': excused, 'late_ded': late_ded, 'late_charged': late_charged,
            'absence_ded': absence_ded, 'absent_days': absent_days,
            'expected_days': expected_days, 'leave_days': leave_days,
            'leave_used': leave_used, 'quota': quota, 'leave_left': quota - leave_used,
            'paid': paid_row, 'net_basic': round(salary - adv - ded, 2)}


def hr_rows(month=None):
    month = month or _mkey()
    return [hr_calc(u, month) for u in q("SELECT * FROM users ORDER BY active DESC, role, id")]


# ---------------- مواعيد فاتت من غير حضور ----------------

@app.route('/missed')
def missed_appts():
    rows = q("""SELECT a.*, p.name pname, p.phone pphone, p.id pid2, sv.name sname, d.name dname
                FROM appointments a LEFT JOIN patients p ON p.id=a.patient_id
                LEFT JOIN services sv ON sv.id=a.service_id LEFT JOIN doctors d ON d.id=a.doctor_id
                WHERE a.date < ? AND a.status IN ('confirmed','arrived','booked')
                ORDER BY a.date DESC, a.time DESC LIMIT 200""", (DB.iso(DB.today()),))
    out = []
    for r in rows:
        r = dict(r)
        if r.get('pphone'):
            txt = ('أهلاً %s 🌸 فاتك موعد %s يوم %s. تحبي نحجزلك موعد تاني؟ — %s'
                   % (r['pname'], r['sname'] or '', DB.day_ar(r['date']), setting('center_name')))
            r['wa'] = 'https://wa.me/%s?text=%s' % (wa_number(r['pphone']), quote(txt))
        out.append(r)
    return render_template('missed.html', active='المواعيد', rows=out,
                           wa_number=wa_number, center=setting('center_name'))


# ---------------- شاشة انتظار العيادة ----------------

@app.route('/screen')
def waiting_screen():
    rows = q("""SELECT a.id, a.time, a.status, p.name pname, d.name dname, sv.name sname
                FROM appointments a LEFT JOIN patients p ON p.id=a.patient_id
                LEFT JOIN doctors d ON d.id=a.doctor_id LEFT JOIN services sv ON sv.id=a.service_id
                WHERE a.date=? AND a.status IN ('arrived','in_session','confirmed')
                ORDER BY CASE a.status WHEN 'in_session' THEN 0 WHEN 'arrived' THEN 1 ELSE 2 END,
                         a.time, a.id""", (DB.iso(DB.today()),))
    cur = next((r for r in rows if r['status'] == 'in_session'), None)
    waiting = [r for r in rows if r['status'] == 'arrived']
    nxt = waiting[0] if waiting else None
    return render_template('screen.html', cur=cur, nxt=nxt, waiting=waiting, rows=rows,
                           brand=setting('center_name'), logo_file=setting('logo_file'))


# ---------------- بحث موحّد ----------------

@app.route('/search')
def unified_search():
    t = (request.args.get('q') or '').strip()
    res = {'patients': [], 'appts': [], 'term': t}
    if t:
        like = '%' + t + '%'
        num = ''.join(ch for ch in t if ch.isdigit())
        res['patients'] = q("""SELECT id, name, code, phone, category FROM patients
                               WHERE name LIKE ? OR code LIKE ? OR REPLACE(REPLACE(phone,' ',''),'-','') LIKE ?
                               ORDER BY id DESC LIMIT 12""", (like, like, '%' + (num or t) + '%'))
        res['appts'] = q("""SELECT a.id, a.date, a.time, a.status, p.name pname, sv.name sname
                            FROM appointments a LEFT JOIN patients p ON p.id=a.patient_id
                            LEFT JOIN services sv ON sv.id=a.service_id
                            WHERE p.name LIKE ? OR p.code LIKE ? OR p.phone LIKE ?
                            ORDER BY a.date DESC, a.time DESC LIMIT 10""", (like, like, like))
    return render_template('search.html', active='', res=res)


@app.route('/hr')
def hr_page():
    month = request.args.get('m') or _mkey()
    rows = hr_rows(month)
    tab = (request.args.get('t') or 'doctors').strip()
    if tab not in ('doctors', 'staff', 'admin', 'other', 'all'):
        tab = 'doctors'
    docs = [r for r in rows if (r['u']['role'] or '') == 'doctor']
    admin = [r for r in rows if (r['u']['role'] or '') in ('manager', 'secretary')]
    other = [r for r in rows if (r['u']['role'] or '') not in ('doctor', 'manager', 'secretary')]
    staff = admin + other
    shown = {'doctors': docs, 'staff': staff, 'admin': admin, 'other': other, 'all': rows}.get(tab, docs)

    def _agg(rs):
        return {'n': len(rs), 'salary': sum(r['salary'] for r in rs),
                'net': sum(r['net'] for r in rs), 'adv': sum(r['adv'] for r in rs),
                'ded': sum(r['ded'] for r in rs), 'late': sum(r['late_ded'] for r in rs),
                'absent': sum(r['absence_ded'] for r in rs),
                'paid': sum(r['net'] for r in rs if r['paid'])}
    return render_template('hr.html', active='الموظفون', rows=shown, month=month,
                           total=sum(r['salary'] for r in rows), label=_month_label(month),
                           tot=_agg(rows), g_docs=_agg(docs), g_staff=_agg(staff),
                           g_admin=_agg(admin), g_other=_agg(other),
                           g_shown=_agg(shown), tab=tab,
                           currency=setting('currency'))


def _month_label(m):
    try:
        y, mm = m.split('-')
        return '%s %s' % (DB.MONTHS[int(mm) - 1], y)
    except Exception:
        return m


@app.route('/hr/attendance')
def hr_attendance_page():
    """لوحة حضور الموظفين: اليوم + شبكة الشهر."""
    month = request.args.get('m') or _mkey()
    day = request.args.get('d') or DB.iso(DB.today())
    try:
        y, mm = [int(x) for x in month.split('-')]
    except Exception:
        y, mm = DB.today().year, DB.today().month
    ndays = calendar.monthrange(y, mm)[1]
    users = q("SELECT * FROM users ORDER BY active DESC, role, id")
    board = []
    for u in users:
        row = q("SELECT * FROM attendance WHERE user_id=? AND day=?", (u['id'], day), one=True)
        lv = q("""SELECT * FROM leaves WHERE user_id=? AND from_date<=? AND COALESCE(to_date,from_date)>=?""",
               (u['id'], day, day), one=True)
        st = 'none'
        if row and row['excused']:
            st = 'excused'
        elif row and row['out_at']:
            st = 'out'
        elif row and row['in_at']:
            st = 'in'
        elif lv:
            st = 'leave'
        board.append({'u': u, 'row': row, 'leave': lv, 'state': st,
                      'late': int((row['late_min'] if row else 0) or 0)})
    grid = []
    for u in users:
        cells = {}
        for a in q("SELECT * FROM attendance WHERE user_id=? AND substr(day,1,7)=?", (u['id'], month)):
            cells[int(a['day'][8:10])] = a
        for l in q("""SELECT * FROM leaves WHERE user_id=?
                      AND (substr(from_date,1,7)=? OR substr(to_date,1,7)=?)""", (u['id'], month, month)):
            try:
                d0 = datetime.date.fromisoformat(l['from_date'])
                d1 = datetime.date.fromisoformat(l['to_date'] or l['from_date'])
            except Exception:
                continue
            if d1 < d0:
                d0, d1 = d1, d0
            while d0 <= d1:
                if d0.strftime('%Y-%m') == month and d0.day not in cells:
                    cells[d0.day] = {'day': DB.iso(d0), 'excused': 1, 'in_at': None,
                                     'out_at': None, 'late_min': 0, 'leave': 1}
                d0 += datetime.timedelta(days=1)
        wd = user_work_days(u)
        days = []
        for i in range(1, ndays + 1):
            dt = datetime.date(y, mm, i)
            days.append({'n': i, 'dow': dt.weekday(), 'work': (not wd) or dt.weekday() in wd,
                         'a': cells.get(i)})
        grid.append({'u': u, 'days': days})
    return render_template('hr_attendance.html', active='الموظفون', board=board, grid=grid,
                           month=month, label=_month_label(month), day=day,
                           day_ar=DB.day_ar(day), today=DB.iso(DB.today()))


@app.route('/hr/attendance.xlsx')
def hr_attendance_xlsx():
    month = request.args.get('m') or _mkey()
    try:
        y, mm = [int(x) for x in month.split('-')]
    except Exception:
        y, mm = DB.today().year, DB.today().month
    ndays = calendar.monthrange(y, mm)[1]
    head = ['الموظف'] + ['%d' % i for i in range(1, ndays + 1)] + ['حضور', 'غياب', 'اعتذار', 'تأخير (د)']
    data = []
    for u in q("SELECT * FROM users ORDER BY active DESC, role, id"):
        cells = {int(a['day'][8:10]): a for a in q(
            "SELECT * FROM attendance WHERE user_id=? AND substr(day,1,7)=?", (u['id'], month))}
        row = [u['name']]
        n_in = n_abs = n_exc = n_late = 0
        wd = user_work_days(u)
        for i in range(1, ndays + 1):
            a = cells.get(i)
            dt = datetime.date(y, mm, i)
            work = (not wd) or dt.weekday() in wd
            if a:
                if a['excused']:
                    row.append('عذر'); n_exc += 1
                elif a['in_at']:
                    row.append('حضر'); n_in += 1; n_late += int(a['late_min'] or 0)
                else:
                    row.append('-')
            elif work and dt <= DB.today():
                row.append('غاب'); n_abs += 1
            else:
                row.append('')
        row += [n_in, n_abs, n_exc, n_late]
        data.append(row)
    body = report_xlsx.grid_xlsx('حضور الموظفين — %s' % _month_label(month), head, data,
                                 center=setting('center_name'))
    resp = make_response(body)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="attendance-%s.xlsx"' % month
    return resp


@app.route('/hr/<int:uid>/payslip')
def hr_payslip_page(uid):
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not u:
        abort(404)
    month = request.args.get('m') or _mkey()
    d = hr_calc(u, month)
    hist = q("""SELECT p.*, u.name FROM salary_paid p JOIN users u ON u.id=p.user_id
                WHERE p.user_id=? ORDER BY p.month DESC LIMIT 12""", (uid,))
    return render_template('hr_payslip.html', active='الموظفون', u=u, d=d, month=month,
                           label=_month_label(month), hist=hist, currency=setting('currency'),
                           today=DB.iso(DB.today()),
                           role_ar={'manager': 'مدير النظام', 'secretary': 'سكرتيرة',
                                    'doctor': 'طبيب/طبيبة'}.get(u['role'], u['role']))


@app.route('/hr/vouchers')
@need_part('users', 'vouchers', 'view')
def hr_vouchers():
    """فواتير صرف المرتبات: قائمة قابلة للفلترة بالشهر والموظف + إجمالي المصروف."""
    month = (request.args.get('m') or '').strip()
    uid = request.args.get('u', type=int) or 0
    where, args = [], []
    if month:
        where.append('p.month=?')
        args.append(month)
    if uid:
        where.append('p.user_id=?')
        args.append(uid)
    wsql = ('WHERE ' + ' AND '.join(where)) if where else ''
    rows = q("""SELECT p.*, u.name uname, u.role urole FROM salary_paid p
                LEFT JOIN users u ON u.id=p.user_id %s ORDER BY p.month DESC, p.id DESC LIMIT 500""" % wsql,
             tuple(args))
    out = [{'id': r['id'], 'name': r['uname'] or '—',
            'role': r['role_ar'] or {'manager': 'مدير النظام', 'secretary': 'سكرتيرة',
                                     'doctor': 'طبيب/طبيبة'}.get(r['urole'], r['urole'] or ''),
            'month': _month_label(r['month']), 'month_key': r['month'],
            'salary': r['salary'] if r['salary'] is not None else r['amount'],
            'deductions': r['deductions'] or 0, 'advances': r['advances'] or 0,
            'net': r['net'] if r['net'] is not None else r['amount'],
            'paid_at': ar_ts(r['paid_at']), 'by': r['by_name'] or '—',
            'method': r['method'] or '—', 'note': r['note'] or ''} for r in rows]
    return render_template('hr_vouchers.html', active='الموظفون', rows=out, n=len(out),
                           total=sum(float(r['net'] or 0) for r in out),
                           month=month, uid=uid,
                           users=q("SELECT id, name FROM users ORDER BY name"),
                           months=[r['month'] for r in q("SELECT DISTINCT month FROM salary_paid ORDER BY month DESC")],
                           currency=setting('currency'))


@app.route('/hr/voucher/<int:vid>.pdf')
@need_part('users', 'vouchers', 'view')
def hr_voucher_pdf(vid):
    p = q("""SELECT p.*, u.name uname, u.role urole FROM salary_paid p
             LEFT JOIN users u ON u.id=p.user_id WHERE p.id=?""", (vid,), one=True)
    if not p:
        abort(404)
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/hr/vouchers')
    d = {'no': p['id'], 'name': p['uname'] or '', 'role': p['role_ar'] or '',
         'month_label': _month_label(p['month']), 'paid_at': ar_ts(p['paid_at']),
         'by': p['by_name'] or '', 'method': p['method'] or '—',
         'salary': p['salary'] if p['salary'] is not None else p['amount'],
         'deductions': p['deductions'] or 0, 'advances': p['advances'] or 0,
         'net': p['net'] if p['net'] is not None else p['amount'], 'note': p['note'] or ''}
    return _pdf_resp(report_pdf.build_salary_voucher(d, center_name=setting('center_name'),
                                                     currency=setting('currency'),
                                                     logo_path=report_logo()),
                     'salary-voucher-%d.pdf' % p['id'])


@app.route('/hr/<int:uid>/paid', methods=['POST'])
def hr_paid(uid):
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not u:
        abort(404)
    month = request.form.get('m') or _mkey()
    d = hr_calc(u, month)
    amount = fnum(request.form.get('amount'), d['net'])
    note = (request.form.get('note') or '').strip()
    mark = '[salary:%d:%s]' % (uid, month)
    _was = q("SELECT * FROM salary_paid WHERE user_id=? AND month=?", (uid, month), one=True)
    _role_ar = {'manager': 'مدير النظام', 'secretary': 'سكرتيرة', 'doctor': 'طبيب/طبيبة'}.get(u['role'], u['role'])
    ex("""INSERT INTO salary_paid(user_id,month,amount,paid_at,by_name,note,method,salary,deductions,advances,net,role_ar)
          VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
          ON CONFLICT(user_id,month) DO UPDATE SET amount=excluded.amount, paid_at=excluded.paid_at,
          by_name=excluded.by_name, note=excluded.note, method=excluded.method, salary=excluded.salary,
          deductions=excluded.deductions, advances=excluded.advances, net=excluded.net, role_ar=excluded.role_ar""",
       (uid, month, amount, _now(), (g.get('user') or {}).get('name') or '', note,
        (request.form.get('method') or 'كاش'), d.get('salary'), round((d.get('late_ded') or 0) + (d.get('absence_ded') or 0) + (d.get('ded') or 0), 2),
        d.get('adv'), d.get('net'), _role_ar))
    if not q("SELECT id FROM expenses WHERE note LIKE ?", ('%' + mark + '%',), one=True):
        ex("""INSERT INTO expenses(date,category,amount,note,paid_by,created_by,created_at)
              VALUES(?,?,?,?,?,?,?)""",
           (DB.iso(DB.today()), 'مرتبات', amount,
            'مرتب %s — %s %s' % (u['name'], _month_label(month), mark),
            (g.get('user') or {}).get('name') or 'النظام', (g.get('user') or {}).get('name') or 'النظام',
            _now()))
    log_action('صرف', 'مرتب %s — %s بمبلغ %s' % (u['name'], _month_label(month), amount))
    if _was:
        flash('تنبيه: مرتب %s لشهر %s كان متسجل صرف بالفعل — تم تحديث الفاتورة بالأرقام الجديدة'
              % (u['name'], _month_label(month)), 'err')
    else:
        flash('اتسجل صرف مرتب %s لشهر %s' % (u['name'], _month_label(month)), 'ok')
    return redirect(request.form.get('next') or ('/hr/%d/payslip?m=%s' % (uid, month)))


@app.route('/hr/<int:uid>/paid/undo', methods=['POST'])
def hr_paid_undo(uid):
    month = request.form.get('m') or _mkey()
    ex("DELETE FROM salary_paid WHERE user_id=? AND month=?", (uid, month))
    mark = '[salary:%d:%s]' % (uid, month)
    row = q("SELECT id FROM expenses WHERE note LIKE ?", ('%' + mark + '%',), one=True)
    if row:
        ex("DELETE FROM expenses WHERE id=?", (row['id'],))
    flash('اتلغى تسجيل الصرف', 'ok')
    return redirect('/hr/%d/payslip?m=%s' % (uid, month))


@app.route('/hr/<int:uid>/quota', methods=['POST'])
def hr_quota(uid):
    try:
        n = max(0, min(365, int(fnum(request.form.get('leave_quota'), 21))))
    except Exception:
        n = 21
    ex("UPDATE users SET leave_quota=? WHERE id=?", (n, uid))
    flash('تم حفظ رصيد الإجازات', 'ok')
    return redirect(request.form.get('next') or ('/hr/%d/payslip' % uid))


@app.route('/hr/leave/<int:lid>/delete', methods=['POST'])
def hr_leave_delete(lid):
    row = q("SELECT * FROM leaves WHERE id=?", (lid,), one=True)
    if row:
        ex("DELETE FROM leaves WHERE id=?", (lid,))
        flash('اتحذفت الإجازة', 'ok')
    return redirect(request.form.get('next') or ('/users/%d' % (row['user_id'] if row else 0)))


@app.route('/hr/advance/<int:aid>/delete', methods=['POST'])
def hr_advance_delete(aid):
    row = q("SELECT * FROM advances WHERE id=?", (aid,), one=True)
    if row:
        ex("DELETE FROM advances WHERE id=?", (aid,))
        flash('اتحذفت الحركة', 'ok')
    return redirect(request.form.get('next') or ('/users/%d' % (row['user_id'] if row else 0)))


@app.route('/hr/<int:uid>/salary', methods=['POST'])
@need_part('users', 'pay', 'add')
def hr_salary(uid):
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not u:
        abort(404)
    new = fnum(request.form.get('salary'), 0)
    day = int(fnum(request.form.get('salary_day'), 1) or 1)
    if float(u['salary'] or 0) != new:
        log_price(field='مرتب: ' + u['name'], old=u['salary'], new=new)
    ex("UPDATE users SET salary=?, salary_day=?, salary_note=?, salary_as_expense=? WHERE id=?",
       (new, max(1, min(28, day)), request.form.get('salary_note') or '',
        1 if request.form.get('salary_as_expense') else 0, uid))
    log_action('تعديل', 'مرتب %s → %s' % (u['name'], new))
    flash('تم حفظ المرتب', 'ok')
    return redirect(request.form.get('next') or '/hr')


@app.route('/hr/<int:uid>/attendance', methods=['POST'])
@need_part('users', 'attendance', 'edit')
def hr_attendance(uid):
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not u:
        abort(404)
    day = request.form.get('day') or DB.iso(DB.today())
    now = datetime.datetime.now()
    row = q("SELECT * FROM attendance WHERE user_id=? AND day=?", (uid, day), one=True)
    act = request.form.get('act') or 'in'
    if act == 'excuse':
        reason = (request.form.get('reason') or '').strip()
        if not reason:
            flash('لازم تكتب سبب الاعتذار', 'err')
            return redirect(request.form.get('next') or ('/users/%d' % uid))
        if row:
            ex("UPDATE attendance SET excused=1, reason=? WHERE id=?", (reason, row['id']))
        else:
            ex("INSERT INTO attendance(user_id,day,excused,reason,created_at) VALUES(?,?,?,?,?)",
               (uid, day, 1, reason, now.isoformat(timespec='minutes')))
        log_action('إضافة', 'اعتذار %s — %s' % (u['name'], reason))
        flash('اتسجل الاعتذار', 'ok')
        return redirect(request.form.get('next') or ('/users/%d' % uid))
    if act == 'in':
        late = 0
        if u['work_from']:
            try:
                h, m2 = [int(x) for x in u['work_from'].split(':')[:2]]
                due = now.replace(hour=h, minute=m2, second=0, microsecond=0)
                late = max(0, int((now - due).total_seconds() // 60))
            except Exception:
                late = 0
        if row:
            ex("UPDATE attendance SET in_at=?, late_min=?, excused=0, reason='' WHERE id=?",
               (now.isoformat(timespec='minutes'), late, row['id']))
        else:
            ex("""INSERT INTO attendance(user_id,day,in_at,late_min,created_at) VALUES(?,?,?,?,?)""",
               (uid, day, now.isoformat(timespec='minutes'), late, now.isoformat(timespec='minutes')))
        log_action('إضافة', 'حضور %s%s' % (u['name'], (' (تأخير %d د)' % late) if late else ''))
    else:
        if row:
            ex("UPDATE attendance SET out_at=? WHERE id=?", (now.isoformat(timespec='minutes'), row['id']))
            log_action('تعديل', 'انصراف %s' % u['name'])
    flash('تم التسجيل', 'ok')
    return redirect(request.form.get('next') or ('/users/%d' % uid))


@app.route('/hr/<int:uid>/leave', methods=['POST'])
def hr_leave(uid):
    f = request.form
    ex("""INSERT INTO leaves(user_id,kind,from_date,to_date,note,created_by,created_at)
          VALUES(?,?,?,?,?,?,?)""",
       (uid, f.get('kind') or 'إجازة', f.get('from_date') or DB.iso(DB.today()),
        f.get('to_date') or f.get('from_date') or DB.iso(DB.today()), f.get('note') or '',
        (g.get('user') or {}).get('name') or '', datetime.datetime.now().isoformat(timespec='minutes')))
    log_action('إضافة', 'إجازة/إذن لموظف #%d' % uid)
    flash('تم تسجيل الإجازة', 'ok')
    return redirect('/users/%d' % uid)


@app.route('/hr/<int:uid>/advance', methods=['POST'])
def hr_advance(uid):
    f = request.form
    ex("""INSERT INTO advances(user_id,kind,day,amount,reason,created_by,created_at)
          VALUES(?,?,?,?,?,?,?)""",
       (uid, f.get('kind') or 'سلفة', f.get('day') or DB.iso(DB.today()),
        fnum(f.get('amount'), 0), f.get('reason') or '',
        (g.get('user') or {}).get('name') or '', datetime.datetime.now().isoformat(timespec='minutes')))
    log_action('إضافة', '%s لموظف #%d بمبلغ %s' % (f.get('kind') or 'سلفة', uid, f.get('amount')))
    flash('تم التسجيل', 'ok')
    return redirect('/users/%d' % uid)


@app.route('/hr/<int:uid>/payslip.pdf')
def hr_payslip_pdf(uid):
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not u:
        abort(404)
    month = request.args.get('m') or _mkey()
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/hr')
    d = [r for r in hr_rows(month) if r['u']['id'] == uid][0]
    data = {'name': u['name'], 'role': {'manager': 'مدير النظام', 'secretary': 'سكرتيرة', 'doctor': 'طبيب/طبيبة'}.get(u['role'], u['role']),
            'month': _month_label(month), 'salary': d['salary'], 'days': d['days'], 'late': d['late'],
            'leaves': len(d['leaves']), 'adv': d['adv'], 'ded': d['ded'], 'net': d['net'],
            'phone': u['phone'] or '', 'note': u['salary_note'] or '',
            'day': u['salary_day'] or 1,
            'late_ded': d['late_ded'], 'absence_ded': d['absence_ded'],
            'absent_days': d['absent_days'], 'leave_days': d['leave_days'],
            'expected_days': d['expected_days'],
            'paid_at': (d['paid']['paid_at'] if d['paid'] else '')}
    return _pdf_resp(report_pdf.build_payslip(data, center_name=setting('center_name'),
                                              currency=setting('currency'), logo_path=report_logo()),
                     'payslip-%s-%s.pdf' % (uid, month))


@app.route('/hr/<int:uid>/payslip.xlsx')
def hr_payslip_xlsx(uid):
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not u:
        abort(404)
    month = request.args.get('m') or _mkey()
    d = [r for r in hr_rows(month) if r['u']['id'] == uid][0]
    data = {'name': u['name'], 'month': _month_label(month), 'salary': d['salary'],
            'days': d['days'], 'late': d['late'], 'leaves': len(d['leaves']),
            'adv': d['adv'], 'ded': d['ded'], 'net': d['net'],
            'late_ded': d['late_ded'], 'absence_ded': d['absence_ded'],
            'absent_days': d['absent_days'], 'leave_days': d['leave_days']}
    body = report_xlsx.payslip_xlsx(data, center=setting('center_name'))
    resp = make_response(body)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="payslip-%s-%s.xlsx"' % (uid, month)
    return resp


@app.route('/hr.pdf')
def hr_pdf():
    month = request.args.get('m') or _mkey()
    rows = hr_rows(month)
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/hr')
    data = [{'name': r['u']['name'], 'salary': r['salary'], 'day': r['u']['salary_day'] or 1,
             'net': r['net'], 'days': r['days'], 'late': r['late'],
             'adv': r['adv'], 'ded': r['ded'], 'late_ded': r['late_ded'],
             'absence_ded': r['absence_ded']} for r in rows]
    return _pdf_resp(report_pdf.build_salaries(data, month_label=_month_label(month),
                                               center_name=setting('center_name'),
                                               currency=setting('currency'), logo_path=report_logo()),
                     'salaries-%s.pdf' % month)


@app.route('/hr.xlsx')
def hr_xlsx():
    month = request.args.get('m') or _mkey()
    rows = [{'name': r['u']['name'], 'salary': r['salary'], 'day': r['u']['salary_day'] or 1,
             'days': r['days'], 'late': r['late'], 'adv': r['adv'], 'ded': r['ded'], 'net': r['net'],
             'late_ded': r['late_ded'], 'absence_ded': r['absence_ded']}
            for r in hr_rows(month)]
    body = report_xlsx.salaries_xlsx(rows, month_label=_month_label(month), center=setting('center_name'))
    resp = make_response(body)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="salaries-%s.xlsx"' % month
    return resp


@app.route('/users/new', methods=['POST'])
def user_new():
    f = request.form
    back = f.get('next') or '/settings'
    un = (f.get('username') or '').strip()
    if not un:
        flash('اسم المستخدم مطلوب', 'err')
        return redirect(back)
    if q("SELECT id FROM users WHERE username=?", (un,), one=True):
        flash('اسم المستخدم مستعمل بالفعل', 'err')
        return redirect(back)
    ex("""INSERT INTO users(username,password_hash,name,role,doctor_id,center_id,active,pin)
          VALUES(?,?,?,?,?,?,1,?)""",
       (un, generate_password_hash(f.get('password') or '1234'), f.get('name') or un,
        f.get('role') or 'secretary', f.get('doctor_id') or None, f.get('center_id') or None,
        (f.get('pin') or '').strip() or None))
    _nu = q("SELECT id, role FROM users WHERE username=?", (un,), one=True)
    if _nu:
        seed_user_perms(_nu['id'], _nu['role'])
    log_action('مستخدمين', 'إضافة حساب: %s (%s)' % (f.get('name') or un, ROLE_LABELS.get(f.get('role') or 'secretary', '')))
    flash('تم إضافة المستخدم', 'ok')
    return redirect(back)


@app.route('/users/<int:uid>/save', methods=['POST'])
def user_save(uid):
    f = request.form
    back = f.get('next') or '/settings'
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not u:
        abort(404)
    me = (g.get('user') or {})
    _role = f.get('role') or u['role']
    _active = 1 if f.get('active') else 0
    # حماية من قفل النظام: لا يمكن لأحد أن يزيل دور المدير عن نفسه أو يوقف حسابه
    if me.get('id') == uid and me.get('role') == 'manager' and (_role != 'manager' or not _active):
        flash('مش ممكن تشيل صلاحية المدير عن نفسك أو توقف حسابك — خلّي مدير تاني يعملها', 'err')
        return redirect(back)
    if u['role'] == 'manager' and (_role != 'manager' or not _active) and _last_active_manager(uid):
        flash('ده آخر حساب مدير نشط — لازم يفضل مدير واحد على الأقل', 'err')
        return redirect(back)
    ex("UPDATE users SET name=?, role=?, doctor_id=?, center_id=?, active=?, pin=?, phone=?, address=? WHERE id=?",
       (f.get('name') or u['name'], f.get('role') or u['role'], f.get('doctor_id') or None,
        f.get('center_id') or None, 1 if f.get('active') else 0, (f.get('pin') or '').strip() or u['pin'],
        (f.get('phone') or '').strip(), (f.get('address') or '').strip(), uid))
    if (f.get('password') or '').strip():
        ex("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(f['password'].strip()), uid))
    save_work(uid, f)
    if _role != u['role']:
        log_action('مستخدمين', 'تغيير دور %s إلى %s' % (u['name'], ROLE_LABELS.get(_role, _role)))
    flash('تم تحديث بيانات %s' % (f.get('name') or u['name']), 'ok')
    return redirect(back)


@app.route('/users/<int:uid>/delete', methods=['POST'])
def user_delete(uid):
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not u:
        abort(404)
    me = (g.get('user') or {}).get('id')
    if me == uid:
        flash('مش ممكن تمسح الحساب اللي انت داخل بيه', 'err')
        return redirect('/settings')
    if u['role'] == 'manager' and _cnt('users', "role='manager' AND active=1", ()) <= 1:
        flash('مش ممكن تمسح آخر حساب مدير', 'err')
        return redirect('/settings')
    ex("DELETE FROM users WHERE id=?", (uid,))
    log_action('مستخدمين', 'حذف حساب: %s' % u['name'])
    flash('تم حذف المستخدم', 'ok')
    return redirect('/settings')


@app.route('/inventory/item/new', methods=['POST'])
def inventory_item_new():
    f = request.form
    name = (f.get('name') or '').strip()
    if not name:
        flash('اسم الصنف مطلوب', 'err')
        return redirect('/inventory')
    ex("INSERT INTO consumables(name,category,unit,qty,min_qty,unit_cost) VALUES(?,?,?,?,?,?)",
       (name, f.get('category') or 'عام', f.get('unit') or 'قطعة', fnum(f.get('qty'), 0),
        fnum(f.get('min_qty'), 0), fnum(f.get('unit_cost'), 0)))
    flash('تم إضافة الصنف', 'ok')
    return redirect('/inventory')


@app.route('/inventory/item/<int:iid>/save', methods=['POST'])
def inventory_item_save(iid):
    f = request.form
    it = q("SELECT * FROM consumables WHERE id=?", (iid,), one=True)
    if not it:
        abort(404)
    _new_cost = fnum(f.get('unit_cost'), it['unit_cost'])
    _new_min = fnum(f.get('min_qty'), it['min_qty'])
    log_price(consumable_id=iid, field='سعر الوحدة', old=it['unit_cost'], new=_new_cost)
    log_price(consumable_id=iid, field='حد التنبيه', old=it['min_qty'], new=_new_min)
    _new_qty = fnum(f.get('qty'), it['qty'])
    if abs(float(_new_qty or 0) - float(it['qty'] or 0)) > 0.0001:
        log_price(consumable_id=iid, field='الكمية المتاحة', old=it['qty'], new=_new_qty)
    _new_cp = fnum(f.get('consumer_price'), it['consumer_price'] if 'consumer_price' in it.keys() else 0)
    if _new_cp:
        log_price(consumable_id=iid, field='سعر المستهلك', old=(it['consumer_price'] if 'consumer_price' in it.keys() else 0), new=_new_cp)
    ex("""UPDATE consumables SET name=?, category=?, unit=?, qty=?, min_qty=?, unit_cost=?, consumer_price=?
          WHERE id=?""",
       (f.get('name') or it['name'], f.get('category') or it['category'], f.get('unit') or it['unit'],
        _new_qty, _new_min, _new_cost, _new_cp, iid))
    flash('تم تحديث الصنف', 'ok')
    return redirect('/inventory')


@app.route('/inventory/item/<int:iid>/delete', methods=['POST'])
def inventory_item_delete(iid):
    it = q("SELECT * FROM consumables WHERE id=?", (iid,), one=True)
    if not it:
        abort(404)
    used = (_cnt('service_items', 'consumable_id=?', (iid,)) + _cnt('session_items', 'consumable_id=?', (iid,)) +
            _cnt('stock_moves', 'consumable_id=?', (iid,)))
    if used:
        flash('مش ممكن يتحذف: مستخدم في %d خدمة/جلسة/حركة مخزون' % used, 'err')
        return redirect('/inventory')
    ex("DELETE FROM consumables WHERE id=?", (iid,))
    flash('تم حذف الصنف', 'ok')
    return redirect('/inventory')


@app.route('/offers/<int:oid>/save', methods=['POST'])
def offer_save(oid):
    f = request.form
    o = q("SELECT * FROM offers WHERE id=?", (oid,), one=True)
    if not o:
        abort(404)
    ex("""UPDATE offers SET title=?, service_id=?, from_date=?, to_date=?, status=?, discount=?, note=?, percent=?
          WHERE id=?""",
       (f.get('title') or o['title'], f.get('service_id') or None, f.get('from_date') or o['from_date'],
        f.get('to_date') or o['to_date'], f.get('status') or o['status'], f.get('discount', ''),
        f.get('note', ''), int(fnum(f.get('percent'), o['percent'] or 0)), oid))
    flash('تم تحديث العرض', 'ok')
    return redirect('/offers')


@app.route('/offers/<int:oid>/delete', methods=['POST'])
def offer_delete(oid):
    ex("DELETE FROM offers WHERE id=?", (oid,))
    flash('تم حذف العرض', 'ok')
    return redirect('/offers')


@app.route('/packages/new', methods=['POST'])
def package_new():
    f = request.form
    pid = f.get('patient_id', type=int)
    sid = f.get('service_id', type=int)
    if not pid or not sid:
        flash('اختاري المريضة والخدمة', 'err')
        return redirect('/packages')
    total = int(fnum(f.get('total'), 0))
    if total <= 0:
        flash('عدد الجلسات لازم يكون أكبر من صفر', 'err')
        return redirect('/packages')
    svc = q("SELECT * FROM services WHERE id=?", (sid,), one=True)
    price = fnum(f.get('price'), (svc['price'] if svc else 0) * total)
    ex("""INSERT INTO packages(patient_id,service_id,name,total,used,price,started_at,active,interval_days,doctor_id)
          VALUES(?,?,?,?,0,?,?,1,?,?)""",
       (pid, sid, f.get('name') or ('باقة ' + (svc['name'] if svc else '')), total, price,
        DB.iso(DB.today()), int(fnum(f.get('interval_days'), 21)), f.get('doctor_id') or None))
    _iv = int(fnum(f.get('interval_days'), 21)) or 21
    _pk = q("SELECT * FROM packages ORDER BY id DESC LIMIT 1", one=True)
    if _pk:
        ex("UPDATE packages SET next_date=? WHERE id=?",
           (DB.iso(DB.today() + datetime.timedelta(days=_iv)), _pk['id']))
    flash('تم إضافة الباقة — الجلسة القادمة بعد %d يوم' % _iv, 'ok')
    return redirect('/packages')


@app.route('/packages/<int:pkid>/save', methods=['POST'])
def package_save(pkid):
    f = request.form
    pk = q("SELECT * FROM packages WHERE id=?", (pkid,), one=True)
    if not pk:
        abort(404)
    ex("UPDATE packages SET name=?, total=?, used=?, price=?, active=?, interval_days=? WHERE id=?",
       (f.get('name') or pk['name'], int(fnum(f.get('total'), pk['total'])),
        int(fnum(f.get('used'), pk['used'])), fnum(f.get('price'), pk['price']),
        1 if f.get('active') else 0, int(fnum(f.get('interval_days'), pk['interval_days'] or 21)), pkid))
    flash('تم تحديث الباقة', 'ok')
    return redirect('/packages')


@app.route('/packages/<int:pkid>/delete', methods=['POST'])
def package_delete(pkid):
    ex("DELETE FROM packages WHERE id=?", (pkid,))
    flash('تم حذف الباقة', 'ok')
    return redirect('/packages')


@app.route('/messages/new', methods=['POST'])
def msg_new():
    f = request.form
    kind = (f.get('kind') or '').strip() or ('custom_%d' % int(datetime.datetime.now().timestamp()))
    if not (f.get('title') or '').strip():
        flash('عنوان الرسالة مطلوب', 'err')
        return redirect('/settings/messages')
    ex("INSERT INTO msg_templates(kind,title,timing,body,enabled) VALUES(?,?,?,?,1)",
       (kind, f.get('title').strip(), f.get('timing', ''), f.get('body', '')))
    flash('تم إضافة نص الرسالة', 'ok')
    return redirect('/settings/messages')


@app.route('/messages/<int:tid>/delete', methods=['POST'])
def msg_delete(tid):
    t = q("SELECT * FROM msg_templates WHERE id=?", (tid,), one=True)
    if not t:
        abort(404)
    if t['kind'] in MSG_DEFAULTS:
        flash('دي رسالة أساسية في البرنامج — أوقفها بدل ما تمسحها', 'err')
        return redirect('/settings/messages')
    ex("DELETE FROM msg_templates WHERE id=?", (tid,))
    flash('تم حذف نص الرسالة', 'ok')
    return redirect('/settings/messages')


@app.route('/doctors/<int:did>/delete', methods=['POST'])
def doctor_delete_disabled(did):
    """الحذف اتقفل — الإيقاف بدله (بياناته وجلساته وحساباته بتفضل)."""
    flash('حذف الطبيب متوقف — استخدم «إيقاف» بدله، وبياناته وجلساته هتفضل زي ما هي.', 'err')
    return redirect('/doctors')


@app.route('/doctors/<int:did>/toggle', methods=['POST'])
def doctor_toggle(did):
    d = q("SELECT * FROM doctors WHERE id=?", (did,), one=True)
    if not d:
        abort(404)
    ex("UPDATE doctors SET active=? WHERE id=?", (0 if d['active'] else 1, did))
    log_action('تعديل', 'طبيب %s → %s' % (d['name'], 'موقوف' if d['active'] else 'نشط'))
    flash('تم %s الطبيب «%s»' % ('إيقاف' if d['active'] else 'تشغيل', d['name']), 'ok')
    return redirect('/doctors')


@app.route('/patients')
def patients():
    term = request.args.get('q', '').strip()
    cat = request.args.get('cat', '')
    sql = """SELECT p.*, (SELECT MAX(date) FROM sessions s WHERE s.patient_id=p.id) last_visit,
                    (SELECT COUNT(*) FROM packages pk WHERE pk.patient_id=p.id AND pk.active=1) pkgs
             FROM patients p WHERE 1=1"""
    args = []
    if term:
        sql += " AND (p.name LIKE ? OR p.phone LIKE ? OR p.code LIKE ?)"
        args += ['%' + term + '%'] * 3
    if cat:
        sql += " AND p.category=?"
        args.append(cat)
    sql += " ORDER BY p.id"
    return render_template('patients.html', active='المريضات', rows=q(sql, args), term=term, cat=cat,
                           total=q("SELECT COUNT(*) c FROM patients", one=True)['c'],
                           today_n=q("SELECT COUNT(DISTINCT patient_id) c FROM appointments WHERE date=?", (DB.iso(DB.today()),), one=True)['c'],
                           open_pk=q("SELECT COUNT(*) c FROM packages WHERE active=1", one=True)['c'])

@app.route('/patients/new', methods=['POST'])
def patients_new():
    f = request.form
    code = str(1000 + (q("SELECT COUNT(*) c FROM patients", one=True)['c'] or 0) + 1)
    pid = ex("""INSERT INTO patients(code,name,phone,age,birth_date,first_visit,category,allergies,notes,center_id,created_at,token,username,password_hash)
                VALUES(?,?,?,?,?,?,?,?,?,1,?,?,?,?)""",
             (code, f['name'], f['phone'], int(f.get('age') or 0), f.get('birth_date') or '',
              DB.iso(DB.today()), f.get('category', 'ليزر'), f.get('allergies', ''), f.get('notes', ''),
              DB.iso(DB.today()), _ptok(), _uname(f['phone'], code), generate_password_hash(DEFAULT_PW)))
    flash('تم تسجيل مريضة جديدة', 'ok')
    nxt = f.get('next') or '/patients'
    return redirect(nxt.replace('PID', str(pid)))

@app.route('/patients/<int:pid>/account', methods=['POST'])
def patient_account_toggle(pid):
    """إيقاف/تفعيل حساب المريضة — الملف والحجوزات بيفضلوا زي ما هم."""
    p = q("SELECT * FROM patients WHERE id=?", (pid,), one=True)
    if not p:
        abort(404)
    new = 0 if (p['account_active'] is None or p['account_active']) else 1
    who = (g.get('user') or {}).get('name') or ''
    ex("UPDATE patients SET account_active=?, account_changed_by=?, account_changed_at=? WHERE id=?",
       (new, who, datetime.datetime.now().isoformat(timespec='minutes'), pid))
    log_action('تعديل', '%s حساب المريضة %s' % ('تفعيل' if new else 'إيقاف', p['name']))
    p_alert(pid, 'حساب', 'حسابك %s' % ('اتفعّل تاني' if new else 'اتوقف'),
            ('كلّمي استقبال العيادة لو محتاجة مساعدة.' if not new else 'تقدري تدخلي صفحتك عادي.'), '/patient')
    flash('تم %s حساب «%s»' % ('تفعيل' if new else 'إيقاف', p['name']), 'ok')
    return redirect(request.form.get('next') or ('/patients/%d' % pid))


def _phone_digits(s):
    return ''.join(ch for ch in (s or '') if ch.isdigit())


def _norm_name(s):
    """توحيد الاسم للمقارنة: مسافات زيادة + الهمزات والتاء المربوطة."""
    s = ' '.join((s or '').split())
    for a, b in (('أ', 'ا'), ('إ', 'ا'), ('آ', 'ا'), ('ى', 'ي'), ('ة', 'ه'), ('ؤ', 'و'), ('ئ', 'ي')):
        s = s.replace(a, b)
    return s


def _last_visit_txt(pid):
    r = q("SELECT date FROM appointments WHERE patient_id=? AND date<=? ORDER BY date DESC LIMIT 1",
          (pid, DB.iso(DB.today())), one=True)
    if not r or not r['date']:
        return '—'
    try:
        return DB.day_ar(r['date'])
    except Exception:
        return r['date']


def _name_pats(name):
    """أنماط بحث للاسم الأول — بتغطي اختلاف الهمزات والتاء المربوطة."""
    words = (name or '').split()
    if not words:
        return []
    first = words[0]
    norm = _norm_name(first)
    forms = {first, norm}
    for a, b in (('ه', 'ة'), ('ة', 'ه'), ('ا', 'أ'), ('ا', 'إ'), ('ى', 'ي'), ('ي', 'ى')):
        if norm.endswith(a):
            forms.add(norm[:-1] + b)
        if norm.startswith(a):
            forms.add(b + norm[1:])
    return ['%' + f + '%' for f in forms if len(f) >= 2]


def _dup_patient(name='', phone=''):
    """بندوّر على ملف موجود: الموبايل الأول (بعد توحيد الأرقام) وبعده الاسم."""
    num = _phone_digits(phone)
    nm = _norm_name(name)
    row = None
    by = ''
    if len(num) >= 7:
        keys = sorted({num} | ({num[-9:]} if len(num) > 9 else set()))
        conds = ' OR '.join(["REPLACE(REPLACE(REPLACE(phone,' ',''),'-',''),'+','') LIKE ?"] * len(keys))
        row = q('SELECT id, name, code, phone FROM patients WHERE ' + conds,
                tuple('%' + k + '%' for k in keys), one=True)
        if row:
            by = 'phone'
    if nm and len(nm) >= 5:
        pats = _name_pats(name)
        cand = []
        if pats:
            cand = q('SELECT id, name, code, phone FROM patients WHERE ' +
                     ' OR '.join(['name LIKE ?'] * len(pats)) + ' LIMIT 300', tuple(pats))
        best = None
        for r in cand:
            sn = _norm_name(r['name'])
            if sn == nm or sn.startswith(nm) or nm.startswith(sn) or nm in sn:
                best = r
                break
        if best:
            if row and row['id'] == best['id']:
                by = 'both'
            elif not row:
                row, by = best, 'name'
    if not row:
        return None
    return {'id': row['id'], 'name': row['name'], 'code': row['code'], 'by': by,
            'last': _last_visit_txt(row['id'])}


def _dup_msg(d):
    what = {'both': 'بنفس الاسم والموبايل', 'name': 'بنفس الاسم'}.get(d['by'], 'بنفس الموبايل')
    return 'فيه ملف مسجل بالفعل %s: %s — رقم الملف %s — آخر زيارة: %s' % (
        what, d['name'], d['code'], d['last'])


@app.route('/patients/quick-check')
def patient_quick_check():
    """بحث سريع قبل التسجيل: الموبايل الأول وبعده الاسم."""
    d = _dup_patient(request.args.get('name') or '', request.args.get('phone') or '')
    if not d:
        return jsonify({'found': False})
    return jsonify({'found': True, 'by': d['by'], 'id': d['id'], 'name': d['name'],
                    'code': d['code'], 'last': d['last'], 'msg': _dup_msg(d),
                    'url': '/patients/%d' % d['id']})


@app.route('/patients/quick', methods=['POST'])
def patient_quick_new():
    """تسجيل سريع: اسم وموبايل وسن وقسم وملاحظات — وبس."""
    f = request.form
    name = (f.get('name') or '').strip()
    phone = (f.get('phone') or '').strip()
    if not name or not phone:
        return jsonify({'ok': False, 'error': 'الاسم والموبايل مطلوبين'})
    dup = _dup_patient(name, phone)
    if dup and not f.get('force'):
        return jsonify({'ok': False, 'dup': True, 'by': dup['by'], 'id': dup['id'],
                        'name': dup['name'], 'code': dup['code'], 'last': dup['last'],
                        'url': '/patients/%d' % dup['id'], 'msg': _dup_msg(dup),
                        'error': _dup_msg(dup)})
    code = str(1000 + (q("SELECT COUNT(*) c FROM patients", one=True)['c'] or 0) + 1)
    pid = ex("""INSERT INTO patients(code,name,phone,age,birth_date,first_visit,category,allergies,notes,center_id,created_at,token,username,password_hash)
                VALUES(?,?,?,?,?,?,?,?,?,1,?,?,?,?)""",
             (code, name, phone, int(f.get('age') or 0), f.get('birth_date') or '',
              DB.iso(DB.today()), f.get('category') or 'ليزر', '', f.get('notes') or '',
              DB.iso(DB.today()), _ptok(), _uname(phone, code), generate_password_hash(DEFAULT_PW)))
    log_action('إضافة', 'تسجيل سريع لمريضة: %s' % name)
    prow = q("SELECT * FROM patients WHERE id=?", (pid,), one=True)
    li = login_info(prow) if prow else {}
    _ap = q("""SELECT a.date, a.time, sv.name sname, d.name dname FROM appointments a
                 LEFT JOIN services sv ON sv.id=a.service_id LEFT JOIN doctors d ON d.id=a.doctor_id
                 WHERE a.patient_id=? AND a.date>=? ORDER BY a.date, a.time LIMIT 1""",
            (pid, DB.iso(DB.today())), one=True)
    wa_txt = msg_render('welcome', {
        'patient_name': name, 'link': li.get('link', ''),
        'date': (DB.day_ar(_ap['date']) if _ap else '—'),
        'time': (DB.t12(_ap['time']) if _ap else '—'),
        'service': (_ap['sname'] if _ap else '—'),
        'doctor': (_ap['dname'] if _ap else '—')})
    if not _ap:
        wa_txt = '\n'.join(l for l in wa_txt.split('\n') if 'لو عندك موعد' not in l)
    if li.get('pw'):
        wa_txt += '\nاسم المستخدم: %s\nكلمة المرور: %s' % (li.get('user', ''), li.get('pw'))
    return jsonify({'ok': True, 'id': pid, 'name': name, 'code': code,
                    'url': '/patients/%d' % pid,
                    'card': '/patients/%d/card' % pid,
                    'card_png': '/patients/%d/card.png' % pid,
                    'book': '/book?newp=%d' % pid,
                    'wa': 'https://wa.me/%s?text=%s' % (wa_number(phone), quote(wa_txt))})


HISTORY_KINDS = [('chronic', 'أمراض مزمنة'), ('allergy', 'حساسية (أدوية / مواد)'),
                 ('meds', 'أدوية بتاخدها بانتظام'), ('surgeries', 'عمليات سابقة'),
                 ('family', 'تاريخ عائلي'), ('smoking', 'تدخين'),
                 ('pregnancy', 'حمل / رضاعة'), ('notes', 'ملاحظات')]


def history_get(pid):
    out = {k: None for k, _ in HISTORY_KINDS}
    try:
        for r in q("SELECT * FROM patient_history WHERE patient_id=?", (pid,)):
            out[r['kind']] = dict(r)
    except Exception:
        pass
    return out


def history_flags(pid):
    """بنود عليها علامة (حساسية / تحذير) — للتنبيه في الكارت وتقرير الجلسة."""
    out = []
    labels = dict(HISTORY_KINDS)
    try:
        for r in q("SELECT * FROM patient_history WHERE patient_id=? AND flag=1", (pid,)):
            t = (r['text'] or '').strip()
            if t:
                out.append({'kind': labels.get(r['kind'], r['kind']), 'text': t})
    except Exception:
        pass
    return out


@app.route('/patients/<int:pid>/history', methods=['POST'])
def patient_history_save(pid):
    """التاريخ المرضي — الطبيبة أو المدير بس (السكرتيرة قراءة فقط)."""
    if (g.get('user') or {}).get('role') not in ('manager', 'doctor'):
        abort(403)
    p = q("SELECT id, name FROM patients WHERE id=?", (pid,), one=True)
    if not p:
        abort(404)
    u = g.get('user') or {}
    n = 0
    for k, _lbl in HISTORY_KINDS:
        flag = 1 if request.form.get('flag_' + k) else 0
        txt = (request.form.get('text_' + k) or '').strip()
        row = q("SELECT id FROM patient_history WHERE patient_id=? AND kind=?", (pid, k), one=True)
        if row:
            ex("UPDATE patient_history SET flag=?, text=?, updated_at=?, updated_by=? WHERE id=?",
               (flag, txt, _now(), u.get('name') or '', row['id']))
        elif txt or flag:
            ex("""INSERT INTO patient_history(patient_id,kind,flag,text,updated_at,updated_by)
                  VALUES(?,?,?,?,?,?)""", (pid, k, flag, txt, _now(), u.get('name') or ''))
        if txt:
            n += 1
    log_action('تعديل', 'تاريخ مرضي %s' % p['name'])
    flash('اتحفظ التاريخ المرضي', 'ok')
    return redirect('/patients/%d' % pid)


@app.route('/patients/<int:pid>/data', methods=['POST'])
def patient_data_save(pid):
    """تعديل بيانات المريضة الأساسية — للمدير والطبيبة زي التاريخ المرضي."""
    if (g.get('user') or {}).get('role') not in ('manager', 'doctor'):
        flash('تعديل البيانات متاح للمدير أو الطبيبة بس', 'err')
        return redirect('/patients/%d' % pid)
    p = q("SELECT * FROM patients WHERE id=?", (pid,), one=True)
    if not p:
        abort(404)
    f = request.form
    name = (f.get('name') or '').strip()
    phone = (f.get('phone') or '').strip()
    if not name or not phone:
        flash('الاسم والموبايل مطلوبين', 'err')
        return redirect('/patients/%d' % pid)
    bd = (f.get('birth_date') or '').strip()
    if bd and not _iso_ok(bd):
        flash('تاريخ الميلاد غير صحيح', 'err')
        return redirect('/patients/%d' % pid)
    age = p['age'] or 0
    if bd:
        try:
            _d = datetime.date.fromisoformat(bd)
            _t = DB.today()
            age = _t.year - _d.year - ((_t.month, _t.day) < (_d.month, _d.day))
        except Exception:
            age = p['age'] or 0
    _mar = (f.get('marital_status') or '').strip()
    if _mar in ('—', '-'):
        _mar = ''
    ex("""UPDATE patients SET name=?, phone=?, birth_date=?, age=?, category=?, allergies=?,
              address=?, marital_status=?, spouse=?, occupation=?, notes=? WHERE id=?""",
       (name, phone, bd, age, (f.get('category') or p['category'] or '').strip(),
        (f.get('allergies') or '').strip(), (f.get('address') or '').strip(), _mar,
        (f.get('spouse') or '').strip(), (f.get('occupation') or '').strip(),
        (f.get('general_notes') or '').strip(), pid))
    log_action('تعديل', 'بيانات المريضة %s' % name)
    flash('اتحفظت بيانات المريضة', 'ok')
    return redirect('/patients/%d' % pid)


@app.route('/sessions/<int:sid>/payment', methods=['POST'])
@need_part('sessions', 'payment', 'add')
def session_payment_add(sid):
    """تسجيل دفعة من المريضة على جلسة (الاستقبال والمدير)."""
    if not money_ok():
        abort(403)
    srow = q("SELECT * FROM sessions WHERE id=?", (sid,), one=True)
    if not srow:
        abort(404)
    nxt = request.form.get('next') or '/patients/%d' % srow['patient_id']
    try:
        amt = float((request.form.get('amount') or '').replace(',', '').strip())
    except Exception:
        amt = 0.0
    due = round(session_net(srow) - session_paid(sid), 2)
    if amt <= 0:
        flash('اكتب مبلغ الدفعة', 'err')
        return redirect(nxt)
    if amt > due:
        amt = max(0.0, due)
    if amt <= 0:
        flash('الجلسة مسددة بالكامل', 'err')
        return redirect(nxt)
    add_session_payment(sid, amt, request.form.get('method') or '',
                        (g.get('user') or {}).get('name') or '', 'دفعة')
    log_action('إضافة', 'دفعة %s على جلسة %s' % (DB.fmt(amt), sid))
    flash('اتسجلت دفعة %s %s' % (DB.fmt(amt), setting('currency')), 'ok')
    return redirect(nxt)


@app.route('/patients/<int:pid>')
def patient_file(pid):
    p = q("SELECT * FROM patients WHERE id=?", (pid,), one=True)
    if not p:
        abort(404)
    sessions = q("""SELECT s.*, sv.name sname, d.name dname, a.status astatus FROM sessions s
                    JOIN services sv ON sv.id=s.service_id JOIN doctors d ON d.id=s.doctor_id
                    LEFT JOIN appointments a ON a.id=s.appointment_id
                    WHERE s.patient_id=?
                    ORDER BY s.date DESC, COALESCE(NULLIF(s.time,''),'00:00') DESC, s.id DESC""", (pid,))
    sess_tot = q("""SELECT COUNT(*) n, COALESCE(SUM(price),0) gross, COALESCE(SUM(discount),0) disc,
                        COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) net
                     FROM sessions WHERE patient_id=?""", (pid,), one=True)
    paid_map = payments_map(pid)
    unbilled = q("""SELECT a.id, a.date, a.time, a.price, a.status, sv.name sname FROM appointments a
                     LEFT JOIN services sv ON sv.id=a.service_id
                     WHERE a.patient_id=? AND a.status NOT IN ('cancelled','no_show')
                       AND NOT EXISTS (SELECT 1 FROM sessions s WHERE s.appointment_id=a.id)
                     ORDER BY a.date, a.time""", (pid,))
    try:
        card_n = max(10, min(200, int(request.args.get('sl') or 10)))
    except Exception:
        card_n = 10
    pkgs = q("""SELECT pk.*, sv.name sname FROM packages pk JOIN services sv ON sv.id=pk.service_id
                WHERE pk.patient_id=? ORDER BY pk.active DESC, pk.id DESC""", (pid,))
    appts = appt_rows("a.patient_id=? ORDER BY a.date DESC, a.time DESC", (pid,)) if False else \
        appt_rows("a.patient_id=?", (pid,), order='a.date DESC, a.time DESC')
    photos = q("SELECT * FROM patient_photos WHERE patient_id=? ORDER BY id DESC", (pid,))
    _pairs = {}
    for _ph in photos:
        _k = _ph['session_id'] or 0
        _d = _pairs.setdefault(_k, {'sid': _k, 'before': None, 'after': None})
        if _ph['kind'] in ('before', 'after') and not _d[_ph['kind']]:
            _d[_ph['kind']] = _ph
    photo_pairs = sorted([v for v in _pairs.values() if v['before'] or v['after']],
                         key=lambda x: -(x['sid'] or 0))
    consents = q("SELECT * FROM consents WHERE patient_id=? ORDER BY id DESC", (pid,))
    presc_rows = q("""SELECT s.id, s.date, s.time, s.presc_no, sv.name sname,
                            (SELECT COUNT(*) FROM session_meds m WHERE m.session_id=s.id) nmeds
                     FROM sessions s JOIN services sv ON sv.id=s.service_id
                     WHERE s.patient_id=?
                       AND EXISTS (SELECT 1 FROM session_meds m WHERE m.session_id=s.id)
                     ORDER BY s.date DESC, s.id DESC""", (pid,))
    notes = q("SELECT * FROM patient_notes WHERE patient_id=? ORDER BY id DESC LIMIT 40", (pid,))
    rt = q("SELECT COUNT(*) n, COALESCE(AVG((r_session+r_staff+r_place+r_treatment)/4.0),0) v FROM ratings WHERE patient_id=?",
           (pid,), one=True)
    return render_template('patient_file.html', active='المريضات', p=p, sessions=sessions, pkgs=pkgs,
                           appts=appts, photos=photos, consents=consents, presc_rows=presc_rows, login=login_info(p),
                           notes=notes, rating_n=rt['n'] or 0, rating_v=round(float(rt['v'] or 0), 1),
                           photo_pairs=photo_pairs,
                           presc_wa={r['id']: presc_wa_link(r['id'], p['phone'], p['name']) for r in sessions[:14]},
                           hist=history_get(pid), hist_kinds=HISTORY_KINDS, hist_flags=history_flags(pid),
                           can_hist=((g.get('user') or {}).get('role') in ('manager', 'doctor')),
                           sess_tot=sess_tot, paid_map=paid_map, unbilled=unbilled, card_n=card_n,
                           rat_map=session_ratings_map(pid), med_map=session_meds_map(pid), show_money=money_ok(),
                           today_iso=DB.iso(DB.today()),
                           can_edit_data=((g.get('user') or {}).get('role') in ('manager', 'doctor')))

@app.route('/patients/<int:pid>/sessions')
def case_sessions(pid):
    p = q("SELECT * FROM patients WHERE id=?", (pid,), one=True)
    if not p:
        abort(404)
    try:
        page_n = max(12, min(500, int(request.args.get('limit') or 12)))
    except Exception:
        page_n = 12
    sessions = q("""SELECT s.*, sv.name sname, sv.category scat, d.name dname, a.status astatus FROM sessions s
                    JOIN services sv ON sv.id=s.service_id JOIN doctors d ON d.id=s.doctor_id
                    LEFT JOIN appointments a ON a.id=s.appointment_id
                    WHERE s.patient_id=?
                    ORDER BY s.date DESC, COALESCE(NULLIF(s.time,''),'00:00') DESC, s.id DESC LIMIT %d""" % page_n,
                 (pid,))
    total_n = q("SELECT COUNT(*) c FROM sessions WHERE patient_id=?", (pid,), one=True)['c']
    sess_tot = q("""SELECT COUNT(*) n, COALESCE(SUM(price),0) gross, COALESCE(SUM(discount),0) disc,
                        COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) net
                     FROM sessions WHERE patient_id=?""", (pid,), one=True)
    return render_template('case_sessions.html', active='المريضات', p=p, sessions=sessions, total_n=total_n,
                           sess_tot=sess_tot, paid_map=payments_map(pid), page_n=page_n,
                           rat_map=session_ratings_map(pid), med_map=session_meds_map(pid), show_money=money_ok(),
                           today_iso=DB.iso(DB.today()),
                           presc_wa={r['id']: presc_wa_link(r['id'], p['phone'], p['name']) for r in sessions})

# ---------------- booking ----------------
@app.route('/book', methods=['GET', 'POST'])
def quick_booking():
    if request.method == 'POST':
        f = request.form
        pid = int(f['patient_id']); sid = int(f['service_id']); did = int(f['doctor_id'])
        svc = q("SELECT * FROM services WHERE id=?", (sid,), one=True)
        _dd = q("SELECT * FROM doctors WHERE id=?", (did,), one=True)
        clash = q("""SELECT id FROM appointments WHERE doctor_id=? AND date=? AND time=? AND status!='cancelled'""",
                  (did, f['date'], f['time']), one=True)
        if clash:
            flash(dsaid(_dd, 'الطبيبة عندها موعد في نفس التوقيت — اختاري ميعاد تاني',
                        'الطبيب عنده موعد في نفس التوقيت — اختاري ميعاد تاني'), 'err')
            return redirect('/book?service_id=%d' % sid)
        if not q("SELECT 1 FROM doctor_services WHERE doctor_id=? AND service_id=?", (did, sid)):
            flash(dsaid(_dd, 'الطبيبة دي مش بتقدم الخدمة المختارة', 'الطبيب ده مش بيقدم الخدمة المختارة'), 'err')
            return redirect('/book?service_id=%d' % sid)
        _room = svc['room_id']
        tnew = f['time']
        if _room:
            _free = room_free_start(_room, f['date'], f['time'], svc['minutes'])
            if not _free:
                flash('القاعة %s مليانة اليوم ده — اختاري يوم تاني أو غيّري القاعة من جدول المواعيد'
                      % (q("SELECT name FROM rooms WHERE id=?", (_room,), one=True) or {'name': ''})['name'], 'err')
                return redirect('/book?service_id=%d' % sid)
            if _free != f['time']:
                tnew = _free
                flash('«%s» كانت مشغولة الساعة %s — الحجز اتحرك لـ %s بعد الحالة السابقة'
                      % ((q("SELECT name FROM rooms WHERE id=?", (_room,), one=True) or {'name': ''})['name'],
                         DB.t12(f['time']), DB.t12(tnew)), 'ok')
        aid = ex("""INSERT INTO appointments(patient_id,doctor_id,service_id,date,time,status,price,notes,created_at,channel,token,room_id)
                    VALUES(?,?,?,?,?,'booked',?,?,?,?,?,?)""",
                 (pid, did, sid, f['date'], tnew, svc['price'], f.get('notes', ''),
                  DB.iso(DB.today()), 'استقبال', _ptok(), _room))
        # رسالة تأكيد
        tpl = q("SELECT * FROM msg_templates WHERE kind='confirm' AND enabled=1", one=True)
        p = q("SELECT * FROM patients WHERE id=?", (pid,), one=True)
        if tpl:
            ex("INSERT INTO msg_log(ts,patient_id,kind,phone,status,body) VALUES(?,?,?,?,?,?)",
               (datetime.datetime.now().isoformat(timespec='minutes'), pid, 'confirm', p['phone'], 'sent',
                'أهلاً %s، تم تأكيد حجزك: %s — %s الساعة %s.' % (p['name'], svc['name'], DB.day_ar(f['date']), DB.t12(tnew))))
        _p = q("SELECT * FROM patients WHERE id=?", (pid,), one=True)
        _svc = q("SELECT * FROM services WHERE id=?", (sid,), one=True)
        _doc = q("SELECT name FROM doctors WHERE id=?", (did,), one=True)
        _body = ('أهلاً %s،\n\nتم تأكيد حجزك: %s — %s الساعة %s مع %s.\n' %
                 (_p['name'], _svc['name'], DB.day_ar(f['date']), DB.t12(tnew), _doc['name']))
        if _svc['prep']:
            _body += '\nتعليمات قبل الجلسة:\n' + _svc['prep'] + '\n'
        _body += '\nلو محتاجة تعديل، كلمينا على %s.\n%s' % (setting('center_phone'), setting('center_name'))
        try:
            _card, _link = patient_card_bytes(_p)
        except Exception:
            _card = None
        email_patient(pid, 'تأكيد حجز — %s' % setting('center_name'), _body, 'email_confirm', str(aid),
                      attachments=[('card-%s.png' % _p['code'], _card, 'image/png')] if _card else None)
        p_alert(pid, 'حجز', 'تم استلام حجزك',
                '%s — %s الساعة %s' % (_svc['name'], DB.day_ar(f['date']), DB.t12(tnew)),
                '/patient')
        flash('تم الحجز — أرسلي لها رسالة التأكيد من واتساب', 'ok')
        return redirect('/appointments/%d/confirm' % aid)
    sid_sel = request.args.get('service_id', type=int)
    dept_sel = request.args.get('dept', type=int)
    cen = request.args.get('center_id', type=int) or (single_center()['id'] if single_center() else None)
    if sid_sel:
        docs = q("""SELECT DISTINCT d.* FROM doctors d JOIN doctor_services ds ON ds.doctor_id=d.id
                      WHERE d.active=1 AND ds.service_id=? ORDER BY d.name""", (sid_sel,))
    else:
        docs = q("SELECT * FROM doctors WHERE active=1 ORDER BY name")
    slots = []
    if docs:
        slots = free_slots(docs[0]['id'], DB.iso(DB.today()), sid_sel, take=10, center_id=cen)
    if not slots and not (docs and doctor_day_closed(docs[0]['id'], DB.iso(DB.today()))):
        h, m = 12, 0
        for i in range(10):
            slots.append('%02d:%02d' % (h, m))
            m += 45
            if m >= 60:
                h += 1; m -= 60
    return render_template('quick_booking.html', active='المواعيد', sid_sel=sid_sel, cen=cen,
                           pid_sel=request.args.get('patient', type=int),
                           centers_list=active_centers(), one_center=single_center(),
                           patients=q("SELECT * FROM patients ORDER BY name"),
                           services=q("SELECT * FROM services WHERE active=1"
                                      + (" AND department_id=%d" % dept_sel if dept_sel else "")
                                      + " ORDER BY id"), docs=docs, dept_sel=dept_sel,
                           days=[DB.today() + datetime.timedelta(days=i) for i in range(4)],
                           slots=slots)

@app.route('/booking', methods=['GET', 'POST'])
def patient_booking():
    """صفحة الحجز الذاتي للمريضة (بدون تسجيل دخول)."""
    dept_sel = request.args.get('dept', type=int)
    services = q("SELECT * FROM services WHERE active=1"
                 + (" AND department_id=%d" % dept_sel if dept_sel else "") + " ORDER BY id")
    docs = q("SELECT * FROM doctors WHERE active=1")
    slots = ['12:00', '12:45', '13:30', '14:15', '15:00', '15:45', '16:30', '17:15']
    if request.method == 'POST':
        f = request.form
        name = f.get('name', '').strip()
        phone = f.get('phone', '').strip()
        try:
            age = int(f.get('age') or 0)
        except Exception:
            age = 0
        if not name or not phone:
            flash('الاسم ورقم الموبايل مطلوبين', 'err')
        else:
            p = q("SELECT * FROM patients WHERE phone=?", (phone,), one=True)
            _lim = booking_limits(p['id'] if p else None, f['date'], f.get('time'))
            if _lim:
                flash(_lim, 'err')
                return render_template('patient_booking.html', offers=active_offers(), dept_sel=dept_sel, done=False, services=services, docs=docs, slots=slots,
                                       days=[DB.today() + datetime.timedelta(days=i) for i in range(1, 6)],
                                       mode='service', sel_day=f['date'], sel={}, nearest=nearest_slot(),
                                       doc_cards=[], doc_sel=None, doc_svcs=[], doc_slots=[], did_sel=None, sid_sel=None)
            if not p:
                code = _next_code()
                pid = ex("""INSERT INTO patients(code,name,phone,age,first_visit,category,created_at,center_id,token,username,password_hash)
                            VALUES(?,?,?,?,?,'ليزر',?,1,?,?,?)""",
                         (code, name, phone, age, DB.iso(DB.today()), DB.iso(DB.today()), _ptok(),
                          _uname(phone, code), generate_password_hash(DEFAULT_PW)))
            else:
                pid = p['id']
                if age and not (p['age'] or 0):
                    ex("UPDATE patients SET age=? WHERE id=?", (age, pid))
            svc = q("SELECT * FROM services WHERE id=?", (int(f['service_id']),), one=True)
            aid = ex("""INSERT INTO appointments(patient_id,doctor_id,service_id,date,time,status,price,notes,created_at,channel,token,
                                             guest_name,guest_phone,guest_age,hold_until)
                  VALUES(?,?,?,?,?,'booked',?,'','%s','حجز زائرة',?,?,?,?,?)""" % DB.iso(DB.today()),
               (pid, int(f['doctor_id']), int(f['service_id']), f['date'], f['time'], svc['price'], _ptok(),
                name, phone, age, hold_until_text()))
            _body = ('أهلاً %s،\n\nتم استلام حجزك: %s — %s الساعة %s.\nهنتواصل معاكي على واتساب لتأكيد الموعد.\n' %
                     (name, svc['name'], DB.day_ar(f['date']), DB.t12(f['time'])))
            if svc['prep']:
                _body += '\nتعليمات قبل الجلسة:\n' + svc['prep'] + '\n'
            _pat = q("SELECT * FROM patients WHERE id=?", (pid,), one=True)
            _body += '\n' + login_text(_pat) + '\n\nالكارت مرفق مع الرسالة.\n'
            _atts = []
            try:
                _png, _plink = patient_card_bytes(dict(_pat))
                _atts = [('card-%s.png' % _pat['code'], _png, 'image/png')]
            except Exception:
                pass
            email_patient(pid, 'استلام حجز — %s' % setting('center_name'), _body, 'email_confirm',
                          str(aid), _atts)
            # الرسالة جاهزة للواتساب أيضًا (من سجل الرسائل)
            try:
                ex("""INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref,channel)
                        VALUES(?,?,?,?,?,?,?,'wa')""",
                   (_now(), pid, 'booking_login', phone, 'pending', _body, str(aid)))
            except Exception:
                pass
            row = q("SELECT token, username, password_hash FROM patients WHERE id=?", (pid,), one=True)
            sel = dict(f)
            sel['token'] = row['token']
            sel['has_account'] = bool(row['username'] and row['password_hash'])
            sel['hold'] = q("SELECT hold_until FROM appointments WHERE id=?", (aid,), one=True)['hold_until'] or ''
            sel['user'] = row['username'] or _uname(phone, '')
            sel['age'] = age
            return render_template('patient_booking.html', offers=active_offers(), dept_sel=dept_sel, done=True, services=services, docs=docs, slots=slots,
                                   days=[DB.today() + datetime.timedelta(days=i) for i in range(1, 6)],
                                   sel=sel)
    # ------- الحجز بالطبيبة -------
    mode = request.args.get('mode', 'service')
    days = [DB.today() + datetime.timedelta(days=i) for i in range(1, 6)]
    days_iso = [DB.iso(x) for x in days]
    _near = nearest_slot()
    sel_day = request.args.get('date') or ((_near or {}).get('date') if (_near or {}).get('date') in days_iso else days_iso[0])
    if sel_day not in days_iso:
        sel_day = days_iso[0]
    did_sel = request.args.get('doctor_id', type=int)
    sid_sel = request.args.get('service_id', type=int)
    doc_cards, doc_sel, doc_svcs, doc_slots, doc_groups = [], None, [], [], []
    service_groups = []
    _d0 = None
    if mode != 'doctor':
        _d0 = None
        if sid_sel:
            _d0 = q("""SELECT d.id FROM doctors d JOIN doctor_services ds ON ds.doctor_id=d.id
                           WHERE d.active=1 AND ds.service_id=? ORDER BY d.name LIMIT 1""", (sid_sel,), one=True)
        if _d0:
            service_groups = free_slots_grouped(_d0['id'], sel_day, sid_sel, take=24)
    if mode == 'doctor':
        if did_sel:
            doc_sel = q("SELECT * FROM doctors WHERE id=? AND active=1", (did_sel,), one=True)
            if doc_sel:
                doc_svcs = q("""SELECT s.* FROM services s JOIN doctor_services ds ON ds.service_id=s.id
                                WHERE ds.doctor_id=? AND s.active=1 ORDER BY s.id""", (did_sel,))
                doc_slots = free_slots(did_sel, sel_day, sid_sel, take=12)
                doc_groups = free_slots_grouped(did_sel, sel_day, sid_sel, take=24)
        else:
            for d in docs:
                svcs = q("""SELECT s.id FROM services s JOIN doctor_services ds ON ds.service_id=s.id
                              WHERE ds.doctor_id=? AND s.active=1""", (d['id'],))
                if not svcs:
                    continue
                sl = free_slots(d['id'], sel_day, None, take=99)
                if not sl:
                    continue
                doc_cards.append({'id': d['id'], 'name': d['name'], 'spec': d['specialty'] or '',
                                  'photo': d['photo'] or '', 'n': len(svcs),
                                  'first': sl[0], 'free': len(sl)})
    _cdoc = doc_sel['id'] if (mode == 'doctor' and doc_sel) else (_d0['id'] if _d0 else None)
    closed_day = bool(_cdoc and doctor_day_closed(_cdoc, sel_day))
    expire_holds()
    return render_template('patient_booking.html', offers=active_offers(), dept_sel=dept_sel, done=False, services=services, docs=docs, slots=slots,
                           closed_day=closed_day,
                           days=days, mode=mode, sel_day=sel_day, days_iso=days_iso, nearest=nearest_slot(),
                           doc_cards=doc_cards, doc_sel=doc_sel, doc_svcs=doc_svcs, doc_slots=doc_slots,
                           doc_groups=doc_groups, service_groups=service_groups,
                           did_sel=did_sel, sid_sel=sid_sel, sel={})

# ---------------- appointments / queue ----------------
@app.route('/appointments')
def appointments():
    tab = request.args.get('tab', 'today')
    _att = doctors_attendance_today() if (g.get('user') or {}).get('role') in ('manager', 'secretary') else []
    if tab == 'upcoming':
        rows = upcoming_appts()
    elif tab == 'unconfirmed':
        rows = unconfirmed_appts()
    else:
        rows = today_appts()
    try:
        unc_n = len(rows) if tab == 'unconfirmed' else len(unconfirmed_appts())
    except Exception:
        unc_n = 0
    counts = {}
    for k in ('booked', 'arrived', 'in_session', 'cancelled', 'done'):
        counts[k] = len([r for r in rows if r['status'] == k])
    _all = rows
    st = (request.args.get('st') or '').strip()
    if st not in [k for k, _ in APPT_STATUSES]:
        st = ''
    rows = filter_status(rows, st)
    # ---- عرض الأسبوع (تقويم أسبوعي) — نفس البيانات، من غير أي جدول جديد ----
    _wk = (request.args.get('wk') or '').strip()
    week_mode = bool(_wk) and tab == 'today'
    try:
        _d0 = datetime.date.fromisoformat(_wk) if _wk else DB.today()
    except Exception:
        _d0 = DB.today()
    _d0 = _d0 - datetime.timedelta(days=(_d0.weekday() + 2) % 7)   # بداية الأسبوع = السبت
    _d1 = _d0 + datetime.timedelta(days=6)
    if week_mode:
        rows = appt_rows("a.date BETWEEN ? AND ?", (DB.iso(_d0), DB.iso(_d1)))
        _all = rows
        counts = {}
        for k in ('booked', 'arrived', 'in_session', 'cancelled', 'done'):
            counts[k] = len([r for r in rows if r['status'] == k])
        rows = filter_status(rows, st)
    week_days = []
    try:
        _wc = {r['date']: r['c'] for r in q(
            "SELECT date, COUNT(*) c FROM appointments WHERE date BETWEEN ? AND ? GROUP BY date",
            (DB.iso(_d0), DB.iso(_d1)))}
    except Exception:
        _wc = {}
    for _i in range(7):
        _dd = _d0 + datetime.timedelta(days=_i)
        week_days.append({'iso': DB.iso(_dd), 'label': DB.day_ar(_dd),
                          'dmy': (DB.day_ar(_dd).split(' ', 1)[1] if ' ' in DB.day_ar(_dd) else DB.day_ar(_dd)),
                          'short': ['السبت', 'الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة'][_i],
                          'n': _wc.get(DB.iso(_dd), 0)})
    _wk = DB.iso(_d0)
    return render_template('appointments.html', active='المواعيد', rows=rows, tab=tab, counts=counts,
                           week_mode=week_mode, week_days=week_days, wk=_wk,
                           wk_prev=DB.iso(_d0 - datetime.timedelta(days=7)),
                           wk_next=DB.iso(_d0 + datetime.timedelta(days=7)),
                           wk_today=DB.iso(DB.today()),
                           att_rows=_att, st=st, st_counts=status_counts(_all), st_list=APPT_STATUSES,
                           total_n=len(_all),
                           unc_n=unc_n, reasons=CANCEL_REASONS, confirm_h=confirm_hours(),
                           rooms_list=q("SELECT id,name FROM rooms WHERE status='نشط' ORDER BY id"),
                           docs_all=q("SELECT id, name FROM doctors WHERE active=1 ORDER BY name"),
                           today_iso=DB.iso(DB.today()),
                           statuses=[('booked', 'محجوز'), ('arrived', 'وصلت'), ('in_session', 'في الجلسة'), ('done', 'تمت'), ('cancelled', 'ملغي')])

@app.route('/appointments/<int:aid>/status', methods=['POST'])
def appt_status(aid):
    st = request.form['status']
    _part = 'cancel' if st == 'cancelled' else ('confirm' if st == 'confirmed' else 'edit')
    if not can_part('appointments', _part, 'edit'):
        abort(403)
    if st == 'arrived':
        try:
            _pid, _msg = ensure_patient_for_appt(aid)
            if _msg:
                flash(_msg, 'ok')
                ex("INSERT INTO audit_log(ts,user_name,action,detail) VALUES(?,?,?,?)",
                   (_now(), (g.get('user') or {}).get('name', ''), 'ربط حجز بملف', _msg))
        except Exception:
            pass
    _arow = q("SELECT a.*, p.id pid2, sv.name sname FROM appointments a LEFT JOIN patients p ON p.id=a.patient_id"
              " LEFT JOIN services sv ON sv.id=a.service_id WHERE a.id=?", (aid,), one=True)
    if _arow and _arow['pid2']:
        _lbl = {'confirmed': 'موعدك اتأكد', 'cancelled': 'موعدك اتلغى',
                'rescheduled': 'موعدك اتأجل', 'no_show': 'موعدك فات'}.get(st)
        if _lbl:
            p_alert(_arow['pid2'], 'موعد', _lbl,
                    '%s — %s الساعة %s' % (_arow['sname'] or '', DB.day_ar(_arow['date']), DB.t12(_arow['time'])),
                    '/patient')
    checked = datetime.datetime.now().strftime('%H:%M') if st == 'arrived' else None
    if checked:
        ex("UPDATE appointments SET status=?, checked_in_at=? WHERE id=?", (st, checked, aid))
    else:
        ex("UPDATE appointments SET status=? WHERE id=?", (st, aid))
    if st == 'arrived':
        try:
            queue_no_assign(aid)
        except Exception:
            pass
    if st == 'arrived':
        try:
            _ap = appt_rows("a.id=?", (aid,), order='a.id')[0]
            _doc = q("SELECT * FROM doctors WHERE id=?", (_ap['doctor_id'],), one=True)
            _body = msg_render('arrival', {'patient_name': _ap['pname'], 'time': DB.t12(_ap['time']),
                                           'service': _ap['sname'], 'doctor': _ap['dname']})
            if _doc and (_doc['phone'] or '').strip():
                ex("INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref) VALUES(?,?,?,?,?,?,?)",
                   (_now(), _ap['patient_id'], 'doctor_arrival', _doc['phone'], 'sent', _body, str(aid)))
        except Exception:
            pass
    if st == 'cancelled':
        ap = q("SELECT * FROM appointments WHERE id=?", (aid,), one=True)
        if ap:
            try:
                notify_waitlist(ap['doctor_id'], ap['date'], ap['service_id'])
            except Exception:
                pass
    return redirect(request.form.get('next') or '/queue')

@app.route('/today')
def today_screen():
    expire_holds()
    rows = today_appts()
    docs = []
    for d in q("SELECT * FROM doctors WHERE active=1 AND session_minutes>0"):
        docs.append({'id': d['id'], 'ini': DB.initials(d['name']),
                     'short': d['name'].replace('د. ', '').split()[0],
                     'count': len([r for r in rows if r['doctor_id'] == d['id']])})
    pending = appt_rows("a.channel IN ('حجز المريضة','حجز زائرة') AND a.status='booked' AND a.date>=?",
                        (DB.iso(DB.today()),))
    for p in pending:
        p2 = dict(p); p2['ini'] = DB.initials(p['pname']); pending = pending
    _all = rows
    st = (request.args.get('st') or '').strip()
    if st not in [k for k, _ in APPT_STATUSES]:
        st = ''
    rows = filter_status(rows, st)
    return render_template('secretary_today.html', active='مواعيد اليوم', rows=rows,
                           doctors=docs, pending=pending, day_iso=DB.iso(DB.today()),
                           st=st, st_counts=status_counts(_all), st_list=APPT_STATUSES, total_n=len(_all),
                           next_iso=DB.iso(DB.today() + datetime.timedelta(days=1)))

@app.route('/queue')
def queue():
    sel = (request.args.get('doc') or '').strip()
    sel_doc = int(sel) if sel.isdigit() else None
    rows = [dict(r) for r in today_appts(sel_doc)]
    rows.sort(key=lambda x: ((x.get('qorder') or 10 ** 6), (x.get('queue_no') or 10 ** 6),
                             _mins(x['time']), x['id']))
    # رقم الدور بقى رقم واحد لليوم كله (appointments.queue_no) — بيتحدد وقت الوصول
    for r in rows:
        r['rorder'] = r.get('queue_no') or None
    for r in rows:
        r['ends'] = _hhmm(_mins(r['time']) + int(r['smin'] or 45))
    try:
        late_arrival_scan()
    except Exception:
        pass
    try:
        _late_mins = int(setting('late_alert_minutes') or 15)
    except Exception:
        _late_mins = 15
    _now_min = _mins(datetime.datetime.now().strftime('%H:%M'))
    for r in rows:
        r['late_min'] = (_now_min - _mins(r['time'])) if (r['status'] == 'booked' and _late_mins > 0) else None
    in_s = [r for r in rows if r['status'] == 'in_session']
    arrived = [r for r in rows if r['status'] == 'arrived']
    waiting = [r for r in rows if r['status'] == 'booked']
    st = (request.args.get('st') or '').strip()
    if st not in [k for k, _ in APPT_STATUSES]:
        st = ''
    _all_q = in_s + arrived + waiting
    if st:
        in_s = [r for r in in_s if st == 'in_session']
        arrived = [r for r in arrived if st == 'arrived']
        waiting = [r for r in waiting if st == 'booked']
    _chips = doctors_on_duty()
    _cnt = {r['d']: r['n'] for r in q("""SELECT doctor_id d, COUNT(*) n FROM appointments
                                          WHERE date=? AND status!='cancelled' GROUP BY doctor_id""",
                                        (DB.iso(DB.today()),))}
    for _d in _chips:
        _d['n'] = _cnt.get(_d['id'], 0)
    return render_template('queue.html', active='الجلسات', in_s=in_s, arrived=arrived, waiting=waiting,
                           late_mins=_late_mins, doc_chips_q=_chips,
                           st=st, st_counts=status_counts(_all_q), st_list=APPT_STATUSES,
                           total_n=len(_all_q),
                           counts={'in': len(in_s), 'arrived': len(arrived), 'waiting': len(waiting)},
                           doc_chips=doctors_on_duty(), sel_doc=sel_doc, chips_url='/queue',
                           busy_rooms=rooms_busy_now())

@app.route('/queue/reorder', methods=['POST'])
def queue_reorder():
    """ترتيب الطابور بالسحب — بيحفظ الترتيب في appointments.qorder."""
    try:
        ids = [int(x) for x in (request.get_json(silent=True) or {}).get('order', [])]
    except Exception:
        ids = []
    if not ids:
        return jsonify({'ok': False})
    for i, aid in enumerate(ids, 1):
        ex("UPDATE appointments SET qorder=? WHERE id=? AND date=?", (i, aid, DB.iso(DB.today())))
    return jsonify({'ok': True, 'n': len(ids)})


@app.route('/upcoming')
def upcoming():
    rows = upcoming_appts()
    groups = []
    for r in rows:
        if not groups or groups[-1]['date'] != r['date']:
            groups.append({'date': r['date'], 'label': DB.day_ar(r['date']), 'rows': []})
        groups[-1]['rows'].append(r)
    return render_template('upcoming.html', active='المواعيد', groups=groups, total=len(rows))

@app.route('/sessions/<int:aid>')
def session_screen(aid):
    _rows = appt_rows("a.id=?", (aid,), order='a.id')
    if not _rows:
        # الرقم ده ممكن يكون رقم جلسة اتسجلت مباشرة (من غير موعد) — نوديها لصفحة الجلسة
        if q("SELECT id FROM sessions WHERE id=?", (aid,), one=True):
            return redirect('/sessions/%d/report' % aid)
        abort(404)
    a = _rows[0]
    is_mgr = (g.get('user') or {}).get('role') == 'manager'
    if is_mgr:
        items = q("""SELECT c.name, c.unit, c.unit_cost, COALESCE(c.consumer_price,0) cp, c.qty stock, si.qty use_qty
                     FROM service_items si JOIN consumables c ON c.id=si.consumable_id
                     WHERE si.service_id=? ORDER BY c.name""", (a['service_id'],))
    else:
        items = q("""SELECT c.name, c.unit, c.qty stock, si.qty use_qty
                     FROM service_items si JOIN consumables c ON c.id=si.consumable_id
                     WHERE si.service_id=? ORDER BY c.name""", (a['service_id'],))
    est_cost = sum((r['use_qty'] or 0) * ((r['unit_cost'] if is_mgr else 0) or 0) for r in items)
    est_charge = sum((r['use_qty'] or 0) * ((r['cp'] or r['unit_cost'] or 0) if is_mgr else 0) for r in items)
    extras_list = q("SELECT id, name, unit, qty FROM consumables ORDER BY name")
    try:
        extra_rows = int(request.args.get('rows') or 3)
    except Exception:
        extra_rows = 3
    extra_rows = max(1, min(extra_rows, 40))
    _svc = q("SELECT price FROM services WHERE id=?", (a['service_id'],), one=True)
    svc_price = (_svc['price'] if _svc else 0) or 0
    _doc = q("SELECT share_type, share_value FROM doctors WHERE id=?", (a['doctor_id'],), one=True)
    return render_template('session.html', active='الجلسات', a=a, items=items, est_cost=est_cost,
                           est_charge=est_charge,
                           rooms_list=q("SELECT id,name FROM rooms WHERE status='نشط' ORDER BY id"),
                           extras_list=extras_list, extra_rows=extra_rows,
                           methods=['كاش', 'فيزا', 'تحويل / محفظة'],
                           svc_price=svc_price, had_offer=(a['notes'] or '').startswith('عرض'), doc=_doc,
                           ref_docs=ref_doctors_all(), ref_last=ref_last_name())

@app.route('/sessions/<int:aid>/close', methods=['POST'])
def session_close(aid):
    guard = _session_editor_only('/sessions/%d' % aid)
    if guard:
        return guard
    f = request.form
    a = q("SELECT * FROM appointments WHERE id=?", (aid,), one=True)
    price = fnum(f.get('price'), a['price'] or 0)
    disc = fnum(f.get('discount'), 0)
    if price < 0 or disc < 0 or disc > price:
        flash('السعر أو الخصم مش مظبوط — الخصم لازم يكون أقل من السعر وبدون أرقام سالبة', 'err')
        return redirect('/sessions/%d' % aid)
    _role = (g.get('user') or {}).get('role')
    if _role == 'doctor':
        # الطبيبة مش بتحدد أسعار — السعر من الحجز والخصم صفر
        price = float(a['price'] or 0)
        disc = 0.0
    try:
        _maxd = float(setting('secretary_max_discount') or 0)
    except Exception:
        _maxd = 0.0
    if _role == 'secretary' and disc > _maxd:
        _pin = (f.get('approve_pin') or '').strip()
        _mgr = q("SELECT * FROM users WHERE role='manager' AND pin=? AND active=1", (_pin,), one=True) if _pin else None
        if not _mgr:
            flash('الخصم %s أكبر من الحد المسموح للسكرتيرة (%s) — محتاجة كود المدير للموافقة'
                  % (DB.fmt(disc), DB.fmt(_maxd)), 'err')
            return redirect('/sessions/%d' % aid)
        ex("INSERT INTO audit_log(ts,user_id,user_name,role,action,detail,ip) VALUES(?,?,?,?,?,?,?)",
           (_now(), (g.get('user') or {}).get('id'), (g.get('user') or {}).get('name'), _role,
            'موافقة خصم', 'جلسة %d · خصم %s · موافقة %s' % (aid, DB.fmt(disc), _mgr['name']),
            request.remote_addr or ''))
    cost = 0.0
    charge = 0.0
    for it in q("""SELECT si.qty, c.unit_cost, COALESCE(c.consumer_price,0) cp FROM service_items si
                   JOIN consumables c ON c.id=si.consumable_id WHERE si.service_id=?""", (a['service_id'],)):
        cost += it['qty'] * it['unit_cost']
        charge += it['qty'] * (it['cp'] or it['unit_cost'])
    _src = (f.get('source') or 'followup').strip()
    if _src not in ('followup', 'referral'):
        _src = 'followup'
    _src_doc = _ref_pick(f) if _src == 'referral' else ''
    _refid = None
    if _src == 'referral' and _src_doc:
        _rd = q("SELECT id FROM ref_doctors WHERE lower(name)=lower(?)", (_src_doc,), one=True)
        if not _rd:
            _refid = ex("INSERT INTO ref_doctors(name,active,created_at) VALUES(?,1,?)", (_src_doc, _now()))
        else:
            _refid = _rd['id']
    _ov = ''
    if (g.get('user') or {}).get('role') == 'manager':
        _ovt = (f.get('share_override') or '').strip()
        if _ovt:
            try:
                _ovv = float(_ovt)
                if 0 < _ovv <= 100:
                    _ov = _ovv
            except Exception:
                _ov = ''
    sid = ex("""INSERT INTO sessions(appointment_id,patient_id,doctor_id,service_id,date,time,price,discount,
                payment_method,notes,items_cost,items_charge,created_at,package_use,source,source_doctor,
                share_override, ref_doctor_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?,?,?)""",
             (aid, a['patient_id'], a['doctor_id'], a['service_id'], a['date'], a['time'], price, disc,
              f.get('payment_method', 'كاش'), f.get('notes', ''), round(cost, 2), round(charge, 2),
              datetime.datetime.now().isoformat(timespec='minutes'), _src, _src_doc,
              (_ov if _ov != '' else None), _refid))
    # مستهلكات إضافية استخدمتها السكرتيرة (صنف + كمية بس — التكلفة بتتحسب هنا)
    for _cid, _qty in zip(request.form.getlist('extra_item'), request.form.getlist('extra_qty')):
        try:
            _cid = int(_cid or 0)
            _qty = float(_qty or 0)
        except Exception:
            continue
        if not _cid or _qty <= 0:
            continue
        _c = q("SELECT * FROM consumables WHERE id=?", (_cid,), one=True)
        if not _c:
            continue
        _add = round(_qty * (_c['unit_cost'] or 0), 2)
        _addch = round(_qty * ((_c['consumer_price'] or 0) or (_c['unit_cost'] or 0)), 2)
        ex("INSERT INTO session_items(session_id,consumable_id,name,qty,unit,cost) VALUES(?,?,?,?,?,?)",
           (sid, _c['id'], _c['name'], _qty, _c['unit'], _add))
        ex("UPDATE consumables SET qty=qty-? WHERE id=?", (_qty, _c['id']))
        ex("INSERT INTO stock_moves(ts,kind,consumable_id,qty,ref) VALUES(?,?,?,?,?)",
           (datetime.datetime.now().isoformat(timespec='minutes'), 'صرف', _c['id'], -_qty,
            'جلسة إضافي ' + str(a['patient_id'])))
        ex("UPDATE sessions SET items_cost=COALESCE(items_cost,0)+?, items_charge=COALESCE(items_charge,0)+? WHERE id=?",
           (_add, _addch, sid))
        cost += _add
        charge += _addch
    for it in q("""SELECT si.consumable_id, si.qty, c.name, c.unit, c.unit_cost FROM service_items si
                   JOIN consumables c ON c.id=si.consumable_id WHERE si.service_id=?""", (a['service_id'],)):
        ex("INSERT INTO session_items(session_id,consumable_id,name,qty,unit,cost) VALUES(?,?,?,?,?,?)",
           (sid, it['consumable_id'], it['name'], it['qty'], it['unit'], it['qty'] * it['unit_cost']))
        ex("UPDATE consumables SET qty=qty-? WHERE id=?", (it['qty'], it['consumable_id']))
        ex("INSERT INTO stock_moves(ts,kind,consumable_id,qty,ref) VALUES(?,?,?,?,?)",
           (datetime.datetime.now().isoformat(timespec='minutes'), 'صرف', it['consumable_id'], -it['qty'],
            'جلسة ' + str(a['patient_id'])))
    ex("UPDATE appointments SET status='done' WHERE id=?", (aid,))
    # لو المريضة عندها باقة نشطة للخدمة دي: خصم جلسة وحجز الجلسة القادمة
    _pk = q("""SELECT * FROM packages WHERE patient_id=? AND service_id=? AND active=1
                AND (total-used)>0 ORDER BY id DESC LIMIT 1""",
            (a['patient_id'], a['service_id']), one=True)
    if _pk:
        ex("UPDATE packages SET used=used+1 WHERE id=?", (_pk['id'],))
        ex("UPDATE sessions SET package_use=1 WHERE id=?", (sid,))
        try:
            package_next(_pk['id'])
        except Exception:
            try:
                _iv = int(_pk['interval_days'] or setting('package_interval_days') or 21)
                _sd = q("SELECT date FROM sessions WHERE id=?", (sid,), one=True)
                _base = (_sd['date'] if _sd else '') or DB.iso(DB.today())
                ex("UPDATE packages SET next_date=? WHERE id=?",
                   (DB.iso(datetime.date.fromisoformat(_base) + datetime.timedelta(days=_iv)), _pk['id']))
            except Exception:
                pass
    # رسالة ما بعد الجلسة
    tpl = q("SELECT * FROM msg_templates WHERE kind='aftercare' AND enabled=1", one=True)
    p = q("SELECT * FROM patients WHERE id=?", (a['patient_id'],), one=True)
    if tpl:
        ex("INSERT INTO msg_log(ts,patient_id,kind,phone,status,body) VALUES(?,?,?,?,?,?)",
           (datetime.datetime.now().isoformat(timespec='minutes'), a['patient_id'], 'aftercare', p['phone'], 'sent',
            'شكراً يا %s، الجلسة خلصت. تعليمات بعد الجلسة: واقي شمس + كريم مرطب 3 مرات يومياً. تفاصيل جلستك: %s/p/%s/s/%d'
            % (p['name'], public_base(), p['token'], sid)))
    _pat = q("SELECT * FROM patients WHERE id=?", (a['patient_id'],), one=True)
    _svc = q("SELECT * FROM services WHERE id=?", (a['service_id'],), one=True)
    _sess = q("SELECT * FROM sessions WHERE id=?", (sid,), one=True)
    _body = 'أهلاً %s،\n\nشكراً لحضورك جلسة %s اليوم.\n' % (_pat['name'], _svc['name'])
    if _sess and _sess['aftercare']:
        _body += '\nتعليمات ما بعد الجلسة:\n' + _sess['aftercare'] + '\n'
    if _sess and _sess['report']:
        _body += '\nتقرير الجلسة:\n' + _sess['report'] + '\n'
    if _svc and _svc['prep']:
        _body += '\nتعليمات قبل الجلسة القادمة:\n' + _svc['prep'] + '\n'
    _body += '\n%s' % setting('center_name')
    email_patient(a['patient_id'], 'تعليمات ما بعد الجلسة — %s' % setting('center_name'), _body, 'email_after', str(sid))
    # 7.15: الجلسة اللي بتتقفل من الاستقبال بتتسجل مدفوعة بقيمتها بعد الخصم (نفس السلوك القديم)
    try:
        _sfin = q("SELECT * FROM sessions WHERE id=?", (sid,), one=True)
        if _sfin and not q("SELECT 1 FROM session_payments WHERE session_id=?", (sid,)):
            add_session_payment(sid, session_net(_sfin), _sfin['payment_method'] or '',
                                (g.get('user') or {}).get('name') or '', 'دفعة الجلسة')
    except Exception:
        pass
    flash('تم إغلاق الجلسة وحفظ سعرها', 'ok')
    return redirect('/queue')

# ---------------- جدولة جلسة الباقة التالية ----------------
PHOTO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'photos')
CONSENT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'consents')


def _ensure_dir(p):
    if not os.path.isdir(p):
        os.makedirs(p, exist_ok=True)
    return p


def _now():
    return datetime.datetime.now().isoformat(timespec='minutes')


def package_next(pkid, send=True):
    """يحجز جلسة الباقة القادمة بعد المدة المحددة ويبعت تأكيد للمريضة."""
    pk = q("""SELECT pk.*, p.name pname, p.email pemail, p.phone pphone, s.name sname
              FROM packages pk JOIN patients p ON p.id=pk.patient_id
              JOIN services s ON s.id=pk.service_id WHERE pk.id=?""", (pkid,), one=True)
    if not pk or not pk['active']:
        return None, 'الباقة مش نشطة'
    left = (pk['total'] or 0) - (pk['used'] or 0)
    if left <= 0:
        return None, 'الباقة خلصت'
    iv = pk['interval_days'] or int(setting('package_interval_days') or 21)
    last = q("""SELECT date, time, doctor_id FROM sessions WHERE patient_id=? AND service_id=?
                ORDER BY date DESC LIMIT 1""", (pk['patient_id'], pk['service_id']), one=True)
    base = datetime.date.fromisoformat(last['date']) if last else DB.today()
    nd = base + datetime.timedelta(days=iv)
    doc = pk['doctor_id'] or (last['doctor_id'] if last else None)
    if not doc:
        r = q("SELECT id FROM doctors WHERE session_minutes>0 ORDER BY active DESC, id LIMIT 1", one=True)
        doc = r['id'] if r else None
    tm = last['time'] if last else '17:00'
    offs = set()
    drow = q("SELECT off_day FROM doctors WHERE id=?", (doc,), one=True) if doc else None
    if drow and drow['off_day']:
        offs.add(drow['off_day'])
    crow = q("SELECT off_day FROM centers WHERE is_main=1", one=True)
    if crow and crow['off_day']:
        offs.add(crow['off_day'])
    for _ in range(14):
        if DB.WEEKDAYS[nd.weekday()] in offs:
            nd = nd + datetime.timedelta(days=1)
        else:
            break
    token = secrets.token_urlsafe(9)
    aid = ex("""INSERT INTO appointments(patient_id,doctor_id,service_id,date,time,status,price,notes,
                created_at,channel,token,confirmed)
                VALUES(?,?,?,?,?,'booked',?,?,?,?,?,0)""",
             (pk['patient_id'], doc, pk['service_id'], DB.iso(nd), tm, 0,
              'جلسة باقة تلقائية (%d من %d)' % ((pk['used'] or 0) + 1, pk['total']),
              _now(), 'باقة', token))
    ex("UPDATE packages SET next_date=?, doctor_id=COALESCE(doctor_id,?) WHERE id=?", (DB.iso(nd), doc, pkid))
    if send:
        link = '%s/c/%s' % (public_base(), token)
        body = msg_render('package_next', {
            'patient_name': pk['pname'], 'service': pk['sname'], 'date': DB.day_ar(DB.iso(nd)),
            'time': DB.t12(tm), 'doctor': (q("SELECT name FROM doctors WHERE id=?", (doc,), one=True) or {'name': ''})['name'],
            'link': link})
        ex("INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref) VALUES(?,?,?,?,?,?,?)",
           (_now(), pk['patient_id'], 'package_next', pk['pphone'] or '', 'sent', body, str(aid)))
        email_patient(pk['patient_id'], 'جلسة الباقة القادمة — %s' % setting('center_name'), body,
                      'package_next', str(aid))
    return aid, 'تم حجز جلسة الباقة يوم %s' % DB.day_ar(DB.iso(nd))


@app.route('/packages/<int:pkid>/next', methods=['POST'])
def package_next_route(pkid):
    f = request.form
    if f.get('interval_days'):
        try:
            ex("UPDATE packages SET interval_days=? WHERE id=?", (int(f['interval_days']), pkid))
        except Exception:
            pass
    aid, msg = package_next(pkid)
    flash(msg, 'ok' if aid else 'err')
    return redirect(f.get('next') or '/packages')


# ---------------- الصور قبل وبعد + إقناع ----------------
@app.route('/patients/<int:pid>/photos', methods=['POST'])
def patient_photo_add(pid):
    f = request.files.get('photo')
    kind = request.form.get('kind') or 'before'
    if not f or not f.filename:
        flash('اختاري صورة الأول', 'err')
        return redirect('/patients/%d' % pid)
    ext = os.path.splitext(f.filename)[1].lower() or '.jpg'
    if ext not in ('.jpg', '.jpeg', '.png', '.webp'):
        flash('الصور المسموحة: jpg / png / webp', 'err')
        return redirect('/patients/%d' % pid)
    _ensure_dir(PHOTO_DIR)
    fn = 'p%d-%s-%s%s' % (pid, kind, datetime.datetime.now().strftime('%Y%m%d%H%M%S'), ext)
    f.save(os.path.join(PHOTO_DIR, fn))
    ex("""INSERT INTO patient_photos(patient_id,kind,file,note,ts,session_id) VALUES(?,?,?,?,?,?)""",
       (pid, kind, fn, request.form.get('note', ''), _now(), None))
    flash('تم حفظ الصورة', 'ok')
    return redirect('/patients/%d#photos' % pid)


@app.route('/sessions/<int:sid>/photos', methods=['POST'])
def session_photo_add(sid):
    """صور قبل/بعد من شاشة الجلسة نفسها (بتتربط بالجلسة)."""
    srow = q("SELECT * FROM sessions WHERE id=?", (sid,), one=True)
    if not srow:
        abort(404)
    pid = srow['patient_id']
    saved = 0
    for kind in ('before', 'after'):
        f = request.files.get(kind)
        if not f or not f.filename:
            continue
        ext = os.path.splitext(f.filename)[1].lower() or '.jpg'
        if ext not in ('.jpg', '.jpeg', '.png', '.webp'):
            flash('الصور المسموحة: jpg / png / webp', 'err')
            continue
        _ensure_dir(PHOTO_DIR)
        fn = 'p%d-%s-s%d-%s%s' % (pid, kind, sid,
                                  datetime.datetime.now().strftime('%Y%m%d%H%M%S'), ext)
        f.save(os.path.join(PHOTO_DIR, fn))
        ex("""INSERT INTO patient_photos(patient_id,kind,file,note,ts,session_id)
              VALUES(?,?,?,?,?,?)""",
           (pid, kind, fn, (request.form.get('note') or '').strip(), _now(), sid))
        saved += 1
    if saved:
        flash('تم حفظ %d صورة للجلسة' % saved, 'ok')
    else:
        flash('اختاري صورة قبل أو بعد الأول', 'err')
    return redirect('/sessions/%d/report#photos' % sid)


@app.route('/lapsed')
def lapsed_patients():
    """مرضى منقطعين: عدّى عليهم ضعف مدة الجلسة الخاص بـتهم من غير ما يحجزوا تاني."""
    try:
        factor = float(fnum(setting('lapsed_factor'), 2) or 2)
    except Exception:
        factor = 2.0
    try:
        default_gap = int(fnum(setting('package_interval_days'), 21) or 21)
    except Exception:
        default_gap = 21
    rows = []
    for p in q("SELECT * FROM patients ORDER BY id DESC"):
        last = q("""SELECT s.date, s.time, sv.name sname, sv.next_days FROM sessions s
                    LEFT JOIN services sv ON sv.id=s.service_id
                    WHERE s.patient_id=? ORDER BY s.date DESC, s.time DESC LIMIT 1""",
                 (p['id'],), one=True)
        if not last or not last['date']:
            continue
        gap = last['next_days'] or default_gap
        try:
            days = (DB.today() - datetime.date.fromisoformat(last['date'])).days
        except Exception:
            continue
        if days < max(7, int(round(gap * factor))):
            continue
        nxt = q("""SELECT date FROM appointments WHERE patient_id=? AND date>=?
                   AND status IN ('booked','confirmed') ORDER BY date LIMIT 1""",
                (p['id'], DB.iso(DB.today())), one=True)
        txt = ('أهلاً %s 🌸 وحشتينا في %s. عدّى %d يوم على آخر جلسة (%s). '
               'تحبي نحجزلك ميعاد؟ — %s'
               % (p['name'], setting('center_name'), days, last['sname'] or '',
                  setting('center_phone') or ''))
        rows.append({'p': p, 'last': last['date'], 'sname': last['sname'] or '',
                     'days': days, 'gap': gap, 'nxt': nxt['date'] if nxt else '',
                     'wa': ('https://wa.me/%s?text=%s' % (wa_number(p['phone']), quote(txt)))
                           if p['phone'] else ''})
    rows.sort(key=lambda r: -r['days'])
    return render_template('lapsed.html', active='المرضى المنقطعين', rows=rows,
                           factor=factor, today=DB.iso(DB.today()))


@app.route('/patients/<int:pid>/photos/<int:phid>/delete', methods=['POST'])
def patient_photo_delete(pid, phid):
    r = q("SELECT * FROM patient_photos WHERE id=? AND patient_id=?", (phid, pid), one=True)
    if r:
        try:
            os.remove(os.path.join(PHOTO_DIR, r['file']))
        except Exception:
            pass
        ex("DELETE FROM patient_photos WHERE id=?", (phid,))
        flash('تم حذف الصورة', 'ok')
    return redirect('/patients/%d#photos' % pid)


@app.route('/patients/<int:pid>/consent', methods=['POST'])
def patient_consent(pid):
    f = request.files.get('signature')
    kind = request.form.get('kind') or 'تصوير قبل وبعد'
    fn = ''
    if f and f.filename:
        ext = os.path.splitext(f.filename)[1].lower() or '.png'
        _ensure_dir(CONSENT_DIR)
        fn = 'c%d-%s%s' % (pid, datetime.datetime.now().strftime('%Y%m%d%H%M%S'), ext)
        f.save(os.path.join(CONSENT_DIR, fn))
    ex("""INSERT INTO consents(patient_id,kind,note,signature_file,signed_by,ts) VALUES(?,?,?,?,?,?)""",
       (pid, kind, request.form.get('note', ''), fn,
        (g.get('user') or {}).get('name') or '', _now()))
    flash('تم تسجيل الإقناع الموقّع', 'ok')
    return redirect('/patients/%d#photos' % pid)


# ---------------- نصوص الرسائل (قوالب) ----------------
MSG_DEFAULTS = {
    'confirm': ('تأكيد الحجز', 'فوري بعد الحجز',
                'أهلاً {patient_name}، تم تأكيد حجزك: {service} — {date} الساعة {time} مع {doctor}.\n'
                'لو محتاجة تعديل: {link}\n{center}'),
    'reminder24': ('تذكير قبل الموعد', 'قبل الموعد بـ 24 ساعة',
                   'فاكرة موعدك بكرة {date} الساعة {time} — {service} مع {doctor}.\n'
                   'للتأكيد: {link}\n{center}'),
    'prep': ('تعليمات قبل الجلسة', 'قبل الموعد بيوم',
             'أهلاً {patient_name}، قبل جلسة {service} يوم {date} الساعة {time}:\n'
             '- ابعدي عن الشمس 48 ساعة\n- بلاش مكياج أو كريمات على المنطقة\n{center}'),
    'aftercare': ('تعليمات بعد الجلسة', 'بعد الجلسة بساعة',
                  'شكراً يا {patient_name}، جلسة {service} خلصت.\n'
                  'تعليمات بعد الجلسة: واقي شمس + كريم مرطب 3 مرات يومياً.\n{center}'),
    'apology': ('اعتذار وتأجيل موعد', 'وقت التأجيل',
                'أهلاً {patient_name}، مضطرين نأجل موعدك يوم {date} الساعة {time} ({service}).\n'
                'موعدك الجديد: {new_date} الساعة {new_time}.\nبنعتذر عن الإزعاج.\n{center}'),
    'package_next': ('جلسة الباقة القادمة', 'بعد كل جلسة باقة',
                     'أهلاً {patient_name}، حددنا لك جلسة {service} القادمة يوم {date} الساعة {time} مع {doctor}.\n'
                     'للتأكيد: {link}\n{center}'),
    'offer': ('عرض أو مناسبة', 'وقت إرسال العرض',
              'أهلاً {patient_name}، عندنا عرض في {center}: {offer}\nللحجز: {link}'),
    'arrival': ('تنبيه وصول مريضة للطبيبة', 'لحظة وصول المريضة',
                'وصلت {patient_name} لموعد الساعة {time} — {service}.\n{center}'),
    'welcome': ('ترحيب وفتح ملف', 'بعد تسجيل مريضة جديدة',
                'أهلاً {patient_name} 🌸\nملفك اتفتح في {center}.\n'
                'بيانات حسابك: من الكارت اللي استلمتيه، أو من هنا: {link}\n'
                'لو عندك موعد: {date} الساعة {time} — {service} مع {doctor}.\n'
                'نورتينا 🌸'),
    'rating': ('طلب تقييم', 'بعد الجلسة بيوم',
               'رأيك يهمنا يا {patient_name} — قيّمي جلستك ({service}) من هنا: {link}\n{center}'),
}

MSG_ALIASES = {'الاسم': 'patient_name', 'الخدمة': 'service', 'الطبيبة': 'doctor',
               'التاريخ': 'date', 'اليوم': 'date', 'الوقت': 'time', 'المركز': 'center',
               'الرابط': 'link'}

MSG_PLACEHOLDERS = [('{patient_name}', 'اسم المريضة'), ('{date}', 'التاريخ'), ('{time}', 'الوقت'),
                    ('{service}', 'الخدمة'), ('{doctor}', 'الطبيبة'), ('{center}', 'اسم المركز'),
                    ('{link}', 'لينك التأكيد / الحجز'), ('{new_date}', 'التاريخ الجديد'),
                    ('{new_time}', 'الوقت الجديد'), ('{offer}', 'نص العرض')]


MSG_PRESETS = [
    {'title': 'تأكيد حجز', 'timing': 'فوري بعد الحجز',
     'body': 'أهلاً {patient_name} \U0001F338\nتم تأكيد حجزك \u2705\n'
             '\U0001F4C5 {date} — \U0001F552 {time}\n'
             '\U0001F48E {service} مع {doctor}\n'
             '\U0001F4CD {center}\nلو محتاجة تعديل: {link}'},
    {'title': 'تذكير قبل الموعد', 'timing': 'قبل الموعد بـ 24 ساعة',
     'body': 'تذكير ودّي \U0001F514\nفاكرة موعدك بكرة {date} الساعة {time} — {service} مع {doctor} \U0001F64F\n'
             'أكدي حضورك من هنا: {link}\n{center}'},
    {'title': 'إلغاء موعد', 'timing': 'وقت الإلغاء',
     'body': 'أهلاً {patient_name}، بنعتذر \U0001F64F\n'
             'موعدك يوم {date} الساعة {time} ({service}) اتلغى.\n'
             'تحبي نحجزلك موعد تاني؟ ردّي علينا أو احجزي من هنا: {link}\n{center}'},
    {'title': 'اعتذار طبيب', 'timing': 'وقت إلغاء الطبيبة',
     'body': 'أهلاً {patient_name}، مضطرين نعتذر \U0001F64F\n'
             '{doctor} مش هتقدر تحضر موعدك يوم {date} الساعة {time} ({service}).\n'
             'موعدك الجديد: \U0001F4C5 {new_date} — \U0001F552 {new_time}\n'
             'بنعتذر عن الإزعاج \U0001F338\n{center}'},
    {'title': 'شكر بعد الزيارة', 'timing': 'بعد الجلسة بساعة',
     'body': 'شكراً يا {patient_name} \U0001F338\n'
             'نورتينا اليوم في جلسة {service}.\n'
             'لو حابة تقيّمي تجربتك: \u2B50 {link}\n{center}'},
]


def msg_body(kind):
    t = q("SELECT body FROM msg_templates WHERE kind=? ORDER BY id LIMIT 1", (kind,), one=True)
    if t and (t['body'] or '').strip():
        return t['body']
    return MSG_DEFAULTS.get(kind, ('', '', ''))[2]


def msg_render(kind, ctx=None):
    """ياخد نص الرسالة ويستبدل المتغيرات."""
    ctx = dict(ctx or {})
    ctx.setdefault('center', setting('center_name'))
    body = msg_body(kind)
    for k, v in ctx.items():
        val = '' if v is None else str(v)
        body = body.replace('{%s}' % k, val)
        for ar, en in MSG_ALIASES.items():
            if en == k:
                body = body.replace('{%s}' % ar, val)
    return body


def msg_sample_ctx():
    return {'patient_name': 'سارة إبراهيم', 'date': DB.day_ar(DB.today()),
            'time': DB.t12('17:30'), 'service': 'ليزر وجه', 'doctor': 'د. هبة عبد الرحمن',
            'center': setting('center_name'), 'link': 'http://127.0.0.1:5055/c/xxxx',
            'new_date': DB.day_ar(DB.iso(DB.today() + datetime.timedelta(days=3))),
            'new_time': DB.t12('18:00'), 'offer': 'خصم 20% على تنظيف البشرة'}


@app.route('/settings/messages')
def settings_messages():
    rows = q("SELECT * FROM msg_templates ORDER BY id")
    have = {r['kind'] for r in rows}
    for k, v in MSG_DEFAULTS.items():
        if k not in have:
            ex("INSERT INTO msg_templates(kind,title,timing,body,enabled) VALUES(?,?,?,?,1)", (k, v[0], v[1], v[2]))
    rows = q("SELECT * FROM msg_templates ORDER BY id")
    have = {r['kind'] for r in rows}
    missing = [{'kind': k, 'title': v[0], 'timing': v[1], 'body': v[2], 'enabled': 1, 'id': 0}
               for k, v in MSG_DEFAULTS.items() if k not in have]
    sample = msg_sample_ctx()
    previews = {k: msg_render(k, sample) for k in MSG_DEFAULTS}
    return render_template('msg_templates.html', active='الرسائل التلقائية', rows=rows,
                           missing=missing, previews=previews, sample=sample,
                           placeholders=MSG_PLACEHOLDERS, defaults=MSG_DEFAULTS,
                           presets=MSG_PRESETS)


@app.route('/settings/messages/<int:tid>/save', methods=['POST'])
def settings_message_save(tid):
    body = request.form.get('body', '')
    title = request.form.get('title', '')
    timing = request.form.get('timing', '')
    if tid:
        ex("UPDATE msg_templates SET body=?, title=COALESCE(NULLIF(?,''),title), timing=? WHERE id=?",
           (body, title, timing, tid))
    else:
        kind = request.form.get('kind', '')
        ex("INSERT INTO msg_templates(kind,title,timing,body,enabled) VALUES(?,?,?,?,1)",
           (kind, title or MSG_DEFAULTS.get(kind, ('', '', ''))[0], timing, body))
    flash('تم حفظ نص الرسالة', 'ok')
    return redirect('/settings/messages')


@app.route('/settings/messages/<int:tid>/reset', methods=['POST'])
def settings_message_reset(tid):
    r = q("SELECT * FROM msg_templates WHERE id=?", (tid,), one=True)
    if r and r['kind'] in MSG_DEFAULTS:
        t, tm, b = MSG_DEFAULTS[r['kind']]
        ex("UPDATE msg_templates SET body=?, title=?, timing=? WHERE id=?", (b, t, tm, tid))
        flash('تم رجوع النص للافتراضي', 'ok')
    return redirect('/settings/messages')


# ---------------- تنبيهات الإدارة ----------------
def _rate_window(d1, d2):
    tot = q("SELECT COUNT(*) c FROM appointments WHERE date>=? AND date<?", (d1, d2), one=True)['c']
    bad = q("""SELECT COUNT(*) c FROM appointments WHERE date>=? AND date<?
               AND status IN ('no_show','cancelled')""", (d1, d2), one=True)['c']
    return tot, bad, (100.0 * bad / tot if tot else 0.0)


def _rat_window(d1, d2):
    rows = q("""SELECT r.* FROM ratings r WHERE substr(r.created_at,1,10)>=?
                AND substr(r.created_at,1,10)<? """, (d1, d2))
    if not rows:
        return 0, 0.0
    v = sum((r['r_session'] + r['r_staff'] + r['r_place'] + r['r_treatment']) / 4.0 for r in rows) / len(rows)
    return len(rows), round(v, 2)


def compute_alerts(save=True):
    today = DB.today()
    iso = DB.iso
    out = []
    t1, b1, r1 = _rate_window(iso(today - datetime.timedelta(days=6)), iso(today + datetime.timedelta(days=1)))
    t2, b2, r2 = _rate_window(iso(today - datetime.timedelta(days=13)), iso(today - datetime.timedelta(days=6)))
    if t1 >= 8 and r1 >= 15 and (r1 - r2) >= 5:
        out.append({'kind': 'no_show', 'severity': 'high', 'title': 'نسبة عدم الحضور طلعت',
                    'body': 'آخر 7 أيام: %.0f%% (%d من %d) — قبل كده %.0f%%. راجعي التأكيدات والمتابعة.'
                            % (r1, b1, t1, r2)})
    n1, a1 = _rat_window(iso(today - datetime.timedelta(days=6)), iso(today + datetime.timedelta(days=1)))
    n2, a2 = _rat_window(iso(today - datetime.timedelta(days=13)), iso(today - datetime.timedelta(days=6)))
    if n1 >= 3 and n2 >= 3 and a2 and a1 <= a2 - 0.3:
        out.append({'kind': 'rating', 'severity': 'mid', 'title': 'متوسط التقييم نزل',
                    'body': 'آخر 7 أيام: %s/5 (%d تقييم) — قبل كده %s/5. شوفي ملاحظات المرضى.' % (a1, n1, a2)})
    elif n1 >= 3 and a1 <= 3.5:
        out.append({'kind': 'rating_low', 'severity': 'mid', 'title': 'التقييم واطي',
                    'body': 'متوسط آخر 7 أيام %s/5 من %d تقييم.' % (a1, n1)})
    if save:
        for x in out:
            done = q("SELECT 1 FROM alerts WHERE kind=? AND ref=?", (x['kind'], iso(today)), one=True)
            if not done:
                ex("""INSERT INTO alerts(ts,kind,severity,title,body,seen,ref) VALUES(?,?,?,?,?,0,?)""",
                   (_now(), x['kind'], x['severity'], x['title'], x['body'], iso(today)))
    return out


ALERT_KINDS = [('stock', 'مخزون', 'inventory'), ('appointment', 'حجوزات', 'appointments'),
               ('booking', 'حجوزات', 'appointments'), ('rating', 'تقييمات', 'ratings'),
               ('rating_low', 'تقييمات', 'ratings'), ('no_show', 'عدم الحضور', 'appointments'),
               ('late_arrival', 'تأخر عن الموعد', 'appointments'),
               ('permissions', 'صلاحيات', 'users'), ('backup', 'نسخ احتياطي', 'backup'),
               ('expense', 'مصاريف', 'expenses'), ('report', 'تقارير', 'reports'),
               ('appt', 'حجوزات', 'appointments'), ('birthday', 'عيد ميلاد', 'patients'),
               ('rate', 'شكر وتقييم', 'patients'), ('staff_absent', 'حضور الموظفين', 'users'),
               ('salary_due', 'المرتبات', 'users'), ('next_visit', 'الجلسة الجاية', 'sessions'),
               ('lapsed', 'مرضى منقطعين', 'patients')]
ALERT_MODULE = {k: m for k, _, m in ALERT_KINDS}
ALERT_LABEL = {k: l for k, l, _ in ALERT_KINDS}


def alert_link(a):
    """لينك التنبيه حسب نوعه."""
    k = a['kind'] or ''
    if k == 'stock':
        return '/inventory?low=1'
    if k in ('no_show', 'appointment', 'booking', 'late_arrival'):
        return '/appointments'
    if k in ('rating', 'rating_low'):
        return '/ratings'
    if k == 'permissions':
        return '/permissions'
    if k == 'backup':
        return '/backup'
    if k == 'expense':
        return '/expenses'
    if k == 'appt':
        return '/appointments?tab=unconfirmed'
    if k == 'birthday':
        return '/messages/bulk?audience=birthday'
    if k == 'rate':
        return '/messages/bulk?audience=thanks'
    if k == 'staff_absent':
        return '/hr/attendance'
    if k == 'salary_due':
        return '/hr'
    if k == 'next_visit':
        _r = str(a['ref'] or '')
        if _r.isdigit():
            return '/sessions/%s/report' % _r
        return '/appointments?tab=upcoming'
    if k == 'lapsed':
        return '/lapsed'
    return '/dashboard'


def alerts_for_user(limit=None):
    u = g.get('user') or {}
    rows = q("SELECT * FROM alerts ORDER BY id DESC" + (" LIMIT %d" % limit if limit else ""))
    if u.get('role') == 'manager':
        return rows
    p = user_perms()
    allowed = {k for k, mod in ALERT_MODULE.items() if (p.get(mod) or {}).get('can_view')}
    return [r for r in rows if (r['kind'] or '') in allowed]


@app.route('/alerts')
def alerts_page():
    kind = request.args.get('k') or ''
    rows = alerts_for_user()
    if kind:
        rows = [r for r in rows if r['kind'] == kind]
    kinds = sorted({(r['kind'] or '') for r in alerts_for_user() if r['kind']})
    unread = len([r for r in alerts_for_user() if not r['seen']])
    return render_template('alerts.html', active='التنبيهات', rows=rows, kinds=kinds, sel_kind=kind,
                           unread=unread, total=len(rows), kind_label=ALERT_LABEL, alert_link=alert_link)


@app.route('/alerts/read-all', methods=['POST'])
def alerts_read_all():
    ids = [r['id'] for r in alerts_for_user()]
    for i in ids:
        ex("UPDATE alerts SET seen=1 WHERE id=?", (i,))
    flash('تم تحديد كل التنبيهات كمقروءة', 'ok')
    return redirect('/alerts')


@app.route('/alerts/<int:aid>/seen', methods=['POST'])
def alert_seen(aid):
    ex("UPDATE alerts SET seen=1 WHERE id=?", (aid,))
    return redirect(request.form.get('next') or '/dashboard')


# ---------------- إغلاق اليوم (طارئ) ----------------
@app.route('/day/close', methods=['POST'])
def day_close():
    day = request.form.get('day') or DB.iso(DB.today())
    target = request.form.get('target') or DB.iso(DB.today() + datetime.timedelta(days=1))
    reason = request.form.get('reason') or 'ظرف طارئ'
    if target <= day:
        flash('اختاري يوم بعد اليوم اللي بتقفليه', 'err')
        return redirect(request.form.get('next') or '/today')
    rows = q("""SELECT a.*, p.name pname, p.phone pphone FROM appointments a JOIN patients p ON p.id=a.patient_id
                WHERE a.date=? AND a.status IN ('booked','arrived','in_session')""", (day,))
    n = 0
    for r in rows:
        ex("""UPDATE appointments SET date=?, status='booked', confirmed=0,
              notes=COALESCE(notes,'')||? WHERE id=?""",
           (target, ' | اتأجل — ' + reason, r['id']))
        body = msg_render('apology', {
            'patient_name': r['pname'], 'date': DB.day_ar(day), 'time': DB.t12(r['time']),
            'service': (q("SELECT name FROM services WHERE id=?", (r['service_id'],), one=True) or {'name': ''})['name'],
            'new_date': DB.day_ar(target), 'new_time': DB.t12(r['time'])}) + '\n(السبب: %s)' % reason
        ex("INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref) VALUES(?,?,?,?,?,?,?)",
           (_now(), r['patient_id'], 'day_close', r['pphone'] or '', 'sent', body, str(r['id'])))
        try:
            email_patient(r['patient_id'], 'تأجيل موعدك — %s' % setting('center_name'), body,
                          'day_close', str(r['id']))
        except Exception:
            pass
        n += 1
    ex("""INSERT INTO audit_log(ts,user_id,user_name,role,action,detail,ip) VALUES(?,?,?,?,?,?,?)""",
       (_now(), (g.get('user') or {}).get('id'), (g.get('user') or {}).get('name'),
        (g.get('user') or {}).get('role'), 'إغلاق يوم',
        '%s → %s · %d موعد · %s' % (day, target, n, reason), request.remote_addr or ''))
    flash('تم تأجيل %d موعد ليوم %s وبعتنا اعتذار للمريضات' % (n, DB.day_ar(target)), 'ok')
    return redirect(request.form.get('next') or '/today')


# ---------------- غياب طبيبة: إعادة توزيع أو تأجيل ----------------
def doctor_candidates(service_id, date, time, exclude_id):
    out = []
    wd = DB.WEEKDAYS[datetime.date.fromisoformat(date).weekday()]
    for d in q("""SELECT DISTINCT d.* FROM doctors d JOIN doctor_services ds ON ds.doctor_id=d.id
                  WHERE ds.service_id=? AND d.active=1 AND d.id!=? ORDER BY d.id""", (service_id, exclude_id)):
        if (d['off_day'] or '') == wd:
            continue
        busy = q("""SELECT 1 FROM appointments WHERE doctor_id=? AND date=? AND time=?
                    AND status IN ('booked','arrived','in_session')""", (d['id'], date, time), one=True)
        if busy:
            continue
        gone = q("SELECT 1 FROM doctor_off WHERE doctor_id=? AND date=?", (d['id'], date), one=True)
        if gone:
            continue
        out.append({'id': d['id'], 'name': d['name']})
    return out


@app.route('/doctors/<int:did>/off', methods=['GET', 'POST'])
def doctor_off_page(did):
    doc = q("SELECT * FROM doctors WHERE id=?", (did,), one=True)
    if not doc:
        abort(404)
    day = request.values.get('date') or DB.iso(DB.today())
    if request.method == 'POST':
        ex("""INSERT INTO doctor_off(doctor_id,date,reason,ts) VALUES(?,?,?,?)""",
           (did, day, request.form.get('reason', ''), _now()))
        flash('تم تسجيل غياب %s يوم %s — راجعي المواعيد تحت' % (doc['name'], DB.day_ar(day)), 'ok')
        return redirect('/doctors/%d/off?date=%s' % (did, day))
    rows = [dict(r) for r in appt_rows("a.doctor_id=? AND a.date=? AND a.status IN ('booked','arrived','in_session')",
                                       (did, day))]
    for r in rows:
        r['cands'] = doctor_candidates(r['service_id'], r['date'], r['time'], did)
    offs = q("SELECT * FROM doctor_off WHERE doctor_id=? ORDER BY date DESC LIMIT 10", (did,))
    return render_template('doctor_off.html', active='الأطباء', doc=doc, day=day, rows=rows, offs=offs)


@app.route('/appointments/<int:aid>/reassign', methods=['POST'])
def appt_reassign(aid):
    a = appt_rows("a.id=?", (aid,), order='a.id')[0]
    newdoc = q("SELECT * FROM doctors WHERE id=?", (request.form.get('doctor_id'),), one=True)
    if not newdoc:
        flash('اختاري طبيبة', 'err')
        return redirect(request.form.get('next') or '/today')
    ex("UPDATE appointments SET doctor_id=?, confirmed=0 WHERE id=?", (newdoc['id'], aid))
    body = msg_render('apology', {
        'patient_name': a['pname'], 'date': DB.day_ar(a['date']), 'time': DB.t12(a['time']),
        'service': a['sname'], 'new_date': DB.day_ar(a['date']), 'new_time': DB.t12(a['time'])}) + \
        '\n(%s الجديد%s: %s بدل %s)' % (dword(newdoc), 'ة' if is_female(newdoc) else '', newdoc['name'], a['dname'])
    ex("INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref) VALUES(?,?,?,?,?,?,?)",
       (_now(), a['patient_id'], 'reassign', a['pphone'] or '', 'sent', body, str(aid)))
    try:
        email_patient(a['patient_id'], 'تغيير الطبيبة في موعدك — %s' % setting('center_name'), body,
                      'reassign', str(aid))
    except Exception:
        pass
    ex("""INSERT INTO audit_log(ts,user_id,user_name,role,action,detail,ip) VALUES(?,?,?,?,?,?,?)""",
       (_now(), (g.get('user') or {}).get('id'), (g.get('user') or {}).get('name'),
        (g.get('user') or {}).get('role'), 'إعادة توزيع موعد',
        'موعد %d من %s إلى %s' % (aid, a['dname'], newdoc['name']), request.remote_addr or ''))
    flash('تم تحويل الموعد لـ %s وبعتنا رسالة للمريضة' % newdoc['name'], 'ok')
    return redirect(request.form.get('next') or '/today')


@app.route('/appointments/<int:aid>/move', methods=['POST'])
def appt_move(aid):
    a = appt_rows("a.id=?", (aid,), order='a.id')[0]
    nd = request.form.get('date') or a['date']
    nt = request.form.get('time') or a['time']
    ex("UPDATE appointments SET date=?, time=?, status='booked', confirmed=0 WHERE id=?", (nd, nt, aid))
    body = msg_render('apology', {
        'patient_name': a['pname'], 'date': DB.day_ar(a['date']), 'time': DB.t12(a['time']),
        'service': a['sname'], 'new_date': DB.day_ar(nd), 'new_time': DB.t12(nt)}) + \
        '\n(%s: %s)' % (dword(a), a['dname'])
    ex("INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref) VALUES(?,?,?,?,?,?,?)",
       (_now(), a['patient_id'], 'move', a['pphone'] or '', 'sent', body, str(aid)))
    try:
        email_patient(a['patient_id'], 'تغيير موعدك — %s' % setting('center_name'), body, 'move', str(aid))
    except Exception:
        pass
    flash('تم تأجيل الموعد وبعتنا رسالة للمريضة', 'ok')
    return redirect(request.form.get('next') or '/today')


# ---------------- سجل الموعد + نقل مواعيد الطبيبة المعتذرة ----------------
def appt_log_add(aid, action, note='', frm='', to='', old_d='', old_t='', new_d='', new_t=''):
    u = g.get('user') or {}
    try:
        ex("""INSERT INTO appt_log(appt_id,ts,action,note,from_doctor,to_doctor,old_date,old_time,
              new_date,new_time,user_name) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
           (aid, _now(), action, note or '', frm or '', to or '', old_d or '', old_t or '',
            new_d or '', new_t or '', u.get('name') or ''))
    except Exception:
        pass


def appt_log_last(ids):
    """آخر سطر في سجل كل موعد — للعرض في قائمة الطبيبة."""
    ids = [int(i) for i in (ids or []) if str(i).isdigit()]
    if not ids:
        return {}
    out = {}
    try:
        ph = ','.join('?' * len(ids))
        for r in q("SELECT * FROM appt_log WHERE appt_id IN (%s) ORDER BY id" % ph, tuple(ids)):
            out[r['appt_id']] = r
    except Exception:
        pass
    return out


def _iso_ok(day):
    try:
        datetime.date.fromisoformat((day or '').strip())
        return True
    except Exception:
        return False


@app.route('/api/free-slots')
@role_required('manager', 'secretary')
def api_free_slots():
    """المواعيد الفاضية لطبيبة في يوم — لتحديد موعد النقل."""
    did = request.args.get('doctor_id', type=int)
    day = (request.args.get('date') or '').strip() or DB.iso(DB.today())
    sid = request.args.get('service_id', type=int)
    if not did or not _iso_ok(day):
        return jsonify({'ok': False, 'slots': []})
    sl = free_slots(did, day, sid, take=24)
    return jsonify({'ok': True, 'date': day, 'slots': [{'v': t, 'l': DB.t12(t)} for t in sl]})


@app.route('/appointments/excuse-transfer', methods=['POST'])
@role_required('manager', 'secretary')
def appt_excuse_transfer():
    """نقل مواعيد الطبيبة المعتذرة: ليوم تاني معاها، أو تحويلها لطبيبة تانية."""
    next_url = request.form.get('next') or '/appointments?tab=today'
    ids = [int(i) for i in request.form.getlist('ids') if str(i).isdigit()]
    if not ids:
        flash('اختاري المواعيد اللي هتتنقل', 'err')
        return redirect(next_url)
    mode = request.form.get('mode') or 'reschedule'
    day = (request.form.get('date') or '').strip()
    if not _iso_ok(day):
        flash('اختاري اليوم الجديد', 'err')
        return redirect(next_url)
    t0 = (request.form.get('time') or '').strip()
    if t0 and not re.match(r'^\d{1,2}:\d{2}$', t0):
        t0 = ''
    newdoc = None
    if mode == 'doctor':
        newdoc = q("SELECT * FROM doctors WHERE id=?", (request.form.get('doctor_id'),), one=True)
        if not newdoc:
            flash('اختاري الطبيبة اللي هتتحول لها المواعيد', 'err')
            return redirect(next_url)
    ok, skipped = 0, []
    for aid in ids:
        rows = appt_rows("a.id=?", (aid,), order='a.id')
        if not rows:
            continue
        a = rows[0]
        if a['status'] in ('cancelled', 'done'):
            skipped.append(a['pname'])
            continue
        target = newdoc['id'] if newdoc else a['doctor_id']
        slots = [t for t in free_slots(target, day, a['service_id'], take=24) if (not t0 or t >= t0)]
        if not slots:
            skipped.append(a['pname'])
            continue
        nt = slots[0]
        old_d, old_t, old_doc, old_dname = a['date'], a['time'], a['doctor_id'], a['dname']
        tdoc = q("SELECT * FROM doctors WHERE id=?", (target,), one=True)
        tname = tdoc['name'] if tdoc else old_dname
        ex("""UPDATE appointments SET doctor_id=?, date=?, time=?, status='booked', confirmed=0
              WHERE id=?""", (target, day, nt, aid))
        body = msg_render('apology', {
            'patient_name': a['pname'], 'date': DB.day_ar(old_d), 'time': DB.t12(old_t),
            'service': a['sname'], 'new_date': DB.day_ar(day), 'new_time': DB.t12(nt)})
        if target != old_doc:
            body += '\n(%s الجديدة: %s)' % (dword(tdoc) if tdoc else 'الطبيبة', tname)
        else:
            body += '\n(%s: %s)' % (dword(a), tname)
        ex("INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref) VALUES(?,?,?,?,?,?,?)",
           (_now(), a['patient_id'], 'move', a['pphone'] or '', 'sent', body, str(aid)))
        try:
            email_patient(a['patient_id'], 'تغيير موعدك — %s' % setting('center_name'), body, 'move', str(aid))
        except Exception:
            pass
        note = 'اتنقلت من %s إلى %s بتاريخ %s الساعة %s' % (
            old_dname or '—', tname or '—', DB.day_ar(day), DB.t12(nt))
        appt_log_add(aid, 'transfer', note, old_dname, tname, old_d, old_t, day, nt)
        try:
            ex("INSERT INTO audit_log(ts,user_name,action,detail) VALUES(?,?,?,?)",
               (_now(), (g.get('user') or {}).get('name', ''), 'نقل موعد', note))
        except Exception:
            pass
        ok += 1
    if ok:
        flash('اتنقل %d موعد وبعتنا رسالة للمريضات بالتغيير' % ok, 'ok')
    if skipped:
        flash('مش اتنقل: %s (لا يوجد موعد فاضي أو الموعد مقفول)' % '، '.join(skipped), 'err')
    return redirect(next_url)


# ---------------- doctor ----------------
def doctor_id():
    if not g.user or not g.user.get('doctor_id'):
        abort(403)
    return g.user['doctor_id']

@app.route('/doctor')
def doctor_dashboard():
    did = doctor_id()
    d = q("SELECT * FROM doctors WHERE id=?", (did,), one=True)
    rows = today_appts(did)
    up = upcoming_appts(did)
    groups = []
    for r in up:
        if not groups or groups[-1]['date'] != r['date']:
            groups.append({'date': r['date'], 'label': DB.day_ar(r['date']), 'rows': []})
        groups[-1]['rows'].append(r)
    sch = doctor_schedule(did)
    return render_template('doctor_dashboard.html', active='مواعيدي', d=d, rows=rows, groups=groups, sch=sch,
                           remaining=len([r for r in rows if r['status'] in ('booked', 'arrived')]))

@app.route('/me')
@role_required('doctor')
def self_file():
    return redirect('/doctors/%d' % doctor_id())

def _session_editor_only(where='/today'):
    """الجلسة وتعديلاتها من عمل الطبيبة (أو المدير) — مش السكرتيرة."""
    if (g.get('user') or {}).get('role') not in ('manager', 'doctor'):
        flash('تعديل الجلسة من عمل الطبيبة بس — تقدر تشوفيها من صفحة الموعد.', 'err')
        return redirect(where)
    return None


def _session_close_mail(sid):
    """إيميل لمدير البرنامج عند إنهاء الجلسة — بتفاصيل الجلسة والروشتة مرفقة.

    بيرجع (status, detail) زي mailer.send. لو اتبعت قبل كده مش بيتبعت تاني.
    """
    row = q("SELECT close_mail FROM sessions WHERE id=?", (sid,), one=True)
    if row and (row['close_mail'] or '').startswith('sent'):
        return 'sent', 'already'
    to = (setting('close_email') or setting('alert_emails') or setting('smtp_user') or '').strip()
    if not to:
        ex("UPDATE sessions SET close_mail=? WHERE id=?", ('skipped:no-address', sid))
        return 'skipped', 'لا يوجد بريد إلكتروني للمدير'
    d = presc_data(sid)
    if not d:
        return 'skipped', 'الجلسة مش موجودة'
    srow = q("""SELECT s.*, sv.name sname FROM sessions s LEFT JOIN services sv ON sv.id=s.service_id
                WHERE s.id=?""", (sid,), one=True)
    items = q("SELECT name, qty, unit FROM session_items WHERE session_id=?", (sid,))
    meds = d.get('meds') or []
    money = []
    try:
        _price = float(srow['price'] or 0)
        _disc = float(srow['discount'] or 0)
        _extra = float((srow['items_charge'] if 'items_charge' in srow.keys() else 0) or 0)
        _paid = float(session_paid(sid) or 0)
        _total = round(_price - _disc + _extra, 2)
        _due = round(_total - _paid, 2)
        money = [('سعر الجلسة', _price), ('الخصم', _disc), ('إضافات', _extra),
                 ('الإجمالي', _total), ('المدفوع', _paid), ('المتبقي', _due)]
    except Exception:
        money = []

    lines = ['المريضة: %s — ملف %s' % (d['patient'], (srow['pcode'] if 'pcode' in srow.keys() else '') or ''),
             'الخدمة: %s' % (srow['sname'] or ''),
             'الطبيبة: %s' % d['doctor'],
             'التاريخ: %s' % d['date_label'],
             'الحالة: تم إنهاء الجلسة']
    if items:
        lines.append('')
        lines.append('المستهلكات:')
        for it in items:
            lines.append('- %s: %s %s' % (it['name'], it['qty'], it['unit'] or ''))
    if (srow['beforecare'] or '').strip():
        lines += ['', 'تعليمات قبل الجلسة:', srow['beforecare'].strip()]
    if (srow['aftercare'] or '').strip():
        lines += ['', 'تعليمات بعد الجلسة:', srow['aftercare'].strip()]
    if meds:
        lines.append('')
        lines.append('الروشتة:')
        for m in meds:
            lines.append('- %s — %s — %s — %s' % (m['name'], m['dose'], m['freq'], m['dur']))
    if money:
        lines += ['', 'الحسابات:'] + ['- %s: %s' % (k, DB.fmt(v)) for k, v in money]
    body = '\n'.join(lines)

    def esc(x):
        return _esc(str(x or ''))

    TH = ('padding:7px 9px;background:#F6EFE6;border:1px solid #E7D9C4;font-size:12px;'
          'font-weight:700;color:#7C4356;text-align:right')
    TD = 'padding:7px 9px;border:1px solid #E7D9C4;font-size:12px;text-align:right'
    TBL = ('width:100%;max-width:600px;border-collapse:collapse;margin:0 0 14px;'
           'background:#fff;direction:rtl')
    HD = 'margin:14px 0 6px;font-size:13px;color:#7C4356'

    html = ['<div dir="rtl" style="font-family:Tahoma,Arial,sans-serif;color:#3b2f2a;background:#FBF7F1;padding:12px">']
    html.append('<h2 style="margin:0 0 12px;color:#7C4356;font-size:16px">إنهاء جلسة — %s</h2>' % esc(setting('center_name')))
    html.append('<div style="%s">' % HD + 'تفاصيل الجلسة</div>')
    html.append('<table style="%s"><tr><th style="%s">البند</th><th style="%s">التفاصيل</th></tr>' % (TBL, TH, TH))
    for k, v in (('المريضة', d['patient']), ('رقم الملف', (srow['pcode'] if 'pcode' in srow.keys() else '') or '—'),
                 ('الخدمة', srow['sname'] or '—'), ('الطبيبة', d['doctor']),
                 ('التاريخ والوقت', d['date_label']), ('الحالة', 'تم إنهاء الجلسة')):
        html.append('<tr><td style="%s;font-weight:700;width:34%%">%s</td><td style="%s">%s</td></tr>'
                    % (TD, esc(k), TD, esc(v)))
    html.append('</table>')
    if items:
        html.append('<div style="%s">المستهلكات المستخدمة</div>' % HD)
        html.append('<table style="%s"><tr><th style="%s">الصنف</th><th style="%s">الكمية</th><th style="%s">الوحدة</th></tr>'
                    % (TBL, TH, TH, TH))
        for i in items:
            html.append('<tr><td style="%s">%s</td><td style="%s">%s</td><td style="%s">%s</td></tr>'
                        % (TD, esc(i['name']), TD, esc(i['qty']), TD, esc(i['unit'])))
        html.append('</table>')
    if (srow['beforecare'] or '').strip():
        html.append('<div style="%s">تعليمات قبل الجلسة</div>' % HD)
        html.append('<table style="%s"><tr><th style="%s">التعليمات</th></tr><tr><td style="%s;white-space:pre-line">%s</td></tr></table>'
                    % (TBL, TH, TD, esc(srow['beforecare'])))
    if (srow['aftercare'] or '').strip():
        html.append('<div style="%s">تعليمات بعد الجلسة</div>' % HD)
        html.append('<table style="%s"><tr><th style="%s">التعليمات</th></tr><tr><td style="%s;white-space:pre-line">%s</td></tr></table>'
                    % (TBL, TH, TD, esc(srow['aftercare'])))
    if meds:
        html.append('<div style="%s">الروشتة</div>' % HD)
        html.append('<table style="%s"><tr><th style="%s">الدواء</th><th style="%s">الجرعة</th><th style="%s">التكرار</th><th style="%s">المدة</th></tr>'
                    % (TBL, TH, TH, TH, TH))
        for m in meds:
            html.append('<tr><td style="%s">%s</td><td style="%s">%s</td><td style="%s">%s</td><td style="%s">%s</td></tr>'
                        % (TD, esc(m['name']), TD, esc(m['dose']), TD, esc(m['freq']), TD, esc(m['dur'])))
        html.append('</table>')
    # الحسابات — للمدير بس (الإيميل بيتبعت له، مش بيظهر للطبيبة في البرنامج)
    if money:
        html.append('<div style="%s">الحسابات</div>' % HD)
        html.append('<table style="%s"><tr><th style="%s">البند</th><th style="%s">المبلغ</th></tr>' % (TBL, TH, TH))
        for _k, _v in money:
            html.append('<tr><td style="%s">%s</td><td style="%s">%s</td></tr>'
                        % (TD, esc(_k), TD, esc('%s %s' % (DB.fmt(_v), setting('currency') or 'ج.م'))))
        html.append('</table>')
    html.append('</div>')
    html = ''.join(html)

    attachments = []
    try:
        if pdf_ready():
            data, _pd = _presc_pdf(sid, 'ar')
            if data:
                attachments.append(('prescription-%d.pdf' % sid, data, 'application/pdf'))
    except Exception:
        pass
    try:
        status, detail = mailer.send(conn(), to, 'إنهاء جلسة — %s' % d['patient'], body,
                                     attachments=attachments, html=html)
    except Exception as e:
        status, detail = 'failed', type(e).__name__
    try:
        ex("UPDATE sessions SET close_mail=? WHERE id=?", ('%s:%s' % (status, detail or ''), sid))
    except Exception:
        pass
    return status, detail


@app.route('/session/new', methods=['GET', 'POST'])
def session_record():
    guard = _session_editor_only()
    if guard:
        return guard
    # الطبيبة بتسجل باسمها، والمدير بيسجل نيابة عن أي طبيبة (شرائط اختيار الطبيبة)
    _is_mgr = (g.get('user') or {}).get('role') == 'manager'
    did = (g.get('user') or {}).get('doctor_id')
    _docs = []
    if not did:
        if not _is_mgr:
            abort(403)
        _docs = q("""SELECT d.id, d.name FROM doctors d WHERE d.active=1 AND EXISTS
                      (SELECT 1 FROM users u WHERE u.doctor_id=d.id AND u.role='doctor') ORDER BY d.id""")
        _pick = (request.values.get('doc') or '').strip()
        did = int(_pick) if _pick.isdigit() else (_docs[0]['id'] if _docs else None)
        if not did:
            abort(403)
    _after_url = '/sessions/to-send' if _is_mgr else '/my-sessions'
    appts = today_appts(did)
    if request.method == 'POST':
        f = request.form
        pid = int(f['patient_id']); sid = int(f['service_id'])
        svc = q("SELECT * FROM services WHERE id=?", (sid,), one=True)
        aid = f.get('appointment_id') or None
        cost = 0.0
        sid_new = ex("""INSERT INTO sessions(appointment_id,patient_id,doctor_id,service_id,date,time,price,discount,
                        payment_method,notes,items_cost,created_at,package_use) VALUES(?,?,?,?,?,?,?,0,'',?,?,?,0)""",
                     (aid, pid, did, sid, DB.iso(DB.today()),
                      datetime.datetime.now().strftime('%H:%M'), svc['price'], f.get('notes', ''), 0.0,
                      datetime.datetime.now().isoformat(timespec='minutes')))
        # المستهلكات اللي الطبيبة حددتها
        for cid, qty in zip(request.form.getlist('consumable_id'), request.form.getlist('consumable_qty')):
            if not cid or not qty or float(qty) <= 0:
                continue
            c = q("SELECT * FROM consumables WHERE id=?", (int(cid),), one=True)
            qty = float(qty)
            cost += qty * c['unit_cost']
            ex("INSERT INTO session_items(session_id,consumable_id,name,qty,unit,cost) VALUES(?,?,?,?,?,?)",
               (sid_new, c['id'], c['name'], qty, c['unit'], qty * c['unit_cost']))
            ex("UPDATE consumables SET qty=qty-? WHERE id=?", (qty, c['id']))
            ex("INSERT INTO stock_moves(ts,kind,consumable_id,qty,ref) VALUES(?,?,?,?,?)",
               (datetime.datetime.now().isoformat(timespec='minutes'), 'صرف', c['id'], -qty, 'جلسة طبيبة'))
        _before = (f.get('beforecare') or '').strip()
        _after = (f.get('aftercare') or '').strip()
        # تعبئة أوتوماتيك من قوالب الخدمة لو الطبيبة ما كتبتش شيء
        if not _before and (svc['prep'] or '').strip():
            _before = svc['prep'].strip()
        if not _after and (svc['aftercare'] or '').strip():
            _after = svc['aftercare'].strip()
        # أدوية الروشتة اللي في الصفحة (اتملت من القالب واتعدلت أو اتزودت) — للجلسة دي بس
        _mnames = request.form.getlist('med_name')
        _mdose = request.form.getlist('med_dose')
        _mfreq = request.form.getlist('med_freq')
        _mdur = request.form.getlist('med_dur')
        _muse = request.form.getlist('med_usage')
        _pos = 0
        _any_med = False
        for _i, _nm in enumerate(_mnames):
            _nm = (_nm or '').strip()
            if not _nm:
                continue
            _pos += 1
            _any_med = True
            ex("""INSERT INTO session_meds(session_id,name,dose,freq,dur,note,position,usage)
                  VALUES(?,?,?,?,?,?,?,?)""",
               (sid_new, _nm,
                (_mdose[_i].strip() if _i < len(_mdose) else ''),
                (_mfreq[_i].strip() if _i < len(_mfreq) else ''),
                (_mdur[_i].strip() if _i < len(_mdur) else ''),
                '', _pos, (_muse[_i].strip() if _i < len(_muse) else '')))
        # لو مفيش أدوية مكتوبة: قالب الروشتة المرتبط بالخدمة يتملى لوحده (القالب نفسه ما بيتغيرش)
        if not _any_med and (svc['presc_tpl_id'] or 0):
            _tpl = q("SELECT * FROM presc_templates WHERE id=?", (svc['presc_tpl_id'],), one=True)
            if _tpl:
                for _line in (_tpl['body'] or '').splitlines():
                    _parts = [x.strip() for x in _line.split('|')]
                    if not _parts or not _parts[0]:
                        continue
                    _pos += 1
                    ex("""INSERT INTO session_meds(session_id,name,dose,freq,dur,note,position,usage)
                          VALUES(?,?,?,?,?,?,?,?)""",
                       (sid_new, _parts[0], (_parts[1] if len(_parts) > 1 else ''),
                        (_parts[2] if len(_parts) > 2 else ''), (_parts[3] if len(_parts) > 3 else ''),
                        '', _pos, (_parts[4] if len(_parts) > 4 else '')))
        # معاملات جهاز الليزر (لو الطبيبة كتبت أي خانة)
        _lv = {k: (f.get('lsr_' + k) or '').strip() for k, _l in LASER_FIELDS}
        if any(_lv.values()):
            ex("""INSERT INTO session_laser(session_id,device,wavelength,fluence,spot_size,pulse_ms,
                  freq_hz,cooling,passes,area,note,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
               (sid_new, _lv['device'], _lv['wavelength'], _lv['fluence'], _lv['spot_size'],
                _lv['pulse_ms'], _lv['freq_hz'], _lv['cooling'], _lv['passes'], _lv['area'],
                _lv['note'], datetime.datetime.now().isoformat(timespec='minutes')))
        ex("UPDATE sessions SET items_cost=?, report=?, aftercare=?, beforecare=? WHERE id=?",
           (round(cost, 2), f.get('report', ''), _after, _before, sid_new))
        if aid:
            ex("UPDATE appointments SET status='done' WHERE id=?", (aid,))
        if (f.get('finish') or '') == '1':
            # إنهاء الجلسة: لازم البيانات تكون كاملة — بنحفظ اللي اتكتب وبنقول الناقص
            _missing = []
            if not (f.get('report') or '').strip():
                _missing.append('تقرير الجلسة')
            if not (f.get('aftercare') or '').strip():
                _missing.append('تعليمات ما بعد الجلسة')
            if _missing:
                flash('الجلسة اتحفظت، لكن ناقص: %s. كمّلها وبعدين اقفل الجلسة.'
                      % ' و'.join(_missing), 'err')
                return redirect('/session/new?appt=%s' % aid if aid else _after_url)
            ex("UPDATE sessions SET finished_at=?, finished_by=? WHERE id=?",
               (datetime.datetime.now().isoformat(timespec='minutes'),
                (g.get('user') or {}).get('name') or '', sid_new))
            try:
                _mst, _mdt = _session_close_mail(sid_new)
            except Exception as _e:
                _mst, _mdt = 'failed', type(_e).__name__
            if _mst == 'sent':
                flash('تم إنهاء الجلسة، واتبعت إيميل لمدير البرنامج', 'ok')
            elif _mst == 'skipped':
                flash('تم إنهاء الجلسة. الإيميل لمدير البرنامج ما اتبعتش: %s' % _mdt, 'err')
            else:
                flash('تم إنهاء الجلسة، لكن إيميل المدير فشل (%s) — الجلسة مقفولة عادي.' % _mdt, 'err')
            return redirect(_after_url)
        _pat = q("SELECT * FROM patients WHERE id=?", (pid,), one=True)
        _svc = q("SELECT * FROM services WHERE id=?", (sid,), one=True)
        _body = 'أهلاً %s،\n\nشكراً لحضورك جلسة %s.\n' % (_pat['name'], _svc['name'])
        if f.get('aftercare'):
            _body += '\nتعليمات ما بعد الجلسة:\n' + f['aftercare'] + '\n'
        if f.get('report'):
            _body += '\nتقرير الجلسة:\n' + f['report'] + '\n'
        if _svc and _svc['prep']:
            _body += '\nتعليمات قبل الجلسة القادمة:\n' + _svc['prep'] + '\n'
        email_patient(pid, 'تعليمات ما بعد الجلسة — %s' % setting('center_name'), _body, 'email_after', str(sid_new))
        flash('تم حفظ الجلسة', 'ok')
        return redirect(_after_url)
    items = q("SELECT * FROM consumables ORDER BY name")
    _me = q("SELECT name FROM doctors WHERE id=?", (did,), one=True)
    before_tips = ['امتنعي عن الشمس المباشرة 48 ساعة قبل الجلسة',
                   'احضري بجلد نظيف بدون كريم أو مكياج',
                   'أبلغي الطبيبة بأي دواء أو حساسية سابقة',
                   'احضري قبل الموعد بعشر دقائق']
    after_tips = ['واقي شمس بمعامل حماية 50 كل 3 ساعات',
                  'كريم مرطب لطيف مرتين يوميًا لمدة 5 أيام',
                  'تجنبي الماء الساخن والساونا 48 ساعة',
                  'بدون مقشرات أو ريتينول لمدة أسبوع']
    return render_template('session_record.html', active='الجلسات', appts=appts, items=items,
                           before_tips=before_tips, after_tips=after_tips,
                           doc_chips=([{'id': d['id'], 'name': d['name']} for d in _docs] if _docs
                                      else [{'id': did, 'name': (_me['name'] if _me else '')}]),
                           sel_doc=did, chips_url='/session/new',
                           patients=q("SELECT * FROM patients ORDER BY name"),
                           drug_names=[r['name'] for r in q("SELECT DISTINCT name FROM drugs WHERE COALESCE(active,1)=1 ORDER BY name")],
                           laser_fields=LASER_FIELDS,
                           services=q("SELECT * FROM services WHERE active=1 ORDER BY id"))

@app.route('/api/next-slots')
def api_next_slots():
    """مواعيد فاضية لطبيبة في يوم — لاختيار الموعد القادم من صفحة الجلسة."""
    role = (g.get('user') or {}).get('role')
    if role not in ('manager', 'secretary', 'doctor'):
        abort(403)
    did = request.args.get('doctor_id', type=int)
    day = (request.args.get('date') or '').strip() or DB.iso(DB.today())
    sid = request.args.get('service_id', type=int)
    if not did or not _iso_ok(day):
        return jsonify({'ok': False, 'slots': [], 'closed': False, 'msg': 'اختاري الطبيبة واليوم'})
    try:
        closed = doctor_day_closed(did, day)
    except Exception:
        closed = False
    sl = [] if closed else free_slots(did, day, sid, take=24)
    msg = ''
    if closed:
        msg = 'الطبيبة مش متاحة في اليوم ده — اختاري يوم تاني'
    elif not sl:
        msg = 'لا توجد مواعيد فاضية في اليوم ده'
    return jsonify({'ok': True, 'date': day, 'day_label': DB.day_ar(day), 'closed': closed,
                    'slots': [{'v': t, 'l': DB.t12(t)} for t in sl], 'msg': msg})


@app.route('/api/service_presc/<int:sid>')
def api_service_presc(sid):
    """أدوية قالب الروشتة المرتبط بالخدمة — بتتملى في صفحة تسجيل الجلسة قبل الحفظ."""
    guard = _session_editor_only()
    if guard:
        return guard
    svc = q("SELECT presc_tpl_id FROM services WHERE id=?", (sid,), one=True)
    meds = []
    if svc and svc['presc_tpl_id']:
        t = q("SELECT body FROM presc_templates WHERE id=?", (svc['presc_tpl_id'],), one=True)
        for line in ((t['body'] if t else '') or '').splitlines():
            parts = [x.strip() for x in line.split('|')]
            if not parts or not parts[0]:
                continue
            meds.append({'name': parts[0],
                         'dose': parts[1] if len(parts) > 1 else '',
                         'freq': parts[2] if len(parts) > 2 else '',
                         'dur': parts[3] if len(parts) > 3 else '',
                         'usage': parts[4] if len(parts) > 4 else ''})
    return jsonify({'meds': meds})

@app.route('/my-sessions')
def my_sessions():
    did = doctor_id()
    start, end = month_bounds()
    rows = q("""SELECT s.*, sv.name sname, p.name pname FROM sessions s JOIN services sv ON sv.id=s.service_id
                JOIN patients p ON p.id=s.patient_id WHERE s.doctor_id=? ORDER BY s.date DESC, s.time DESC LIMIT 40""", (did,))
    month_n = q("SELECT COUNT(*) c FROM sessions WHERE doctor_id=? AND date>=? AND date<?", (did, start, end), one=True)['c']
    _me = q("SELECT name FROM doctors WHERE id=?", (did,), one=True)
    return render_template('my_sessions.html', active='الجلسات', rows=rows, month_n=month_n,
                           month=DB.MONTHS[DB.today().month - 1],
                           doc_chips=[{'id': did, 'name': (_me['name'] if _me else '')}],
                           sel_doc=did, chips_url='/my-sessions')

@app.route('/patients/<int:pid>/clinical')
def patient_clinical(pid):
    p = q("SELECT id,code,name,age,birth_date,category,allergies,notes FROM patients WHERE id=?", (pid,), one=True)
    if not p:
        abort(404)
    sessions = q("""SELECT s.id, s.date, s.notes, s.report, sv.name sname FROM sessions s
                    JOIN services sv ON sv.id=s.service_id
                    WHERE s.patient_id=? ORDER BY s.date DESC, s.time DESC LIMIT 20""", (pid,))
    pkgs = q("""SELECT pk.*, sv.name sname FROM packages pk JOIN services sv ON sv.id=pk.service_id
                WHERE pk.patient_id=? AND pk.active=1 ORDER BY pk.id DESC""", (pid,))
    nxt = appt_rows("a.patient_id=? AND a.date>=? AND a.status!='cancelled'",
                    (pid, DB.iso(DB.today())))
    return render_template('patient_clinical.html', active='مواعيدي', p=p, sessions=sessions,
                           pkgs=pkgs, nxt=nxt[:2])

# ---------------- بوابة المريضة (QR) ----------------
def public_base():
    b = setting('public_base')
    if b:
        return b.rstrip('/')
    return request.host_url.rstrip('/')

# ---------------- حسابات المريضات ----------------
def patient_card_bytes(p):
    try:
        CARD.set_family(current_font(), font_families().get(current_font(), {}))
    except Exception:
        pass
    try:
        lf = setting('logo_file')
        CARD.set_logo(os.path.join(LOGO_DIR, lf) if lf else None)
    except Exception:
        pass
    th = THEMES[current_theme()]
    CARD.set_colors({'rose': th['rose'], 'rose_d': th['rose_d'], 'rose_l': th['rose_l'],
                     'ink': th['ink'], 'muted': th['muted'], 'line': th['line'], 'bg': th['bg']})
    link = '%s/p/%s' % (public_base(), p['token'])
    pwd = session.pop('card_pwd_%d' % p['id'], None) or DEFAULT_PW
    return CARD.build(dict(p), setting('center_name'), setting('center_en'),
                      p['username'] or '', pwd, link, p['phone'], setting('center_address') or ''), link

def card_password(p):
    """آخر باسورد اتولد للمريضة (متخزن في السشن لحد ما تتبعت)."""
    return session.get('card_pwd_%d' % p['id'], '')

@app.route('/patients/<int:pid>/reset', methods=['POST'])
def patient_reset_password(pid):
    p = q("SELECT * FROM patients WHERE id=?", (pid,), one=True)
    if not p:
        abort(404)
    new = DEFAULT_PW
    uname = _uname(p['phone'], p['code'])
    ex("UPDATE patients SET password_hash=?, username=? WHERE id=?",
       (generate_password_hash(new), uname, pid))
    session['card_pwd_%d' % pid] = new
    flash('تم رجوع كلمة المرور للافتراضي: %s — اطبعي/أرسلي الكارت للمريضة' % new, 'ok')
    return redirect('/patients/%d/card' % pid)

@app.route('/patients/<int:pid>/card')
@need_part('patients', 'print', 'view')
def patient_card_page(pid):
    p = q("SELECT * FROM patients WHERE id=?", (pid,), one=True)
    if not p:
        abort(404)
    link = '%s/p/%s' % (public_base(), p['token'])
    return render_template('patient_card.html', active='المريضات', p=p, link=link,
                           pwd=card_password(p))

@app.route('/patients/<int:pid>/card.png')
@need_part('patients', 'print', 'view')
def patient_card_png(pid):
    p = q("SELECT * FROM patients WHERE id=?", (pid,), one=True)
    if not p:
        abort(404)
    data, link = patient_card_bytes(p)
    return app.response_class(data, mimetype='image/png',
                              headers={'Content-Disposition': 'inline; filename="card-%s.png"' % p['code']})

@app.route('/patients/<int:pid>/send-card', methods=['POST'])
def patient_send_card(pid):
    p = q("SELECT * FROM patients WHERE id=?", (pid,), one=True)
    if not p:
        abort(404)
    data, link = patient_card_bytes(p)
    body = ('أهلاً %s،\n\nدي بيانات الدخول الخاص بـتك على نظام %s:\n'
            'اسم المستخدم: %s\nكلمة المرور: %s\nاللينك: %s\n\nالكارت مرفق مع الرسالة.\n'
            % (p['name'], setting('center_name'), p['username'] or '', card_password(p) or '••••••', link))
    email_patient(pid, 'كارت المريضة وبيانات الدخول — %s' % setting('center_name'), body, 'email_card',
                  str(pid), attachments=[('card-%s.png' % p['code'], data, 'image/png')])
    flash('تم إرسال الكارت على إيميل المريضة (لو الإيميل متسجل والإعدادات شغالة)', 'ok')
    return redirect('/patients/%d/card' % pid)

def offer_calc(o):
    """سعر الخدمة قبل خصم العرض وبعده — None لو العرض مش مربوط بخدمة أو لا يوجد نسبة."""
    try:
        before = float(o['sprice'] or 0)
    except Exception:
        before = 0
    try:
        pct = int(o['percent'] or 0)
    except Exception:
        pct = 0
    if not before or pct <= 0:
        return None
    after = round(before * (100 - pct) / 100.0)
    return {'before': before, 'after': after, 'pct': pct, 'save': before - after}


def active_offers():
    t = DB.iso(DB.today())
    return q("""SELECT o.*, s.name sname, s.price sprice FROM offers o
                LEFT JOIN services s ON s.id=o.service_id
                WHERE o.status='نشط' AND o.from_date<=? AND o.to_date>=? ORDER BY o.id DESC""", (t, t))


def patient_family(pid):
    """أفراد عيلة المريضة — كل واحد ليه ملف وجلسات لوحده."""
    rows = q("""SELECT p.*, f.relation rel FROM family_members f JOIN patients p ON p.id=f.member_id
                WHERE f.owner_id=? ORDER BY f.id""", (pid,))
    return rows

def allowed_subject(owner_pid, target_pid):
    if not target_pid or target_pid == owner_pid:
        return owner_pid
    for m in patient_family(owner_pid):
        if m['id'] == target_pid:
            return target_pid
    return owner_pid

@app.route('/patient/family', methods=['POST'])
def patient_family_add():
    pid = session.get('pid')
    if not pid:
        return redirect('/patient/login')
    f = request.form
    code = str(1300 + (q("SELECT COUNT(*) c FROM patients", one=True)['c'] or 0))
    new_id = ex("""INSERT INTO patients(code,name,phone,age,first_visit,category,allergies,notes,center_id,created_at,email,token,username,password_hash)
                  VALUES(?,?,?,?,?,?,?,?,1,?,?,?,?,?)""",
                (code, f['name'], f.get('mobile', ''), int(f.get('age') or 0), DB.iso(DB.today()),
                 'ليزر', '', 'فرد عيلة', DB.iso(DB.today()), f.get('email', ''), _ptok(),
                 _uname(f.get('mobile', ''), code), generate_password_hash(DEFAULT_PW)))
    ex("INSERT INTO family_members(owner_id,member_id,relation) VALUES(?,?,?)",
       (pid, new_id, f.get('relation', 'قريب')))
    flash('تم إضافة الفرد — تقدري تحجزي له من نفس الحساب', 'ok')
    return redirect('/patient?m=%d' % new_id)

# ---------------- تقويم الموعد (.ics + Google Calendar) ----------------

def _appt_ics_data(a):
    """بيانات الموعد اللي بتتحط في التقويم."""
    svc_min = int(a['smin'] or 30) if a['smin'] else 30
    return {'title': '%s — %s' % (a['sname'] or 'جلسة', setting('center_name')),
            'date': a['date'], 'time': a['time'] or '12:00', 'minutes': svc_min,
            'doctor': a['dname'] or '', 'place': setting('center_address') or setting('center_name') or ''}


def _appt_row(aid):
    return q("""SELECT a.*, sv.name sname, sv.minutes smin, d.name dname FROM appointments a
                LEFT JOIN services sv ON sv.id=a.service_id LEFT JOIN doctors d ON d.id=a.doctor_id
                WHERE a.id=?""", (aid,), one=True)


# ---------------- إشعارات المريضة ----------------

def p_alert(pid, kind, title, body='', link=''):
    try:
        ex("""INSERT INTO patient_alerts(patient_id,kind,title,body,link,seen,created_at)
              VALUES(?,?,?,?,?,0,?)""",
           (pid, kind, title, body or '', link or '',
            datetime.datetime.now().isoformat(timespec='minutes')))
    except Exception:
        pass


def p_alerts(pid, unread_only=False, limit=40):
    sql = "SELECT * FROM patient_alerts WHERE patient_id=?" + (" AND COALESCE(seen,0)=0" if unread_only else "")
    return q(sql + " ORDER BY id DESC LIMIT %d" % limit, (pid,))


def p_unread(pid):
    try:
        return q("SELECT COUNT(*) c FROM patient_alerts WHERE patient_id=? AND COALESCE(seen,0)=0",
                 (pid,), one=True)['c'] or 0
    except Exception:
        return 0


@app.route('/patient/alerts')
def patient_alerts_page():
    pid = session.get('pid')
    if not pid:
        return redirect('/patient/login')
    rows = p_alerts(pid)
    return render_template('patient_alerts.html', rows=rows, unread=p_unread(pid),
                           brand=setting('center_name'), logo_file=setting('logo_file'))


@app.route('/patient/alerts/read', methods=['POST'])
def patient_alerts_read():
    pid = session.get('pid')
    if not pid:
        return redirect('/patient/login')
    ex("UPDATE patient_alerts SET seen=1 WHERE patient_id=?", (pid,))
    return redirect('/patient/alerts')


@app.route('/appointments/<int:aid>/calendar.ics')
def appointment_ics(aid):
    a = _appt_row(aid)
    if not a:
        abort(404)
    d = _appt_ics_data(a)
    try:
        hh, mm = [int(x) for x in d['time'].split(':')[:2]]
    except Exception:
        hh, mm = 12, 0
    start = datetime.datetime.combine(datetime.date.fromisoformat(d['date']),
                                      datetime.time(hh, mm))
    end = start + datetime.timedelta(minutes=d['minutes'])
    fmt = lambda dt: dt.strftime('%Y%m%dT%H%M%S')
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Candles Clinics//AR//',
             'CALSCALE:GREGORIAN', 'BEGIN:VEVENT',
             'UID:appt-%d@candles' % aid, 'DTSTAMP:' + fmt(datetime.datetime.now()),
             'DTSTART:' + fmt(start), 'DTEND:' + fmt(end),
             'SUMMARY:' + d['title'], 'DESCRIPTION:' + (d['doctor'] or ''),
             'LOCATION:' + (d['place'] or ''),
             'BEGIN:VALARM', 'TRIGGER:-PT2H', 'ACTION:DISPLAY',
             'DESCRIPTION:' + d['title'], 'END:VALARM',
             'END:VEVENT', 'END:VCALENDAR']
    body = '\r\n'.join(lines) + '\r\n'
    resp = make_response(body.encode('utf-8'))
    resp.headers['Content-Type'] = 'text/calendar; charset=utf-8'
    resp.headers['Content-Disposition'] = 'attachment; filename="appointment-%d.ics"' % aid
    return resp


@app.route('/appointments/<int:aid>/gcal')
def appointment_gcal(aid):
    a = _appt_row(aid)
    if not a:
        abort(404)
    d = _appt_ics_data(a)
    try:
        hh, mm = [int(x) for x in d['time'].split(':')[:2]]
    except Exception:
        hh, mm = 12, 0
    start = datetime.datetime.combine(datetime.date.fromisoformat(d['date']), datetime.time(hh, mm))
    end = start + datetime.timedelta(minutes=d['minutes'])
    fmt = lambda dt: dt.strftime('%Y%m%dT%H%M%S')
    url = ('https://calendar.google.com/calendar/render?action=TEMPLATE'
           '&text=%s&dates=%s/%s&details=%s&location=%s&ctz=Africa/Cairo'
           % (quote(d['title']), fmt(start), fmt(end), quote(d['doctor'] or ''), quote(d['place'] or '')))
    return redirect(url)


@app.route('/patient/book', methods=['GET', 'POST'])
def patient_book():
    pid = session.get('pid')
    if not pid:
        return redirect('/patient/login')
    mode = request.args.get('mode', 'service')
    sid = request.args.get('service_id', type=int)
    did = request.args.get('doctor_id', type=int)
    fam = patient_family(pid)
    sub = allowed_subject(pid, request.args.get('for', type=int))
    if request.method == 'POST':
        f = request.form
        sub = allowed_subject(pid, int(f.get('for') or 0))
        sid2, did2 = int(f['service_id']), int(f['doctor_id'])
        _lim = booking_limits(sub, f['date'], f.get('time'))
        if _lim:
            flash(_lim, 'err')
            return redirect('/patient/book?for=%d&service_id=%d' % (sub, sid2))
        svc = q("SELECT * FROM services WHERE id=?", (sid2,), one=True)
        price = svc['price']
        offer_id = f.get('offer') or ''
        if offer_id:
            off = q("SELECT * FROM offers WHERE id=?", (int(offer_id),), one=True)
            if off and off['percent']:
                price = round(price * (100 - off['percent']) / 100.0)
        _room = svc['room_id']
        tnew = f['time']
        if _room:
            _free = room_free_start(_room, f['date'], f['time'], svc['minutes'])
            if not _free:
                flash('الوقت ده القاعة مشغولة واليوم كله مليان — اختاري يوم تاني أو كلمي المركز.', 'err')
                return redirect('/patient/book?for=%d&service_id=%d' % (sub, sid2))
            tnew = _free
        aid = ex("""INSERT INTO appointments(patient_id,doctor_id,service_id,date,time,status,price,notes,created_at,channel,token,hold_until,room_id)
                    VALUES(?,?,?,?,?,'booked',?,?,?,'حجز المريضة',?,?,?)""",
                 (sub, did2, sid2, f['date'], tnew, price,
                  ('عرض: ' + off['title']) if offer_id and off else '', DB.iso(DB.today()), _ptok(), hold_until_text(),
                  _room))
        p = q("SELECT * FROM patients WHERE id=?", (sub,), one=True)
        body = ('أهلاً %s،\n\nتم استلام حجزك: %s — %s الساعة %s.\nهنتواصل معاكي لتأكيد الموعد.\n'
                % (p['name'], svc['name'], DB.day_ar(f['date']), DB.t12(tnew)))
        if svc['prep']:
            body += '\nتعليمات قبل الجلسة:\n' + svc['prep'] + '\n'
        email_patient(sub, 'استلام حجز — %s' % setting('center_name'), body, 'email_confirm', str(aid))
        flash('تم استلام حجزك — هنأكده معاكي على واتساب', 'ok')
        return redirect('/patient')

    docs = q("""SELECT DISTINCT d.* FROM doctors d JOIN doctor_services ds ON ds.doctor_id=d.id
                WHERE d.active=1 AND ds.service_id=? ORDER BY d.name""", (sid,)) if sid else []
    services_of_doc = q("""SELECT s.* FROM services s JOIN doctor_services ds ON ds.service_id=s.id
                           WHERE ds.doctor_id=? AND s.active=1 ORDER BY s.id""", (did,)) if did else []
    slots = []
    h, m = 12, 0
    for _ in range(10):
        slots.append('%02d:%02d' % (h, m))
        m += 45
        if m >= 60:
            h += 1
            m -= 60
    offer = request.args.get('offer', '')
    offer_row = None
    if offer:
        offer_row = q("""SELECT o.*, s.name sname, s.price sprice FROM offers o
                           LEFT JOIN services s ON s.id=o.service_id WHERE o.id=?""", (int(offer) if offer.isdigit() else 0,), one=True)
    return render_template('patient_book.html', mode=mode, sid=sid, did=did, docs=docs, offer=offer,
                           offer_row=offer_row, offer_pr=offer_calc(offer_row) if offer_row else None,
                           fam=fam, owner_id=pid, sub=sub,
                           services=q("SELECT * FROM services WHERE active=1 ORDER BY id"),
                           services_of_doc=services_of_doc,
                           doctors=q("SELECT * FROM doctors WHERE active=1 ORDER BY name"),
                           days=[DB.today() + datetime.timedelta(days=i) for i in range(1, 8)],
                           slots=slots)

@app.route('/api/booking/options')
def api_booking_options():
    """خيارات الحجز للواجهة التفاعلية (أطباء / خدمات / مواعيد فاضية) — بدون إعادة تحميل الصفحة."""
    cur = setting('currency') or ''
    mode = request.args.get('mode', 'service')
    sid = request.args.get('service_id', type=int)
    did = request.args.get('doctor_id', type=int)
    days = [DB.today() + datetime.timedelta(days=i) for i in range(1, 6)]
    days_iso = [DB.iso(x) for x in days]
    day = request.args.get('date') or days_iso[0]
    if day not in days_iso:
        day = days_iso[0]
    out = {'ok': True, 'date': day, 'days': [{'v': d, 'l': DB.day_ar(x)} for d, x in zip(days_iso, days)],
           'doctors': [], 'services': [], 'slots': [], 'doctor': None}

    def slots_for(doc_id, service_id):
        return [{'v': t, 'l': DB.t12(t)} for t in free_slots(doc_id, day, service_id, take=12)]

    def groups_for(doc_id, service_id):
        return [{'key': g['key'], 'label': g['label'],
                 'slots': [{'v': t, 'l': DB.t12(t)} for t in g['slots']]}
                for g in free_slots_grouped(doc_id, day, service_id, take=24)]

    def svc_rows(rows):
        # صفحة المريضة ما بتعرضش أسعار — السعر بيتقال عند تأكيد الحجز
        return [{'id': r['id'], 'name': r['name'], 'minutes': r['minutes']} for r in rows]

    if mode == 'doctor':
        if did:
            d = q("SELECT * FROM doctors WHERE id=? AND active=1", (did,), one=True)
            if d:
                out['doctor'] = {'id': d['id'], 'name': d['name'], 'spec': d['specialty'] or '',
                                 'photo': d['photo'] or '', 'word': dword(d)}
                svcs = q("""SELECT s.* FROM services s JOIN doctor_services ds ON ds.service_id=s.id
                            WHERE ds.doctor_id=? AND s.active=1 ORDER BY s.id""", (did,))
                out['services'] = svc_rows(svcs)
                if not sid and svcs:
                    sid = svcs[0]['id']
                out['slots'] = slots_for(did, sid)
                out['groups'] = groups_for(did, sid)
        else:
            for d in q("SELECT * FROM doctors WHERE active=1 ORDER BY name"):
                svcs = q("""SELECT s.id FROM services s JOIN doctor_services ds ON ds.service_id=s.id
                              WHERE ds.doctor_id=? AND s.active=1""", (d['id'],))
                if not svcs:
                    continue
                sl = free_slots(d['id'], day, None, take=99)
                if not sl:
                    continue
                out['doctors'].append({'id': d['id'], 'name': d['name'], 'spec': d['specialty'] or '',
                                       'photo': d['photo'] or '', 'n': len(svcs),
                                       'first': DB.t12(sl[0]), 'free': len(sl)})
    else:
        if sid:
            docs = q("""SELECT DISTINCT d.* FROM doctors d JOIN doctor_services ds ON ds.doctor_id=d.id
                        WHERE d.active=1 AND ds.service_id=? ORDER BY d.name""", (sid,))
            out['doctors'] = [{'id': d['id'], 'name': d['name'], 'spec': d['specialty'] or '',
                               'photo': d['photo'] or ''} for d in docs]
            if not did and docs:
                did = docs[0]['id']
        if did:
            out['slots'] = slots_for(did, sid)
            out['groups'] = groups_for(did, sid)
    if did and doctor_day_closed(did, day):
        out['closed'] = True
        out['slots'] = []
        out['groups'] = []
    return jsonify(out)


@app.route('/booking/account', methods=['POST'])
def guest_account():
    """الزائرة تعمل حساب بعد الحجز عشان تتابع جلساتها."""
    f = request.form
    p = q("SELECT * FROM patients WHERE token=?", (f.get('token', ''),), one=True)
    pw = (f.get('password') or '').strip()
    sel = dict(f)
    sel['has_account'] = False
    if not p:
        flash('اللينك مش صحيح', 'err')
        return redirect('/booking')
    if not pw:
        pw = DEFAULT_PW
    if len(pw) < 4:
        return render_template('patient_booking.html', done=True, sel=sel, account_err='كلمة المرور لازم 4 حروف أو أرقام على الأقل')
    user = _uname(p['phone'], p['code'])
    taken = q("SELECT id FROM patients WHERE username=? AND id!=?", (user, p['id']), one=True)
    if taken:
        user = p['code']
    ex("UPDATE patients SET username=?, password_hash=? WHERE id=?",
       (user, generate_password_hash(pw), p['id']))
    return render_template('patient_booking.html', done=True, sel=sel, account_ok=True, account_user=user)


@app.route('/patient/login', methods=['GET', 'POST'])
def patient_login():
    if request.method == 'POST':
        user = (request.form.get('username') or '').strip()
        pw = request.form.get('password') or ''
        p = q("SELECT * FROM patients WHERE username=? OR code=? OR phone=?",
              (user, user, user), one=True)
        if p and p['password_hash'] and check_password_hash(p['password_hash'], pw):
            if p['account_active'] is not None and not p['account_active']:
                flash('حسابك موقوف — كلّمي استقبال العيادة لتفعيله.', 'err')
                return render_template('patient_login.html')
            session['pid'] = p['id']
            return redirect('/patient')
        flash('رقم الموبايل أو كلمة المرور غير صحيحة', 'err')
    return render_template('patient_login.html')

@app.route('/patient/password', methods=['POST'])
def patient_password():
    pid = session.get('pid')
    if not pid:
        return redirect('/patient/login')
    p = q("SELECT * FROM patients WHERE id=?", (pid,), one=True)
    cur = request.form.get('current') or ''
    new = (request.form.get('new') or '').strip()
    if not p or not p['password_hash'] or not check_password_hash(p['password_hash'], cur):
        flash('كلمة المرور الحالية غلط', 'err')
    elif len(new) < 4:
        flash('كلمة المرور الجديدة لازم 4 حروف أو أرقام على الأقل', 'err')
    else:
        ex("UPDATE patients SET password_hash=? WHERE id=?", (generate_password_hash(new), pid))
        flash('تم تغيير كلمة المرور', 'ok')
    return redirect('/patient')


@app.route('/patient/logout')
def patient_logout():
    session.pop('pid', None)
    return redirect('/landing')

@app.route('/patient')
def patient_home():
    pid = session.get('pid')
    if not pid:
        return redirect('/patient/login')
    fam = patient_family(pid)
    target = request.args.get('m', type=int)
    target = allowed_subject(pid, target)
    p, rows, nxt, pkgs = patient_portal_data(target)
    if not p:
        abort(404)
    rated = {r['session_id']: r for r in q("SELECT * FROM ratings WHERE patient_id=?", (target,))}
    return render_template('portal.html', p_unread=p_unread(target), p=p, rows=rows, nxt=nxt[:3], pkgs=pkgs, token=p['token'],
                           logged=True, fam=fam, owner_id=pid, sub=target, offers=active_offers(),
                           rated=rated, eta=queue_eta(target))

def patient_portal_data(pid):
    p = q("SELECT id,code,name,category,token FROM patients WHERE id=?", (pid,), one=True)
    rows = q("""SELECT s.id, s.date, s.time, s.notes, s.report, s.aftercare, sv.name sname
                FROM sessions s JOIN services sv ON sv.id=s.service_id
                WHERE s.patient_id=? ORDER BY s.date DESC, s.time DESC LIMIT 30""", (pid,))
    nxt = appt_rows("a.patient_id=? AND a.date>=? AND a.status!='cancelled'",
                    (pid, DB.iso(DB.today())))
    pkgs = q("""SELECT pk.*, sv.name sname FROM packages pk JOIN services sv ON sv.id=pk.service_id
                WHERE pk.patient_id=? AND pk.active=1 ORDER BY pk.id DESC""", (pid,))
    return p, rows, nxt, pkgs

def patient_portal_by_id(pid):
    p, rows, nxt, pkgs = patient_portal_data(pid)
    if not p:
        abort(404)
    return render_template('portal.html', p_unread=p_unread(pid), p=p, rows=rows, nxt=nxt[:3], pkgs=pkgs, token=p['token'],
                           logged=True)

@app.route('/p/<token>')
def patient_portal(token):
    p = q("SELECT id FROM patients WHERE token=?", (token,), one=True)
    if not p:
        abort(404)
    p, rows, nxt, pkgs = patient_portal_data(p['id'])
    rated = {r['session_id']: r for r in q("SELECT * FROM ratings WHERE patient_id=?", (p['id'],))}
    return render_template('portal.html', p_unread=p_unread(p['id']), p=p, rows=rows, nxt=nxt[:3], pkgs=pkgs, token=token, rated=rated,
                           logged=False, offers=active_offers(), fam=[], owner_id=p['id'], sub=p['id'],
                           eta=queue_eta(p['id']))

@app.route('/p/<token>/care/<int:sid>')
def patient_care(token, sid):
    """صفحة العناية بعد الجلسة (اللي بيفتحها الـQR في الروشتة)."""
    p = q("SELECT id, code, name, category FROM patients WHERE token=?", (token,), one=True)
    if not p:
        abort(404)
    s = q('''SELECT s.id, s.date, s.time, s.aftercare, s.next_visit_at, sv.name sname, d.name dname
             FROM sessions s JOIN services sv ON sv.id=s.service_id JOIN doctors d ON d.id=s.doctor_id
             WHERE s.id=? AND s.patient_id=?''', (sid, p['id']), one=True)
    if not s:
        abort(404)
    _sv = q("SELECT aftercare FROM services WHERE id=?", (s['service_id'],), one=True) if s['service_id'] else None
    care = ((s['aftercare'] or '').strip() or (_sv['aftercare'] if _sv else '') or
            (setting('aftercare_general') or '')).strip()
    _pd = presc_data(sid) or {}
    return render_template('portal_care.html', p=p, s=s, care=care, meds=_pd.get('meds') or [],
                           token=token)


@app.route('/p/<token>/s/<int:sid>')
def patient_session(token, sid):
    p = q("SELECT id,code,name,category FROM patients WHERE token=?", (token,), one=True)
    if not p:
        abort(404)
    s = q("""SELECT s.id, s.date, s.time, s.notes, s.report, sv.name sname, d.name dname
             FROM sessions s JOIN services sv ON sv.id=s.service_id JOIN doctors d ON d.id=s.doctor_id
             WHERE s.id=? AND s.patient_id=?""", (sid, p['id']), one=True)
    if not s:
        abort(404)
    return render_template('portal_session.html', p=p, s=s, token=token)

def stock_for_drug(name):
    """بند المخزون المطابق لاسم الدوا (لو موجود) — كمية وسعر الوحدة."""
    name = (name or '').strip()
    if not name:
        return None
    try:
        return q("""SELECT id, name, unit, qty, min_qty, unit_cost, consumer_price FROM consumables
                    WHERE lower(name)=lower(?) ORDER BY id LIMIT 1""", (name,), one=True)
    except Exception:
        return None


def drugs_all(only_active=True):
    sql = "SELECT * FROM drugs" + (" WHERE active=1" if only_active else "") + " ORDER BY name"
    return q(sql)


def drug_catalog_touch(name, dose='', form='', usage='', dur=''):
    """يضيف/يحدّث الدوا في قائمة الأدوية المحفوظة."""
    name = (name or '').strip()
    if not name:
        return
    row = q("SELECT * FROM drugs WHERE lower(name)=lower(?)", (name,), one=True)
    if row:
        sets, vals = [], []
        if (dose or '').strip() and not (row['dose'] or '').strip():
            sets.append('dose=?'); vals.append(dose.strip())
        if (usage or '').strip() and not (row['usage'] or '').strip():
            sets.append('usage=?'); vals.append(usage.strip())
        try:
            _has_dur = not (row['dur'] or '').strip()
        except Exception:
            _has_dur = True
        if (dur or '').strip() and _has_dur:
            sets.append('dur=?'); vals.append(dur.strip())
        if sets:
            ex("UPDATE drugs SET %s WHERE id=?" % ', '.join(sets), tuple(vals) + (row['id'],))
        return
    ex("INSERT INTO drugs(name,dose,form,usage,dur,in_clinic,active,created_at) VALUES(?,?,?,?,?,0,1,?)",
       (name, (dose or '').strip(), (form or '').strip(), (usage or '').strip(), (dur or '').strip(), _now()))


@app.route('/drugs')
def drugs_page():
    rows = [dict(r) for r in drugs_all(only_active=False)]
    _cnt = {r['name']: r['c'] for r in q(
        "SELECT name, COUNT(*) c FROM session_meds GROUP BY name")}
    for r in rows:
        r['used'] = _cnt.get(r['name'], 0)
        _st = stock_for_drug(r['name'])
        r['stock'] = _st
        r['stock_qty'] = (_st['qty'] if _st else None)
        r['stock_cost'] = (_st['unit_cost'] if _st else None)
        r['stock_unit'] = (_st['unit'] if _st else '')
        r['low'] = bool(_st and float(_st['qty'] or 0) <= float(_st['min_qty'] or 0))
    rows.sort(key=lambda r: (-(r['used'] or 0), r['name'] or ''))
    return render_template('drugs.html', active='الإعدادات', rows=rows,
                           forms=['كريم', 'مرهم', 'أقراص', 'كبسولات', 'أمبولات', 'محلول', 'سبراي', 'غسول'])


def drugs_usage_data(p='month', frm='', to=''):
    """استخدام الأدوية في فترة: كل دوا، كام مرة، مع أي طبيبة، كام مريضة."""
    today = DB.today()
    if p == 'day':
        start = end = DB.iso(today)
    elif p == 'custom' and _iso_ok(frm) and _iso_ok(to):
        start, end = frm, to
    else:
        start = today.replace(day=1).isoformat()
        end = DB.iso(today)
    rows = q("""SELECT m.name nm, COUNT(*) uses, COUNT(DISTINCT s.patient_id) pats,
                       COUNT(DISTINCT s.doctor_id) docs, MAX(s.date) last_date,
                       GROUP_CONCAT(DISTINCT d.name) doc_names
                FROM session_meds m JOIN sessions s ON s.id=m.session_id
                LEFT JOIN doctors d ON d.id=s.doctor_id
                WHERE s.date>=? AND s.date<=? GROUP BY m.name ORDER BY uses DESC, m.name""",
             (start, end))
    out = [dict(r) for r in rows]
    for r in out:
        _st = stock_for_drug(r['nm'])
        r['stock_qty'] = (_st['qty'] if _st else None)
        r['stock_cost'] = (_st['unit_cost'] if _st else None)
        r['stock_unit'] = (_st['unit'] if _st else '')
        r['low'] = bool(_st and float(_st['qty'] or 0) <= float(_st['min_qty'] or 0))
        r['has_stock'] = bool(_st)
    tot = sum(r['uses'] for r in out)
    pats = len({r2['pid'] for r2 in q(
        """SELECT DISTINCT s.patient_id pid FROM session_meds m JOIN sessions s ON s.id=m.session_id
           WHERE s.date>=? AND s.date<=?""", (start, end))})
    return {'start': start, 'end': end, 'rows': out, 'total_uses': tot, 'patients': pats,
            'label': (DB.day_ar(datetime.date.fromisoformat(start)) if start == end
                      else '%s — %s' % (DB.day_ar(datetime.date.fromisoformat(start)),
                                        DB.day_ar(datetime.date.fromisoformat(end))))}


def ref_doctors_all():
    try:
        return q("SELECT * FROM ref_doctors WHERE active=1 ORDER BY name")
    except Exception:
        return []


def ref_last_name():
    """آخر طبيب محوّل اتسجل — يبقى الافتراضي."""
    try:
        r = q("""SELECT source_doctor FROM sessions WHERE source='referral' AND source_doctor!=''
                  ORDER BY id DESC LIMIT 1""", one=True)
        return (r['source_doctor'] if r else '') or ''
    except Exception:
        return ''


@app.route('/ref-doctors/add', methods=['POST'])
def ref_doctor_add():
    if (g.get('user') or {}).get('role') not in ('manager', 'secretary', 'doctor'):
        abort(403)
    name = (request.form.get('name') or '').strip()
    if name:
        row = q("SELECT * FROM ref_doctors WHERE lower(name)=lower(?)", (name,), one=True)
        if row:
            ex("UPDATE ref_doctors SET active=1 WHERE id=?", (row['id'],))
        else:
            ex("INSERT INTO ref_doctors(name,active,created_at) VALUES(?,1,?)", (name, _now()))
        flash('اتضاف الطبيب المحوّل للقائمة', 'ok')
    return redirect(request.form.get('next') or '/appointments?tab=today')


def _ref_pick(f):
    """اسم الطبيب المحوّل: من القائمة أو طبيب جديد يتكتب مرة واحدة."""
    new = (f.get('source_doctor_new') or '').strip()
    if new:
        row = q("SELECT * FROM ref_doctors WHERE lower(name)=lower(?)", (new,), one=True)
        if not row:
            ex("INSERT INTO ref_doctors(name,active,created_at) VALUES(?,1,?)", (new, _now()))
        return new
    return (f.get('source_doctor') or '').strip()


def ref_period(p='month', frm='', to=''):
    today = DB.today()
    if p == 'day':
        return DB.iso(today), DB.iso(today)
    if p == 'custom' and _iso_ok(frm) and _iso_ok(to):
        return frm, to
    return today.replace(day=1).isoformat(), DB.iso(today)


def ref_doctor_data(name, p='month', frm='', to=''):
    """تقرير طبيب محوّل من برة: جلساته، نسبته، ومستحقه في الفترة."""
    start, end = ref_period(p, frm, to)
    rows = []
    for r in q("""SELECT s.*, p.name pname, p.code pcode, sv.name sname
                  FROM sessions s LEFT JOIN patients p ON p.id=s.patient_id
                  LEFT JOIN services sv ON sv.id=s.service_id
                  WHERE (s.ref_doctor_id=(SELECT id FROM ref_doctors WHERE lower(name)=lower(?) LIMIT 1)
                         OR (s.source='referral' AND lower(s.source_doctor)=lower(?)))
                    AND s.date>=? AND s.date<=? ORDER BY s.date DESC, s.time DESC""",
               (name, name, start, end)):
        d = dict(r)
        d['base'] = round(float(d['price'] or 0) - float(d['discount'] or 0), 2)
        d['pct'] = float(d['share_override']) if d.get('share_override') not in (None, '') else 0.0
        d['due'] = round(d['base'] * d['pct'] / 100.0, 2)
        rows.append(d)
    return {'name': name, 'start': start, 'end': end, 'rows': rows,
            'total_base': round(sum(r['base'] for r in rows), 2),
            'total_due': round(sum(r['due'] for r in rows), 2),
            'label': (DB.day_ar(datetime.date.fromisoformat(start)) if start == end
                      else '%s — %s' % (DB.day_ar(datetime.date.fromisoformat(start)),
                                        DB.day_ar(datetime.date.fromisoformat(end))))}


@app.route('/ref-doctors')
def ref_doctors_page():
    rows = []
    for r in ref_doctors_all():
        c = q("""SELECT COUNT(*) n, COALESCE(SUM(COALESCE(share_override,0)/100.0*
                     (COALESCE(price,0)-COALESCE(discount,0))),0) due
                 FROM sessions WHERE (ref_doctor_id=(SELECT id FROM ref_doctors WHERE lower(name)=lower(?) LIMIT 1)
                    OR (source='referral' AND lower(source_doctor)=lower(?)))""",
              (r['name'], r['name']), one=True)
        rows.append({'id': r['id'], 'name': r['name'], 'n': c['n'], 'due': round(c['due'] or 0, 2)})
    return render_template('ref_doctors.html', active='التقارير', rows=rows)


@app.route('/ref-doctors/<int:rid>/report')
def ref_doctor_report(rid):
    rd = q("SELECT * FROM ref_doctors WHERE id=?", (rid,), one=True)
    if not rd:
        abort(404)
    d = ref_doctor_data(rd['name'], request.args.get('p', 'month'),
                        request.args.get('from') or '', request.args.get('to') or '')
    return render_template('ref_doctor_report.html', active='التقارير', d=d, rid=rid,
                           p=request.args.get('p', 'month'), frm=request.args.get('from') or '',
                           to=request.args.get('to') or '')


@app.route('/ref-doctors/<int:rid>/report.pdf')
def ref_doctor_report_pdf(rid):
    rd = q("SELECT * FROM ref_doctors WHERE id=?", (rid,), one=True)
    if not rd:
        abort(404)
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/ref-doctors/%d/report' % rid)
    d = ref_doctor_data(rd['name'], request.args.get('p', 'month'),
                        request.args.get('from') or '', request.args.get('to') or '')
    return _pdf_resp(report_pdf.build_ref_doctor(d, center_name=setting('center_name'),
                                                 currency=setting('currency'),
                                                 logo_path=report_logo()),
                     'ref-doctor-%d.pdf' % rid)


@app.route('/ref-doctors/<int:rid>/report.xlsx')
def ref_doctor_report_xlsx(rid):
    rd = q("SELECT * FROM ref_doctors WHERE id=?", (rid,), one=True)
    if not rd:
        abort(404)
    if not report_xlsx.XLSX_OK:
        flash('تصدير Excel مش متاح على الجهاز ده', 'err')
        return redirect('/ref-doctors/%d/report' % rid)
    d = ref_doctor_data(rd['name'], request.args.get('p', 'month'),
                        request.args.get('from') or '', request.args.get('to') or '')
    try:
        wb = report_xlsx._book()
        rows = [[DB.day_ar(datetime.date.fromisoformat(r['date'])), r['pname'] or '', r['pcode'] or '',
                 r['sname'] or '', float(r['base']), float(r['pct']), float(r['due'])] for r in d['rows']]
        rows.append(['الإجمالي', '', '', '', float(d['total_base']), '', float(d['total_due'])])
        report_xlsx._sheet(wb, 'حالات محوّلة', ['التاريخ', 'المريضة', 'الملف', 'الخدمة', 'قيمة الجلسة',
                                                'النسبة %', 'المستحق'],
                           rows, [16, 26, 12, 22, 14, 12, 14], total_rows=1, money_cols=(5, 7))
        data = report_xlsx._save(wb)
    except Exception as e:
        flash('ملف Excel مش متاح: %s' % type(e).__name__, 'err')
        return redirect('/ref-doctors/%d/report' % rid)
    resp = make_response(data)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="ref-doctor-%d.xlsx"' % rid
    return resp


def visits_data(p='month', frm='', to='', src=''):
    today = DB.today()
    if p == 'day':
        start = end = DB.iso(today)
    elif p == 'custom' and _iso_ok(frm) and _iso_ok(to):
        start, end = frm, to
    else:
        start = today.replace(day=1).isoformat()
        end = DB.iso(today)
    sql = ("""SELECT s.id, s.date, s.time, s.source, s.source_doctor, s.share_override, p.name pname, p.code pcode,
                     sv.name sname, d.name dname, s.price
              FROM sessions s JOIN patients p ON p.id=s.patient_id
              JOIN services sv ON sv.id=s.service_id LEFT JOIN doctors d ON d.id=s.doctor_id
              WHERE s.date>=? AND s.date<=?""")
    args = [start, end]
    if src in ('referral', 'followup'):
        sql += " AND COALESCE(s.source,'followup')=?"
        args.append(src)
    sql += " ORDER BY s.date DESC, s.time DESC"
    rows = [dict(r) for r in q(sql, tuple(args))]
    refs = len([r for r in rows if (r['source'] or '') == 'referral'])
    return {'start': start, 'end': end, 'rows': rows, 'total': len(rows), 'referrals': refs,
            'followups': len(rows) - refs,
            'label': (DB.day_ar(datetime.date.fromisoformat(start)) if start == end
                      else '%s — %s' % (DB.day_ar(datetime.date.fromisoformat(start)),
                                        DB.day_ar(datetime.date.fromisoformat(end))))}


@app.route('/reports/visits')
def visits_report():
    d = visits_data(request.args.get('p', 'month'), request.args.get('from') or '',
                    request.args.get('to') or '', request.args.get('src') or '')
    return render_template('visits_report.html', active='التقارير', d=d,
                           p=request.args.get('p', 'month'), frm=request.args.get('from') or '',
                           to=request.args.get('to') or '', src=request.args.get('src') or '')


@app.route('/reports/visits.xlsx')
def visits_report_xlsx():
    d = visits_data(request.args.get('p', 'month'), request.args.get('from') or '',
                    request.args.get('to') or '', request.args.get('src') or '')
    if not report_xlsx.XLSX_OK:
        flash('تصدير Excel مش متاح على الجهاز ده', 'err')
        return redirect('/reports/visits')
    try:
        wb = report_xlsx._book()
        rows = [[DB.day_ar(datetime.date.fromisoformat(r['date'])), DB.t12(r['time']) if r['time'] else '',
                 r['pname'] or '', r['pcode'] or '', r['sname'] or '', r['dname'] or '',
                 ('حالة محوّلة من طبيب' if (r['source'] or '') == 'referral' else 'متابعة بالمركز'),
                 r['source_doctor'] or '', float(r['price'] or 0)] for r in d['rows']]
        report_xlsx._sheet(wb, 'الزيارات', ['التاريخ', 'الوقت', 'المريضة', 'الملف', 'الخدمة',
                                           'الطبيبة', 'مصدر الحالة', 'الطبيب المحوّل', 'السعر'],
                           rows, [16, 12, 26, 12, 22, 22, 18, 22, 12], money_cols=(9,))
        data = report_xlsx._save(wb)
    except Exception as e:
        flash('ملف Excel مش متاح: %s' % type(e).__name__, 'err')
        return redirect('/reports/visits')
    resp = make_response(data)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="visits-%s.xlsx"' % d['start']
    return resp


@app.route('/reports/drugs')
def drugs_usage_page():
    d = drugs_usage_data(request.args.get('p', 'month'), request.args.get('from') or '',
                         request.args.get('to') or '')
    return render_template('drugs_usage.html', active='التقارير', d=d,
                           p=request.args.get('p', 'month'),
                           frm=request.args.get('from') or '', to=request.args.get('to') or '')


@app.route('/reports/drugs.xlsx')
def drugs_usage_xlsx():
    d = drugs_usage_data(request.args.get('p', 'month'), request.args.get('from') or '',
                         request.args.get('to') or '')
    if not report_xlsx.XLSX_OK:
        flash('تصدير Excel مش متاح على الجهاز ده', 'err')
        return redirect('/reports/drugs')
    try:
        wb = report_xlsx._book()
        rows = [[r['nm'] or '', r['uses'], r['pats'], r['doc_names'] or '',
                 DB.day_ar(datetime.date.fromisoformat(r['last_date'])) if r['last_date'] else '',
                 ('' if r['stock_qty'] is None else float(r['stock_qty'])),
                 ('' if r['stock_cost'] is None else float(r['stock_cost']))]
                for r in d['rows']]
        rows.append(['الإجمالي', d['total_uses'], d['patients'], '', '', '', ''])
        report_xlsx._sheet(wb, 'استخدام الأدوية', ['الدوا', 'مرات الاستخدام', 'عدد المريضات',
                                                  'الطبيبات', 'آخر استخدام', 'الكمية بالمخزن', 'سعر الوحدة'],
                           rows, [30, 16, 16, 34, 18, 16, 14], total_rows=1, money_cols=(7,))
        data = report_xlsx._save(wb)
    except Exception as e:
        flash('ملف Excel مش متاح: %s' % type(e).__name__, 'err')
        return redirect('/reports/drugs')
    resp = make_response(data)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="drugs-usage-%s.xlsx"' % d['start']
    return resp


@app.route('/reports/drugs.pdf')
def drugs_usage_pdf():
    d = drugs_usage_data(request.args.get('p', 'month'), request.args.get('from') or '',
                         request.args.get('to') or '')
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/reports/drugs')
    return _pdf_resp(report_pdf.build_drugs_usage(d, center_name=setting('center_name'),
                                                  logo_path=report_logo()),
                     'drugs-usage-%s.pdf' % d['start'])


@app.route('/drugs.xlsx')
def drugs_xlsx():
    rows = [dict(r) for r in drugs_all(only_active=False)]
    if not report_xlsx.XLSX_OK:
        flash('تصدير Excel مش متاح على الجهاز ده', 'err')
        return redirect('/drugs')
    try:
        wb = report_xlsx._book()
        data_rows = []
        for r in rows:
            _st = stock_for_drug(r['name'])
            data_rows.append([r['name'] or '', r['dose'] or '', r['form'] or '', r['usage'] or '',
                              r['dur'] or '', 'نعم' if r['in_clinic'] else 'لا',
                              'نشط' if r['active'] else 'موقوف',
                              (float(_st['qty']) if _st else ''),
                              (float(_st['unit_cost'] or 0) if _st else '')])
        report_xlsx._sheet(wb, 'الأدوية', ['اسم الدوا', 'الجرعة', 'الشكل', 'تعليمات الاستخدام',
                                           'المدة الافتراضية', 'متوفر بالعيادة', 'الحالة',
                                           'الكمية بالمخزن', 'سعر الوحدة'],
                           data_rows, [30, 16, 14, 40, 18, 16, 12, 16, 14], money_cols=(9,))
        data = report_xlsx._save(wb)
    except Exception as e:
        flash('ملف Excel مش متاح: %s' % type(e).__name__, 'err')
        return redirect('/drugs')
    resp = make_response(data)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="drugs.xlsx"'
    return resp


@app.route('/drugs/template.xlsx')
def drugs_template_xlsx():
    """قالب Excel للاستيراد: نفس العناوين + صف مثال."""
    if not report_xlsx.XLSX_OK:
        flash('تصدير Excel مش متاح على الجهاز ده', 'err')
        return redirect('/drugs')
    try:
        wb = report_xlsx._book()
        report_xlsx._sheet(wb, 'الأدوية', ['اسم الدوا', 'الجرعة', 'الشكل', 'تعليمات الاستخدام',
                                           'المدة', 'متوفر بالعيادة'],
                           [['كريم مرطب', '5%', 'كريم', 'دهن على الوجه مساءً', '14 يوم', 'نعم']],
                           [30, 16, 14, 40, 18, 16])
        data = report_xlsx._save(wb)
    except Exception as e:
        flash('ملف Excel مش متاح: %s' % type(e).__name__, 'err')
        return redirect('/drugs')
    resp = make_response(data)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="drugs-template.xlsx"'
    return resp


@app.route('/drugs/import', methods=['POST'])
def drugs_import():
    """استيراد الأدوية من ملف Excel (اسم / جرعة / شكل / تعليمات / مدة)."""
    if (g.get('user') or {}).get('role') not in ('manager', 'secretary', 'doctor'):
        abort(403)
    if not report_xlsx.XLSX_OK:
        flash('استيراد Excel مش متاح على الجهاز ده', 'err')
        return redirect('/drugs')
    up = request.files.get('file')
    if not up or not up.filename:
        flash('اختاري ملف Excel الأول', 'err')
        return redirect('/drugs')
    try:
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(up.read()), data_only=True)
        ws = wb.active
        added, skipped = 0, 0
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i == 0:
                continue
            vals = [('' if v is None else str(v).strip()) for v in (list(row) + [''] * 6)[:6]]
            name, dose, form, usage, dur = vals[0], vals[1], vals[2], vals[3], vals[4]
            _inc = vals[5]
            in_clinic = 1 if _inc in ('نعم', '1', 'yes', 'Yes', 'YES', 'true') else 0
            if not name or name == 'اسم الدوا':
                continue
            if q("SELECT 1 FROM drugs WHERE lower(name)=lower(?)", (name,), one=True):
                skipped += 1
                continue
            ex("INSERT INTO drugs(name,dose,form,usage,dur,in_clinic,active,created_at) VALUES(?,?,?,?,?,?,1,?)",
               (name, dose, form, usage, dur, in_clinic, _now()))
            added += 1
        log_action('إضافة', 'استيراد أدوية من Excel: %d' % added)
        flash('اتضاف %d دوا من الملف%s' % (added, (' · %d موجود بالفعل' % skipped) if skipped else ''), 'ok')
    except Exception as e:
        flash('الملف مش مقروء: %s' % type(e).__name__, 'err')
    return redirect('/drugs')


@app.route('/drugs/save', methods=['POST'])
def drug_save():
    if (g.get('user') or {}).get('role') not in ('manager', 'secretary', 'doctor'):
        abort(403)
    f = request.form
    did = f.get('id', type=int)
    name = (f.get('name') or '').strip()
    if not name:
        flash('اكتب اسم الدوا', 'err')
        return redirect('/drugs')
    _dn = (f.get('dur_n') or '').strip()
    _du = (f.get('dur_unit') or 'يوم').strip()
    _dur = ('%s %s' % (_dn, _du)).strip() if _dn else ''
    vals = (name, (f.get('dose') or '').strip(), (f.get('form') or '').strip(),
            (f.get('usage') or '').strip(), _dur, 1 if f.get('in_clinic') else 0,
            1 if f.get('active') else 0)
    if did:
        ex("UPDATE drugs SET name=?, dose=?, form=?, usage=?, dur=?, in_clinic=?, active=? WHERE id=?",
           vals + (did,))
        flash('اتعدل الدوا', 'ok')
    else:
        ex("INSERT INTO drugs(name,dose,form,usage,dur,in_clinic,active,created_at) VALUES(?,?,?,?,?,?,?,?)",
           vals + (_now(),))
        flash('اتضاف الدوا للقائمة', 'ok')
    return redirect('/drugs')


@app.route('/drugs/<int:did>/delete', methods=['POST'])
def drug_delete(did):
    if (g.get('user') or {}).get('role') not in ('manager', 'secretary', 'doctor'):
        abort(403)
    ex("DELETE FROM drugs WHERE id=?", (did,))
    flash('اتمسح الدوا من القائمة', 'ok')
    return redirect('/drugs')


def frequent_drugs(limit=10):
    """أكثر 10 أدوية استخداماً — اقتراحات سريعة في فورم الروشتة."""
    out = []
    for r in q("""SELECT m.name nm, COUNT(*) c FROM session_meds m GROUP BY lower(m.name)
                  ORDER BY c DESC, m.name LIMIT ?""", (limit,)):
        dr = q("SELECT * FROM drugs WHERE lower(name)=lower(?)", (r['nm'],), one=True)
        out.append({'name': r['nm'], 'c': r['c'],
                    'dose': (dr['dose'] if dr else '') or '', 'dur': (dr['dur'] if dr else '') or '',
                    'usage': (dr['usage'] if dr else '') or ''})
    return out


def presc_templates_all():
    try:
        return q("SELECT * FROM presc_templates WHERE active=1 ORDER BY id")
    except Exception:
        return []


def presc_next_no(sid):
    """رقم روشتة تسلسلي — بيتحدد أول مرة تتطبع فيها الروشتة."""
    s = q("SELECT presc_no FROM sessions WHERE id=?", (sid,), one=True)
    if s and s['presc_no']:
        return s['presc_no']
    try:
        n = int(setting('presc_seq') or 0) + 1
        ex("INSERT INTO settings(key,value) VALUES('presc_seq',?) "
           "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(n),))
        ex("UPDATE sessions SET presc_no=? WHERE id=?", (n, sid))
        return n
    except Exception:
        return None


@app.route('/sessions/<int:sid>/meds/copy', methods=['POST'])
def session_meds_copy(sid):
    """نسخ أدوية روشتة سابقة لنفس المريضة."""
    if (g.get('user') or {}).get('role') not in ('manager', 'secretary', 'doctor'):
        abort(403)
    src = request.form.get('from_sid', type=int)
    if not src:
        s0 = q("SELECT patient_id FROM sessions WHERE id=?", (sid,), one=True)
        prev = q("""SELECT id FROM sessions WHERE patient_id=? AND id<? AND id!=(SELECT id FROM sessions WHERE id=?)
                    ORDER BY id DESC LIMIT 1""", ((s0['patient_id'] if s0 else 0), sid, sid), one=True)
        src = prev['id'] if prev else None
    if not src:
        flash('لا يوجد جلسة سابقة للمريضة دي فيها روشتة', 'err')
        return redirect('/sessions/%d/report' % sid)
    rows = session_meds(src)
    if not rows:
        flash('الجلسة السابقة مفيهاش أدوية', 'err')
        return redirect('/sessions/%d/report' % sid)
    pos = (q("SELECT COALESCE(MAX(position),0) p FROM session_meds WHERE session_id=?",
             (sid,), one=True) or {'p': 0})['p']
    n = 0
    for m in rows:
        if q("SELECT 1 FROM session_meds WHERE session_id=? AND lower(name)=lower(?)",
             (sid, m['name'] or ''), one=True):
            continue
        pos += 1
        ex("""INSERT INTO session_meds(session_id,name,dose,freq,dur,note,position,usage)
              VALUES(?,?,?,?,?,?,?,?)""",
           (sid, m['name'], m['dose'], m['freq'], m['dur'], m['note'], pos, m['usage']))
        n += 1
    flash('اتنقل %d دوا من روشتة الجلسة السابقة' % n, 'ok')
    return redirect('/sessions/%d/report' % sid)


@app.route('/sessions/<int:sid>/meds/template', methods=['POST'])
def session_meds_template(sid):
    """تطبيق قالب روشتة محفوظ."""
    if (g.get('user') or {}).get('role') not in ('manager', 'secretary', 'doctor'):
        abort(403)
    tid = request.form.get('template_id', type=int)
    t = q("SELECT * FROM presc_templates WHERE id=?", (tid,), one=True)
    if not t:
        flash('اختاري قالب', 'err')
        return redirect('/sessions/%d/report' % sid)
    pos = (q("SELECT COALESCE(MAX(position),0) p FROM session_meds WHERE session_id=?",
             (sid,), one=True) or {'p': 0})['p']
    n = 0
    for line in (t['body'] or '').splitlines():
        parts = [x.strip() for x in line.split('|')]
        if not parts or not parts[0]:
            continue
        nm = parts[0]
        if q("SELECT 1 FROM session_meds WHERE session_id=? AND lower(name)=lower(?)", (sid, nm), one=True):
            continue
        pos += 1
        ex("""INSERT INTO session_meds(session_id,name,dose,freq,dur,note,position,usage)
              VALUES(?,?,?,?,?,?,?,?)""",
           (sid, nm, (parts[1] if len(parts) > 1 else ''), (parts[2] if len(parts) > 2 else ''),
            (parts[3] if len(parts) > 3 else ''), '', pos, (parts[4] if len(parts) > 4 else '')))
        n += 1
    flash('اتضاف %d دوا من قالب «%s»' % (n, t['name']), 'ok')
    return redirect('/sessions/%d/report' % sid)


def session_meds(sid):
    """أدوية الجلسة كسطور منظمة."""
    return q("SELECT * FROM session_meds WHERE session_id=? ORDER BY position, id", (sid,))


def meds_text(sid):
    """نص العلاج المنظم — للرسائل والـPDF."""
    out = []
    for m in session_meds(sid):
        bits = [m['name'] or '']
        for k in ('dose', 'freq', 'dur'):
            if (m[k] or '').strip():
                bits.append(m[k].strip())
        line = ' - '.join([b for b in bits if b])
        if (m['note'] or '').strip():
            line += ' (' + m['note'].strip() + ')'
        if line:
            out.append('• ' + line)
        try:
            _u = (m['usage'] or '').strip()
        except Exception:
            _u = ''
        if _u:
            out.append('   التعليمات: ' + _u)
        try:
            if int(m['dispensed'] or 0):
                out.append('   (اتصرف من العيادة)')
        except Exception:
            pass
        try:
            _dr = q("SELECT in_clinic FROM drugs WHERE lower(name)=lower(?)", (m['name'] or '',), one=True)
        except Exception:
            _dr = None
        if _dr is not None:
            out.append('   ' + ('متوفر بالعيادة' if _dr['in_clinic'] else 'يُشترى من الخارج'))
    return '\n'.join(out)


FREQ_OPTS = [('مرة يومياً', 'مرة يومياً'), ('مرتين يومياً', 'مرتين يومياً'),
             ('3 مرات يومياً', '3 مرات يومياً'), ('4 مرات يومياً', '4 مرات يومياً'),
             ('عند اللزوم', 'عند اللزوم')]
DUR_UNITS = [('يوم', 'يوم'), ('أسبوع', 'أسبوع')]


@app.route('/sessions/<int:sid>/meds/add', methods=['POST'])
def session_med_add(sid):
    if (g.get('user') or {}).get('role') not in ('manager', 'secretary', 'doctor'):
        abort(403)
    f = request.form
    name = (f.get('name') or '').strip()
    if not name:
        flash('اكتب اسم الدوا', 'err')
        return redirect('/sessions/%d/report' % sid)
    if q("SELECT 1 FROM session_meds WHERE session_id=? AND lower(name)=lower(?)", (sid, name), one=True):
        flash('الدوا «%s» مضاف بالفعل في الروشتة — عدّل السطر الموجود بدل ما تضيفه تاني' % name, 'err')
        return redirect('/sessions/%d/report' % sid)
    dur_n = (f.get('dur_n') or '').strip()
    dur_u = (f.get('dur_unit') or 'يوم').strip()
    dur = ('%s %s' % (dur_n, dur_u)).strip() if dur_n else ''
    pos = (q("SELECT COALESCE(MAX(position),0) p FROM session_meds WHERE session_id=?",
             (sid,), one=True) or {'p': 0})['p'] + 1
    ex("""INSERT INTO session_meds(session_id,name,dose,freq,dur,note,position,usage)
          VALUES(?,?,?,?,?,?,?,?)""",
       (sid, name, (f.get('dose') or '').strip(), (f.get('freq') or '').strip(), dur,
        (f.get('note') or '').strip(), pos, (f.get('usage') or '').strip()))
    drug_catalog_touch(name, (f.get('dose') or '').strip(), (f.get('form') or '').strip(),
                       (f.get('usage') or '').strip(), dur)
    flash('اتضاف الدوا للعلاج', 'ok')
    return redirect('/sessions/%d/report' % sid)


@app.route('/sessions/<int:sid>/meds/<int:mid>/save', methods=['POST'])
def session_med_save(sid, mid):
    if (g.get('user') or {}).get('role') not in ('manager', 'secretary', 'doctor'):
        abort(403)
    f = request.form
    dur_n = (f.get('dur_n') or '').strip()
    dur_u = (f.get('dur_unit') or 'يوم').strip()
    dur = ('%s %s' % (dur_n, dur_u)).strip() if dur_n else ''
    ex("""UPDATE session_meds SET name=?, dose=?, freq=?, dur=?, note=?, usage=?
          WHERE id=? AND session_id=?""",
       ((f.get('name') or '').strip(), (f.get('dose') or '').strip(), (f.get('freq') or '').strip(),
        dur, (f.get('note') or '').strip(), (f.get('usage') or '').strip(), mid, sid))
    flash('اتعدل سطر الدوا', 'ok')
    return redirect('/sessions/%d/report' % sid)


@app.route('/sessions/<int:sid>/meds/<int:mid>/dispense', methods=['POST'])
def session_med_dispense(sid, mid):
    """تعليم سطر دوا إنه اتصرف من العيادة — بيخصم من المخزون وقتها بس."""
    if (g.get('user') or {}).get('role') not in ('manager', 'secretary', 'doctor'):
        abort(403)
    m = q("SELECT * FROM session_meds WHERE id=? AND session_id=?", (mid, sid), one=True)
    if not m:
        abort(404)
    want = 1 if request.form.get('on') else 0
    cur = int(m['dispensed'] or 0)
    if want == cur:
        return redirect('/sessions/%d/report' % sid)
    if want:
        st = stock_for_drug(m['name'])
        if not st:
            flash('الدوا ده مش مربوط بصنف في المخزون — اربطه من صفحة الأدوية الأول', 'err')
            return redirect('/sessions/%d/report' % sid)
        if float(st['qty'] or 0) <= 0:
            flash('الكمية في المخزون خلصت — مش ممكن الصرف', 'err')
            return redirect('/sessions/%d/report' % sid)
        ex("UPDATE session_meds SET dispensed=1, consumable_id=? WHERE id=?", (st['id'], mid))
        ex("UPDATE consumables SET qty=qty-1 WHERE id=?", (st['id'],))
        ex("INSERT INTO stock_moves(ts,kind,consumable_id,qty,ref) VALUES(?,?,?,?,?)",
           (_now(), 'صرف', st['id'], -1, 'وصفة جلسة %d' % sid))
        flash('اتسجل صرف الدوا من العيادة واتخصم من المخزون', 'ok')
    else:
        ex("UPDATE session_meds SET dispensed=0, consumable_id=NULL WHERE id=?", (mid,))
        if m['consumable_id']:
            ex("UPDATE consumables SET qty=qty+1 WHERE id=?", (m['consumable_id'],))
            ex("INSERT INTO stock_moves(ts,kind,consumable_id,qty,ref) VALUES(?,?,?,?,?)",
               (_now(), 'مرتجع', m['consumable_id'], 1, 'إلغاء صرف جلسة %d' % sid))
        flash('اتلغى صرف الدوا ورجعت الكمية للمخزون', 'ok')
    return redirect('/sessions/%d/report' % sid)


@app.route('/sessions/<int:sid>/meds/<int:mid>/delete', methods=['POST'])
def session_med_delete(sid, mid):
    if (g.get('user') or {}).get('role') not in ('manager', 'secretary', 'doctor'):
        abort(403)
    ex("DELETE FROM session_meds WHERE id=? AND session_id=?", (mid, sid))
    flash('اتمسح سطر الدوا', 'ok')
    return redirect('/sessions/%d/report' % sid)


def drug_suggestions(limit=80):
    """أدوية/علاجات اتكتبت قبل كده — للاقتراح السريع في خانة العلاج."""
    seen, out = set(), []
    for r in q("SELECT treatment FROM sessions WHERE treatment IS NOT NULL AND treatment!='' "
               "ORDER BY id DESC LIMIT 400"):
        for line in (r['treatment'] or '').replace('،', '\n').splitlines():
            t = line.strip(' -•\t')
            if len(t) < 2 or t in seen:
                continue
            seen.add(t)
            out.append(t)
            if len(out) >= limit:
                return out
    return out


@app.route('/sessions/<int:sid>/next', methods=['POST'])
def session_next_book(sid):
    """يحجز الموعد القادم للمريضة على نفس الطبيبة والخدمة بأقرب ميعاد فاضي."""
    _role = (g.get('user') or {}).get('role')
    s = q("SELECT * FROM sessions WHERE id=?", (sid,), one=True)
    if not s:
        abort(404)
    if _role == 'doctor' and (g.get('user') or {}).get('doctor_id') != s['doctor_id']:
        abort(403)
    if _role not in ('manager', 'secretary', 'doctor'):
        abort(403)
    day = (request.form.get('date') or '').strip()
    if not _iso_ok(day):
        flash('اختاري تاريخ الموعد القادم', 'err')
        return redirect('/sessions/%d/report' % sid)
    if q("SELECT 1 FROM appointments WHERE id=?", (s['next_appt_id'],), one=True):
        flash('الموعد القادم محجوز بالفعل', 'err')
        return redirect('/sessions/%d/report' % sid)
    want = (request.form.get('time') or '').strip()
    _ndid = request.form.get('doctor_id', type=int) or s['doctor_id']
    if not q("SELECT 1 FROM doctors WHERE id=? AND active=1", (_ndid,), one=True):
        _ndid = s['doctor_id']
    slots = free_slots(_ndid, day, s['service_id'], take=24)
    if want and want in slots:
        tt = want
    elif slots:
        tt = slots[0]
    else:
        flash('لا توجد مواعيد فاضية عند الطبيبة في اليوم ده — اختاري يوم تاني', 'err')
        return redirect('/sessions/%d/report' % sid)
    _svc = q("SELECT * FROM services WHERE id=?", (s['service_id'],), one=True)
    _pat = q("SELECT * FROM patients WHERE id=?", (s['patient_id'],), one=True)
    aid = ex("""INSERT INTO appointments(patient_id,doctor_id,service_id,date,time,status,price,notes,
                created_at,channel,token,room_id) VALUES(?,?,?,?,?,'booked',?,?,?,?,?,?)""",
             (s['patient_id'], _ndid, s['service_id'], day, tt,
              (_svc['price'] if _svc else 0) or 0, 'موعد الجلسة القادمة',
              _now(), 'موعد قادم', _ptok(), (_svc['room_id'] if _svc else None)))
    ex("UPDATE sessions SET next_appt_id=?, next_visit_at=? WHERE id=?", (aid, day, sid))
    _d = q("SELECT * FROM doctors WHERE id=?", (_ndid,), one=True)
    body = msg_render('package_next', {
        'patient_name': _pat['name'] if _pat else '', 'date': DB.day_ar(day), 'time': DB.t12(tt),
        'service': (_svc['name'] if _svc else ''), 'doctor': (_d['name'] if _d else '')})
    ex("INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref) VALUES(?,?,?,?,?,?,?)",
       (_now(), s['patient_id'], 'next_visit', (_pat['phone'] if _pat else '') or '', 'sent', body, str(aid)))
    try:
        email_patient(s['patient_id'], 'موعدك القادم — %s' % setting('center_name'), body, 'next_visit', str(aid))
    except Exception:
        pass
    appt_log_add(aid, 'next_visit', 'موعد الجلسة القادمة بعد جلسة %d' % sid, '', (_d['name'] if _d else ''),
                 '', '', day, tt)
    flash('اتحجز الموعد القادم %s الساعة %s' % (DB.day_ar(day), DB.t12(tt)), 'ok')
    return redirect('/sessions/%d/report' % sid)


@app.route('/sessions/<int:sid>/report')
def session_report(sid):
    s = q("""SELECT s.*, sv.name sname, sv.minutes smin, d.name dname, p.name pname, p.code pcode, p.token ptoken
             FROM sessions s JOIN services sv ON sv.id=s.service_id JOIN doctors d ON d.id=s.doctor_id
             JOIN patients p ON p.id=s.patient_id WHERE s.id=?""", (sid,), one=True)
    if not s:
        abort(404)
    items = q("SELECT * FROM session_items WHERE session_id=?", (sid,))
    laser = laser_get(sid)
    laser_rows = [(lbl, (laser[k] or '')) for k, lbl in LASER_FIELDS if laser and (laser[k] or '').strip()]
    link = '%s/p/%s/s/%d' % (public_base(), s['ptoken'], s['id'])
    svc = q("SELECT * FROM services WHERE id=?", (s['service_id'],), one=True)
    pat = q("SELECT * FROM patients WHERE id=?", (s['patient_id'],), one=True)
    _nxt = q("SELECT * FROM appointments WHERE id=?", (s['next_appt_id'],), one=True) if s['next_appt_id'] else None
    parts = []
    _mt = meds_text(sid)
    if _mt:
        parts.append('العلاج / الأدوية:\n' + _mt)
    elif s['treatment']:
        parts.append('العلاج / الأدوية:\n' + s['treatment'])
    _after = (s['aftercare'] or '').strip() or ((svc['aftercare'] if svc else '') or '').strip()
    if _after:
        parts.append('تعليمات ما بعد الجلسة:\n' + _after)
    if s['report']:
        parts.append('تقرير الجلسة:\n' + s['report'])
    if svc and svc['prep']:
        parts.append('تعليمات قبل الجلسة القادمة:\n' + svc['prep'])
    parts.append('تفاصيل جلستك: %s' % link)
    wa_text = '\n\n'.join(parts)
    wa_link = 'https://wa.me/%s?text=%s' % (wa_number(pat['phone']), quote(wa_text))
    # لينك واتساب جاهز لكل تعليمات على حدة (قبل / بعد) — الموظف بيبعته بنفسه
    _wnum = wa_number(pat['phone']) if pat else ''
    _wh = 'أهلاً %s،\n\n' % (s['pname'] or '')
    _wf = '\n\nمع تحيات فريق %s' % (setting('center_name') or '')
    _wbef = (s['beforecare'] or '').strip() or ((svc['prep'] if svc else '') or '').strip()
    _waft = (s['aftercare'] or '').strip() or ((svc['aftercare'] if svc else '') or '').strip()
    wa_before = ('https://wa.me/%s?text=%s' % (_wnum, quote(_wh + 'تعليمات قبل الجلسة:\n' + _wbef + _wf))) if (_wnum and _wbef) else ''
    wa_after = ('https://wa.me/%s?text=%s' % (_wnum, quote(_wh + 'تعليمات بعد الجلسة:\n' + _waft + _wf))) if (_wnum and _waft) else ''
    return render_template('session_report.html', s=s, items=items, link=link, svc=svc,
                           wa_before=wa_before, wa_after=wa_after,
                           wa_link=wa_link, show_money=(g.user['role'] == 'manager'),
                           drugs=drug_suggestions(), nxt=_nxt,
                           meds=session_meds(sid), laser_rows=laser_rows, freq_opts=FREQ_OPTS, dur_units=DUR_UNITS,
                           alerts=history_flags(s['patient_id']),
                           freq_drugs=frequent_drugs(), presc_tpls=presc_templates_all(),
                           presc_no=(s['presc_no'] or ''),
                           ref_docs=ref_doctors_all(), ref_last=ref_last_name(),
                           presc_wa=presc_wa_link(sid, pat['phone'] if pat else '', s['pname'] or ''),
                           catalog=[{'id': d['id'], 'name': d['name'] or '', 'dose': d['dose'] or '',
                                     'form': d['form'] or '', 'usage': (d['usage'] or '') or '',
                                     'dur': (d['dur'] or '') or ''}
                                    for d in drugs_all()],
                           next_iso=(_nxt['date'] if _nxt else (s['next_visit_at'] or '')),
                           next_default_iso=(_nxt['date'] if _nxt else (s['next_visit_at'] or DB.iso(DB.today() + datetime.timedelta(days=(svc['next_days'] if (svc and svc['next_days']) else 1))))),
                           sess_photos=q("SELECT * FROM patient_photos WHERE session_id=? ORDER BY id", (sid,)),
                           pat_phone=(pat['phone'] if pat else ''),
                           can_book=(g.user['role'] in ('manager', 'secretary', 'doctor')),
                           next_docs=q("SELECT id, name FROM doctors WHERE active=1 ORDER BY id"),
                           next_service_id=s['service_id'], next_doctor_id=s['doctor_id'])

def _wa_session_text(sid):
    """نص واتساب جاهز للمريضة: الروشتة والتعليمات بعد الجلسة."""
    d = presc_data(sid)
    if not d:
        return ''
    srow = q("SELECT * FROM sessions WHERE id=?", (sid,), one=True)
    lines = ['أهلاً %s،' % d['patient'], '', 'دي تفاصيل جلستك في %s:' % setting('center_name'),
             'الخدمة: %s' % (d.get('sname') or ''), 'التاريخ: %s' % d['date_label']]
    if (srow['aftercare'] or '').strip():
        lines += ['', 'تعليمات بعد الجلسة:', srow['aftercare'].strip()]
    meds = d.get('meds') or []
    if meds:
        lines += ['', 'الروشتة:']
        for m in meds:
            lines.append('- %s — %s — %s — %s' % (m['name'], m['dose'], m['freq'], m['dur']))
    lines += ['', 'الروشتة مرفقة كصورة/PDF في نفس المحادثة.', 'مع تحيات فريق %s' % setting('center_name')]
    return '\n'.join(lines)


@app.route('/sessions/to-send')
def sessions_to_send():
    """جلسات خلصت من الطبيبة ومستنية السكرتيرة تراجعها وتبعت للمريضة."""
    role = (g.get('user') or {}).get('role')
    if role not in ('manager', 'secretary'):
        flash('الصفحة دي للسكرتيرة والمدير.', 'err')
        return redirect('/today')
    rows = q("""SELECT s.id, s.date, s.time, s.finished_at, s.finished_by, s.send_at, s.send_by,
                       s.send_presc_at, s.send_presc_by, s.send_before_at, s.send_before_by,
                       s.send_after_at, s.send_after_by,
                       p.name pname, p.phone pphone, p.code pcode, sv.name sname, d.name dname
                FROM sessions s JOIN patients p ON p.id=s.patient_id
                LEFT JOIN services sv ON sv.id=s.service_id LEFT JOIN doctors d ON d.id=s.doctor_id
                WHERE s.finished_at IS NOT NULL
                ORDER BY (s.send_at IS NOT NULL), s.finished_at DESC LIMIT 100""")
    wa_texts = {}
    for r in rows:
        _d = presc_data(r['id']) or {}
        _s = q("SELECT beforecare, aftercare FROM sessions WHERE id=?", (r['id'],), one=True) or {}
        _head = 'أهلاً %s،\n\n' % (_d.get('patient') or r['pname'])
        _foot = '\n\nمع تحيات فريق %s' % setting('center_name')
        _meds = '\n'.join('- %s — %s — %s — %s' % (m['name'], m['dose'], m['freq'], m['dur'])
                          for m in (_d.get('meds') or []))
        wa_texts[r['id']] = {
            'presc': _head + 'دي روشتة جلسة %s (%s):\n%s\n\nالروشتة مرفقة كصورة/PDF في نفس المحادثة.%s'
                     % (_d.get('sname') or '', _d.get('date_label') or '', _meds or '—', _foot),
            'before': _head + 'تعليمات قبل الجلسة:\n%s%s' % ((_s['beforecare'] or '—').strip(), _foot),
            'after': _head + 'تعليمات بعد الجلسة:\n%s%s' % ((_s['aftercare'] or '—').strip(), _foot),
        }
    return render_template('sessions_to_send.html', active='الجلسات', rows=rows,
                           wa_number=wa_number, quote=quote, wa_texts=wa_texts)


@app.route('/sessions/<int:sid>/sent', methods=['POST'])
def session_mark_sent(sid):
    """تم إرسال شيء من الجلسة للمريضة (روشتة / قبل / بعد) — بنسجل مين وامتى."""
    role = (g.get('user') or {}).get('role')
    if role not in ('manager', 'secretary'):
        flash('التأكيد ده للسكرتيرة أو المدير.', 'err')
        return redirect('/today')
    kind = (request.form.get('kind') or 'presc').strip()
    if kind not in ('presc', 'before', 'after'):
        kind = 'presc'
    _now = datetime.datetime.now().isoformat(timespec='minutes')
    _by = (g.get('user') or {}).get('name') or ''
    ex("UPDATE sessions SET send_%s_at=?, send_%s_by=? WHERE id=?" % (kind, kind), (_now, _by, sid))
    if kind == 'presc':
        ex("UPDATE sessions SET send_at=?, send_by=? WHERE id=?", (_now, _by, sid))
    log_action('إرسال', 'إرسال %s جلسة #%d للمريضة' % ({'presc': 'روشتة', 'before': 'تعليمات قبل',
                                                        'after': 'تعليمات بعد'}[kind], sid))
    flash('تم تسجيل الإرسال', 'ok')
    return redirect(request.form.get('next') or '/sessions/to-send')


@app.route('/sessions/<int:sid>/reopen', methods=['POST'])
def session_reopen(sid):
    """إعادة فتح جلسة مقفولة — للطبيبة أو المدير، عشان تعدّل بعد الإنهاء."""
    guard = _session_editor_only('/sessions/%d/report' % sid)
    if guard:
        return guard
    ex("UPDATE sessions SET finished_at=NULL, finished_by=NULL WHERE id=?", (sid,))
    flash('الجلسة اتفتحت تاني — تقدر تعدّل', 'ok')
    return redirect('/sessions/%d/report' % sid)


@app.route('/sessions/<int:sid>/report/save', methods=['POST'])
def session_report_save(sid):
    guard = _session_editor_only('/sessions/%d' % sid)
    if guard:
        return guard
    _tr = (request.form.get('treatment') or '').strip()
    if (g.get('user') or {}).get('role') == 'manager' and request.form.get('share_override') is not None:
        _ovt = (request.form.get('share_override') or '').strip()
        _ovv = None
        if _ovt:
            try:
                _f = float(_ovt)
                if 0 < _f <= 100:
                    _ovv = _f
            except Exception:
                _ovv = None
        ex("UPDATE sessions SET share_override=? WHERE id=?", (_ovv, sid))
    _src = (request.form.get('source') or '').strip()
    if _src:
        if _src not in ('followup', 'referral'):
            _src = 'followup'
        _sdoc = _ref_pick(request.form) if _src == 'referral' else ''
        _refid2 = None
        if _src == 'referral' and _sdoc:
            _rd2 = q("SELECT id FROM ref_doctors WHERE lower(name)=lower(?)", (_sdoc,), one=True)
            if _rd2:
                _refid2 = _rd2['id']
            else:
                _refid2 = ex("INSERT INTO ref_doctors(name,active,created_at) VALUES(?,1,?)", (_sdoc, _now()))
        ex("UPDATE sessions SET source=?, source_doctor=?, ref_doctor_id=? WHERE id=?",
           (_src, _sdoc, _refid2, sid))
    if request.form.get('next_visit_at') is None:
        ex("UPDATE sessions SET notes=?, report=?, aftercare=?, treatment=?, consent=? WHERE id=?",
           (request.form.get('notes', ''), request.form.get('report', ''), request.form.get('aftercare', ''),
            _tr, (request.form.get('consent') or '').strip(), sid))
    else:
        _nv = (request.form.get('next_visit_at') or '').strip()
        if _nv and not _iso_ok(_nv):
            _nv = ''
        ex("UPDATE sessions SET notes=?, report=?, aftercare=?, treatment=?, next_visit_at=?, consent=? WHERE id=?",
           (request.form.get('notes', ''), request.form.get('report', ''), request.form.get('aftercare', ''),
            _tr, _nv or None, (request.form.get('consent') or '').strip(), sid))
    # ---- تعليمات الخدمة: تتسجل مع الجلسة لو الطبيبة ماكتبتش تعليمات بنفسها ----
    try:
        _sr0 = q("SELECT * FROM sessions WHERE id=?", (sid,), one=True)
        if _sr0 and not (_sr0['aftercare'] or '').strip():
            _sv0 = q("SELECT aftercare FROM services WHERE id=?", (_sr0['service_id'],), one=True)
            if _sv0 and (_sv0['aftercare'] or '').strip():
                ex("UPDATE sessions SET aftercare=? WHERE id=?", (_sv0['aftercare'].strip(), sid))
    except Exception:
        pass
    # ---- الموعد الجاي أوتوماتيك حسب مدة الخدمة (لو المستخدم سابه فاضي) ----
    if setting('next_appt_auto') != '0':
        _sr = q("SELECT * FROM sessions WHERE id=?", (sid,), one=True)
        if _sr and not (_sr['next_visit_at'] or '').strip():
            _nd = None
            try:
                _sv = q("SELECT next_days FROM services WHERE id=?", (_sr['service_id'],), one=True)
                _nd = int(_sv['next_days']) if (_sv and _sv['next_days']) else None
            except Exception:
                _nd = None
            if _nd is None:
                try:
                    _nd = int(fnum(setting('package_interval_days'), 21) or 21)
                except Exception:
                    _nd = 21
            if _nd:
                try:
                    _base = datetime.date.fromisoformat(_sr['date'])
                except Exception:
                    _base = DB.today()
                ex("UPDATE sessions SET next_visit_at=? WHERE id=?",
                   (DB.iso(_base + datetime.timedelta(days=_nd)), sid))
    flash('تم حفظ التقرير', 'ok')
    return redirect('/sessions/%d/report' % sid)

def email_patient(pid, subject, body, kind, ref='', attachments=None):
    """يبعت إيميل للمريضة ويسجله — في ثريد عشان الشاشة متستناش."""
    import threading

    def work():
        try:
            with app.app_context():
                c = DB.connect()
                p = c.execute("SELECT * FROM patients WHERE id=?", (pid,)).fetchone()
                if not p:
                    c.close()
                    return
                status, detail = mailer.send(c, p['email'], subject, body, attachments)
                c.execute("""INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref,channel)
                             VALUES(?,?,?,?,?,?,?,'email')""",
                          (datetime.datetime.now().isoformat(timespec='minutes'), pid, kind,
                           p['email'] or '', status, body, ref))
                c.commit()
                c.close()
        except Exception:
            pass
    threading.Thread(target=work, daemon=True).start()


WA_SVG = '<svg viewBox="0 0 24 24" width="12" height="12" fill="currentColor" aria-hidden="true"><path d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884m8.413-18.297A11.815 11.815 0 0012.05 0C5.495 0 .16 5.335.157 11.892c0 2.096.547 4.142 1.588 5.945L.057 24l6.305-1.654a11.882 11.882 0 005.683 1.448h.005c6.554 0 11.89-5.335 11.893-11.893a11.821 11.821 0 00-3.48-8.413Z"/></svg>'

@app.template_global()
def wa_icon(phone, name=''):
    """أيقونة واتساب جانب اسم المريضة — رسالة جاهزة على رقم موبايلها.

    بتختفي لو لا يوجد موبايل، ولو اللي فاتح دكتور (الدكتور مالوش أرقام مرضى).
    """
    u = g.get('user') or {}
    if u.get('role') == 'doctor':
        return Markup('')
    num = wa_number(phone)
    if not num:
        return Markup('')
    text = 'مرحبًا %s \U0001F338' % (name or '')
    center = setting('center_name')
    if center:
        text += ' — ' + center
    href = 'https://wa.me/%s?text=%s' % (num, quote(text))
    return Markup('<a class="wa" target="_blank" rel="noopener" title="واتساب" aria-label="واتساب" href="' + href + '">' + WA_SVG + '</a>')

def wa_number(phone):
    d = ''.join(ch for ch in (phone or '') if ch.isdigit())
    if d.startswith('0'):
        d = '20' + d[1:]
    return d

def fill_tpl(kind, appt):
    t = q("SELECT * FROM msg_templates WHERE kind=? AND enabled=1", (kind,), one=True)
    if not t:
        return ''
    svc = q("SELECT * FROM services WHERE id=?", (appt['service_id'],), one=True)
    prep = (svc['prep'] or '') if svc else ''
    body = t['body']
    body = body.replace('{الاسم}', appt['pname']).replace('{الخدمة}', appt['sname'])
    body = body.replace('{اليوم}', DB.day_ar(appt['date'])).replace('{التاريخ}', appt['date'])
    body = body.replace('{الوقت}', DB.t12(appt['time'])).replace('{الطبيبة}', appt['dname'])
    body = body.replace('{الجلسة}', appt['sname']).replace('{الموعد_القادم}', '')
    if prep:
        body += '\n\nتعليمات قبل الجلسة:\n' + prep
    if kind == 'reminder' and appt['token']:
        body += '\n\nللتأكيد أو التأجيل: %s/c/%s' % (public_base(), appt['token'])
    return body

@app.route('/appointments/<int:aid>/confirm')
def appt_confirm(aid):
    a = appt_rows("a.id=?", (aid,), order='a.id')[0]
    msg = fill_tpl('confirm', a)
    _pat = q("SELECT * FROM patients WHERE id=?", (a['patient_id'],), one=True)
    if _pat and (a['channel'] or '') in ('حجز زائرة', 'حجز المريضة'):
        msg += '\n\n' + login_text(_pat)
    svc = q("SELECT * FROM services WHERE id=?", (a['service_id'],), one=True)
    link = 'https://wa.me/%s?text=%s' % (wa_number(a['pphone']), quote(msg))
    return render_template('confirm_card.html', active='المواعيد', a=a, msg=msg, link=link, svc=svc,
                           drow=q("SELECT * FROM doctors WHERE id=?", (a['doctor_id'],), one=True),
                           card_link='/patients/%d/card.png' % a['patient_id'])

@app.route('/email/settings', methods=['POST'])
def email_settings():
    for k in ('smtp_host', 'smtp_port', 'smtp_user', 'smtp_from', 'email_enabled', 'alert_emails',
              'smtp_tls', 'stock_alert_on', 'close_email'):
        if k in request.form:
            ex("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (k, request.form[k]))
    pwd = (request.form.get('smtp_pass') or '').strip()
    if pwd:
        ex("INSERT INTO settings(key,value) VALUES('smtp_pass',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
           (pwd,))
    flash('تم حفظ إعدادات الإيميل', 'ok')
    return redirect('/settings')

@app.template_global()
def mail_state():
    """حالة إعدادات الإيميل بجملة واحدة مفهومة (بتظهر في الإعدادات)."""
    enabled = setting('email_enabled') == '1'
    user = (setting('smtp_user') or '').strip()
    pwd = (setting('smtp_pass') or '').strip()
    to = (setting('close_email') or setting('alert_emails') or '').strip()
    missing = []
    if not user:
        missing.append('إيميل الإرسال')
    if not pwd:
        missing.append('كلمة مرور التطبيق')
    if not to:
        missing.append('إيميل المدير')
    last = (setting('mail_last_test') or '').strip()
    if missing:
        return {'ok': False, 'text': 'ناقص: ' + ' · '.join(missing)}
    if not enabled:
        return {'ok': False, 'text': 'الإعدادات مكتملة لكن الإرسال مقفول'}
    if last.startswith('sent'):
        return {'ok': True, 'text': 'جاهز — آخر تجربة نجحت'}
    if last.startswith('failed'):
        return {'ok': False, 'text': 'آخر تجربة فشلت — راجع البيانات'}
    return {'ok': True, 'text': 'جاهز — جرّب رسالة تجريبية للتأكيد'}


@app.route('/email/test', methods=['POST'])
def email_test():
    to = request.form.get('to', '')
    c2 = DB.connect()
    status, detail = mailer.test(c2, to)
    c2.close()
    try:
        ex("INSERT INTO settings(key,value) VALUES('mail_last_test',?) "
           "ON CONFLICT(key) DO UPDATE SET value=excluded.value", ('%s:%s' % (status, detail or ''),))
    except Exception:
        pass
    flash('نتيجة التجربة: %s %s' % (status, detail), 'ok' if status == 'sent' else 'err')
    return redirect('/settings')

@app.route('/services/<int:sid>/prep', methods=['POST'])
def service_prep(sid):
    ex("UPDATE services SET prep=? WHERE id=?", (request.form.get('prep', ''), sid))
    flash('تم حفظ تعليمات ما قبل الجلسة', 'ok')
    return redirect('/settings')

# ---------------- تذكير بتأكيد أو تأجيل (من غير دخول) ----------------
DAYS7 = ['السبت', 'الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة']


def dow_index(day):
    """0 = السبت ... 6 = الجمعة (بداية الأسبوع عندنا السبت)."""
    try:
        d = datetime.date.fromisoformat(str(day)[:10])
    except Exception:
        return None
    return (d.weekday() + 2) % 7


def hhmm(v, default=''):
    """تنضيف وقت من الفورم — لازم HH:MM."""
    v = (v or '').strip()
    if not v:
        return default
    try:
        h, m = [int(x) for x in v.replace('.', ':').split(':')[:2]]
    except Exception:
        return default
    if not (0 <= h <= 23 and 0 <= m <= 59):
        return default
    return '%02d:%02d' % (h, m)


def doctor_hours_rows(doctor_id):
    return q("SELECT * FROM doctor_hours WHERE doctor_id=? ORDER BY dow", (doctor_id,))


def doctor_day_periods(doctor_id, day):
    """فترات عمل الطبيب في يوم معين.
    None = لا يوجد إعداد أيام لسه (نرجع للمواعيد القديمة)، [] = اليوم مقفول."""
    rows = doctor_hours_rows(doctor_id)
    if not rows:
        return None
    idx = dow_index(day)
    row = None
    for r in rows:
        if int(r['dow']) == idx:
            row = r
            break
    if row is None or not row['enabled']:
        return []
    d = q("SELECT work_from, work_to FROM doctors WHERE id=?", (doctor_id,), one=True)
    f1 = row['from1'] or ((d['work_from'] if d else '') or '12:00')
    t1 = row['to1'] or ((d['work_to'] if d else '') or '20:00')
    out = [('am', 'صباحية', f1, t1)]
    if row['from2'] and row['to2']:
        out.append(('pm', 'مسائية', row['from2'], row['to2']))
    return out


def doctor_day_closed(doctor_id, day):
    return doctor_day_periods(doctor_id, day) == []


def hours_summary(doctor_id):
    """ملخص أيام العمل للعرض السريع: أسماء الأيام + المواعيد لو موحدة."""
    rows = doctor_hours_rows(doctor_id)
    d = q("SELECT work_from, work_to, off_day FROM doctors WHERE id=?", (doctor_id,), one=True)
    if not rows:
        return {'days': [], 'on_names': [], 'text': '—', 'times': '',
                'n': 0, 'closed': []}
    days = []
    for i in range(7):
        row = None
        for r in rows:
            if int(r['dow']) == i:
                row = r
                break
        on = bool(row and row['enabled'])
        days.append({'idx': i, 'name': DAYS7[i], 'on': on,
                     'from1': (row['from1'] if row else '') or '',
                     'to1': (row['to1'] if row else '') or '',
                     'from2': (row['from2'] if row else '') or '',
                     'to2': (row['to2'] if row else '') or ''})
    on_days = [x for x in days if x['on']]
    names = [x['name'] for x in on_days]
    spans = {'%s-%s' % (x['from1'], x['to1']) for x in on_days}
    if not on_days:
        times = ''
    elif len(spans) == 1:
        x = on_days[0]
        times = '%s – %s' % (x['from1'], x['to1'])
        if x['from2'] and x['to2'] and all(y['from2'] == x['from2'] and y['to2'] == x['to2'] for y in on_days):
            times += ' · مسائي %s – %s' % (x['from2'], x['to2'])
    else:
        times = 'مواعيد مختلفة كل يوم'
    text = '، '.join(names) if names else 'كل الأيام مقفولة'
    return {'days': days, 'on_names': names, 'text': text, 'times': times,
            'n': len(names), 'closed': [x['name'] for x in days if not x['on']]}


def doctor_schedule(doctor_id, center_id=None):
    """مواعيد الطبيب في مركز معين — لو مركز واحد بس، هو المختار تلقائيًا."""
    if not center_id:
        sc = single_center()
        if sc:
            center_id = sc['id']
    row = None
    if center_id:
        row = q("SELECT * FROM doctor_centers WHERE doctor_id=? AND center_id=?", (doctor_id, center_id), one=True)
    if not row:
        row = q("""SELECT dc.* FROM doctor_centers dc JOIN centers c ON c.id=dc.center_id
                   WHERE dc.doctor_id=? AND c.status='نشط' ORDER BY c.is_main DESC LIMIT 1""", (doctor_id,), one=True)
    d = q("SELECT * FROM doctors WHERE id=?", (doctor_id,), one=True)
    if not row:
        return {'work_from': d['work_from'], 'work_to': d['work_to'], 'off_day': d['off_day'],
                'work_from2': d['work_from2'], 'work_to2': d['work_to2'], 'center_id': center_id}
    row = dict(row)
    if not row.get('work_from2') and d:
        row['work_from2'] = d['work_from2']
        row['work_to2'] = d['work_to2']
    return row


def schedule_periods(sch):
    """فترتين في اليوم: صباحية ومسائية. بترجع [(المفتاح، الاسم، من، إلى)] بدون الفترات الفاضية."""
    out = []
    for key, label, f, t in (('am', 'صباحية', sch['work_from'] if 'work_from' in sch.keys() else None,
                              sch['work_to'] if 'work_to' in sch.keys() else None),
                             ('pm', 'مسائية', sch['work_from2'] if 'work_from2' in sch.keys() else None,
                              sch['work_to2'] if 'work_to2' in sch.keys() else None)):
        if f and t:
            out.append((key, label, f, t))
    if not out and (sch['work_from'] if 'work_from' in sch.keys() else None):
        out.append(('am', 'صباحية', sch['work_from'], sch['work_to'] or '20:00'))
    return out


def free_slots(doctor_id, day, service_id=None, take=8, center_id=None):
    svc = q("SELECT minutes, room_id FROM services WHERE id=?", (service_id,), one=True) if service_id else None
    step = int(svc['minutes']) if svc and svc['minutes'] else 45
    _room = svc['room_id'] if svc else None
    taken = {r['time'] for r in q("""SELECT time FROM appointments WHERE doctor_id=? AND date=?
                                    AND status!='cancelled'""", (doctor_id, day))}
    sch = doctor_schedule(doctor_id, center_id)
    _per = doctor_day_periods(doctor_id, day)
    out = []
    for _key, _label, f, t in (_per if _per is not None else schedule_periods(sch)):
        try:
            h0, m0 = [int(x) for x in (f or '12:00').split(':')[:2]]
            h1, m1 = [int(x) for x in (t or '20:00').split(':')[:2]]
        except Exception:
            h0, m0, h1, m1 = 12, 0, 20, 0
        h, m = h0, m0
        while (h * 60 + m) < (h1 * 60 + m1) and len(out) < take:
            tt = '%02d:%02d' % (h, m)
            if tt not in taken and tt not in out and not room_conflict(_room, day, tt, step):
                out.append(tt)
            m += step
            if m >= 60:
                h += 1
                m -= 60
    return out


def free_slots_grouped(doctor_id, day, service_id=None, take=24, center_id=None):
    """المواعيد الفاضية مقسومة صباحية/مسائية — للعرض في صفحة الحجز."""
    svc = q("SELECT minutes, room_id FROM services WHERE id=?", (service_id,), one=True) if service_id else None
    step = int(svc['minutes']) if svc and svc['minutes'] else 45
    _room = svc['room_id'] if svc else None
    taken = {r['time'] for r in q("""SELECT time FROM appointments WHERE doctor_id=? AND date=?
                                    AND status NOT IN ('cancelled','expired')""", (doctor_id, day))}
    sch = doctor_schedule(doctor_id, center_id)
    _per = doctor_day_periods(doctor_id, day)
    groups = []
    for key, label, f, t in (_per if _per is not None else schedule_periods(sch)):
        try:
            h0, m0 = [int(x) for x in (f or '12:00').split(':')[:2]]
            h1, m1 = [int(x) for x in (t or '20:00').split(':')[:2]]
        except Exception:
            h0, m0, h1, m1 = 12, 0, 20, 0
        h, m, slots = h0, m0, []
        while (h * 60 + m) < (h1 * 60 + m1) and len(slots) < take:
            tt = '%02d:%02d' % (h, m)
            if tt not in taken and not room_conflict(_room, day, tt, step):
                slots.append(tt)
            m += step
            if m >= 60:
                h += 1
                m -= 60
        groups.append({'key': key, 'label': label, 'slots': slots})
    return groups


@app.route('/c/<token>', methods=['GET', 'POST'])
def appt_confirm_link(token):
    rows = appt_rows("a.token=?", (token,), order='a.id')
    if not rows:
        abort(404)
    a = rows[0]
    if request.method == 'POST':
        act = request.form.get('act')
        if act == 'confirm':
            ex("UPDATE appointments SET confirmed=1 WHERE id=?", (a['id'],))
            ex("""INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref,channel)
                  VALUES(?,?,?,?,?,?,?,'link')""",
               (datetime.datetime.now().isoformat(timespec='minutes'), a['patient_id'], 'confirm_click',
                a['pphone'], 'delivered', 'أكدت الحضور', str(a['id'])))
            flash('تم تأكيد حضورك — مستنيينك', 'ok')
        elif act == 'cancel':
            reason = (request.form.get('reason') or 'مش هقدر أجي').strip()
            note = (request.form.get('note') or '').strip()
            cancel_appointment(a['id'], reason + (' — ' + note if note else ''), 'المريضة (لينك)')
            flash('تم إلغاء الموعد — لو حبيتي تحجزي تاني إحنا موجودين', 'ok')
            return redirect('/c/%s' % token)
        elif act == 'reschedule' and request.form.get('date') and request.form.get('time'):
            ex("UPDATE appointments SET date=?, time=?, confirmed=1 WHERE id=?",
               (request.form['date'], request.form['time'], a['id']))
            ex("""INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref,channel)
                  VALUES(?,?,?,?,?,?,?,'link')""",
               (datetime.datetime.now().isoformat(timespec='minutes'), a['patient_id'], 'reschedule_click',
                a['pphone'], 'delivered', 'غيرت الموعد', str(a['id'])))
            flash('تم تغيير الموعد', 'ok')
            return redirect('/c/%s' % token)
        return redirect('/c/%s' % token)
    days = [DB.today() + datetime.timedelta(days=i) for i in range(1, 8)]
    sel_day = request.args.get('d') or DB.iso(days[0])
    slots = free_slots(a['doctor_id'], sel_day, a['service_id'])
    return render_template('confirm_link.html', a=a, token=token, days=days, sel_day=sel_day, slots=slots)


# ---------------- قائمة الانتظار ----------------
@app.route('/patient/appt/<int:aid>/cancel', methods=['POST'])
def patient_appt_cancel(aid):
    pid = session.get('pid')
    if not pid:
        return redirect('/patient/login')
    a = q("SELECT id, patient_id FROM appointments WHERE id=?", (aid,), one=True)
    if not a:
        abort(404)
    if a['patient_id'] not in [r['id'] for r in patient_family(pid)] and a['patient_id'] != pid:
        abort(403)
    reason = (request.form.get('reason') or 'مش هقدر أجي').strip()
    note = (request.form.get('note') or '').strip()
    cancel_appointment(aid, reason + (' — ' + note if note else ''), 'المريضة (البوابة)')
    flash('الموعد اتلغى — لو حبيتي تحجزي تاني إحنا موجودين', 'ok')
    return redirect('/patient')


@app.route('/patient/wait', methods=['POST'])
def patient_wait():
    pid = session.get('pid')
    if not pid:
        return redirect('/patient/login')
    f = request.form
    sub = allowed_subject(pid, int(f.get('for') or 0))
    ex("""INSERT INTO waitlist(patient_id,doctor_id,service_id,date,created_at,status)
          VALUES(?,?,?,?,?,'waiting')""",
       (sub, int(f.get('doctor_id') or 0) or None, int(f.get('service_id') or 0) or None,
        f.get('date') or DB.iso(DB.today()), datetime.datetime.now().isoformat(timespec='minutes')))
    flash('انضميتي لقائمة الانتظار — هنبلغك أول ما يفضى ميعاد', 'ok')
    return redirect('/patient')


@app.route('/waitlist')
def waitlist_page():
    rows = q("""SELECT w.*, p.name pname, p.phone pphone, p.email pemail, d.name dname, s.name sname
                FROM waitlist w LEFT JOIN patients p ON p.id=w.patient_id
                LEFT JOIN doctors d ON d.id=w.doctor_id LEFT JOIN services s ON s.id=w.service_id
                ORDER BY w.status, w.date, w.id DESC""")
    return render_template('waitlist.html', active='المواعيد', rows=rows)


def notify_waitlist(doctor_id, day, service_id=None):
    people = q("""SELECT w.*, p.name pname, p.email pemail, p.phone pphone FROM waitlist w
                  JOIN patients p ON p.id=w.patient_id
                  WHERE w.status='waiting' AND w.date=? AND (w.doctor_id IS NULL OR w.doctor_id=?)""",
               (day, doctor_id))
    dname = q("SELECT name FROM doctors WHERE id=?", (doctor_id,), one=True)
    for w in people:
        body = ('أهلاً %s،\n\nفضي ميعاد يوم %s مع %s.\nلو تحبي تاخدي الميعاد كلمينا أو احجزي من حسابك.\n%s'
                % (w['pname'], DB.day_ar(day), dname['name'] if dname else '', setting('center_name')))
        email_patient(w['patient_id'], 'ميعاد فضي — %s' % setting('center_name'), body, 'email_waitlist', str(w['id']))
        ex("UPDATE waitlist SET status='notified', notified_at=? WHERE id=?",
           (datetime.datetime.now().isoformat(timespec='minutes'), w['id']))


# ---------------- من غير زيارة من 6 شهور ----------------
@app.route('/reports/inactive', methods=['GET', 'POST'])
def inactive_report():
    days = request.args.get('days', type=int) or 180
    cut = DB.iso(DB.today() - datetime.timedelta(days=days))
    rows = q("""SELECT p.*, (SELECT MAX(s.date) FROM sessions s WHERE s.patient_id=p.id) last_visit,
                       (SELECT COUNT(*) FROM sessions s WHERE s.patient_id=p.id) n
                FROM patients p""")
    rows = [r for r in rows if (r['last_visit'] or '') < cut]
    if request.method == 'POST':
        sent = 0
        for pidv in request.form.getlist('pid'):
            p = q("SELECT * FROM patients WHERE id=?", (int(pidv),), one=True)
            if not p:
                continue
            body = ('أهلاً %s،\n\nوحشتينا في %s. لو حابة تحجزي جلسة متابعة كلمينا أو احجزي من حسابك.\n'
                    % (p['name'], setting('center_name')))
            email_patient(p['id'], 'وحشتينا — %s' % setting('center_name'), body, 'email_winback', str(p['id']))
            sent += 1
        flash('تم إرسال رسالة المتابعة لـ %d مريضة' % sent, 'ok')
        return redirect('/reports/inactive?days=%d' % days)
    return render_template('inactive.html', active='الإيراد والتقارير', rows=rows, days=days,
                           wa_number=wa_number,
                           wa_text='وحشتينا في %s — تحبي تحجزي جلسة متابعة؟' % setting('center_name'))


# ---------------- تقرير آخر اليوم ----------------
def daily_report_data(day=None):
    day = day or DB.iso(DB.today())
    s = q("""SELECT COUNT(*) n, COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) gross, COALESCE(SUM(items_cost),0) cost
             FROM sessions WHERE date=?""", (day,), one=True)
    collected = q("""SELECT COALESCE(SUM(p.amount),0) v FROM session_payments p JOIN sessions s ON s.id=p.session_id
                     WHERE s.date=?""", (day,), one=True)['v']
    appts = q("""SELECT status, COUNT(*) c FROM appointments WHERE date=? GROUP BY status""", (day,))
    st = {r['status']: r['c'] for r in appts}
    renew = q("""SELECT COUNT(*) c FROM packages WHERE active=1 AND (total-used)<=1""", one=True)['c']
    rat = q("""SELECT r.*, p.name pname FROM ratings r JOIN patients p ON p.id=r.patient_id
                WHERE substr(r.created_at,1,10)=? ORDER BY r.id DESC""", (day,))
    # نشاط اليوم
    made = q("""SELECT COUNT(*) c FROM appointments WHERE substr(created_at,1,10)=?""", (day,), one=True)['c']
    _src = q("""SELECT channel ch, COUNT(*) c FROM appointments WHERE substr(created_at,1,10)=?
                 GROUP BY channel ORDER BY c DESC""", (day,))
    sources = [{'label': src_label(r['ch']), 'n': r['c']} for r in _src]
    confirmed = q("""SELECT COUNT(*) c FROM appointments WHERE date=? AND confirmed=1""", (day,), one=True)['c']
    clicks = q("""SELECT kind, COUNT(*) c FROM msg_log WHERE substr(ts,1,10)=? AND kind IN
                  ('confirm_click','reschedule_click') GROUP BY kind""", (day,))
    cl = {r['kind']: r['c'] for r in clicks}
    # تسجيل الدخول
    logins = q("""SELECT user_name, role, ts FROM audit_log WHERE action='دخول' AND substr(ts,1,10)=?
                  ORDER BY ts""", (day,))
    # جلسات لكل طبيب ولكل خدمة
    per_doc = q("""SELECT d.name dname, COUNT(*) n, COALESCE(SUM(s.price-s.discount+COALESCE(s.items_charge,0)),0) gross
                   FROM sessions s JOIN doctors d ON d.id=s.doctor_id WHERE s.date=?
                   GROUP BY d.id ORDER BY n DESC""", (day,))
    per_svc = q("""SELECT sv.name sname, COUNT(*) n, COALESCE(SUM(s.price-s.discount+COALESCE(s.items_charge,0)),0) gross
                   FROM sessions s JOIN services sv ON sv.id=s.service_id WHERE s.date=?
                   GROUP BY sv.id ORDER BY n DESC""", (day,))
    # المستهلكات المصروفة
    cons_used = q("""SELECT si.name, SUM(si.qty) qty, si.unit, COALESCE(SUM(si.cost),0) cost
                     FROM session_items si JOIN sessions s ON s.id=si.session_id WHERE s.date=?
                     GROUP BY si.name ORDER BY cost DESC""", (day,))
    # مستحقات اليوم والشهر لكل طبيب
    dstart, dend = day, DB.iso(DB.date_add(day)) if hasattr(DB, 'date_add') else (day, None)
    day_end = DB.iso(datetime.date.fromisoformat(day) + datetime.timedelta(days=1))
    mstart, mend = month_bounds()
    dues_day = all_dues(day, day_end)
    dues_month = all_dues(mstart, mend)
    # أداء الأطباء
    perf = []
    for d in q("SELECT * FROM doctors WHERE session_minutes>0 ORDER BY id"):
        ds = doctor_stats(d['id'], day, day_end)
        nosh = q("""SELECT COUNT(*) c FROM appointments WHERE doctor_id=? AND date=?
                    AND status IN ('cancelled','no_show')""", (d['id'], day), one=True)['c']
        rr = q("""SELECT AVG((r.r_session+r.r_staff+r.r_place+r.r_treatment)/4.0) a FROM ratings r
                  JOIN sessions s ON s.id=r.session_id WHERE s.doctor_id=? AND s.date=?""", (d['id'], day), one=True)['a']
        perf.append({'name': d['name'], 'sessions': ds['sessions'], 'gross': ds['gross'],
                     'noshow': nosh, 'rating': round(rr, 1) if rr else 0})
    tmr = DB.iso(datetime.date.fromisoformat(day) + datetime.timedelta(days=1))
    tmr_rows = appt_rows("a.date=? AND a.status!='cancelled'", (tmr,))
    tmr_unconf = [r for r in tmr_rows if not r['confirmed']]
    # المخزون
    # آخر 7 أيام (إيراد / لم تحضر / إلغاء / تقييم)
    week = []
    for i in range(6, -1, -1):
        dd = datetime.date.fromisoformat(day) - datetime.timedelta(days=i)
        di = DB.iso(dd)
        rv = q("SELECT COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) v, COUNT(*) n FROM sessions WHERE date=?", (di,), one=True)
        ns = q("SELECT COUNT(*) c FROM appointments WHERE date=? AND status='no_show'", (di,), one=True)['c']
        cx = q("SELECT COUNT(*) c FROM appointments WHERE date=? AND status='cancelled'", (di,), one=True)['c']
        rt = q("""SELECT AVG((r_session+r_staff+r_place+r_treatment)/4.0) a FROM ratings
                  WHERE substr(created_at,1,10)=?""", (di,), one=True)['a']
        week.append({'label': DB.WEEKDAYS[dd.weekday()], 'iso': di, 'rev': rv['v'], 'n': rv['n'],
                     'no_show': ns, 'cancelled': cx, 'rating': round(rt, 2) if rt else 0})
    hours = q("""SELECT substr(time,1,2) h, COUNT(*) c FROM sessions WHERE date=?
                GROUP BY h ORDER BY c DESC LIMIT 1""", (day,))
    stock_out = q("""SELECT name, unit, qty, min_qty FROM consumables WHERE COALESCE(qty,0)<=0
                     ORDER BY name""")
    stock_low = q("""SELECT name, unit, qty, min_qty FROM consumables
                      WHERE COALESCE(qty,0)>0 AND COALESCE(qty,0)<=COALESCE(min_qty,0)
                      ORDER BY qty""")
    stock_alert_rows = q("""SELECT c.name, c.unit, c.qty, c.min_qty,
                                  (SELECT MAX(m.ts) FROM stock_moves m WHERE m.consumable_id=c.id) last_move
                           FROM consumables c
                           WHERE COALESCE(c.qty,0)<=0
                              OR (COALESCE(c.qty,0)<=COALESCE(c.min_qty,0) AND COALESCE(c.min_qty,0)>0)
                           ORDER BY (COALESCE(c.qty,0)*1.0/NULLIF(c.min_qty,0))""")
    dues_day_total = sum(x['due'] for x in dues_day)
    net_rev = s['gross'] - s['cost'] - dues_day_total
    return {'day': day, 'tomorrow': tmr, 'tmr_rows': tmr_rows, 'tmr_unconf': tmr_unconf,
            'tmr_conf': len(tmr_rows) - len(tmr_unconf),
            'sessions': s['n'], 'gross': s['gross'], 'cost': s['cost'],
            'collected': collected, 'remaining': s['gross'] - collected,
            'noshow': st.get('no_show', 0) + st.get('cancelled', 0),
            'cancelled': st.get('cancelled', 0), 'no_show': st.get('no_show', 0),
            'booked': st.get('booked', 0), 'renew': renew, 'ratings': rat,
            'avg_rating': round(sum((r['r_session'] + r['r_staff'] + r['r_place'] + r['r_treatment']) / 4.0
                                    for r in rat) / len(rat), 1) if rat else 0,
            'dues_total': sum(x['due'] for x in dues_month),
            'made': made, 'sources': sources,
            'confirmed': confirmed, 'resched': cl.get('reschedule_click', 0),
            'confirm_clicks': cl.get('confirm_click', 0), 'logins': logins,
            'per_doc': per_doc, 'per_svc': per_svc, 'cons_used': cons_used,
            'dues_day': dues_day, 'dues_month': dues_month, 'perf': perf,
            'stock_out': stock_out, 'stock_low': stock_low, 'stock_alert_rows': stock_alert_rows,
            'dues_day_total': dues_day_total, 'net_rev': net_rev,
            'week': week, 'avg_ticket': (s['gross'] / s['n']) if s['n'] else 0,
            'busiest': (hours[0]['h'] if hours else ''), 'busiest_n': (hours[0]['c'] if hours else 0),
            'top_service': (per_svc[0] if per_svc else None),
            'top_doc': (per_doc[0] if per_doc else None)}



def _doc_where(doc_id, alias=''):
    """شرط فلتر الطبيب — بيرجع (نص الشرط، وسائط)."""
    if not doc_id:
        return '', []
    col = (alias + '.') if alias else ''
    return ' AND %sdoctor_id=?' % col, [doc_id]


def range_report_data(start, end, doc_id=None):
    """تقرير فترة (من/إلى) — نفس شكل تقرير آخر اليوم، مع فلتر طبيب اختياري."""
    dw, da = _doc_where(doc_id)
    s = q("""SELECT COUNT(*) n, COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) gross, COALESCE(SUM(items_cost),0) cost
             FROM sessions WHERE date>=? AND date<?""" + dw, (start, end) + tuple(da), one=True)
    open_ = q("""SELECT COALESCE(SUM(price),0) v, COUNT(*) n FROM appointments
                  WHERE date>=? AND date<? AND status IN ('booked','arrived','in_session')""" + dw,
               (start, end) + tuple(da), one=True)
    collected = s['gross']
    remaining = open_['v']
    total_rev = collected + remaining
    cats = q("""SELECT s.category cat, COUNT(*) n, COALESCE(SUM(s2.price-s2.discount+COALESCE(s2.items_charge,0)),0) rev,
                       COALESCE(SUM(s2.items_cost),0) cost
                FROM sessions s2 JOIN services s ON s.id=s2.service_id
                WHERE s2.date>=? AND s2.date<?""" + _doc_where(doc_id, 's2')[0] + """
                GROUP BY s.category ORDER BY rev DESC""", (start, end) + tuple(da))
    st = {r['status']: r['c'] for r in q(
        "SELECT status, COUNT(*) c FROM appointments WHERE date>=? AND date<?" + dw + " GROUP BY status",
        (start, end) + tuple(da))}
    renew = q("SELECT COUNT(*) c FROM packages WHERE active=1 AND (total-used)<=1", one=True)['c']
    rat = q("""SELECT r.*, p.name pname FROM ratings r JOIN patients p ON p.id=r.patient_id
               JOIN sessions s ON s.id=r.session_id
               WHERE substr(r.created_at,1,10)>=? AND substr(r.created_at,1,10)<?""" + _doc_where(doc_id, 's')[0] + """
               ORDER BY r.id DESC""", (start, end) + tuple(da))
    made = q("""SELECT COUNT(*) c FROM appointments WHERE substr(created_at,1,10)>=?
                AND substr(created_at,1,10)<?""" + dw, (start, end) + tuple(da), one=True)['c']
    sources = [{'label': src_label(r['ch']), 'n': r['c']} for r in q(
        """SELECT channel ch, COUNT(*) c FROM appointments WHERE substr(created_at,1,10)>=?
           AND substr(created_at,1,10)<?""" + dw + """ GROUP BY channel ORDER BY c DESC""",
        (start, end) + tuple(da))]
    confirmed = q("SELECT COUNT(*) c FROM appointments WHERE date>=? AND date<? AND confirmed=1" + dw,
                  (start, end) + tuple(da), one=True)['c']
    cl = {r['kind']: r['c'] for r in q("""SELECT kind, COUNT(*) c FROM msg_log
              WHERE substr(ts,1,10)>=? AND substr(ts,1,10)<?
              AND kind IN ('confirm_click','reschedule_click') GROUP BY kind""", (start, end))}
    logins = q("""SELECT user_name, role, ts FROM audit_log WHERE action='دخول'
                  AND substr(ts,1,10)>=? AND substr(ts,1,10)<? ORDER BY ts""", (start, end))
    per_doc = q("""SELECT d.name dname, COUNT(*) n, COALESCE(SUM(s.price-s.discount+COALESCE(s.items_charge,0)),0) gross
                   FROM sessions s JOIN doctors d ON d.id=s.doctor_id
                   WHERE s.date>=? AND s.date<?""" + _doc_where(doc_id, 's')[0] + """
                   GROUP BY d.id ORDER BY n DESC""", (start, end) + tuple(da))
    per_svc = q("""SELECT sv.name sname, COUNT(*) n, COALESCE(SUM(s.price-s.discount+COALESCE(s.items_charge,0)),0) gross
                   FROM sessions s JOIN services sv ON sv.id=s.service_id
                   WHERE s.date>=? AND s.date<?""" + _doc_where(doc_id, 's')[0] + """
                   GROUP BY sv.id ORDER BY n DESC""", (start, end) + tuple(da))
    cons_used = q("""SELECT si.name, SUM(si.qty) qty, si.unit, COALESCE(SUM(si.cost),0) cost
                     FROM session_items si JOIN sessions s ON s.id=si.session_id
                     WHERE s.date>=? AND s.date<?""" + _doc_where(doc_id, 's')[0] + """
                     GROUP BY si.name ORDER BY cost DESC""", (start, end) + tuple(da))
    dues_range = [d for d in all_dues(start, end) if not doc_id or d.get('id') == doc_id]
    perf = []
    for _d in q("SELECT * FROM doctors WHERE session_minutes>0 ORDER BY id"):
        if doc_id and _d['id'] != doc_id:
            continue
        ds = doctor_stats(_d['id'], start, end)
        nosh = q("""SELECT COUNT(*) c FROM appointments WHERE doctor_id=? AND date>=? AND date<?
                    AND status IN ('cancelled','no_show')""", (_d['id'], start, end), one=True)['c']
        rr = q("""SELECT AVG((r.r_session+r.r_staff+r.r_place+r.r_treatment)/4.0) a FROM ratings r
                  JOIN sessions s ON s.id=r.session_id WHERE s.doctor_id=? AND s.date>=? AND s.date<?""",
               (_d['id'], start, end), one=True)['a']
        perf.append({'name': _d['name'], 'sessions': ds['sessions'], 'gross': ds['gross'],
                     'noshow': nosh, 'rating': round(rr, 1) if rr else 0})
    tmr = end
    tmr_rows = appt_rows("a.date=? AND a.status!='cancelled'", (tmr,))
    tmr_unconf = [r for r in tmr_rows if not r['confirmed']]
    week = []
    last = datetime.date.fromisoformat(end) - datetime.timedelta(days=1)
    for i in range(6, -1, -1):
        dd = last - datetime.timedelta(days=i)
        di = DB.iso(dd)
        rv = q("SELECT COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) v, COUNT(*) n FROM sessions WHERE date=?" + dw,
               (di,) + tuple(da), one=True)
        ns = q("SELECT COUNT(*) c FROM appointments WHERE date=? AND status='no_show'" + dw, (di,) + tuple(da), one=True)['c']
        cx = q("SELECT COUNT(*) c FROM appointments WHERE date=? AND status='cancelled'" + dw, (di,) + tuple(da), one=True)['c']
        rt = q("""SELECT AVG((r_session+r_staff+r_place+r_treatment)/4.0) a FROM ratings r
                  JOIN sessions s ON s.id=r.session_id WHERE substr(r.created_at,1,10)=?""" + _doc_where(doc_id, 's')[0],
               (di,) + tuple(da), one=True)['a']
        week.append({'label': DB.WEEKDAYS[dd.weekday()], 'iso': di, 'rev': rv['v'], 'n': rv['n'],
                     'no_show': ns, 'cancelled': cx, 'rating': round(rt, 2) if rt else 0})
    hours = q("""SELECT substr(time,1,2) h, COUNT(*) c FROM sessions WHERE date>=? AND date<?""" + dw + """
                GROUP BY h ORDER BY c DESC LIMIT 1""", (start, end) + tuple(da))
    stock_out = q("SELECT name, unit, qty, min_qty FROM consumables WHERE COALESCE(qty,0)<=0 ORDER BY name")
    stock_low = q("""SELECT name, unit, qty, min_qty FROM consumables
                     WHERE COALESCE(qty,0)>0 AND COALESCE(qty,0)<=COALESCE(min_qty,0) ORDER BY qty""")
    dues_total = sum(x['due'] for x in dues_range)
    exp = expenses_total(start, end)
    exp_cats = expenses_by_cat(start, end)
    net_rev = s['gross'] - s['cost'] - dues_total - exp['total']
    # مقارنة بالفترة اللي قبلها (نفس عدد الأيام)
    _len = (datetime.date.fromisoformat(end) - datetime.date.fromisoformat(start)).days
    p_start = DB.iso(datetime.date.fromisoformat(start) - datetime.timedelta(days=_len))
    p_end = start
    _ps = q("""SELECT COUNT(*) n, COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) gross, COALESCE(SUM(items_cost),0) cost
                FROM sessions WHERE date>=? AND date<?""" + dw, (p_start, p_end) + tuple(da), one=True)
    _pc = q("""SELECT COUNT(*) c FROM appointments WHERE date>=? AND date<?
                 AND status IN ('cancelled','no_show')""" + dw, (p_start, p_end) + tuple(da), one=True)['c']
    _pr = q("""SELECT AVG((r.r_session+r.r_staff+r.r_place+r.r_treatment)/4.0) a FROM ratings r
                 JOIN sessions s ON s.id=r.session_id WHERE s.date>=? AND s.date<?""" + _doc_where(doc_id, 's')[0],
             (p_start, p_end) + tuple(da), one=True)['a']
    _pdues = sum(x['due'] for x in all_dues(p_start, p_end) if not doc_id or x.get('id') == doc_id)
    _pexp = expenses_total(p_start, p_end)['total']
    prev = {'sessions': _ps['n'], 'gross': _ps['gross'], 'cost': _ps['cost'],
            'expenses': _pexp,
            'dues_total': _pdues, 'net_rev': _ps['gross'] - _ps['cost'] - _pdues - _pexp,
            'noshow': _pc, 'avg_rating': round(_pr, 1) if _pr else 0,
            'label': '%s — %s' % (DB.day_ar(p_start), DB.day_ar(DB.iso(datetime.date.fromisoformat(p_end) - datetime.timedelta(days=1))))}
    doc_name = ''
    if doc_id:
        _dnr = q("SELECT name FROM doctors WHERE id=?", (doc_id,), one=True)
        doc_name = _dnr['name'] if _dnr else ''
    return {'day': start, 'range_start': start, 'range_end': end, 'doc_id': doc_id,
            'doc_name': doc_name, 'prev': prev, 'prev_label': prev['label'], 'cats': cats,
            'total_rev': total_rev, 'open_n': open_['n'],
            'tomorrow': tmr, 'tmr_rows': tmr_rows, 'tmr_unconf': tmr_unconf,
            'tmr_conf': len(tmr_rows) - len(tmr_unconf),
            'sessions': s['n'], 'gross': s['gross'], 'cost': s['cost'],
            'collected': collected, 'remaining': remaining,
            'noshow': st.get('no_show', 0) + st.get('cancelled', 0),
            'cancelled': st.get('cancelled', 0), 'no_show': st.get('no_show', 0),
            'booked': st.get('booked', 0), 'renew': renew, 'ratings': rat,
            'avg_rating': round(sum((r['r_session'] + r['r_staff'] + r['r_place'] + r['r_treatment']) / 4.0
                                    for r in rat) / len(rat), 1) if rat else 0,
            'dues_total': dues_total, 'made': made, 'sources': sources,
            'confirmed': confirmed, 'resched': cl.get('reschedule_click', 0),
            'confirm_clicks': cl.get('confirm_click', 0), 'logins': logins,
            'per_doc': per_doc, 'per_svc': per_svc, 'cons_used': cons_used,
            'dues_day': dues_range, 'dues_month': dues_range, 'perf': perf,
            'stock_out': stock_out, 'stock_low': stock_low,
            'dues_day_total': dues_total, 'net_rev': net_rev,
            'expenses_total': exp['total'], 'expenses_n': exp['count'], 'exp_cats': exp_cats,
            'week': week, 'avg_ticket': (s['gross'] / s['n']) if s['n'] else 0,
            'busiest': (hours[0]['h'] if hours else ''), 'busiest_n': (hours[0]['c'] if hours else 0),
            'top_service': (per_svc[0] if per_svc else None),
            'top_doc': (per_doc[0] if per_doc else None)}


def custom_range():
    """من/إلى من الـquery — بترجع (start, end) وend مش شامل (اليوم اللي بعد «إلى»)."""
    f = request.args.get('from') or ''
    t = request.args.get('to') or ''
    try:
        d1 = datetime.date.fromisoformat(f)
    except Exception:
        d1 = DB.today().replace(day=1)
    try:
        d2 = datetime.date.fromisoformat(t)
    except Exception:
        d2 = DB.today()
    if d2 < d1:
        d1, d2 = d2, d1
    return DB.iso(d1), DB.iso(d2 + datetime.timedelta(days=1)), d1, d2


def period_days(start, end, doc_id=None):
    """سلسلة يومية للفترة [start, end) — لو الفترة أطول من 35 يوم بتتجمّع أسابيع."""
    dw, da = _doc_where(doc_id)
    rows = q("""SELECT date d, COUNT(*) n, COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) rev
                FROM sessions WHERE date>=? AND date<?""" + dw + " GROUP BY date",
             (start, end) + tuple(da))
    got = {r['d']: (r['rev'] or 0, r['n'] or 0) for r in rows}
    d1 = datetime.date.fromisoformat(start)
    d2 = datetime.date.fromisoformat(end) - datetime.timedelta(days=1)
    out, cur = [], d1
    while cur <= d2:
        k = DB.iso(cur)
        rv, n = got.get(k, (0, 0))
        out.append({'iso': k, 'label': '%d/%d' % (cur.day, cur.month), 'rev': rv, 'n': n})
        cur += datetime.timedelta(days=1)
    if len(out) > 35:                      # فترات طويلة: تجميع أسبوعي
        wk = []
        for i in range(0, len(out), 7):
            chunk = out[i:i + 7]
            wk.append({'iso': chunk[0]['iso'], 'label': chunk[0]['label'],
                       'rev': sum(x['rev'] for x in chunk), 'n': sum(x['n'] for x in chunk)})
        out = wk
    return out


def daily_report_text(d):
    cur = setting('currency')
    L = ['تقرير آخر اليوم — %s' % setting('center_name'), DB.day_ar(d['day']), '']
    L.append('== الإجماليات ==')
    L.append('الجلسات المنفذة: %d' % d['sessions'])
    L.append('الإيراد: %s %s · المحصّل: %s %s · المتبقي: %s %s' %
             (DB.fmt(d['gross']), cur, DB.fmt(d['collected']), cur, DB.fmt(d['remaining']), cur))
    L.append('المستهلكات: %s %s' % (DB.fmt(d['cost']), cur))
    L.append('مواعيد لم تحضر: %d · إلغاء: %d · باقات محتاجة تجديد: %d' %
             (d['no_show'], d['cancelled'], d['renew']))
    L.append('')
    L.append('== نشاط اليوم ==')
    L.append('حجوزات جديدة: %d · مواعيد مؤكدة: %d · إلغاء: %d · تأجيل: %d' %
             (d['made'], d['confirmed'], d['cancelled'], d['resched']))
    L.append('تأكيدات من لينك المريضة: %d' % d['confirm_clicks'])
    L.append('')
    L.append('== تسجيل الدخول ==')
    if d['logins']:
        for r in d['logins']:
            L.append('  %s — %s (%s)' % (r['ts'][11:16], r['user_name'], r['role']))
    else:
        L.append('  لا يوجد تسجيل دخول مسجل')
    L.append('')
    L.append('== الجلسات لكل طبيب ==')
    for r in d['per_doc']:
        L.append('  %s: %d جلسة — %s %s' % (r['dname'], r['n'], DB.fmt(r['gross']), cur))
    if not d['per_doc']:
        L.append('  لا يوجد جلسات')
    L.append('')
    L.append('== الجلسات لكل خدمة ==')
    for r in d['per_svc']:
        L.append('  %s: %d — %s %s' % (r['sname'], r['n'], DB.fmt(r['gross']), cur))
    L.append('')
    L.append('== المستهلكات المصروفة ==')
    for r in d['cons_used']:
        L.append('  %s: %s %s — تكلفة %s %s' % (r['name'], DB.fmt(r['qty']), r['unit'], DB.fmt(r['cost']), cur))
    if not d['cons_used']:
        L.append('  لا يوجد صرف')
    L.append('')
    L.append('== مستحقات الأطباء ==')
    for r in d['dues_day']:
        L.append('  %s: اليوم %s %s · الشهر %s %s (%s)' %
                 (r['name'], DB.fmt(r['due']), cur,
                  DB.fmt(next((m['due'] for m in d['dues_month'] if m['name'] == r['name']), 0)), cur, r['method']))
    L.append('  إجمالي الشهر: %s %s' % (DB.fmt(d['dues_total']), cur))
    L.append('')
    L.append('== أداء الأطباء ==')
    for p in d['perf']:
        L.append('  %s: %d جلسة · إيراد %s %s · لم تحضر %d · تقييم %s/5' %
                 (p['name'], p['sessions'], DB.fmt(p['gross']), cur, p['noshow'], p['rating'] or '—'))
    L.append('')
    L.append('== مواعيد بكرة (%s) ==' % DB.day_ar(d['tomorrow']))
    L.append('الإجمالي: %d · مؤكد: %d · لسه مش مؤكد: %d' %
             (len(d['tmr_rows']), d['tmr_conf'], len(d['tmr_unconf'])))
    for r in d['tmr_unconf']:
        L.append('  غير مؤكد — %s · %s · %s مع %s' %
                 (DB.t12(r['time']), r['pname'], r['sname'], r['dname']))
    if d['tmr_rows'] and not d['tmr_unconf']:
        L.append('  كل مواعيد بكرة مؤكدة')
    if not d['tmr_rows']:
        L.append('  لا توجد مواعيد بكرة')
    L.append('')
    L.append('== تقييمات اليوم (%d) ==' % len(d['ratings']))
    if d['ratings']:
        L.append('المتوسط العام: %s/5' % d['avg_rating'])
        for r in d['ratings']:
            L.append('  %s — جلسة %d · طاقم %d · مكان %d · معاملة %d%s' %
                     (r['pname'], r['r_session'], r['r_staff'], r['r_place'], r['r_treatment'],
                      ('\n    ملاحظة: ' + r['note']) if r['note'] else ''))
    else:
        L.append('  لا يوجد تقييمات')
    L.append('')
    L.append('— رسالة تلقائية من نظام %s' % setting('center_name'))
    return '\n'.join(L)


def send_daily_report(manual=False):
    d = daily_report_data()
    to = setting('report_email') or setting('smtp_user')
    if not to or not to.strip():
        return 'skipped', 'لا يوجد بريد إلكتروني للتقرير'
    cn = DB.connect()
    atts, att_note = report_attachments(d)
    html, inline = None, None
    try:
        _imgs = daily_charts(d)
        _note = _imgs.pop('_note', '') if isinstance(_imgs, dict) else ''
        _d2 = dict(d)
        _d2['charts_note'] = _note
        cids = {k: 'chart-' + k for k in _imgs}
        inline = [(cids[k], v, 'image/png') for k, v in _imgs.items()] or None
        html = daily_email_html(_d2, cids)
    except Exception:
        html, inline = None, None
    status, detail = mailer.send(cn, to, 'تقرير آخر اليوم — %s (%s)' % (setting('center_name'), d['day']),
                                 daily_report_text(d) + att_note, attachments=atts,
                                 html=html, inline=inline)
    cn.execute("""INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref,channel)
                  VALUES(?,?,?,?,?,?,?,'email')""",
               (datetime.datetime.now().isoformat(timespec='minutes'), None, 'daily_report',
                to, status, daily_report_text(d)[:2000], d['day']))
    cn.execute("INSERT INTO settings(key,value) VALUES('report_last',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (d['day'],))
    cn.commit()
    cn.close()
    return status, detail


# ---------------- التقرير الشهري ----------------
def month_key(d=None):
    d = d or DB.today()
    return d.strftime('%Y-%m')


def month_bounds_of(mkey):
    y, m = int(mkey[:4]), int(mkey[5:7])
    start = datetime.date(y, m, 1)
    nxt = (start + datetime.timedelta(days=32)).replace(day=1)
    return DB.iso(start), DB.iso(nxt)


def month_label_of(mkey):
    y, m = int(mkey[:4]), int(mkey[5:7])
    return '%s %d' % (DB.MONTHS[m - 1], y)


def prev_month_key(mkey):
    y, m = int(mkey[:4]), int(mkey[5:7])
    return (datetime.date(y, m, 1) - datetime.timedelta(days=1)).strftime('%Y-%m')


def _rat_avg(rows):
    if not rows:
        return 0
    return round(sum((r['r_session'] + r['r_staff'] + r['r_place'] + r['r_treatment']) / 4.0
                     for r in rows) / len(rows), 1)


def _month_core(start, end):
    s = q("""SELECT COUNT(*) n, COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) gross, COALESCE(SUM(items_cost),0) cost
             FROM sessions WHERE date>=? AND date<?""", (start, end), one=True)
    st = {r['status']: r['c'] for r in
          q("SELECT status, COUNT(*) c FROM appointments WHERE date>=? AND date<? GROUP BY status", (start, end))}
    openv = q("""SELECT COALESCE(SUM(price),0) v FROM appointments
                 WHERE date>=? AND date<? AND status IN ('booked','arrived','in_session')""",
              (start, end), one=True)['v']
    rat = q("""SELECT r.*, p.name pname FROM ratings r JOIN patients p ON p.id=r.patient_id
               WHERE substr(r.created_at,1,10)>=? AND substr(r.created_at,1,10)<?
               ORDER BY r.id DESC""", (start, end))
    dues = [x for x in all_dues(start, end) if x['sessions'] or x['due']]
    return {'sessions': s['n'], 'gross': s['gross'], 'cost': s['cost'], 'open_value': openv,
            'cancelled': st.get('cancelled', 0), 'no_show': st.get('no_show', 0),
            'ratings': rat, 'avg_rating': _rat_avg(rat), 'dues_month': dues,
            'dues_total': sum(x['due'] for x in dues)}


def monthly_report_data(month=None):
    mkey = month or month_key()
    try:
        start, end = month_bounds_of(mkey)
    except Exception:
        mkey = month_key()
        start, end = month_bounds_of(mkey)
    pkey = prev_month_key(mkey)
    pstart, pend = month_bounds_of(pkey)
    cur_m = _month_core(start, end)
    prev_m = _month_core(pstart, pend)
    cur_m['net_rev'] = cur_m['gross'] - cur_m['cost'] - cur_m['dues_total']
    prev_m['net_rev'] = prev_m['gross'] - prev_m['cost'] - prev_m['dues_total']
    made = q("""SELECT COUNT(*) c FROM appointments WHERE substr(created_at,1,10)>=?
                AND substr(created_at,1,10)<? """, (start, end), one=True)['c']
    confirmed = q("SELECT COUNT(*) c FROM appointments WHERE date>=? AND date<? AND confirmed=1",
                  (start, end), one=True)['c']
    cl = {r['kind']: r['c'] for r in q("""SELECT kind, COUNT(*) c FROM msg_log
              WHERE substr(ts,1,10)>=? AND substr(ts,1,10)<?
              AND kind IN ('confirm_click','reschedule_click') GROUP BY kind""", (start, end))}
    logins_n = q("""SELECT COUNT(*) c FROM audit_log WHERE action='دخول'
                    AND substr(ts,1,10)>=? AND substr(ts,1,10)<? """, (start, end), one=True)['c']
    per_doc = q("""SELECT d.name dname, COUNT(*) n, COALESCE(SUM(s.price-s.discount+COALESCE(s.items_charge,0)),0) gross
                   FROM sessions s JOIN doctors d ON d.id=s.doctor_id
                   WHERE s.date>=? AND s.date<? GROUP BY d.id ORDER BY n DESC""", (start, end))
    per_svc = q("""SELECT sv.name sname, COUNT(*) n, COALESCE(SUM(s.price-s.discount+COALESCE(s.items_charge,0)),0) gross
                   FROM sessions s JOIN services sv ON sv.id=s.service_id
                   WHERE s.date>=? AND s.date<? GROUP BY sv.id ORDER BY n DESC""", (start, end))
    cons_used = q("""SELECT si.name, SUM(si.qty) qty, si.unit, COALESCE(SUM(si.cost),0) cost
                     FROM session_items si JOIN sessions s ON s.id=si.session_id
                     WHERE s.date>=? AND s.date<? GROUP BY si.name ORDER BY cost DESC""", (start, end))
    perf = []
    for d in q("SELECT * FROM doctors WHERE session_minutes>0 ORDER BY id"):
        st = doctor_stats(d['id'], start, end)
        nosh = q("""SELECT COUNT(*) c FROM appointments WHERE doctor_id=? AND date>=? AND date<?
                    AND status IN ('cancelled','no_show')""", (d['id'], start, end), one=True)['c']
        rr = q("""SELECT AVG((r.r_session+r.r_staff+r.r_place+r.r_treatment)/4.0) a FROM ratings r
                  JOIN sessions s ON s.id=r.session_id WHERE s.doctor_id=? AND s.date>=? AND s.date<?""",
               (d['id'], start, end), one=True)['a']
        perf.append({'name': d['name'], 'sessions': st['sessions'], 'gross': st['gross'],
                     'noshow': nosh, 'rating': round(rr, 1) if rr else 0})
    stock_out = q("SELECT name, unit, qty, min_qty FROM consumables WHERE COALESCE(qty,0)<=0 ORDER BY name")
    stock_low = q("""SELECT name, unit, qty, min_qty FROM consumables
                     WHERE COALESCE(qty,0)>0 AND COALESCE(qty,0)<=COALESCE(min_qty,0) ORDER BY qty""")
    renew = q("SELECT COUNT(*) c FROM packages WHERE active=1 AND (total-used)<=1", one=True)['c']
    d = dict(cur_m)
    d.update({'month': mkey, 'label': month_label_of(mkey), 'start': start, 'end': end,
              'prev': prev_m, 'prev_month': pkey, 'prev_label': month_label_of(pkey),
              'made': made, 'confirmed': confirmed, 'resched': cl.get('reschedule_click', 0),
              'confirm_clicks': cl.get('confirm_click', 0), 'logins_n': logins_n,
              'per_doc': per_doc, 'per_svc': per_svc, 'cons_used': cons_used, 'perf': perf,
              'stock_out': stock_out, 'stock_low': stock_low, 'renew': renew})
    return d


def monthly_report_text(d):
    cur = setting('currency')

    def m(v):
        return '%s %s' % (DB.fmt(v), cur)
    L = ['التقرير الشهري — %s' % setting('center_name'), d['label'], '']
    L.append('== الإجماليات ==')
    L.append('الجلسات: %d · الإيراد: %s · المستهلكات: %s' % (d['sessions'], m(d['gross']), m(d['cost'])))
    L.append('مستحقات الأطباء: %s · صافي الإيراد: %s' % (m(d['dues_total']), m(d['net_rev'])))
    L.append('متبقي في مواعيد مفتوحة: %s' % m(d['open_value']))
    L.append('لم تحضر: %d · إلغاء: %d · متوسط التقييم: %s/5 (%d تقييم)' %
             (d['no_show'], d['cancelled'], d['avg_rating'], len(d['ratings'])))
    L.append('')
    p = d['prev']
    L.append('== مقارنة بـ %s ==' % d['prev_label'])
    for lbl, a, b in (('الإيراد', d['gross'], p['gross']), ('الجلسات', d['sessions'], p['sessions']),
                      ('صافي الإيراد', d['net_rev'], p['net_rev']),
                      ('متوسط التقييم', d['avg_rating'], p['avg_rating'])):
        diff = ('%+.0f%%' % ((float(a) - float(b)) / float(b) * 100.0)) if b else '—'
        L.append('  %s: %s (كان %s · %s)' % (lbl, DB.fmt(a) if isinstance(a, float) else a,
                                             DB.fmt(b) if isinstance(b, float) else b, diff))
    L.append('')
    L.append('== نشاط الشهر ==')
    L.append('حجوزات جديدة: %d · مؤكدة: %d · إلغاء: %d · لم تحضر: %d · تأجيل: %d' %
             (d['made'], d['confirmed'], d['cancelled'], d['no_show'], d['resched']))
    L.append('تسجيل دخول: %d' % d['logins_n'])
    L.append('')
    L.append('== الجلسات لكل طبيب ==')
    for r in d['per_doc']:
        L.append('  %s: %d جلسة — %s' % (r['dname'], r['n'], m(r['gross'])))
    L.append('== الجلسات لكل خدمة ==')
    for r in d['per_svc']:
        L.append('  %s: %d — %s' % (r['sname'], r['n'], m(r['gross'])))
    L.append('== المستهلكات ==')
    for r in d['cons_used']:
        L.append('  %s: %s %s — %s' % (r['name'], DB.fmt(r['qty']), r['unit'], m(r['cost'])))
    L.append('== مستحقات الأطباء ==')
    for r in d['dues_month']:
        L.append('  %s: %s (%d جلسة · %s)' % (r['name'], m(r['due']), r['sessions'], r['method']))
    L.append('  الإجمالي: %s' % m(d['dues_total']))
    L.append('')
    L.append('== أداء الأطباء ==')
    for p2 in d['perf']:
        L.append('  %s: %d جلسة · %s · لم تحضر %d · تقييم %s/5' %
                 (p2['name'], p2['sessions'], m(p2['gross']), p2['noshow'], p2['rating'] or '—'))
    L.append('')
    L.append('== تنبيهات المخزون ==')
    L.append('  خلص: %d صنف · عند الحد الأدنى: %d صنف' % (len(d['stock_out']), len(d['stock_low'])))
    for r in list(d['stock_out'])[:10]:
        L.append('  خلص — %s (%s)' % (r['name'], r['unit']))
    for r in list(d['stock_low'])[:10]:
        L.append('  عند الحد — %s: %s %s' % (r['name'], DB.fmt(r['qty']), r['unit']))
    L.append('')
    L.append('التقييمات: %d تقييم، متوسط %s/5 (التفاصيل في ملف PDF المرفق)' % (len(d['ratings']), d['avg_rating']))
    L.append('')
    L.append('— رسالة تلقائية من نظام %s' % setting('center_name'))
    return '\n'.join(L)


def send_monthly_report(month=None, manual=False):
    d = monthly_report_data(month)
    to = setting('report_email') or setting('smtp_user')
    if not to or not to.strip():
        return 'skipped', 'لا يوجد بريد إلكتروني للتقرير'
    atts, note = report_attachments_monthly(d)
    cn = DB.connect()
    status, detail = mailer.send(cn, to, 'التقرير الشهري — %s (%s)' % (setting('center_name'), d['label']),
                                 monthly_report_text(d) + note, attachments=atts)
    cn.execute("""INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref,channel)
                  VALUES(?,?,?,?,?,?,?,'email')""",
               (datetime.datetime.now().isoformat(timespec='minutes'), None, 'monthly_report',
                to, status, monthly_report_text(d)[:2000], d['month']))
    cn.execute("INSERT INTO settings(key,value) VALUES('report_last_month',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (d['month'],))
    cn.commit()
    cn.close()
    return status, detail


def report_attachments_monthly(d):
    out, notes = [], []
    try:
        if not pdf_ready():
            raise RuntimeError(pdf_problem())
        out.append(('monthly-report-%s.pdf' % d['month'], report_pdf.build_monthly(
            d, center_name=setting('center_name'), currency=setting('currency'),
            month_label=d['label'], logo_path=report_logo()), 'application/pdf'))
    except Exception as e:
        notes.append('\n(ملف PDF مش اتولد: %s — التقرير مرفق CSV بس)' % pdf_problem())
    try:
        out.append(('monthly-report-%s.xlsx' % d['month'], report_xlsx_bytes(d, monthly=True),
                    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'))
    except Exception as e:
        notes.append('\n(ملف Excel مش اتولد: %s)' % type(e).__name__)
    return out, ''.join(notes)


def daily_charts(d):
    """رسوم التقرير اليومي كـPNG. لو حصل أي فشل بيرجع {'_note': السبب}."""
    try:
        import charts
    except Exception as e:
        return {'_note': 'الرسوم اتخطت — مكتبة الرسوم مش متاحة (%s)' % type(e).__name__}
    if not getattr(charts, 'TEXT_OK', False):
        return {'_note': 'الرسوم اتخطت — مكتبة تشكيل العربي (arabic-reshaper / python-bidi) مش متسطبة'}
    cur = setting('currency')
    w = d.get('week') or []
    labels = [x['label'] for x in w]
    out = {}
    try:
        out['rev'] = charts.bars(labels, [x['rev'] for x in w], title='إيراد آخر 7 أيام', unit=cur, money=True)
    except Exception:
        pass
    try:
        docs = list(d['per_doc'])[:6]
        if docs:
            out['docs'] = charts.bars([x['dname'].replace('د. ', '') for x in docs], [x['n'] for x in docs],
                                      title='الجلسات لكل طبيب', color=(142, 85, 103), unit='جلسة')
    except Exception:
        pass
    try:
        out['bad'] = charts.stacked(labels,
                                    [('لم تحضر', [x['no_show'] for x in w], (214, 158, 46)),
                                     ('إلغاء', [x['cancelled'] for x in w], (190, 100, 100))],
                                    title='لم تحضر والإلغاء آخر 7 أيام')
    except Exception:
        pass
    try:
        if any(x['rating'] for x in w):
            out['rating'] = charts.line(labels, [x['rating'] for x in w], title='اتجاه التقييم آخر 7 أيام',
                                        color=(214, 158, 46), ymax=5)
    except Exception as e:
        out.setdefault('_note', 'بعض الرسوم اتخطت (%s)' % type(e).__name__)
    if len(out) < 3 and '_note' not in out:
        out['_note'] = 'بعض الرسوم اتخطت'
    return out


# ---------------- فاتورة / كشف حساب / تعليمات بعد الجلسة ----------------

def _pdf_resp(data, filename):
    resp = make_response(data)
    resp.headers['Content-Type'] = 'application/pdf'
    resp.headers['Content-Disposition'] = 'inline; filename="%s"' % filename
    return resp


def _appt_full(aid):
    return q("""SELECT a.*, p.name pname, p.code pcode, p.phone pphone, p.age page,
                       d.name dname, sv.name sname, sv.price sprice
                FROM appointments a LEFT JOIN patients p ON p.id=a.patient_id
                LEFT JOIN doctors d ON d.id=a.doctor_id LEFT JOIN services sv ON sv.id=a.service_id
                WHERE a.id=?""", (aid,), one=True)


def _invoice_data(aid):
    a = _appt_full(aid)
    if not a:
        abort(404)
    ses = q("SELECT * FROM sessions WHERE appointment_id=? ORDER BY id DESC", (aid,), one=True)
    gross = float((ses['price'] if ses else a['price']) or 0)
    disc = float((ses['discount'] if ses else 0) or 0)
    charge = float((ses['items_charge'] if ses else 0) or 0)
    total = max(0.0, gross - disc) + charge
    paid = session_paid(ses['id']) if ses else 0.0
    if paid > total:
        paid = total
    return {
        'no': 'INV-%05d' % (ses['id'] if ses else a['id']),
        'date_label': DB.day_ar(a['date']) + (' · ' + DB.t12(a['time']) if a['time'] else ''),
        'patient': a['pname'] or '', 'code': a['pcode'] or '', 'phone': a['pphone'] or '',
        'doctor': a['dname'] or '', 'service': a['sname'] or '',
        'method': (ses['payment_method'] if ses and ses['payment_method'] else ('—' if ses else 'لسه متحصلة')),
        'payments_n': (q("SELECT COUNT(*) c FROM session_payments WHERE session_id=?", (ses['id'],), one=True)['c'] if ses else 0),
        'gross': gross, 'discount': disc, 'total': total, 'paid': paid, 'due': total - paid,
        'lines': ([{'name': a['sname'] or 'جلسة', 'qty': 1, 'amount': max(0.0, gross - disc)}] +
                  ([{'name': 'مستهلكات مستخدمة', 'qty': 1, 'amount': charge}] if charge else [])),
        'note': ('الجلسة لسه مفتوحة — الإيصال مبدئي.' if not ses else
                 (('باقي على المريضة %s %s من إجمالي %s.' % (DB.fmt(total - paid), setting('currency'), DB.fmt(total)))
                  if (total - paid) > 0.01 else '')),
    }


@app.route('/sessions/<int:aid>/invoice.pdf')
def session_invoice_pdf(aid):
    if not money_ok():
        abort(403)
    d = _invoice_data(aid)
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/sessions/%d' % aid)
    return _pdf_resp(report_pdf.build_invoice(d, logo_path=report_logo(), **report_builders()),
                     'invoice-%s.pdf' % d['no'])


@app.route('/sessions/<int:aid>/aftercare.pdf')
def session_aftercare_pdf(aid):
    a = _appt_full(aid)
    if not a:
        abort(404)
    ses = q("SELECT * FROM sessions WHERE appointment_id=? ORDER BY id DESC", (aid,), one=True)
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/sessions/%d' % aid)
    d = {'patient': a['pname'] or '', 'service': a['sname'] or '', 'doctor': a['dname'] or '',
         'date_label': DB.day_ar(a['date']) + (' · ' + DB.t12(a['time']) if a['time'] else ''),
         'aftercare': (ses['aftercare'] if ses else '') or '',
         'general': setting('aftercare_general') or '',
         'next_label': ''}
    return _pdf_resp(report_pdf.build_aftercare(d, center_name=setting('center_name'),
                                                logo_path=report_logo()),
                     'aftercare-%d.pdf' % aid)


def presc_wa_link(sid, phone, pname=''):
    """لينك واتساب برسالة جاهزة للروشتة (بدون إرسال تلقائي — الموظف هو من يرسل)."""
    try:
        _s = q("SELECT p.token ptoken FROM sessions s JOIN patients p ON p.id=s.patient_id WHERE s.id=?",
               (sid,), one=True)
        _tok = _s['ptoken'] if _s else ''
    except Exception:
        _tok = ''
    link = '%s/p/%s/s/%d' % (public_base(), _tok, sid) if _tok else ''
    txt = 'روشتة العلاج من %s\n%s' % (setting('center_name') or '', link)
    return 'https://wa.me/%s?text=%s' % (wa_number(phone), quote(txt))


FONT_DIR_PDF = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'fonts')
PRESC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'prescriptions')


def presc_qr_path(link):
    """يولّد QR PNG صغير للينك الجلسة (مكتبة qrcode)."""
    try:
        import qrcode
        _ensure_dir(PRESC_DIR)
        fp = os.path.join(PRESC_DIR, '_qr_%s.png' % abs(hash(link)))
        if not os.path.exists(fp):
            img = qrcode.make(link)
            img = img.resize((240, 240))
            img.save(fp)
        return fp
    except Exception:
        return None


def _presc_notes_for(s):
    """ملاحظات الروشتة = ملاحظات العيادة العامة + تعليمات الخدمة بعد الجلسة (لو موجودة)."""
    notes = (setting('presc_notes') or '').strip()
    try:
        sv = q("SELECT aftercare FROM services WHERE id=?", (s['service_id'],), one=True)
    except Exception:
        sv = None
    _ac = ((sv['aftercare'] if sv else '') or '').strip()
    if _ac:
        notes = (notes + '\n' if notes else '') + 'تعليمات بعد الجلسة: ' + _ac
    return notes


CONSENT_DEFAULT = ('أقر أنا الموقعة أدناه بأنني تلقيت شرحًا واضحًا لطبيعة الجلسة ونتائجها المتوقعة، '
                   'وأنني أفهم التعليمات المذكورة في هذه الروشتة وألتزم بتطبيقها، ووافقت على إجراء الجلسة '
                   'بمحض إرادتي، مع علمي بضرورة المتابعة في المواعيد المحددة.')


def presc_data(sid, lang='ar'):
    """بيانات الروشتة (نفس الشكل للـPDF وللصورة ولسناب شوت)."""
    s = q("""SELECT s.*, sv.name sname, sv.consent sconsent, d.name dname, p.name pname, p.code pcode, p.token ptoken
             FROM sessions s JOIN services sv ON sv.id=s.service_id
             JOIN doctors d ON d.id=s.doctor_id JOIN patients p ON p.id=s.patient_id
             WHERE s.id=?""", (sid,), one=True)
    if not s:
        return None
    meds = []
    for m in session_meds(sid):
        dr = q("SELECT in_clinic FROM drugs WHERE lower(name)=lower(?)", (m['name'] or '',), one=True)
        meds.append({'name': m['name'] or '', 'dose': m['dose'] or '', 'freq': m['freq'] or '',
                     'dur': m['dur'] or '', 'usage': m['usage'] or '',
                     'in_clinic': bool(dr['in_clinic']) if dr else False})
    nxt = q("SELECT * FROM appointments WHERE id=?", (s['next_appt_id'],), one=True) if s['next_appt_id'] else None
    return {'sid': sid, 'patient': s['pname'] or '', 'doctor': s['dname'] or '',
            'date_label': DB.day_ar(s['date']) + (' · ' + DB.t12(s['time']) if s['time'] else ''),
            'meds': meds, 'session_no': s['id'],
            'notes': _presc_notes_for(s),
            'lang': lang,
            'next_label': ('%s · %s' % (DB.day_ar(nxt['date']), DB.t12(nxt['time']))) if nxt
                          else (DB.day_ar(s['next_visit_at']) if s['next_visit_at'] else ''),
            'link': '%s/p/%s/care/%d' % (public_base(), s['ptoken'] or '', sid),
            'rating_url': '%s/patient/rate/%d?t=%s' % (public_base(), sid, s['ptoken'] or ''),
            'consent': ((s['consent'] or '').strip() or (s['sconsent'] or '').strip() or CONSENT_DEFAULT)}


def _presc_pdf(sid, lang='ar', size=None, copies=None):
    d = presc_data(sid, lang)
    if not d:
        return None, None
    d['presc_no'] = presc_next_no(sid)
    _size = size or (setting('presc_size') or 'A4')
    try:
        _copies = int(copies if copies is not None else (setting('presc_copies') or 1))
    except Exception:
        _copies = 1
    if _copies not in (1, 2):
        _copies = 1
    _foot = '  ·  '.join([x for x in [setting('center_address'),
                                      setting('center_phones') or setting('center_phone')] if x])
    _rate = d.get('rating_url') or ''
    return report_pdf.build_prescription_b(
        d, center_name=setting('center_name'), logo_path=report_logo(), lang=lang,
        qr_path=presc_qr_path(_rate or d['link']), sign_path=setting('presc_sign') or None,
        size=_size, copies=_copies, footer_line=_foot, rate_line=('لتقييم الخدمة: %s' % _rate) if _rate else ''), d


def presc_snapshot(sid, pdf_bytes, data):
    """يحفظ نسخة ثابتة من الروشتة المطبوعة في ملف المريضة."""
    try:
        _ensure_dir(PRESC_DIR)
        fn = 'presc-%d-%s.pdf' % (sid, datetime.datetime.now().strftime('%Y%m%d%H%M%S'))
        with open(os.path.join(PRESC_DIR, fn), 'wb') as fh:
            fh.write(pdf_bytes)
        ex("""INSERT INTO prescription_snapshots(session_id,ts,user_name,pdf_file,data_json)
              VALUES(?,?,?,?,?)""",
           (sid, _now(), (g.get('user') or {}).get('name') or '', fn,
            json.dumps(data, ensure_ascii=False)[:8000]))
        return fn
    except Exception:
        return None


@app.route('/sessions/<int:sid>/prescription.pdf')
def session_prescription_pdf(sid):
    """روشتة العلاج — للطبيبة والسكرتيرة والمدير. من غير أسعار."""
    lang = 'en' if (request.args.get('lang') == 'en') else 'ar'
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/sessions/%d/report' % sid)
    _sz = 'A5' if (request.args.get('size') or '').upper() == 'A5' else None
    _cp = request.args.get('copies', type=int)
    data, _d = _presc_pdf(sid, lang, size=_sz, copies=_cp)
    if data is None:
        abort(404)
    if request.args.get('save') == '1':
        presc_snapshot(sid, data, _d)
    return _pdf_resp(data, 'prescription-%d.pdf' % sid)


@app.route('/sessions/<int:sid>/prescription.png')
def session_prescription_png(sid):
    """نفس الروشتة كصورة PNG (لإرسالها واتس) — تشكيل عربي صحيح بـRaqm."""
    from PIL import Image, ImageDraw, ImageFont, features
    d = presc_data(sid)
    if not d:
        abort(404)
    d['presc_no'] = presc_next_no(sid)
    W_, H_ = 1240, 1754
    img = Image.new('RGB', (W_, H_), (255, 255, 255))
    dr = ImageDraw.Draw(img)
    fr = os.path.join(FONT_DIR_PDF, 'Cairo-Regular.ttf')
    fb = os.path.join(FONT_DIR_PDF, 'Cairo-Bold.ttf')
    raqm = False
    try:
        raqm = bool(features.check('raqm'))
    except Exception:
        raqm = False
    eng = ImageFont.Layout.RAQM if raqm else ImageFont.Layout.BASIC

    def fnt(sz, bold=False):
        try:
            return ImageFont.truetype(fb if bold else fr, sz, layout_engine=eng)
        except Exception:
            try:
                return ImageFont.truetype(fb if bold else fr, sz)
            except Exception:
                return ImageFont.load_default()

    def shape(txt):
        """لو Raqm مش متاح: تشكيل يدوي بـarabic_reshaper + bidi."""
        if raqm:
            return txt
        try:
            import arabic_reshaper
            from bidi.algorithm import get_display
            return get_display(arabic_reshaper.reshape(txt))
        except Exception:
            return txt

    def text_right(y, txt, f, color=(58, 47, 43), x_right=W_ - 70):
        t = shape(txt)
        if raqm:
            dr.text((x_right, y), t, font=f, fill=color, anchor='ra', direction='rtl', language='ar')
        else:
            w = dr.textlength(t, font=f)
            dr.text((x_right - w, y), t, font=f, fill=color)

    dr.rectangle([0, 0, W_, 104], fill=(250, 244, 236))
    dr.rectangle([0, 104, W_, 112], fill=(142, 85, 103))
    lg = report_logo()
    if lg:
        try:
            logo = Image.open(lg).convert('RGBA')
            ratio = 100.0 / logo.width
            logo = logo.resize((100, max(1, int(logo.height * ratio))))
            img.paste(logo, (60, 18), logo)
        except Exception:
            pass
    text_right(14, setting('center_name') or '', fnt(42, True))
    text_right(66, 'روشتة علاج', fnt(26, True), (211, 152, 40))
    y = 136
    dr.rounded_rectangle([60, y, W_ - 60, y + 150], radius=18, outline=(231, 217, 211), fill=(255, 252, 250))
    text_right(y + 18, 'الاسم: %s' % d['patient'], fnt(34, True))
    text_right(y + 64, 'الطبيب المعالج: %s' % d['doctor'], fnt(28))
    text_right(y + 106, d['date_label'], fnt(24), (138, 123, 116))
    y += 175
    for i, m in enumerate(d['meds'], 1):
        hh = 150 if m['usage'] else 110
        dr.rounded_rectangle([60, y, W_ - 60, y + hh], radius=18, outline=(231, 217, 211), fill=(255, 255, 255))
        dr.rectangle([W_ - 68, y + 12, W_ - 60, y + hh - 12], fill=(142, 85, 103))
        _nm = m['name'] or ''
        if not m['in_clinic']:
            _nm = (_nm + ' *').strip()
        text_right(y + 16, '%d. %s' % (i, _nm), fnt(34, True))
        l2 = '   ·   '.join([x for x in [m['dose'], m['freq'], m['dur']] if x])
        text_right(y + 64, l2, fnt(26))
        if m['usage']:
            text_right(y + 104, 'التعليمات: %s' % m['usage'], fnt(24), (138, 123, 116))
        y += hh + 18
    if d['next_label']:
        dr.rounded_rectangle([60, y, W_ - 60, y + 110], radius=18, outline=(226, 205, 160), fill=(252, 246, 232))
        text_right(y + 16, 'الموعد القادم', fnt(24, True), (211, 152, 40))
        text_right(y + 56, d['next_label'], fnt(32, True))
    dr.line([60, H_ - 90, W_ - 60, H_ - 90], fill=(231, 217, 211))
    text_right(H_ - 74, setting('center_name') or '', fnt(22), (138, 123, 116))
    if d.get('presc_no'):
        t_no = shape('روشتة رقم %s' % d['presc_no'])
        f22 = fnt(22)
        if raqm:
            dr.text((60, H_ - 74), t_no, font=f22, fill=(138, 123, 116), anchor='la', direction='rtl', language='ar')
        else:
            dr.text((60, H_ - 74), t_no, font=f22, fill=(138, 123, 116))
    bio = io.BytesIO()
    img.save(bio, 'PNG')
    resp = make_response(bio.getvalue())
    resp.headers['Content-Type'] = 'image/png'
    resp.headers['Content-Disposition'] = 'attachment; filename="rosheta-%d.png"' % sid
    return resp


@app.route('/sessions/<int:sid>/report.pdf')
def session_report_pdf(sid):
    """تقرير الجلسة PDF بشكل أنيق (A4)."""
    s = q("""SELECT s.*, sv.name sname, sv.minutes smin, d.name dname, d.specialty dspec,
                    p.name pname, p.code pcode
             FROM sessions s JOIN services sv ON sv.id=s.service_id
             JOIN doctors d ON d.id=s.doctor_id JOIN patients p ON p.id=s.patient_id
             WHERE s.id=?""", (sid,), one=True)
    if not s:
        abort(404)
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/sessions/%d/report' % sid)
    _nxt = q("SELECT * FROM appointments WHERE id=?", (s['next_appt_id'],), one=True) if s['next_appt_id'] else None
    if _nxt:
        next_label = '%s · %s' % (DB.day_ar(_nxt['date']), DB.t12(_nxt['time']))
    elif s['next_visit_at']:
        next_label = DB.day_ar(s['next_visit_at'])
    else:
        next_label = ''
    d = {'patient': s['pname'] or '', 'code': s['pcode'] or '',
         'date_label': DB.day_ar(s['date']) + (' · ' + DB.t12(s['time']) if s['time'] else ''),
         'service': (s['sname'] or '') + (' · %d دقيقة' % s['smin'] if s['smin'] else ''),
         'doctor': s['dname'] or '', 'specialty': s['dspec'] or '',
         'center_line': setting('center_name') or '',
         'notes': s['notes'] or '', 'treatment': meds_text(sid) or (s['treatment'] or ''),
         'report': s['report'] or '', 'aftercare': s['aftercare'] or '',
         'next_label': next_label, 'general': setting('aftercare_general') or '',
         'alerts': history_flags(s['patient_id']), 'laser': laser_text(sid)}
    return _pdf_resp(report_pdf.build_session_report(d, center_name=setting('center_name'),
                                                     currency=setting('currency'),
                                                     logo_path=report_logo()),
                     'session-%d.pdf' % sid)


@app.route('/patients/<int:pid>/statement.pdf')
@need_part('patients', 'print', 'view')
def patient_statement_pdf(pid):
    if not money_ok():
        abort(403)
    p = q("SELECT * FROM patients WHERE id=?", (pid,), one=True)
    if not p:
        abort(404)
    start, end, _d1, _d2 = custom_range()
    rows = q("""SELECT s.id, s.date, sv.name service, d.name doctor, s.price, s.discount,
                       (MAX(0, COALESCE(s.price,0) - COALESCE(s.discount,0)) + COALESCE(s.items_charge,0)) total,
                       COALESCE((SELECT SUM(p.amount) FROM session_payments p WHERE p.session_id=s.id),0) paid
                FROM sessions s LEFT JOIN services sv ON sv.id=s.service_id
                LEFT JOIN doctors d ON d.id=s.doctor_id
                WHERE s.patient_id=? AND s.date>=? AND s.date<? ORDER BY s.date, s.id""",
             (pid, start, end))
    out = [{'date': day_ar_y(r['date']), 'service': r['service'] or '—', 'doctor': r['doctor'] or '—',
            'total': r['total'], 'paid': round(float(r['paid'] or 0), 2),
            'due': round(float(r['total'] or 0) - float(r['paid'] or 0), 2)} for r in rows]
    opens = q("""SELECT a.date, a.price, sv.name service, d.name doctor FROM appointments a
                 LEFT JOIN services sv ON sv.id=a.service_id LEFT JOIN doctors d ON d.id=a.doctor_id
                 WHERE a.patient_id=? AND a.date>=? AND a.date<? AND a.status NOT IN ('cancelled','no_show')
                 AND NOT EXISTS (SELECT 1 FROM sessions s WHERE s.appointment_id=a.id)
                 ORDER BY a.date""", (pid, start, end))
    open_rows = [{'date': day_ar_y(r['date']), 'service': r['service'] or '—',
                  'doctor': r['doctor'] or '—', 'total': r['price'] or 0} for r in opens]
    total = sum(float(r['total'] or 0) for r in out) + sum(float(r['total'] or 0) for r in open_rows)
    paid = sum(float(r['paid'] or 0) for r in out)
    unbilled_total = sum(float(r['total'] or 0) for r in open_rows)
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/patients/%d' % pid)
    d = {'patient': p['name'], 'code': p['code'] or '', 'phone': p['phone'] or '',
         'period_label': '%s — %s' % (day_ar_y(start),
                                      day_ar_y(DB.iso(datetime.date.fromisoformat(end) - datetime.timedelta(days=1)))),
         'rows': out, 'open_rows': open_rows, 'n': len(out),
         'total': total, 'paid': paid, 'due': round(total - paid, 2),
         'sess_total': round(sum(float(r['total'] or 0) for r in out), 2),
         'sess_due': round(sum(float(r['due'] or 0) for r in out), 2),
         'unbilled_total': round(unbilled_total, 2)}
    return _pdf_resp(report_pdf.build_statement(d, logo_path=report_logo(), **report_builders()),
                     'statement-%s.pdf' % (p['code'] or pid))


@app.route('/reports/daily/chart/<name>.png')
def daily_report_chart(name):
    d = daily_report_data()
    imgs = daily_charts(d)
    data = imgs.get(name)
    if not data:
        abort(404)
    resp = make_response(data)
    resp.headers['Content-Type'] = 'image/png'
    resp.headers['Cache-Control'] = 'no-store'
    return resp


def daily_email_html(d, cids):
    """نص الإيميل HTML مع الرسوم inline."""
    cur = setting('currency')
    _sa = d.get('stock_alert_rows') or []
    _sa_html = ''.join(
        '<tr><td style="padding:4px 8px;border-bottom:1px solid #EEE3DD">%s</td>'
        '<td style="padding:4px 8px;border-bottom:1px solid #EEE3DD">%s %s · حد %s</td></tr>'
        % (c['name'], DB.fmt(c['qty']), c['unit'] or '', DB.fmt(c['min_qty'])) for c in _sa) or \
        '<tr><td colspan="2" style="padding:6px 8px;color:#888">لا توجد أصناف تحت حد التنبيه</td></tr>'
    rows = ''.join(
        '<tr><td style="padding:4px 8px;border-bottom:1px solid #EEE3DD">%s</td>'
        '<td style="padding:4px 8px;border-bottom:1px solid #EEE3DD">%s</td></tr>' % (k, v)
        for k, v in (
            ('الجلسات', d['sessions']),
            ('الإيراد', '%s %s' % (DB.fmt(d['gross']), cur)),
            ('المحصّل', '%s %s' % (DB.fmt(d['collected']), cur)),
            ('المتبقي', '%s %s' % (DB.fmt(d['remaining']), cur)),
            ('المستهلكات', '%s %s' % (DB.fmt(d['cost']), cur)),
            ('مستحقات الأطباء', '%s %s' % (DB.fmt(d['dues_day_total']), cur)),
            ('صافي الإيراد', '%s %s' % (DB.fmt(d['net_rev']), cur)),
            ('لم تحضر + إلغاء', '%d' % (d['no_show'] + d['cancelled'])),
            ('متوسط التقييم', '%s/5' % d['avg_rating']),
        ))
    imgs = ''
    for key, cap in (('rev', 'إيراد آخر 7 أيام'), ('docs', 'الجلسات لكل طبيب'),
                     ('bad', 'لم تحضر والإلغاء'), ('rating', 'اتجاه التقييم')):
        if key in cids:
            imgs += ('<div style="margin:10px 0"><div style="font:600 12px Arial;color:#8E5567;margin-bottom:4px">%s</div>'
                     '<img src="cid:%s" style="width:100%%;max-width:620px;border:1px solid #EEE3DD;border-radius:8px"></div>'
                     % (cap, cids[key]))
    stats = ('<div style="font:12px Arial;color:#3A2F2B;background:#F7F2ED;border:1px solid #EFE3D8;'
             'border-radius:8px;padding:10px;margin:10px 0">'
             'متوسط قيمة الجلسة: <b>%s %s</b> · أكتر ساعة: <b>%s</b> (%d جلسة) · '
             'أعلى خدمة: <b>%s</b> · أعلى طبيبة: <b>%s</b></div>'
             % (DB.fmt(d['avg_ticket']), cur, (d['busiest'] + ':00' if d['busiest'] else '—'), d['busiest_n'],
                d['top_service']['sname'] if d['top_service'] else '—',
                d['top_doc']['dname'] if d['top_doc'] else '—'))
    return ('<div dir="rtl" style="font:13px Arial;color:#3A2F2B;text-align:right">'
            '<div style="font:700 16px Arial;color:#8E5567;margin-bottom:6px">%s</div>'
            '<div style="color:#8A7B74;font-size:12px;margin-bottom:10px">تقرير آخر اليوم — %s</div>'
            '<table style="border-collapse:collapse;font:12px Arial;width:100%%;max-width:620px">%s</table>'
            '%s%s'
            '<div style="font:600 13px Arial;color:#8E5567;margin:12px 0 4px">تنبيهات المخزون</div>'
            '<table style="border-collapse:collapse;font:12px Arial;width:100%%;max-width:620px">%s</table>'
            '%s'
            '<div style="color:#8A7B74;font-size:11px;margin-top:10px">التفاصيل الكاملة في ملف PDF و Excel المرفقين.</div>'
            '</div>' % (setting('center_name'), DB.day_ar(d['day']), rows, stats, imgs, _sa_html,
                        ('<div style="color:#B95252;font-size:12px;margin-top:8px">%s</div>' % d['charts_note'])
                        if d.get('charts_note') else ''))


def report_builders():
    """إعدادات مشتركة لتوليد ملفات التقرير."""
    return dict(center_name=setting('center_name'), currency=setting('currency'))


def report_logo():
    f = setting('logo_file')
    if f:
        p = os.path.join(LOGO_DIR, f)
        if os.path.exists(p):
            return p
    return os.path.join(LOGO_DIR, 'default.png')


def pdf_ready():
    return bool(report_pdf is not None and getattr(report_pdf, 'PDF_OK', False))


def pdf_problem():
    if report_pdf is None:
        return 'مكتبة توليد PDF مش متسطبة — شغّلي start.bat عشان تتسطب من مجلد wheels'
    return getattr(report_pdf, 'PDF_ERROR', '') or 'مشكلة في مكتبة PDF'


def report_pdf_bytes(d=None):
    if not pdf_ready():
        raise RuntimeError(pdf_problem())
    d = dict(d or daily_report_data())
    try:
        _ch = daily_charts(d)
        d['charts'] = {k: v for k, v in _ch.items() if k != '_note'}
        d['charts_note'] = _ch.get('_note', '')
    except Exception:
        d['charts'] = {}
        d['charts_note'] = 'الرسوم اتخطت'
    return report_pdf.build(d, day_label=DB.day_ar(d['day']), logo_path=report_logo(), **report_builders())


def xlsx_ready():
    return bool(report_xlsx is not None and getattr(report_xlsx, 'XLSX_OK', False))


def report_xlsx_bytes(d=None, monthly=False):
    if not xlsx_ready():
        raise RuntimeError('مكتبة Excel مش متسطبة — شغّلي start.bat عشان تتسطب من مجلد wheels')
    d = dict(d or daily_report_data())
    if monthly:
        # نوحّد أسماء الحقول بين التقرير الشهري واليومي
        d.setdefault('collected', d.get('gross', 0))
        d.setdefault('remaining', d.get('open_value', 0))
        d.setdefault('dues_day_total', d.get('dues_total', 0))
        if 'dues_day' not in d:
            d['dues_day'] = [{'name': x['name'], 'due': x['due'], 'method': x['method']}
                             for x in d.get('dues_month', [])]
        d.setdefault('tmr_rows', [])
        d.setdefault('week', [])
        d.setdefault('busiest', '')
        d.setdefault('busiest_n', 0)
        d.setdefault('avg_ticket', (d.get('gross', 0) / d['sessions']) if d.get('sessions') else 0)
        d.setdefault('top_service', (d['per_svc'][0] if d.get('per_svc') else None))
        d.setdefault('top_doc', (d['per_doc'][0] if d.get('per_doc') else None))
    ch = {}
    if not monthly:
        try:
            ch = daily_charts(d)
        except Exception:
            ch = {}
    return report_xlsx.build(d, center_name=setting('center_name'), currency=setting('currency'),
                             day_label=DB.day_ar(d['day']) if not monthly else d.get('label', ''),
                             charts=ch, title='تقرير آخر اليوم' if not monthly else 'التقرير الشهري')


def report_csv_bytes(d=None):
    d = d or daily_report_data()
    return report_pdf.build_csv(d, day_label=DB.day_ar(d['day']), **report_builders())


def report_attachments(d):
    """(attachments, ملاحظة تتحط في نص الإيميل)."""
    out, notes = [], []
    try:
        out.append(('daily-report-%s.pdf' % d['day'], report_pdf_bytes(d), 'application/pdf'))
    except Exception as e:
        notes.append('\n(ملف PDF مش اتولد: %s — التقرير مرفق CSV بس)' % pdf_problem())
    try:
        out.append(('daily-report-%s.xlsx' % d['day'], report_xlsx_bytes(d),
                    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'))
    except Exception as e:
        notes.append('\n(ملف Excel مش اتولد: %s)' % type(e).__name__)
    return out, ''.join(notes)


@app.route('/reports/monthly', methods=['GET', 'POST'])
def monthly_mail_page():
    if request.method == 'POST':
        mk = request.form.get('month') or month_key()
        status, detail = send_monthly_report(mk, manual=True)
        flash('نتيجة الإرسال: %s %s' % (status, detail), 'ok' if status == 'sent' else 'err')
        return redirect('/reports/monthly?month=%s' % mk)
    mk = request.args.get('month') or month_key()
    d = monthly_report_data(mk)
    months = []
    base = DB.today().replace(day=1)
    for i in range(0, 12):
        mm = (base - datetime.timedelta(days=1))
        months.append(base.strftime('%Y-%m'))
        base = mm.replace(day=1)
    months = sorted(set(months), reverse=True)
    return render_template('report_monthly.html', active='الإيراد والتقارير', d=d,
                           body=monthly_report_text(d), months=months,
                           to=(setting('report_email') or setting('smtp_user') or ''),
                           rtime=setting('report_time'), last=setting('report_last_month'))



@app.route('/reports/custom.pdf')
def custom_report_pdf():
    start, end, d1, d2 = custom_range()
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/reports')
    d = range_report_data(start, end)
    d['days'] = period_days(start, end)
    try:
        _ch = daily_charts(d)
        d['charts'] = {k: v for k, v in _ch.items() if k != '_note'}
        d['charts_note'] = _ch.get('_note', '')
    except Exception:
        d['charts'] = {}
        d['charts_note'] = 'الرسوم اتخطت'
    label = '%s — %s' % (DB.day_ar(DB.iso(d1)), DB.day_ar(DB.iso(d2)))
    pdf = report_pdf.build(d, day_label=label, logo_path=report_logo(), title='تقرير فترة مخصصة',
                           sessions_label='جلسات الفترة', charts_first=True, **report_builders())
    resp = make_response(pdf)
    resp.headers['Content-Type'] = 'application/pdf'
    resp.headers['Content-Disposition'] = 'attachment; filename="report-%s-to-%s.pdf"' % (start, DB.iso(d2))
    return resp


@app.route('/reports/custom.xlsx')
def custom_report_xlsx():
    start, end, d1, d2 = custom_range()
    d = range_report_data(start, end)
    d['days'] = period_days(start, end)
    try:
        data = report_xlsx_bytes(d)
    except Exception as e:
        flash('ملف Excel مش متاح: %s' % type(e).__name__, 'err')
        return redirect('/reports')
    resp = make_response(data)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="report-%s-to-%s.xlsx"' % (start, DB.iso(d2))
    return resp


@app.route('/reports/custom')
def custom_report_page():
    start, end, d1, d2 = custom_range()
    d = range_report_data(start, end)
    return render_template('report_custom.html', active='الإيراد والتقارير', d=d,
                           frm=DB.iso(d1), to=DB.iso(d2),
                           label='%s — %s' % (DB.day_ar(DB.iso(d1)), DB.day_ar(DB.iso(d2))))


@app.route('/reports/daily.xlsx')
def daily_report_xlsx():
    d = daily_report_data()
    try:
        data = report_xlsx_bytes(d)
    except Exception as e:
        flash('ملف Excel مش متاح: %s' % type(e).__name__, 'err')
        return redirect('/reports/daily')
    resp = make_response(data)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="daily-report-%s.xlsx"' % d['day']
    return resp


@app.route('/reports/monthly.xlsx')
def monthly_report_xlsx():
    d = monthly_report_data(request.args.get('month') or month_key())
    try:
        data = report_xlsx_bytes(d, monthly=True)
    except Exception as e:
        flash('ملف Excel مش متاح: %s' % type(e).__name__, 'err')
        return redirect('/reports/monthly')
    resp = make_response(data)
    resp.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp.headers['Content-Disposition'] = 'attachment; filename="monthly-report-%s.xlsx"' % d['month']
    return resp


@app.route('/reports/monthly.pdf')
def monthly_report_pdf():
    d = monthly_report_data(request.args.get('month') or month_key())
    try:
        pdf = report_pdf.build_monthly(d, center_name=setting('center_name'), currency=setting('currency'),
                                       month_label=d['label'], logo_path=report_logo())
    except Exception as e:
        flash('ملف PDF مش متاح: %s' % pdf_problem(), 'err')
        return redirect('/reports/monthly')
    resp = make_response(pdf)
    resp.headers['Content-Type'] = 'application/pdf'
    resp.headers['Content-Disposition'] = 'inline; filename="monthly-report-%s.pdf"' % d['month']
    return resp


@app.route('/reports/monthly.csv')
def monthly_report_csv():
    d = monthly_report_data(request.args.get('month') or month_key())
    try:
        data = report_pdf.build_csv_monthly(d, center_name=setting('center_name'),
                                            currency=setting('currency'), month_label=d['label'])
    except Exception as e:
        flash('مشكلة في توليد ملف CSV: %s' % type(e).__name__, 'err')
        return redirect('/reports/monthly')
    resp = make_response(data)
    resp.headers['Content-Type'] = 'text/csv; charset=utf-8'
    resp.headers['Content-Disposition'] = 'attachment; filename="monthly-report-%s.csv"' % d['month']
    return resp


@app.route('/reports/daily.pdf')
def daily_report_pdf():
    d = daily_report_data()
    try:
        pdf = report_pdf_bytes(d)
    except Exception as e:
        flash('ملف PDF مش متاح: %s' % pdf_problem(), 'err')
        return redirect('/reports/daily')
    resp = make_response(pdf)
    resp.headers['Content-Type'] = 'application/pdf'
    resp.headers['Content-Disposition'] = 'inline; filename="daily-report-%s.pdf"' % d['day']
    return resp


@app.route('/reports/daily.csv')
def daily_report_csv():
    d = daily_report_data()
    try:
        data = report_csv_bytes(d)
    except Exception as e:
        flash('مشكلة في توليد ملف CSV: %s' % type(e).__name__, 'err')
        return redirect('/reports/daily')
    resp = make_response(data)
    resp.headers['Content-Type'] = 'text/csv; charset=utf-8'
    resp.headers['Content-Disposition'] = 'attachment; filename="daily-report-%s.csv"' % d['day']
    return resp


@app.route('/reports/daily', methods=['GET', 'POST'])
def daily_report_page():
    if request.method == 'POST':
        status, detail = send_daily_report(manual=True)
        flash('نتيجة الإرسال: %s %s' % (status, detail), 'ok' if status == 'sent' else 'err')
        return redirect('/reports/daily')
    _d = daily_report_data()
    return render_template('daily_report.html', active='الإيراد والتقارير', d=_d, charts=daily_charts(_d),
                           body=daily_report_text(daily_report_data()),
                           to=(setting('report_email') or setting('smtp_user') or ''),
                           rtime=setting('report_time'), last=setting('report_last'))


@app.route('/reports/daily/settings', methods=['POST'])
def daily_report_settings():
    for k in ('report_email', 'report_time'):
        if k in request.form:
            ex("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (k, request.form[k]))
    flash('تم حفظ إعدادات تقرير آخر اليوم', 'ok')
    return redirect('/reports/daily')


# ---------------- manager extras ----------------
@app.route('/packages')
def packages():
    rows = open_packages()
    near = [r for r in rows if r['total'] - r['used'] <= 1]
    top = q("""SELECT pk.name, COUNT(*) c FROM packages pk GROUP BY pk.name ORDER BY c DESC LIMIT 4""")
    return render_template('packages.html', active='الباقات', rows=rows, near=near, top=top, today_iso=DB.iso(DB.today()),
                           patients_list=q("SELECT id,name,code FROM patients ORDER BY name"),
                           services_list=q("SELECT id,name,price FROM services WHERE active=1 ORDER BY name"),
                           doctors_list=q("SELECT id,name FROM doctors WHERE active=1 ORDER BY name"),
                           total=len(rows), renewals=q("SELECT COUNT(*) c FROM packages WHERE used>=total-1", one=True)['c'],
                           services_n=q("SELECT COUNT(DISTINCT service_id) c FROM packages", one=True)['c'],
                           usage=round(100.0 * sum(r['used'] for r in rows) / max(1, sum(r['total'] for r in rows))))

@app.route('/packages/<int:pkid>/renew', methods=['POST'])
def package_renew(pkid):
    p = q("SELECT * FROM packages WHERE id=?", (pkid,), one=True)
    if p:
        ex("""INSERT INTO packages(patient_id,service_id,name,total,used,price,started_at,active)
              VALUES(?,?,?,?,0,?,?,1)""", (p['patient_id'], p['service_id'], p['name'], p['total'], p['price'], DB.iso(DB.today())))
        ex("UPDATE packages SET active=0 WHERE id=?", (pkid,))
        flash('تم تجديد الباقة', 'ok')
    return redirect('/packages')

@app.route('/messages')
def auto_messages():
    tpls = q("SELECT * FROM msg_templates ORDER BY id")
    start, end = month_bounds()
    stats = q("""SELECT status, COUNT(*) c FROM msg_log WHERE ts>=? GROUP BY status""", (start,))
    st = {r['status']: r['c'] for r in stats}
    total = sum(st.values())
    last = q("""SELECT m.*, p.name pname FROM msg_log m LEFT JOIN patients p ON p.id=m.patient_id
                ORDER BY m.ts DESC LIMIT 12""")
    return render_template('auto_messages.html', active='الرسائل التلقائية', tpls=tpls, st=st, total=total,
                           last=last, month=DB.MONTHS[DB.today().month - 1], sample=msg_sample_ctx())

@app.route('/messages/<int:tid>/toggle', methods=['POST'])
def msg_toggle(tid):
    r = q("SELECT enabled FROM msg_templates WHERE id=?", (tid,), one=True)
    ex("UPDATE msg_templates SET enabled=? WHERE id=?", (0 if r['enabled'] else 1, tid))
    return redirect('/messages')

@app.route('/messages/<int:tid>/save', methods=['POST'])
def msg_save(tid):
    ex("UPDATE msg_templates SET body=?, timing=? WHERE id=?", (request.form['body'], request.form['timing'], tid))
    flash('تم تحديث نص الرسالة', 'ok')
    return redirect('/messages')

@app.route('/reports')
def monthly_report():
    start, end = month_bounds()
    rev = q("SELECT COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) v, COUNT(*) n FROM sessions WHERE date>=? AND date<?", (start, end), one=True)
    avg = round(rev['v'] / rev['n']) if rev['n'] else 0
    total_appts = q("SELECT COUNT(*) c FROM appointments WHERE date>=? AND date<?", (start, end), one=True)['c'] + rev['n']
    noshow = q("""SELECT COUNT(*) c FROM appointments WHERE date>=? AND date<? AND status IN ('cancelled','no_show')""", (start, end), one=True)['c']
    rate = round(100.0 * noshow / max(1, total_appts), 1)
    top = q("""SELECT s.name, COUNT(*) n, COALESCE(SUM(x.price-x.discount+COALESCE(x.items_charge,0)),0) v FROM sessions x
               JOIN services s ON s.id=x.service_id WHERE x.date>=? AND x.date<? GROUP BY s.name ORDER BY n DESC""", (start, end))
    docs = []
    for d in q("SELECT * FROM doctors WHERE session_minutes>0 ORDER BY id"):
        st = doctor_stats(d['id'], start, end)
        att = q("""SELECT COUNT(*) c FROM appointments WHERE doctor_id=? AND date>=? AND date<? AND status IN ('done','in_session','arrived')""",
                (d['id'], start, end), one=True)['c']
        allx = q("""SELECT COUNT(*) c FROM appointments WHERE doctor_id=? AND date>=? AND date<?""",
                 (d['id'], start, end), one=True)['c'] + st['sessions']
        docs.append({'name': d['name'], 'n': st['sessions'], 'rev': st['gross'],
                     'att': round(100.0 * (allx - att) / allx) if allx else 0,
                     'avg': round(st['gross'] / st['sessions']) if st['sessions'] else 0,
                     'active': d['active']})
    months = []
    for i in range(5, -1, -1):
        m = month_start(DB.today(), i)
        a, b = DB.iso(m), DB.iso(month_start(DB.today(), i - 1))
        v = q("SELECT COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) v FROM sessions WHERE date>=? AND date<?", (a, b), one=True)['v']
        months.append({'label': DB.MONTHS[m.month - 1], 'value': v, 'now': i == 0})
    peak = max([m['value'] for m in months] + [1])
    return render_template('monthly_report.html', active='الإيراد والتقارير', rev=rev, avg=avg, rate=rate,
                           noshow=noshow, total_appts=total_appts, top=top[:6], docs=docs, months=months,
                           peak=peak, month=DB.MONTHS[DB.today().month - 1],
                           total6=sum(m['value'] for m in months),
                           recovered=q("SELECT COUNT(*) c FROM appointments WHERE date>=? AND date<? AND status='booked'", (start, end), one=True)['c'],
                           month_start_iso=start, today_iso=DB.iso(DB.today()))

@app.route('/backup')
def backup():
    rows = q("SELECT * FROM backups ORDER BY ts DESC LIMIT 10")
    files = []
    try:
        files = sorted([f for f in os.listdir(backup_dir()) if f.endswith('.db')], reverse=True)[:10]
    except Exception:
        files = []
    return render_template('backup.html', active='الإعدادات', rows=rows, files=files,
                           auto_date=setting('last_auto_backup') or '',
                           s={k: setting(k) for k in ('backup_time', 'backup_target', 'backup_email', 'backup_keep_days')},
                           last=rows[0] if rows else None,
                           counts=q("SELECT COUNT(*) c FROM patients", one=True)['c'] + q("SELECT COUNT(*) c FROM sessions", one=True)['c'])

@app.route('/backup/now', methods=['POST'])
def backup_now():
    dest, status, size = run_backup('يدوي')
    log_action('نسخة احتياطية', os.path.basename(dest))
    flash('تم إنشاء نسخة احتياطية: %s' % os.path.basename(dest), 'ok')
    return redirect('/backup')

@app.route('/backup/settings', methods=['POST'])
def backup_settings():
    for k in ('backup_time', 'backup_dir', 'usb_path', 'usb_day', 'usb_time', 'backup_keep_days',
              'backup_target', 'backup_email', 'backup_password'):
        if k in request.form:
            ex("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (k, request.form[k]))
    log_action('إعدادات النسخ', 'تحديث مسارات النسخ')
    flash('تم حفظ إعدادات النسخ', 'ok')
    return redirect('/backup')

@app.route('/backup/restore', methods=['POST'])
def backup_restore():
    name = request.form.get('file', '')
    _pwd = request.form.get('password', '')
    folder = backup_dir()
    _src = os.path.join(folder, name) if name else ''
    if _src and _src.endswith('.enc'):
        try:
            import secure
            with open(_src, 'rb') as fh:
                _data = secure.decrypt(fh.read(), _pwd)
            with open(DB.DB_PATH, 'wb') as fh:
                fh.write(_data)
            flash('تم استعادة النسخة المشفّرة', 'ok')
            return redirect('/backup')
        except Exception as e:
            flash('مش قادر أفتح النسخة: %s' % str(e)[:60], 'err')
            return redirect('/backup')
    src = os.path.join(folder, os.path.basename(name))
    if os.path.exists(src):
        safety = os.path.join(folder, 'before-restore-%s.db' % datetime.datetime.now().strftime('%Y%m%d-%H%M'))
        try:
            shutil.copyfile(DB.DB_PATH, safety)
            shutil.copyfile(src, DB.DB_PATH)
            log_action('استعادة نسخة', os.path.basename(name))
            flash('تم استعادة النسخة: %s' % os.path.basename(name), 'ok')
        except Exception:
            flash('تعذّر الاستعادة', 'err')
    else:
        flash('ملف النسخة غير موجود', 'err')
    return redirect('/backup')

@app.route('/backup/download')
def backup_download():
    d = os.path.dirname(os.path.abspath(__file__))
    return send_from_directory(d, 'clinic.db', as_attachment=True, download_name='noor-clinic.db')

@app.errorhandler(403)
def forbidden(e):
    """صفحة «مش مسموح» — قبل كده كانت بتعرض شاشة الدخول، فكان بيتهيأ للمستخدم إنه اتطرد من الحساب."""
    html = """<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>مش مسموح · %s</title>
<link rel="stylesheet" href="/font.css"><link rel="stylesheet" href="/static/app.css">
</head><body style="margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#F7F1EE">
<div style="max-width:400px;margin:16px;background:#fff;border:1px solid #EADFD8;border-radius:16px;padding:26px 22px;text-align:center">
  <div style="font-family:'Noto Kufi Arabic';font-size:15px;font-weight:700;color:#8E5567">مش مسموح لك بالإجراء ده</div>
  <div style="font-family:'Noto Kufi Arabic';font-size:11.5px;color:#8A7F85;line-height:2;margin-top:8px">
    حسابك مش عنده الصلاحية دي. لو محتاجها، المدير يفعّلها لك من «المستخدمون والصلاحيات».</div>
  <a href="/" style="display:inline-block;margin-top:16px;padding:9px 20px;border-radius:10px;background:#8E5567;color:#fff;
     text-decoration:none;font-family:'Noto Kufi Arabic';font-size:12px">رجوع للرئيسية</a>
</div></body></html>""" % (setting('center_name') or 'عيادات كاندلز')
    return html, 403

@app.errorhandler(404)
def notfound(e):
    return redirect(url_for('home'))

def lan_ip():
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('8.8.8.8', 80))
        return s.getsockname()[0]
    except Exception:
        return '127.0.0.1'
    finally:
        s.close()

# ======================= متابعة المرضى + الرسائل المجمعة + أداء العيادة =======================

@app.template_global()
def asset_v():
    """رقم إصدار الملفات الثابتة — بيتغير مع كل نسخة عشان المتصفح ما يفضلش على CSS قديم."""
    try:
        return (setting('version') or '1').replace('.', '')
    except Exception:
        return '1'


CANCEL_REASONS = ['ظرف طارئ', 'مشغولة', 'مريضة', 'غيّرت رأيها', 'السعر', 'مش عارفة توصل', 'سبب تاني']


def confirm_hours():
    try:
        return max(1, int(float(setting('confirm_hours') or 24)))
    except Exception:
        return 24


def appt_dt(a):
    try:
        return datetime.datetime.strptime('%s %s' % (a['date'], (a['time'] or '00:00')[:5]), '%Y-%m-%d %H:%M')
    except Exception:
        return None


def public_base():
    b = setting('public_base') or ''
    if b:
        return b.rstrip('/')
    try:
        return request.url_root.rstrip('/')
    except Exception:
        return ''


def confirm_text(a):
    link = '%s/c/%s' % (public_base(), a['token'])
    return ('مرحبًا %s \U0001F338\nموعدك يوم %s الساعة %s — %s مع %s.\n'
            'أكدي الحضور أو غيّري الميعاد من اللينك: %s'
            % (a['pname'], DB.day_ar(a['date']), DB.t12(a['time']), a['sname'] or '', a['dname'] or '', link))


def unconfirmed_appts():
    """مواعيد لسه ما اتأكدتش وجاي وقتها خلال ساعات التأكيد."""
    hours = confirm_hours()
    rows = appt_rows("a.status='booked' AND COALESCE(a.confirmed,0)=0 AND a.date>=? AND a.date<=?",
                     (DB.iso(DB.today()), DB.iso(DB.today() + datetime.timedelta(days=3))),
                     order='a.date, a.time')
    now = datetime.datetime.now()
    out = []
    for r in rows:
        dt = appt_dt(r)
        if not dt:
            continue
        mins = int((dt - now).total_seconds() // 60)
        if mins > hours * 60:
            continue
        d = dict(r)
        d['mins_left'] = mins
        if mins >= 0:
            if mins >= 1440:
                d['left_txt'] = 'باقي %d يوم' % int(mins // 1440)
            elif mins >= 120:
                d['left_txt'] = 'باقي %d ساعة' % int(round(mins / 60.0))
            else:
                d['left_txt'] = 'باقي %d دقيقة' % mins
        else:
            m2 = -mins
            d['left_txt'] = ('فات %d ساعة' % int(round(m2 / 60.0))) if m2 >= 120 else ('فات %d دقيقة' % m2)
        txt = confirm_text(d)
        num = wa_number(d.get('pphone'))
        d['wa_link'] = ('https://wa.me/%s?text=%s' % (num, quote(txt))) if num else ''
        out.append(d)
    return out


def cancel_appointment(aid, reason, by='الاستقبال'):
    """إلغاء موعد مع سبب + إبلاغ المريضة + تنبيه للإدارة."""
    a = q("""SELECT a.*, p.name pname, p.id pid2, s.name sname, d.name dname
             FROM appointments a LEFT JOIN patients p ON p.id=a.patient_id
             LEFT JOIN services s ON s.id=a.service_id LEFT JOIN doctors d ON d.id=a.doctor_id
             WHERE a.id=?""", (aid,), one=True)
    if not a:
        return None
    ex("UPDATE appointments SET status='cancelled', cancel_reason=?, cancel_by=? WHERE id=?",
       (reason or '', by, aid))
    if a['pid2']:
        p_alert(a['pid2'], 'موعد', 'موعدك اتلغى',
                '%s — %s الساعة %s' % (a['sname'] or '', DB.day_ar(a['date']), DB.t12(a['time'])), '/patient')
    try:
        ex("""INSERT INTO alerts(ts,kind,severity,title,body,seen,ref) VALUES(?,?,?,?,?,0,?)""",
           (_now(), 'appt', 'mid', 'موعد ملغي: %s' % (a['pname'] or ''),
            '%s — %s %s · السبب: %s' % (a['sname'] or '', DB.day_ar(a['date']), DB.t12(a['time']),
                                        reason or ''), str(aid)))
    except Exception:
        pass
    try:
        log_action('إلغاء موعد', '%s — %s (%s)' % (a['pname'], reason or '', by))
    except Exception:
        pass
    return a


def queue_eta(pid):
    """دور المريضة اليوم ووقت الانتظار المتوقع."""
    try:
        rows = appt_rows("a.patient_id=? AND a.date=? AND a.status IN ('booked','arrived','in_session')",
                         (pid, DB.iso(DB.today())), order='a.time')
        if not rows:
            return None
        a = rows[0]
        ahead = q("""SELECT COUNT(*) c FROM appointments WHERE date=? AND doctor_id=? AND id!=?
                     AND status IN ('arrived','in_session') AND time<=?""",
                  (a['date'], a['doctor_id'], a['id'], a['time']), one=True)['c'] or 0
        mins = int(a['smin'] or setting('session_minutes') or 30)
        return {'time': DB.t12(a['time']), 'ahead': ahead, 'wait': int(ahead) * mins,
                'service': a['sname'], 'doctor': a['dname'], 'status': a['status'],
                'today': a['date'] == DB.iso(DB.today())}
    except Exception:
        return None


@app.route('/appointments/<int:aid>/cancel', methods=['POST'])
def appt_cancel_reason(aid):
    reason = (request.form.get('reason') or '').strip() or 'بدون سبب'
    note = (request.form.get('note') or '').strip()
    cancel_appointment(aid, reason + (' — ' + note if note else ''),
                       (g.get('user') or {}).get('name') or 'الاستقبال')
    flash('الموعد اتلغى والميعاد اتفضى', 'ok')
    return redirect(request.form.get('next') or '/appointments')


@app.route('/patients/<int:pid>/note', methods=['POST'])
def patient_note_add(pid):
    body = (request.form.get('body') or '').strip()
    kind = request.form.get('kind') or 'متابعة'
    if not body:
        flash('اكتبي الملاحظة الأول', 'err')
        return redirect('/patients/%d' % pid)
    ex("INSERT INTO patient_notes(patient_id,kind,body,by_name,created_at) VALUES(?,?,?,?,?)",
       (pid, kind, body, (g.get('user') or {}).get('name') or '',
        datetime.datetime.now().isoformat(timespec='minutes')))
    log_action('متابعة', 'ملاحظة على ملف %d' % pid)
    flash('اتضافت لسجل المتابعة', 'ok')
    return redirect('/patients/%d' % pid)


@app.route('/patients/<int:pid>/file.pdf')
@need_part('patients', 'print', 'view')
def patient_file_pdf(pid):
    p = q("SELECT * FROM patients WHERE id=?", (pid,), one=True)
    if not p:
        abort(404)
    if not pdf_ready():
        flash(pdf_problem(), 'err')
        return redirect('/patients/%d' % pid)
    sessions = q("""SELECT s.id, s.date, s.report, s.notes, s.price, s.discount, s.items_charge,
                           sv.name sname, d.name dname,
                           COALESCE((SELECT SUM(sp.amount) FROM session_payments sp
                                     WHERE sp.session_id=s.id),0) paid
                    FROM sessions s
                    LEFT JOIN services sv ON sv.id=s.service_id LEFT JOIN doctors d ON d.id=s.doctor_id
                    WHERE s.patient_id=? ORDER BY s.date DESC, s.id DESC""", (pid,))
    pkgs = q("""SELECT pk.name, pk.used, pk.total, sv.name sname FROM packages pk
                LEFT JOIN services sv ON sv.id=pk.service_id WHERE pk.patient_id=? AND pk.active=1""", (pid,))
    upc = appt_rows("a.patient_id=? AND a.date>=? AND a.status NOT IN ('cancelled','no_show')",
                    (pid, DB.iso(DB.today())), order='a.date, a.time')
    rt = q("SELECT COUNT(*) n, COALESCE(AVG((r_session+r_staff+r_place+r_treatment)/4.0),0) v FROM ratings WHERE patient_id=?",
           (pid,), one=True)
    ratings = q("""SELECT r.*, s.date sdate, sv.name sname FROM ratings r
                   LEFT JOIN sessions s ON s.id=r.session_id LEFT JOIN services sv ON sv.id=s.service_id
                   WHERE r.patient_id=? ORDER BY r.id DESC LIMIT 20""", (pid,))
    notes = q("SELECT * FROM patient_notes WHERE patient_id=? ORDER BY id DESC LIMIT 30", (pid,))
    paid = q("SELECT COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) v, COUNT(*) n FROM sessions WHERE patient_id=?", (pid,), one=True)
    _lv = q("SELECT MAX(date) v FROM sessions WHERE patient_id=?", (pid,), one=True)
    _meds = {}
    for _m in q("""SELECT m.session_id, m.name FROM session_meds m
                    JOIN sessions s ON s.id=m.session_id WHERE s.patient_id=?
                    ORDER BY m.session_id, m.position, m.id""", (pid,)):
        if (_m['name'] or '').strip():
            _meds.setdefault(_m['session_id'], []).append(_m['name'].strip())
    _rat = {r['session_id']: round((r['r_session'] + r['r_staff'] + r['r_place'] + r['r_treatment']) / 4.0, 1)
            for r in q("""SELECT session_id, r_session, r_staff, r_place, r_treatment FROM ratings
                          WHERE patient_id=? AND session_id IS NOT NULL""", (pid,))}
    _pay = q("""SELECT COALESCE(SUM(sp.amount),0) v FROM session_payments sp
                   JOIN sessions s ON s.id=sp.session_id WHERE s.patient_id=?""", (pid,), one=True)
    _tot = float(paid['v'] or 0)
    _paid = float(_pay['v'] or 0)
    if _paid > _tot:
        _paid = _tot
    d = {'patient': p['name'], 'code': p['code'] or '', 'phone': p['phone'] or '',
         'category': p['category'] or '', 'birth_date': date_ar(p['birth_date']),
         'first_visit': day_ar_y(p['first_visit']), 'last_visit': day_ar_y(_lv['v'] if _lv else ''),
         'allergies': p['allergies'] or '', 'date_label': DB.day_ar(DB.iso(DB.today())),
         'n_sessions': paid['n'] or 0, 'sessions_total': _tot,
         'paid_total': _paid, 'due_total': max(0.0, _tot - _paid),
         'rating_label': ('%s/5' % round(float(rt['v']), 1)) if (rt['n'] or 0) else '',
         'pkgs': [{'name': r['name'], 'service': r['sname'] or '', 'used': r['used'],
                   'total': r['total'], 'left': max(0, int(r['total'] or 0) - int(r['used'] or 0))} for r in pkgs],
         'sessions': [{'date': day_ar_y(r['date']), 'service': r['sname'] or '',
                       'doctor': r['dname'] or '', 'report': (r['report'] or r['notes'] or ''),
                       'price': float(r['price'] or 0), 'discount': float(r['discount'] or 0),
                       'charge': float(r['items_charge'] or 0),
                       'net': max(0.0, float(r['price'] or 0) - float(r['discount'] or 0)) + float(r['items_charge'] or 0),
                       'rating': _rat.get(r['id'], ''), 'meds': _meds.get(r['id'], []),
                       'paid': min(float(r['paid'] or 0),
                                   max(0.0, float(r['price'] or 0) - float(r['discount'] or 0)) + float(r['items_charge'] or 0))}
                      for r in sessions],
         'upcoming': [{'date': day_ar_y(r['date']), 'time': DB.t12(r['time']),
                       'service': r['sname'] or '', 'doctor': r['dname'] or ''} for r in upc],
         'ratings': [{'date': day_ar_y(r['sdate']) if r['sdate'] else '', 'service': r['sname'] or '',
                      'avg': round((r['r_session'] + r['r_staff'] + r['r_place'] + r['r_treatment']) / 4.0, 1),
                      'comment': (r['note'] if 'note' in r.keys() else '') or ''} for r in ratings],
         'notes': [{'at': (r['created_at'] or '')[:16].replace('T', ' '), 'by': r['by_name'] or '',
                    'body': r['body'] or ''} for r in notes]}
    return _pdf_resp(report_pdf.build_patient_file(d, logo_path=report_logo(), show_money=money_ok(),
                                                   **report_builders()),
                     'file-%s.pdf' % (p['code'] or pid))


# ---------- الرسائل المجمعة والمجدولة ----------
AUDIENCES = [('all', 'كل المريضات'), ('tomorrow', 'مواعيد بكرة'),
             ('unconfirmed', 'مواعيد لسه ما اتأكدتش'), ('inactive30', 'ماجوش من 30 يوم'),
             ('packages', 'باقات لسه مفتوحة'), ('birthday', 'عيد ميلاد اليوم'),
             ('thanks', 'شكر وتقييم (جلسات من غير تقييم)')]


def audience_patients(key):
    today = DB.iso(DB.today())
    try:
        if key == 'tomorrow':
            t = DB.iso(DB.today() + datetime.timedelta(days=1))
            return q("""SELECT DISTINCT p.id, p.name, p.phone, p.token FROM appointments a JOIN patients p ON p.id=a.patient_id
                        WHERE a.date=? AND a.status NOT IN ('cancelled','no_show') AND COALESCE(p.phone,'')!=''
                        ORDER BY p.name""", (t,))
        if key == 'unconfirmed':
            ids = [r['patient_id'] for r in unconfirmed_appts()]
            if not ids:
                return []
            ph = ','.join('?' * len(ids))
            return q("SELECT id, name, phone, token FROM patients WHERE id IN (%s) ORDER BY name" % ph, ids)
        if key == 'inactive30':
            dd = DB.iso(DB.today() - datetime.timedelta(days=30))
            return q("""SELECT p.id, p.name, p.phone, p.token FROM patients p
                        WHERE COALESCE(p.phone,'')!='' AND COALESCE(p.last_visit, p.first_visit, '') < ?
                        AND NOT EXISTS (SELECT 1 FROM appointments a WHERE a.patient_id=p.id AND a.date>=?)
                        ORDER BY p.name""", (dd, dd))
        if key == 'packages':
            return q("""SELECT DISTINCT p.id, p.name, p.phone, p.token FROM packages k JOIN patients p ON p.id=k.patient_id
                        WHERE k.active=1 AND k.used < k.total AND COALESCE(p.phone,'')!='' ORDER BY p.name""")
        if key == 'birthday':
            md = DB.today().strftime('%m-%d')
            return q("""SELECT id, name, phone, token FROM patients WHERE substr(COALESCE(birth_date,''),6,5)=?
                        AND COALESCE(phone,'')!='' ORDER BY name""", (md,))
        if key == 'thanks':
            dd = DB.iso(DB.today() - datetime.timedelta(days=7))
            return q("""SELECT DISTINCT p.id, p.name, p.phone, p.token FROM sessions s JOIN patients p ON p.id=s.patient_id
                        WHERE s.date>=? AND COALESCE(p.phone,'')!=''
                        AND NOT EXISTS (SELECT 1 FROM ratings r WHERE r.session_id=s.id)
                        ORDER BY p.name""", (dd,))
        return q("SELECT id, name, phone, token FROM patients WHERE COALESCE(phone,'')!='' ORDER BY name")
    except Exception:
        return []


@app.route('/messages/bulk', methods=['GET', 'POST'])
def messages_bulk():
    if request.method == 'POST':
        f = request.form
        aud = f.get('audience') or 'all'
        body = (f.get('body') or '').strip()
        title = (f.get('title') or '').strip() or dict(AUDIENCES).get(aud, 'رسالة')
        send_at = (f.get('send_at') or '').strip().replace('T', ' ')
        if not body:
            flash('اكتبي نص الرسالة الأول', 'err')
            return redirect('/messages/bulk?audience=' + aud)
        qid = ex("""INSERT INTO msg_queue(created_at,send_at,audience,title,body,status,by_name)
                    VALUES(?,?,?,?,?,?,?)""",
                 (_now(), send_at, aud, title, body, 'pending',
                  (g.get('user') or {}).get('name') or ''))
        log_action('رسالة جماعية', '%s → %s' % (title, dict(AUDIENCES).get(aud, aud)))
        return redirect('/messages/send/%d' % qid)
    aud = request.args.get('audience') or 'all'
    counts = {}
    for _k, _l in AUDIENCES:
        try:
            counts[_k] = len(audience_patients(_k))
        except Exception:
            counts[_k] = 0
    return render_template('msg_bulk.html', active='الرسائل التلقائية', audiences=AUDIENCES, aud=aud,
                           rows=audience_patients(aud), counts=counts, now=_now(),
                           queue=q("SELECT * FROM msg_queue ORDER BY id DESC LIMIT 15"),
                           aud_label=dict(AUDIENCES))


@app.route('/messages/send/<int:qid>')
def messages_send(qid):
    m = q("SELECT * FROM msg_queue WHERE id=?", (qid,), one=True)
    if not m:
        abort(404)
    sent = {r['patient_id'] for r in q("SELECT patient_id FROM msg_log WHERE kind='bulk' AND ref=?", (str(qid),))}
    out = []
    for p in audience_patients(m['audience']):
        num = wa_number(p['phone'])
        txt = (m['body'] or '').replace('{name}', p['name'] or '').replace(
            '{link}', '%s/p/%s' % (public_base(), p['token'] or ''))
        out.append({'id': p['id'], 'name': p['name'], 'phone': p['phone'],
                    'done': p['id'] in sent,
                    'wa': ('https://wa.me/%s?text=%s' % (num, quote(txt))) if num else ''})
    return render_template('msg_send.html', active='الرسائل التلقائية', m=m, rows=out,
                           n_done=len([r for r in out if r['done']]), n=len(out),
                           aud_label=dict(AUDIENCES))


@app.route('/messages/send/<int:qid>/mark', methods=['POST'])
def messages_send_mark(qid):
    pid = request.form.get('patient_id', type=int)
    if pid:
        ex("""INSERT INTO msg_log(ts,patient_id,kind,phone,status,body,ref,channel)
              VALUES(?,?,?,?,?,?,?,'whatsapp')""",
           (_now(), pid, 'bulk', '', 'sent', '', str(qid)))
    return redirect('/messages/send/%d' % qid)


@app.route('/messages/send/<int:qid>/finish', methods=['POST'])
def messages_send_finish(qid):
    ex("UPDATE msg_queue SET status='sent', sent_at=? WHERE id=?", (_now(), qid))
    flash('اتقفلت الرسالة', 'ok')
    return redirect('/messages/bulk')


@app.route('/messages/queue/<int:qid>/delete', methods=['POST'])
def messages_queue_delete(qid):
    ex("DELETE FROM msg_queue WHERE id=?", (qid,))
    flash('اتشالت من القائمة', 'ok')
    return redirect('/messages/bulk')


# ---------- تقرير أداء العيادة ----------
def _dstat(did, start, end):
    """إيراد وحصة الطبيبة في فترة (بنفس حساب مستحقاتها)."""
    try:
        return doctor_stats(did, start, end)
    except Exception:
        return {'gross': 0, 'due': 0}


def performance_data(start, end):
    appts = q("SELECT * FROM appointments WHERE date>=? AND date<?", (start, end))
    n = len(appts)
    cancelled = len([a for a in appts if a['status'] == 'cancelled'])
    noshow = len([a for a in appts if a['status'] == 'no_show'])
    done = len([a for a in appts if a['status'] == 'done'])
    waits = []
    for a in appts:
        if a['checked_in_at']:
            diff = _mins(a['checked_in_at']) - _mins(a['time'])
            if -120 <= diff <= 300:
                waits.append(diff)
    avg_wait = int(round(sum(waits) / float(len(waits)))) if waits else 0
    top_svc = q("""SELECT sv.name, COUNT(*) c, COALESCE(SUM(s.price-s.discount),0) v
                   FROM sessions s JOIN services sv ON sv.id=s.service_id
                   WHERE s.date>=? AND s.date<? GROUP BY sv.id ORDER BY c DESC LIMIT 10""", (start, end))
    by_hour = q("""SELECT substr(time,1,2) h, COUNT(*) c FROM appointments
                   WHERE date>=? AND date<? GROUP BY h ORDER BY h""", (start, end))
    docs = q("""SELECT d.id, d.name, COUNT(*) c, COALESCE(AVG((r.r_session+r.r_staff+r.r_place+r.r_treatment)/4.0),0) rt
                FROM sessions s JOIN doctors d ON d.id=s.doctor_id
                LEFT JOIN ratings r ON r.session_id=s.id
                WHERE s.date>=? AND s.date<? GROUP BY d.id ORDER BY c DESC""", (start, end))
    hours = []
    for r in by_hour:
        try:
            hours.append({'h': '%s:00' % int(r['h']), 'c': r['c']})
        except Exception:
            pass
    mx = max([x['c'] for x in hours]) if hours else 0
    _refcnt = {r['doctor_id']: r['c'] for r in q(
        """SELECT doctor_id, COUNT(*) c FROM sessions WHERE date>=? AND date<?
           AND ref_doctor_id IS NOT NULL GROUP BY doctor_id""", (start, end))}
    _refs = [{'name': r['nm'], 'c': r['c'], 'due': round(r['due'] or 0, 2)} for r in q(
        """SELECT COALESCE(NULLIF(source_doctor,''),'(بدون اسم)') nm, COUNT(*) c,
                  COALESCE(SUM(COALESCE(share_override,0)/100.0*(COALESCE(price,0)-COALESCE(discount,0))),0) due
           FROM sessions WHERE date>=? AND date<? AND ref_doctor_id IS NOT NULL
           GROUP BY nm ORDER BY c DESC""", (start, end))]
    return {'n': n, 'cancelled': cancelled, 'noshow': noshow, 'done': done,
            'cancel_pct': round(100.0 * (cancelled + noshow) / n, 1) if n else 0,
            'noshow_pct': round(100.0 * noshow / n, 1) if n else 0,
            'avg_wait': avg_wait, 'waits_n': len(waits),
            'top_svc': top_svc, 'hours': hours, 'hours_max': mx,
            'docs': [{'name': r['name'], 'c': r['c'], 'rt': round(float(r['rt'] or 0), 1),
                      'rev': _dstat(r['id'], start, end)['gross'],
                      'shr': _dstat(r['id'], start, end)['due'],
                      'ref_n': _refcnt.get(r['id'], 0)} for r in docs],
            'refs': _refs,
            'docs_rev': sum(_dstat(r['id'], start, end)['gross'] for r in docs),
            'docs_shr': sum(_dstat(r['id'], start, end)['due'] for r in docs)}


@app.route('/reports/performance')
def performance_report():
    start, end = month_bounds()
    label = DB.MONTHS[DB.today().month - 1] + ' ' + str(DB.today().year)
    if request.args.get('from') and request.args.get('to'):
        start = request.args['from']
        end = DB.iso(datetime.date.fromisoformat(request.args['to']) + datetime.timedelta(days=1))
        label = '%s — %s' % (start, request.args['to'])
    return render_template('performance.html', active='الإيراد والتقارير', d=performance_data(start, end),
                           label=label, start=start[:10],
                           end=DB.iso(datetime.date.fromisoformat(end) - datetime.timedelta(days=1)))


@app.template_global()
def month_cmp():
    """الشهر الحالي مقابل الشهر السابق — للإحصائيات على الداشبورد."""
    try:
        today = DB.today()
        cur_s = today.replace(day=1)
        prev_s = (cur_s - datetime.timedelta(days=1)).replace(day=1)

        def st(s, e):
            r = q("SELECT COALESCE(SUM(price-discount+COALESCE(items_charge,0)),0) v, COUNT(*) n FROM sessions WHERE date>=? AND date<?",
                  (DB.iso(s), DB.iso(e)), one=True)
            pn = q("SELECT COUNT(DISTINCT patient_id) c FROM sessions WHERE date>=? AND date<?",
                   (DB.iso(s), DB.iso(e)), one=True)['c'] or 0
            return float(r['v'] or 0), int(r['n'] or 0), int(pn)
        cv, cn, cp = st(cur_s, today + datetime.timedelta(days=1))
        pv, pn, pp = st(prev_s, cur_s)

        def pct(a, b):
            if not b:
                return None
            return round(100.0 * (a - b) / b, 1)
        return {'rev': cv, 'rev_prev': pv, 'rev_pct': pct(cv, pv),
                'n': cn, 'n_prev': pn, 'n_pct': pct(cn, pn),
                'p': cp, 'p_prev': pp, 'p_pct': pct(cp, pp)}
    except Exception:
        return None




# ==================== الصفحة التعريفية (Landing) ====================
# مسار عام: /landing (وبديل قصير /p/<slug>) — بيشتغل على أي هوست من غير أي إعداد.
# القالب الأساسي + تواريخ المناسبات بتتقرأ من جدول settings (لا يوجد أعمدة جديدة).

LANDING_SEASON_ICONS = {
    'newyear': '<svg viewBox="0 0 24 24"><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M18.4 5.6l-2.1 2.1M7.7 16.3l-2.1 2.1"/><circle cx="12" cy="12" r="3.2"/></svg>',
    'ramadan': '<svg viewBox="0 0 24 24"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/><path d="M17 4.5l.8 1.9 1.9.8-1.9.8-.8 1.9-.8-1.9-1.9-.8 1.9-.8z"/></svg>',
    'fitr': '<svg viewBox="0 0 24 24"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/><path d="M17.5 4.5v3M16 6h3"/></svg>',
    'adha': '<svg viewBox="0 0 24 24"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/><path d="M18 5.5l.9 2 2 .9-2 .9-.9 2-.9-2-2-.9 2-.9z"/></svg>',
    'sham': '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="2.6"/><path d="M12 4.2c1.6 1.6 1.6 3.2 0 4.8-1.6-1.6-1.6-3.2 0-4.8zM12 19.8c-1.6-1.6-1.6-3.2 0-4.8 1.6 1.6 1.6 3.2 0 4.8zM4.2 12c1.6-1.6 3.2-1.6 4.8 0-1.6 1.6-3.2 1.6-4.8 0zM19.8 12c-1.6 1.6-3.2 1.6-4.8 0 1.6-1.6 3.2-1.6 4.8 0z"/></svg>',
    'mawlid': '<svg viewBox="0 0 24 24"><path d="M12 3l2.2 3.1L18 4.9l-.9 3.8 3.4 1.9-3 2.4.6 3.8-3.7-1.1L12 19.5l-2.4-3.8L5.9 16.8l.6-3.8-3-2.4 3.4-1.9L6 4.9l3.8 1.2z"/><circle cx="12" cy="11.4" r="2.1"/></svg>',
    'women': '<svg viewBox="0 0 24 24"><circle cx="12" cy="8.4" r="3"/><path d="M12 11.4c-3.2 0-5.2 1.9-5.2 4.6h10.4c0-2.7-2-4.6-5.2-4.6z"/></svg>',
    'mother': '<svg viewBox="0 0 24 24"><path d="M12 20s-6.5-4.1-6.5-9A3.6 3.6 0 0 1 12 8.6 3.6 3.6 0 0 1 18.5 11c0 4.9-6.5 9-6.5 9z"/></svg>',
}

LANDING_SEASONS = {
    'newyear': dict(title='كل سنة وأنتي طيبة', line='عروض رأس السنة — خصم 25% على أول جلسة',
                    dates='من 25 ديسمبر إلى 7 يناير', frm=(12, 25), to=(1, 7)),
    'ramadan': dict(title='رمضان كريم', line='مواعيد العيادة في رمضان من 10 ص إلى 4 م',
                    dates='من 1 إلى 30 رمضان', frm=(3, 1), to=(3, 30)),
    'fitr': dict(title='عيد فطر مبارك', line='كل عام وأنتي بخير — هدية عيد مع كل باقة',
                 dates='أول 3 أيام العيد', frm=(3, 20), to=(3, 23)),
    'adha': dict(title='عيد أضحى مبارك', line='كل عام وأنتم بخير — خصم 20% على الباقات',
                 dates='من 8 إلى 13 يونيو', frm=(6, 8), to=(6, 13)),
    'sham': dict(title='شم النسيم', line='خصم 15% على جلسات تنظيف البشرة',
                 dates='من 15 إلى 21 أبريل', frm=(4, 15), to=(4, 21)),
    'mawlid': dict(title='المولد النبوي', line='كل عام وأنتم بخير — خصم 15% على الباقات',
                   dates='من 20 إلى 27 أغسطس', frm=(8, 20), to=(8, 27)),
    'women': dict(title='كل عام وأنتي بخير', line='يوم المرأة 8 مارس — خصم 20% على أي جلسة',
                  dates='يوم 8 مارس', frm=(3, 8), to=(3, 8)),
    'mother': dict(title='كل سنة وكل أم بخير', line='عيد الأم — هدية جلسة تنظيف مع أي باقة',
                   dates='من 15 إلى 25 مارس', frm=(3, 15), to=(3, 25)),
}

LANDING_REVIEWS = [
    dict(name='نورهان م.', stars=5, text='أول مرة أحس إن في عيادة بتحترم وقتك. الجلسة كانت مريحة والنتيجة باينة من أول مرة.'),
    dict(name='سارة ع.', stars=5, text='الدكتورة شرحت كل شيء قبل الجلسة، والمتابعة بعدها كانت أحسن من المتوقع.'),
    dict(name='منى ح.', stars=4, text='المكان نضيف والاستقبال محترم. حجزت أونلاين ووصلني تأكيد في نفس اليوم.'),
]

LANDING_SERVICE_IMAGES = (
    (('ليزر وجه', 'ليزر للوجه', 'ليزر الوجه'), 'landing/svc-laser-face.jpg'),
    (('فيلر', 'شفايف', 'شفاه'), 'landing/svc-filler.jpg'),
    (('بوتوكس',), 'landing/svc-botox.jpg'),
    (('ميزو', 'ديرما', 'ميكرونيدل'), 'landing/svc-meso.jpg'),
    (('تغذية', 'وزن', 'تخسيس', 'دايت', 'رجيم'), 'landing/svc-nutrition.jpg'),
    (('تنظيف', 'بشرة', 'جلد', 'تقشير', 'هايدرا', 'كربون'), 'landing/svc-cleansing.jpg'),
    (('تجميل',), 'landing/svc-filler.jpg'),
    (('ليزر', 'شعر'), 'landing/svc-laser.jpg'),
)


AR_MONTHS = ('يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو',
             'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر')


def _landing_md_label(s):
    """'2027-02-08' → '8 فبراير 2027' · '02-08' → '8 فبراير'."""
    try:
        p = [int(x) for x in str(s or '').strip().split('-')]
    except Exception:
        return str(s or '')
    if len(p) == 3 and 1 <= p[1] <= 12:
        return '%d %s %d' % (p[2], AR_MONTHS[p[1] - 1], p[0])
    if len(p) == 2 and 1 <= p[0] <= 12:
        return '%d %s' % (p[1], AR_MONTHS[p[0] - 1])
    return str(s or '')


def _landing_window_label(frm, to, kind='season'):
    """نص مدة الظهور اللي بيتعرض في الإعدادات."""
    if kind == 'base' or not (frm and to):
        return 'دايم — طول السنة'
    dated = len(str(frm).split('-')) == 3 or len(str(to).split('-')) == 3
    if str(frm).strip() == str(to).strip():
        return ('يوم %s' if dated else 'كل سنة يوم %s') % _landing_md_label(frm)
    if dated:
        return 'من %s إلى %s' % (_landing_md_label(frm), _landing_md_label(to))
    return 'كل سنة من %s إلى %s' % (_landing_md_label(frm), _landing_md_label(to))


def _landing_window_hit(today, frm, to):
    """هل اليوم داخل الفترة؟ بتقبل 'MM-DD' (كل سنة) أو 'YYYY-MM-DD' (سنة محددة)."""
    try:
        fp = [int(x) for x in str(frm or '').strip().split('-')]
        tp = [int(x) for x in str(to or '').strip().split('-')]
    except Exception:
        return False
    if len(fp) == 3 or len(tp) == 3:
        try:
            if len(fp) == 3:
                start = datetime.date(fp[0], fp[1], fp[2])
            else:
                start = datetime.date(today.year, fp[0], fp[1])
            if len(tp) == 3:
                end = datetime.date(tp[0], tp[1], tp[2])
            else:
                end = datetime.date(start.year, tp[0], tp[1])
        except ValueError:
            return False
        if end < start:
            end = datetime.date(end.year + 1, end.month, end.day)
        return start <= today <= end
    if len(fp) == 2 and len(tp) == 2:
        return _landing_in_window(today, tuple(fp), tuple(tp))
    return False


def _landing_in_window(today, frm, to):
    """هل اليوم داخل الفترة؟ بتشتغل حتى لو الفترة بتلف على آخر السنة."""
    md = (today.month, today.day)
    if frm <= to:
        return frm <= md <= to
    return md >= frm or md <= to


def _landing_img(slot, default):
    """مسار صورة من جدول landing_images، وإلا الافتراضي."""
    try:
        r = q("SELECT path FROM landing_images WHERE slot=?", (slot,), one=True)
        if r and r['path']:
            return url_for('static', filename=r['path'])
    except Exception:
        pass
    return url_for('static', filename=default)


def _landing_templates():
    """قوالب اللاندنج من قاعدة البيانات (ولو الجدول لسه مش موجود نرجع لثابت في الكود)."""
    try:
        rows = q("SELECT * FROM landing_templates WHERE active=1 ORDER BY sort, id")
        if rows:
            return rows
    except Exception:
        pass
    return []


def _landing_active_template():
    """القالب النشط: قالب مناسبة لو إحنا في فترته، وإلا القالب الأساسي."""
    from datetime import date as _date
    today = _date.today()
    rows = _landing_templates()
    if rows:
        base = None
        for r in rows:
            if r['kind'] == 'base' and r['is_default']:
                base = r['code']
                break
        if not base:
            base = setting('landing_template', 'champagne') or 'champagne'
        for r in rows:
            if r['kind'] != 'season' or not r['auto']:
                continue
            if not (r['from_md'] and r['to_md']):
                continue
            if _landing_window_hit(today, r['from_md'], r['to_md']):
                return r['code']
        return base
    # fallback: الثوابت في الكود
    for key, s in LANDING_SEASONS.items():
        if setting('landing_season_%s_on' % key, '1') != '1':
            continue
        if _landing_in_window(today, s['frm'], s['to']):
            return key
    return setting('landing_template', 'champagne') or 'champagne'


def _wa_link(v):
    """رقم واتساب دولي من أي صيغة محلية."""
    import re as _re
    d = _re.sub(r'\D', '', v or '')
    if not d:
        return ''
    if d.startswith('00'):
        d = d[2:]
    if d.startswith('0'):
        d = '20' + d[1:]
    return d


def _landing_ar_hour(t):
    try:
        hh = int(str(t).split(':')[0])
    except Exception:
        return str(t)
    suf = 'ص' if hh < 12 else 'م'
    return '%d %s' % (hh % 12 or 12, suf)


def _landing_hours():
    h = setting('center_hours', '')
    if h:
        return h
    a, b = setting('open_from', ''), setting('open_to', '')
    if a and b:
        return 'يوميًا من %s إلى %s' % (_landing_ar_hour(a), _landing_ar_hour(b))
    return ''


def _landing_hours_row(row):
    """مواعيد العمل من صف الفرع الرئيسي (open_from/open_to/off_day)."""
    if not row:
        return ''
    a, b = (row['open_from'] or ''), (row['open_to'] or '')
    if not (a and b):
        return ''
    txt = 'يوميًا من %s إلى %s' % (_landing_ar_hour(a), _landing_ar_hour(b))
    if (row['off_day'] or '').strip():
        txt += ' — %s أجازة' % row['off_day'].strip()
    return txt


def _landing_img_slot(slot):
    """مسار صورة من خانة في landing_images، وإلا ''."""
    try:
        r = q("SELECT path FROM landing_images WHERE slot=?", (slot,), one=True)
        if r and r['path']:
            return url_for('static', filename=r['path'])
    except Exception:
        pass
    return ''


def _landing_kw_img(name):
    """صورة افتراضية حسب اسم الخدمة/القسم، وإلا ''."""
    for keys, img in LANDING_SERVICE_IMAGES:
        if any(k in (name or '') for k in keys):
            return url_for('static', filename=img)
    return ''


def _landing_dept_img(dept_id=None, name=''):
    """صورة القسم: خانة dept-<id>، وإلا صورة افتراضية حسب اسم القسم."""
    if dept_id:
        p = _landing_img_slot('dept-%d' % dept_id)
        if p:
            return p
    return _landing_kw_img(name) or _landing_img('svc-default', 'landing/svc-derma.jpg')


def _landing_service_img(name, sid=None, dept_id=None, dept_name=''):
    """صورة الخدمة: صورتها الخاصة (svc-<id>)، وإلا صورة مناسبة لاسمها، وإلا صورة القسم."""
    if sid:
        p = _landing_img_slot('svc-%d' % sid)
        if p:
            return p
    return _landing_kw_img(name) or _landing_dept_img(dept_id, dept_name)


LANDING_FAQ = (
    ('إزاي أحجز؟',
     'من زر «احجزي الآن» في الصفحة، أو على واتساب، أو بالتليفون — وفريق الاستقبال بيأكد معاك الميعاد.'),
    ('محتاجة استشارة قبل الجلسة؟',
     'بنبدأ دائمًا باستشارة وتقييم لبشرتك، والطبيبة بتحدد الخطة المناسبة قبل أي جلسة.'),
    ('إزالة الشعر بالليزر بتوجع؟',
     'الإحساس أقرب للمسة دافئة سريعة، وفيه تبريد بيحمي البشرة طول الجلسة.'),
    ('محتاجة كام جلسة؟',
     'عدد الجلسات بتحدده الطبيبة حسب نوع بشرتك والشعر والمنطقة، وبيتظبط معاك في الاستشارة.'),
    ('في فترة نقاهة بعد الجلسة؟',
     'معظم الجلسات بدون نقاهة وبترجعي ليومك على طول. بعض الجلسات ممكن يبان فيها احمرار بسيط بيخف خلال يوم.'),
    ('الأسعار إزاي؟',
     'سعر كل خدمة ظاهر في قسم الخدمات، والعروض والباكات بتتظبط في الاستشارة على حسب خطتك.'),
    ('الخصوصية؟',
     'الجلسات في غرف منفصلة، وملفك وبياناتك عندنا بس.'),
)

def _landing_count(n, one, two, few, many):
    """عدد بصيغة عربية سليمة: 1 / 2 / 3-10 / 11+."""
    if n == 1:
        return one
    if n == 2:
        return two
    if 3 <= n <= 10:
        return '%d %s' % (n, few)
    return '%d %s' % (n, many)


LANDING_SVC_ICONS = (
    (('ليزر', 'شعر', 'إزالة'), 'laser'),
    (('فيلر', 'بوتوكس', 'ميزو', 'ديرما', 'ميكرونيدل'), 'drop'),
    (('تنظيف', 'بشرة', 'تقشير', 'هايدرا', 'كربون'), 'sparkle'),
    (('تغذية', 'وزن', 'تخسيس', 'دايت'), 'leaf'),
)


def _landing_svc_icon(name):
    for keys, ic in LANDING_SVC_ICONS:
        if any(k in (name or '') for k in keys):
            return ic
    return 'sparkle'


def _landing_svc_card(r, dept_id=None, dept_name=''):
    """كارت خدمة واحد في شريط القسم."""
    _p = r['price'] or 0
    return dict(id=r['id'], name=r['name'],
                note=('%d دقيقة' % r['minutes']) if r['minutes'] else '',
                price=('{:,.0f}'.format(_p)) if _p > 0 else '',
                icon=_landing_svc_icon(r['name']),
                img=_landing_service_img(r['name'], r['id'], dept_id, dept_name))


@app.route('/landing')
def landing():
    """الصفحة التعريفية العامة — بقالب المناسبة لو في فترتها، وإلا القالب الأساسي."""
    from datetime import date as _date
    today = _date.today()
    tpl = _landing_active_template()
    season = None
    if tpl in LANDING_SEASONS:
        s = LANDING_SEASONS[tpl]
        _cls = dict(newyear='ny', ramadan='rm', fitr='ef', adha='ea', sham='sn',
                    mawlid='mw', women='wm', mother='mo')
        season = dict(key=tpl, cls=_cls.get(tpl, 'ny'), title=s['title'], line=s['line'],
                      dates=s['dates'], icon=LANDING_SEASON_ICONS.get(tpl, ''))

    brand = setting('center_name', 'عيادات كاندلز')
    address = setting('center_address', '')
    raw_phones = setting('center_phones', '') or setting('center_phone', '')
    phones = [p.strip() for p in raw_phones.replace('،', ',').replace('·', ',').split(',') if p.strip()]
    maps_url = setting('landing_map_url', '')
    if not maps_url and address:
        from urllib.parse import quote as _q
        maps_url = 'https://www.google.com/maps/search/?api=1&query=' + _q(brand + '، ' + address)

    # الأقسام وخدماتها — كل قسم وتحته خدماته
    _svc = q("SELECT id, name, category, price, minutes, department_id FROM services "
             "WHERE active=1 ORDER BY id")
    _dep = q("SELECT id, name, note FROM departments WHERE COALESCE(active,1)=1 "
             "ORDER BY COALESCE(sort,99), id")
    depts = []
    for d in _dep:
        _items = [_landing_svc_card(r, d['id'], d['name']) for r in _svc
                  if r['department_id'] == d['id']]
        if _items:
            depts.append(dict(id=d['id'], name=d['name'], note=(d['note'] or ''),
                              n_label=_landing_count(len(_items), 'خدمة واحدة', 'خدمتان', 'خدمات', 'خدمة'),
                              img=_landing_dept_img(d['id'], d['name']), services=_items))
    _free = [_landing_svc_card(r, None, '') for r in _svc if not r['department_id']]
    if _free:
        depts.append(dict(id=0, name='خدمات أخرى', note='',
                          n_label=_landing_count(len(_free), 'خدمة واحدة', 'خدمتان', 'خدمات', 'خدمة'),
                          img=_landing_dept_img(None, ''), services=_free))
    services = [s for d in depts for s in d['services']]
    depts_label = _landing_count(len(depts), 'قسم واحد', 'قسمان', 'أقسام', 'قسم')
    services_label = _landing_count(len(services), 'خدمة واحدة', 'خدمتان', 'خدمات', 'خدمة')

    # فريقنا الطبي — الأطباء اللي عليهم صور بس
    team = []
    for d in q("SELECT id, name, specialty, staff_note, photo FROM doctors "
               "WHERE COALESCE(active,1)=1 ORDER BY id"):
        _role = (d['staff_note'] or d['specialty'] or '').strip()
        if any(k in _role for k in ('مساعدة', 'استقبال', 'سكرتير', 'تمريض')):
            continue
        _pic = _landing_img_slot('doc-%d' % d['id'])
        if not _pic and (d['photo'] or '').startswith('/'):
            _pic = d['photo']
        if not _pic:
            continue
        team.append(dict(id=d['id'], name=d['name'], role=_role, img=_pic))
    team_label = _landing_count(len(team), 'طبيبة واحدة', 'طبيبتان', 'أطباء', 'طبيب')

    offers_rows = q("SELECT title, note, percent, to_date FROM offers WHERE status='نشط' "
                    "AND (to_date IS NULL OR to_date='' OR to_date>=?) ORDER BY id LIMIT 3",
                    (today.isoformat(),))

    # أرقام الثقة + الفروع
    _sess = q("SELECT COUNT(*) c FROM sessions", one=True)['c'] or 0
    stats = dict(sessions=('{:,.0f}+'.format((_sess // 100) * 100) if _sess >= 200 else str(_sess)),
                 doctors=(q("SELECT COUNT(*) c FROM doctors WHERE COALESCE(active,1)=1", one=True)['c'] or 0))
    _main = q("SELECT name, address, phone, open_from, open_to, off_day FROM centers "
              "WHERE COALESCE(is_main,0)=1 AND status='نشط' ORDER BY id LIMIT 1", one=True)
    branches = []
    if _main:
        # أرقام الإعدادات هي المعتمدة؛ رقم الفرع احتياطي فقط
        _ph = phones or [p.strip() for p in (_main['phone'] or '').replace('·', ',').split(',') if p.strip()]
        branches.append(dict(name=_main['name'], address=address or _main['address'] or '',
                             phones=_ph, maps_url=maps_url))
    elif address:
        branches.append(dict(name=brand, address=address, phones=phones, maps_url=maps_url))
    hours_txt = setting('landing_hours', '') or _landing_hours_row(_main) or _landing_hours()

    return render_template('landing.html',
                           tpl=tpl, season=season, brand=brand,
                           brand_disp=(setting('landing_brand', '') or setting('center_en', '') or 'Candles Clinics'),
                           brand_sub=setting('landing_brand_sub', ''),
                           brand_suffix=setting('center_name', ''),
                           brand_en=setting('center_en', ''),
                           area=setting('center_city', 'المنصورة'),
                           address=address, phones=phones, maps_url=maps_url,
                           whatsapp=_wa_link(setting('landing_whatsapp', '') or setting('whatsapp', '') or setting('center_phone', '')),
                           hours=hours_txt,
                           tax_license=setting('tax_license', ''),
                           instagram=setting('landing_instagram', 'https://www.instagram.com/candlesclinics'),
                           facebook=setting('landing_facebook', 'https://m.facebook.com/profile.php?id=1236417479551204'),
                           headline_pre=setting('landing_headline_pre', 'جمالك يبدأ من '),
                           blurb=setting('landing_blurb', 'بشرتك تستاهل عناية حقيقية. ليزر وجلدية وتغذية علاجية بأحدث الأجهزة، وفريق طبي بيسمعك قبل ما يوصف — في مكان هادي وخصوصية كاملة.'),
                           stat_rating=setting('landing_stat_rating', '4.9'),
                           blocks=[dict(b, img=_landing_block_img(b['image'])) for b in landing_blocks_list(True)],
                           depts=depts, services=services, offers=offers_rows, reviews=LANDING_REVIEWS,
                           depts_label=depts_label, services_label=services_label,
                           team=team, team_label=team_label, stats=stats, branches=branches,
                           faq=LANDING_FAQ,
                           imgs=dict(banner=_landing_img('banner', 'landing/banner.jpg'),
                                     banner_custom='landing/uploads/' in (_landing_img_slot('banner') or ''),
                                     gal1=_landing_img('gal-1', 'landing/gal-1.jpg'),
                                     gal2=_landing_img('gal-2', 'landing/gal-2.jpg'),
                                     gal3=_landing_img('gal-3', 'landing/gal-3.jpg'),
                                     gal4=_landing_img('gal-4', 'landing/gal-4.jpg'),
                                     ba1b=_landing_img('ba1-before', 'landing/ba1-before.jpg'),
                                     ba1a=_landing_img('ba1-after', 'landing/ba1-after.jpg'),
                                     ba2b=_landing_img('ba2-before', 'landing/ba2-before.jpg'),
                                     ba2a=_landing_img('ba2-after', 'landing/ba2-after.jpg')),
                           show_prices=(setting('landing_show_prices', '0') == '1'),
                           booking_url=url_for('patient_booking'), year=today.year)


@app.route('/p/<slug>')
def landing_p(slug):
    """بديل قصير لنفس الصفحة: /p/<أي-اسم>."""
    return landing()


def _landing_numbers(raw):
    """توحيد أرقام اللاندنج: أرقام إنجليزي + كود الدولة (01xxxxxxxxx ← 201xxxxxxxxx)."""
    out = []
    for part in str(raw or '').replace('،', ',').replace('·', ',').replace('\n', ',').split(','):
        d = ''.join(ch for ch in part if ch.isdigit())
        if not d:
            continue
        if d.startswith('00'):
            d = d[2:]
        if d.startswith('0') and len(d) == 11:
            d = '20' + d[1:]
        out.append(d)
    return ', '.join(out)


LASER_FIELDS = [('device', 'نوع الجهاز'), ('wavelength', 'الطول الموجي (nm)'),
                ('fluence', 'الفلوانس (J/cm²)'), ('spot_size', 'حجم البصمة (mm)'),
                ('pulse_ms', 'مدة النبضة (ms)'), ('freq_hz', 'التردد (Hz)'),
                ('cooling', 'نظام التبريد'), ('passes', 'عدد النبضات / التمريرات'),
                ('area', 'المنطقة المعالجة'), ('note', 'ملاحظات')]


def laser_get(sid):
    """معاملات جهاز الليزر المسجلة مع الجلسة."""
    try:
        return q("SELECT * FROM session_laser WHERE session_id=? ORDER BY id DESC LIMIT 1", (sid,), one=True)
    except Exception:
        return None


def laser_text(sid):
    """معاملات الليزر كنص للطباعة في تقرير الجلسة."""
    r = laser_get(sid)
    if not r:
        return ''
    out = []
    for k, lbl in LASER_FIELDS:
        v = (r[k] or '').strip() if k in r.keys() else ''
        if v:
            out.append('%s: %s' % (lbl, v))
    return '\n'.join(out)


def landing_blocks_list(only_visible=False):
    """بلوكات محتوى اللاندنج اللي المدير بيضيفها — بالترتيب."""
    try:
        rows = q("SELECT * FROM landing_blocks" + (" WHERE visible=1" if only_visible else "") +
                 " ORDER BY position, id")
    except Exception:
        rows = []
    return [dict(r) for r in rows]


def _landing_block_img(path):
    """مسار صورة البلوك: رابط كامل زي ما هو، وإلا من مجلد static."""
    path = (path or '').strip()
    if not path:
        return ''
    if path.startswith('http://') or path.startswith('https://') or path.startswith('/'):
        return path
    return '/static/' + path


@app.route('/landing/blocks')
def landing_blocks_page():
    """إدارة محتوى اللاندنج — المدير بس."""
    if (g.get('user') or {}).get('role') != 'manager':
        abort(403)
    blocks = [dict(b, img=_landing_block_img(b['image'])) for b in landing_blocks_list()]
    eb = None
    _eid = request.args.get('edit', type=int)
    if _eid:
        _r = q("SELECT * FROM landing_blocks WHERE id=?", (_eid,), one=True)
        if _r:
            eb = dict(_r, img=_landing_block_img(_r['image']))
    try:
        depts = q("SELECT id, name FROM departments ORDER BY id")
    except Exception:
        depts = []
    return render_template('landing_blocks.html', active='الإعدادات', blocks=blocks, eb=eb,
                           services=q("SELECT id, name FROM services WHERE active=1 ORDER BY id"),
                           depts=depts)


@app.route('/landing/blocks/save', methods=['POST'])
def landing_blocks_save():
    if (g.get('user') or {}).get('role') != 'manager':
        abort(403)
    f = request.form
    bid = (f.get('id') or '').strip()
    kind = (f.get('kind') or 'free').strip()
    ref_id = f.get('ref_id', type=int) or None
    image = (f.get('image') or '').strip()
    up = request.files.get('file')
    if up and up.filename:
        try:
            from PIL import Image as _Img
            im = _Img.open(up.stream).convert('RGB')
            if im.width > 1400:
                im = im.resize((1400, int(im.height * 1400 / im.width)), _Img.LANCZOS)
            up_dir = os.path.join(app.static_folder, 'landing', 'uploads')
            os.makedirs(up_dir, exist_ok=True)
            nm = 'blk-%s.jpg' % datetime.datetime.now().strftime('%Y%m%d%H%M%S')
            im.save(os.path.join(up_dir, nm), 'JPEG', quality=82, optimize=True, progressive=True)
            image = 'landing/uploads/' + nm
        except Exception:
            flash('الصورة ما اترفعتش — جرّب صورة تانية', 'err')
    title = (f.get('title') or '').strip()
    body = (f.get('body') or '').strip()
    btn_text = (f.get('btn_text') or '').strip()
    btn_link = (f.get('btn_link') or '').strip()
    visible = 1 if (f.get('visible') or '') in ('1', 'on') else 0
    if not title:
        flash('اكتب عنوان البلوك الأول', 'err')
        return redirect('/landing/blocks')
    if bid:
        ex("""UPDATE landing_blocks SET kind=?, ref_id=?, title=?, body=?, image=?, btn_text=?,
              btn_link=?, visible=? WHERE id=?""",
           (kind, ref_id, title, body, image, btn_text, btn_link, visible, int(bid)))
        flash('اتحفظ البلوك', 'ok')
    else:
        pos = (q("SELECT COALESCE(MAX(position),0) p FROM landing_blocks", one=True)['p'] or 0) + 1
        ex("""INSERT INTO landing_blocks(kind,ref_id,title,body,image,btn_text,btn_link,position,visible,created_at)
              VALUES(?,?,?,?,?,?,?,?,?,?)""",
           (kind, ref_id, title, body, image, btn_text, btn_link, pos, visible,
            datetime.datetime.now().isoformat(timespec='minutes')))
        flash('اتضاف البلوك', 'ok')
    return redirect('/landing/blocks')


@app.route('/landing/blocks/delete', methods=['POST'])
def landing_blocks_delete():
    if (g.get('user') or {}).get('role') != 'manager':
        abort(403)
    bid = request.form.get('id', type=int)
    if bid:
        ex("DELETE FROM landing_blocks WHERE id=?", (bid,))
        flash('اتحذف البلوك', 'ok')
    return redirect('/landing/blocks')


@app.route('/landing/blocks/move', methods=['POST'])
def landing_blocks_move():
    if (g.get('user') or {}).get('role') != 'manager':
        abort(403)
    bid = request.form.get('id', type=int)
    d = (request.form.get('dir') or '').strip()
    rows = landing_blocks_list()
    ids = [r['id'] for r in rows]
    if bid in ids:
        i = ids.index(bid)
        j = i - 1 if d == 'up' else i + 1
        if 0 <= j < len(ids):
            other = rows[j]['id']
            p1, p2 = rows[i]['position'], rows[j]['position']
            ex("UPDATE landing_blocks SET position=? WHERE id=?", (p2, bid))
            ex("UPDATE landing_blocks SET position=? WHERE id=?", (p1, other))
            flash('اتغير الترتيب', 'ok')
    return redirect('/landing/blocks')


@app.route('/landing/blocks/toggle', methods=['POST'])
def landing_blocks_toggle():
    if (g.get('user') or {}).get('role') != 'manager':
        abort(403)
    bid = request.form.get('id', type=int)
    r = q("SELECT visible FROM landing_blocks WHERE id=?", (bid,), one=True)
    if r:
        ex("UPDATE landing_blocks SET visible=? WHERE id=?", (0 if r['visible'] else 1, bid))
    return redirect('/landing/blocks')


@app.route('/landing/settings', methods=['GET', 'POST'])
def landing_settings():
    """إعدادات الصفحة التعريفية — المدير بس."""
    if request.method == 'POST':
        _fields = ('landing_brand', 'landing_headline_pre', 'landing_blurb', 'landing_stat_rating',
                   'center_address', 'landing_map_url', 'center_phones', 'landing_whatsapp',
                   'landing_hours', 'tax_license', 'landing_instagram', 'landing_facebook')
        _c = conn()
        for _f in _fields:
            _v = (request.form.get(_f) or '').strip()
            if _f == 'landing_whatsapp':
                _v = _landing_numbers(_v)
            _c.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                       "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (_f, _v))
        _c.commit()
        flash('اتحفظت بيانات الصفحة', 'ok')
        return redirect('/landing/settings')
    keys = ('landing_brand', 'landing_headline_pre', 'landing_blurb', 'landing_stat_rating',
            'center_address', 'landing_map_url', 'center_phones', 'landing_whatsapp',
            'landing_hours', 'tax_license', 'landing_instagram', 'landing_facebook',
            'landing_template')
    s = {k: setting(k, '') for k in keys}
    if not s['landing_brand']:
        s['landing_brand'] = setting('center_en', '') or 'Candles Clinics'
    if not s['landing_headline_pre']:
        s['landing_headline_pre'] = 'جمالك يبدأ من '
    if not s['landing_template']:
        s['landing_template'] = 'champagne'
    rows = [dict(r, window_label=_landing_window_label(r['from_md'], r['to_md'], r['kind']))
            for r in _landing_templates()]
    base_templates = [r for r in rows if r['kind'] == 'base'] or \
                     [dict(code=k, name=n) for k, n in (('champagne', 'شامبانيا — كريمي وذهبي'),
                                                        ('t1', 'وردي وذهبي فخم'), ('t2', 'أبيض نظيف واسع'),
                                                        ('t3', 'غامق أنيق بذهبي'), ('t4', 'بطاقات كبيرة بالصور'))]
    season_templates = [r for r in rows if r['kind'] == 'season']
    slots = [('banner', 'بانر أول الصفحة'), ('gal-1', 'جولة — الاستقبال'), ('gal-2', 'جولة — غرفة الليزر'),
             ('gal-3', 'جولة — أجهزة الليزر'), ('gal-4', 'جولة — داخل العيادة'), ('ba1-before', 'قبل/بعد — حالة ١ (قبل)'),
             ('ba1-after', 'قبل/بعد — حالة ١ (بعد)'), ('ba2-before', 'قبل/بعد — حالة ٢ (قبل)'),
             ('ba2-after', 'قبل/بعد — حالة ٢ (بعد)')]
    images = []
    for slot, label in slots:
        r = q("SELECT path FROM landing_images WHERE slot=?", (slot,), one=True)
        images.append((slot, label, url_for('static', filename=r['path']) if r and r['path'] else ''))
    svc_imgs = []
    for r in q("""SELECT s.id, s.name, s.department_id, COALESCE(d.name,'') dept
                    FROM services s LEFT JOIN departments d ON d.id=s.department_id
                   WHERE s.active=1 ORDER BY COALESCE(d.sort,99), s.id"""):
        svc_imgs.append(dict(id=r['id'], name=r['name'], dept=r['dept'],
                             own=_landing_img_slot('svc-%d' % r['id']),
                             path=_landing_service_img(r['name'], r['id'], r['department_id'], r['dept'])))
    dept_imgs = []
    for d in q("SELECT id, name FROM departments WHERE COALESCE(active,1)=1 "
               "ORDER BY COALESCE(sort,99), id"):
        dept_imgs.append(dict(id=d['id'], name=d['name'],
                              own=_landing_img_slot('dept-%d' % d['id']),
                              path=_landing_dept_img(d['id'], d['name'])))
    doc_imgs = []
    for d in q("SELECT id, name, COALESCE(staff_note,'') role, COALESCE(photo,'') photo "
               "FROM doctors WHERE COALESCE(active,1)=1 ORDER BY id"):
        doc_imgs.append(dict(id=d['id'], name=d['name'], role=d['role'],
                             own=_landing_img_slot('doc-%d' % d['id']),
                             path=_landing_img_slot('doc-%d' % d['id'])
                                  or (d['photo'] if d['photo'].startswith('/') else '')))
    return render_template('landing_admin.html', active='الإعدادات', s=s,
                           base_templates=base_templates, season_templates=season_templates,
                           images=images, svc_imgs=svc_imgs, dept_imgs=dept_imgs, doc_imgs=doc_imgs)


@app.route('/landing/settings/templates', methods=['POST'])
def landing_settings_templates():
    c = conn()
    tpl = (request.form.get('landing_template') or '').strip()
    if tpl:
        c.execute("INSERT INTO settings(key,value) VALUES('landing_template',?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (tpl,))
        c.execute("UPDATE landing_templates SET is_default=0")
        c.execute("UPDATE landing_templates SET is_default=1 WHERE code=?", (tpl,))
    for r in c.execute("SELECT code FROM landing_templates WHERE kind='season'").fetchall():
        code = r['code']
        frm = (request.form.get('from_%s' % code) or '').strip()
        to = (request.form.get('to_%s' % code) or '').strip()
        auto = 1 if request.form.get('auto_%s' % code) else 0
        c.execute("UPDATE landing_templates SET from_md=?, to_md=?, auto=? WHERE code=?",
                  (frm or None, to or None, auto, code))
    c.commit()
    flash('اتحفظت القوالب والتواريخ', 'ok')
    return redirect('/landing/settings')


@app.route('/landing/settings/image/<slot>', methods=['POST'])
def landing_settings_image(slot):
    """رفع صورة خانة — بتصغير وضغط تلقائي."""
    f = request.files.get('file')
    if not f or not f.filename:
        flash('اختار صورة الأول', 'err')
        return redirect('/landing/settings')
    allowed = ('banner', 'gal-1', 'gal-2', 'gal-3', 'gal-4', 'ba1-before', 'ba1-after', 'ba2-before', 'ba2-after')
    if slot not in allowed and not re.fullmatch(r'(svc|dept|doc)-\d+', slot or ''):
        flash('خانة غير معروفة', 'err')
        return redirect('/landing/settings')
    try:
        from PIL import Image as _Img
        import io as _io
        im = _Img.open(f.stream).convert('RGB')
        maxw = 1600
        if im.width > maxw:
            im = im.resize((maxw, int(im.height * maxw / im.width)), _Img.LANCZOS)
        up_dir = os.path.join(app.static_folder, 'landing', 'uploads')
        os.makedirs(up_dir, exist_ok=True)
        name = '%s-%s.jpg' % (slot, datetime.datetime.now().strftime('%Y%m%d%H%M%S'))
        im.save(os.path.join(up_dir, name), 'JPEG', quality=82, optimize=True, progressive=True)
        rel = 'landing/uploads/' + name
        c = conn()
        c.execute("INSERT INTO landing_images(slot,path,updated_at) VALUES(?,?,?) "
                  "ON CONFLICT(slot) DO UPDATE SET path=excluded.path, updated_at=excluded.updated_at",
                  (slot, rel, datetime.datetime.now().isoformat(timespec='seconds')))
        c.commit()
        flash('اترفعت الصورة', 'ok')
    except Exception as e:
        flash('مشكلة في الصورة: %s' % e, 'err')
    return redirect('/landing/settings')


if __name__ == '__main__':
    DB.init()
    import threading
    threading.Thread(target=backup_worker, daemon=True).start()
    ip = lan_ip()
    print('=' * 58)
    print('  عيادات كاندلز — النظام شغال')
    print('  على الجهاز ده:   http://127.0.0.1:5055')
    print('  على الشبكة:      http://%s:5055' % ip)
    print('  سيب الشاشة دي مفتوحة، واقفلها لما تخلص شغل.')
    print('=' * 58)
    app.run(host='0.0.0.0', port=5055, debug=False, threaded=True)

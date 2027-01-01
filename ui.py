# -*- coding: utf-8 -*-
"""عناصر الواجهة المشتركة: الأيقونات، الهيدر، التاب بار، القائمة الجانبية."""
from markupsafe import Markup, escape as _esc

ICONS = {
 'bell': '<path d="M6 9a6 6 0 0 1 12 0c0 5 2 6 2 6H4s2-1 2-6z"/><path d="M10 19a2 2 0 0 0 4 0"/>',
 'cal': '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M8 3v4M16 3v4M3 11h18"/>',
 'users': '<circle cx="9" cy="8" r="3.4"/><path d="M3 20c0-3.6 3.1-6 6.5-6S16 16.4 16 20"/><path d="M17 11a3 3 0 1 0-1.6-5.5"/><path d="M18 20c0-2.6-1-4.4-2.6-5.3"/>',
 'user': '<circle cx="12" cy="8" r="3.6"/><path d="M5 20c0-3.7 3.1-6.2 7-6.2s7 2.5 7 6.2"/>',
 'file': '<path d="M5 4h11l3 3v13H5z"/><path d="M9 12h6M9 16h4"/>',
 'box': '<path d="M3 8l9-4 9 4-9 4-9-4z"/><path d="M3 8v8l9 4 9-4V8"/>',
 'coin': '<circle cx="12" cy="12" r="8"/><path d="M12 8v8M9.5 10.5h5M9.5 13.5h5"/>',
 'chart': '<path d="M4 19V9M10 19V5M16 19v-6M22 19H2"/>',
 'gear': '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-2.7 1.1V21a2 2 0 1 1-4 0v-.1A1.6 1.6 0 0 0 7.5 19a1.6 1.6 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1A1.6 1.6 0 0 0 3 13.8H3a2 2 0 1 1 0-4h.1A1.6 1.6 0 0 0 4.7 7.5a1.6 1.6 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1A1.6 1.6 0 0 0 10 3V3a2 2 0 1 1 4 0v.1a1.6 1.6 0 0 0 1.8 1.4 1.6 1.6 0 0 0 1.1-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0 1.4 1.8H21a2 2 0 1 1 0 4h-.1a1.6 1.6 0 0 0-1.5 1.2z"/>',
 'gift': '<rect x="3" y="8" width="18" height="4" rx="1.5"/><path d="M5 12v8h14v-8M12 8v12"/><path d="M12 8S10.5 4 8.5 4a2 2 0 0 0 0 4zM12 8s1.5-4 3.5-4a2 2 0 0 1 0 4z"/>',
 'shield': '<path d="M12 3l7 3v6c0 4.2-3 7.4-7 9-4-1.6-7-4.8-7-9V6z"/><path d="M9 12l2 2 4-4"/>',
 'search': '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
 'plus': '<path d="M12 5v14M5 12h14"/>',
 'wa': '<path d="M20 12a8 8 0 0 1-11.7 7.1L4 20l1-4.2A8 8 0 1 1 20 12z"/><path d="M9 9.5c0 3 2.5 5.5 5.5 5.5"/>',
 'check': '<path d="M4 12l5 5L20 6"/>',
 'lock': '<rect x="4" y="10" width="16" height="10" rx="2.5"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>',
 'trash': '<path d="M4 7h16"/><path d="M9 7V5.5A1.5 1.5 0 0 1 10.5 4h3A1.5 1.5 0 0 1 15 5.5V7"/><path d="M6.5 7l.8 12.1A1.6 1.6 0 0 0 8.9 20.7h6.2a1.6 1.6 0 0 0 1.6-1.6L17.5 7"/><path d="M10.2 11v5.6M13.8 11v5.6"/>',
 'eye': '<path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6-10-6-10-6z"/><circle cx="12" cy="12" r="2.6"/>',
 'clock': '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
 'home': '<path d="M4 11l8-7 8 7v8a1 1 0 0 1-1 1h-4v-6H9v6H5a1 1 0 0 1-1-1z"/>',
 'dots': '<circle cx="6" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="18" cy="12" r="1.6"/>',
 'print': '<path d="M7 8V4h10v4"/><rect x="4" y="8" width="16" height="8" rx="2"/><path d="M7 16h10v4H7z"/>',
 'filter': '<path d="M4 6h16M7 12h10M10 18h4"/>',
 'edit': '<path d="M4 20h4L20 8l-4-4L4 16z"/>',
 'back': '<path d="M15 6l-6 6 6 6"/>',
 'star': '<path d="M12 4l2.2 5 5.3.6-4 3.6 1.1 5.2L12 15.8 7.4 18.4l1.1-5.2-4-3.6 5.3-.6z"/>',
 'phone': '<path d="M6 4h3l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v3a2 2 0 0 1-2.2 2A16 16 0 0 1 4 6.2 2 2 0 0 1 6 4z"/>',
 'building': '<path d="M4 20V6l8-3 8 3v14"/><path d="M9.5 20v-4.5h5V20"/><path d="M8 9h.01M12 9h.01M16 9h.01M8 12.5h.01M12 12.5h.01M16 12.5h.01"/>',
 'chev': '<path d="M6 9.5l6 6 6-6"/>',
 'alert': '<path d="M12 4l8 15H4z"/><path d="M12 10v4M12 17h.01"/>',
 'logout': '<path d="M9 20H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1h4"/><path d="M16 8l4 4-4 4M20 12H9"/>',
 'play': '<path d="M7 5l12 7-12 7z"/>',
 'download': '<path d="M12 4v11M7 11l5 5 5-5"/><path d="M5 20h14"/>',
 'cloud': '<path d="M7 18a4 4 0 0 1 .4-8 5.5 5.5 0 0 1 10.4 1.6A3.5 3.5 0 0 1 17.5 18z"/>',
 'plusbox': '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M12 9v6M9 12h6"/>',
 'scissors': '<circle cx="6" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><path d="M8 8l12 12M20 4L8 16"/>',
 'card': '<rect x="2.5" y="5" width="19" height="14" rx="3"/><circle cx="8" cy="11.2" r="2"/><path d="M5.6 16.2c.6-1.9 4.2-1.9 4.8 0"/><path d="M14.6 10.6h4M14.6 13.6h4"/>',
 'wallet': '<rect x="3" y="6" width="18" height="13" rx="3"/><path d="M3 10h18M16 14.5h2"/>',
 'refresh': '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 5v6h-6"/>',
 'save': '<path d="M5 4h11l3 3v13H5z"/><path d="M8 4v5h7V4M8 15h8"/>',
 'list': '<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/>',
 'sun': '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M19 5l-1.5 1.5M6.5 17.5L5 19"/>',
}

LOGO = Markup('<svg viewBox="0 0 24 24"><path d="M13 2.8c.8 4.1 1.6 4.9 5.7 5.7-4.1.8-4.9 1.6-5.7 5.7-.8-4.1-1.6-4.9-5.7-5.7 4.1-.8 4.9-1.6 5.7-5.7z"/>'
              '<path d="M6.6 15.4c.35 1.9.75 2.3 2.65 2.65-1.9.35-2.3.75-2.65 2.65-.35-1.9-.75-2.3-2.65-2.65 1.9-.35 2.3-.75 2.65-2.65z"/></svg>')

STATUS = {
    'booked':    ('booked', 'محجوز'),
    'arrived':   ('arrived', 'وصلت'),
    'in_session':('session', 'في الجلسة'),
    'done':      ('done', 'خلصت'),
    'cancelled': ('cancel', 'ملغي'),
    'no_show':   ('cancel', 'لم تحضر'),
    'expired':   ('cancel', 'انتهى بدون تأكيد'),
}

LOGO_SPARK = LOGO


ICON_SIZES = (14, 18, 24)          # المقاسات المعتمدة: صغير / عادي / كبير


def ic(name, size=18, extra=''):
    """أيقونة من المجموعة الموحّدة — أي مقاس بيتقرّب لأقرب مقاس معتمد."""
    try:
        size = int(size or 18)
    except Exception:
        size = 18
    size = min(ICON_SIZES, key=lambda x: (abs(x - size), x))
    return Markup('<svg class="ic" style="width:%dpx;height:%dpx" viewBox="0 0 24 24" %s>%s</svg>'
                  % (size, size, extra, ICONS.get(name, '')))

def badge(status):
    kind, label = STATUS.get(status, ('prog', status))
    return Markup('<span class="badge b-%s"><i></i>%s</span>' % (_esc(kind), _esc(label)))

def statusbar():
    return Markup(
      '<div class="statusbar"><div class="num">12:20</div><div class="sb-r">'
      '<svg width="17" height="11" viewBox="0 0 17 11" fill="none"><rect x="0" y="6" width="3" height="5" rx="1" fill="#5C5458"/>'
      '<rect x="4.5" y="4" width="3" height="7" rx="1" fill="#5C5458"/><rect x="9" y="2" width="3" height="9" rx="1" fill="#5C5458"/>'
      '<rect x="13.5" y="0" width="3" height="11" rx="1" fill="#5C5458"/></svg>'
      '<svg width="15" height="11" viewBox="0 0 15 11" fill="none"><path d="M1 4.2a9 9 0 0 1 13 0M3.5 7a6 6 0 0 1 8 0M7.5 9.8l1.2-1.4" stroke="#5C5458" stroke-width="1.3" stroke-linecap="round"/></svg>'
      '<svg width="24" height="11" viewBox="0 0 24 11" fill="none"><rect x="0.5" y="0.5" width="19" height="10" rx="3" stroke="#B9AEB2"/>'
      '<rect x="2" y="2" width="15" height="7" rx="2" fill="#5C5458"/><path d="M21 4v3" stroke="#B9AEB2" stroke-width="1.4" stroke-linecap="round"/></svg>'
      '</div></div>')

def phone_header(brand, sub, avatar, centers=1, bell=True, logout_url=''):
    b = Markup('<div class="iconbtn">%s<span class="dot"></span></div>' % ic('bell', 15)) if bell else Markup('')
    if logout_url:
        b = Markup(str(b) + '<a class="iconbtn" href="%s" title="خروج">%s</a>' % (logout_url, ic('logout', 15)))
    chev = Markup('<span style="display:inline-block;vertical-align:-2px;margin-right:3px;color:var(--rose)">%s</span>' % ic('chev', 11)) if centers > 1 else Markup('')
    return Markup(
      '<div class="hdr"><div class="logo%s">%s</div><div class="hdr-t"><div class="c1">%s%s</div><div class="c2">%s</div></div>'
      '<div class="hdr-acts">%s<div class="ava" style="width:32px;height:32px;border-radius:10px">%s</div></div></div>'
      % (' has-img' if 'brandmark' in str(LOGO) else '', LOGO, _esc(brand), chev, _esc(sub), b, _esc(avatar)))

PHONE_TABS = {
 'manager': [('الرئيسية', 'home', '/dashboard'), ('المواعيد', 'cal', '/appointments'), ('المريضات', 'users', '/patients'), ('المزيد', 'dots', '/settings')],
 'secretary': [('مواعيد اليوم', 'cal', '/today'), ('المريضات', 'users', '/patients'), ('الجلسات', 'file', '/queue'), ('الإشعارات', 'bell', '/messages')],
 'doctor': [('مواعيدي', 'cal', '/doctor'), ('الجلسات', 'file', '/my-sessions'), ('الإشعارات', 'bell', '/doctor'), ('حسابي', 'user', '/me')],
}

def tabbar(role, active):
    out = ''
    for label, icon, href in PHONE_TABS.get(role, []):
        on = ' on' if label == active else ''
        out += '<a class="tb%s" href="%s">%s<span>%s</span></a>' % (on, href, ic(icon, 19), label)
    return Markup('<div class="tabbar">%s</div>' % out)

# ترتيب القائمة الجانبية: كل عنصر لوحده، من غير دمج
NAV = [('لوحة التحكم', 'home', '/dashboard'), ('المواعيد', 'cal', '/appointments'), ('الجلسات', 'file', '/queue'),
       ('المرضى المنقطعين', 'alert', '/lapsed'),
       ('المريضات', 'users', '/patients'), ('الباقات', 'star', '/packages'),
       ('الأطباء', 'user', '/doctors'), ('جداول الأطباء', 'clock', '/schedules'), ('الخدمات والأسعار', 'list', '/services'), ('الأقسام', 'list', '/departments'),
       ('المخزون', 'box', '/inventory'), ('مستحقات الطبيب', 'coin', '/dues'), ('المصاريف', 'wallet', '/expenses'),
       ('العروض والمناسبات', 'gift', '/offers'), ('الإيراد والتقارير', 'chart', '/reports'),
       ('تقييمات المرضى', 'star', '/ratings/dashboard'),
       ('__', 'الإدارة', ''),
       ('الرسائل التلقائية', 'wa', '/messages'), ('المستخدمون والصلاحيات', 'users', '/permissions'),
       ('المرتبات', 'wallet', '/hr'), ('حضور الموظفين', 'clock', '/hr/attendance'),
       ('المراكز', 'building', '/centers'), ('الغرف / القاعات', 'building', '/rooms'),
       ('الإعدادات', 'gear', '/settings')]

NAV_ROLES = {
    'لوحة التحكم': ('manager',),
    'المواعيد': ('manager', 'secretary'),
    'المريضات': ('manager', 'secretary'),
    'المرضى المنقطعين': ('manager', 'secretary'),
    'الباقات': ('manager',),
    'الأطباء': ('manager',),
    'جداول الأطباء': ('manager', 'secretary'),
    'الخدمات والأسعار': ('manager', 'secretary'),
    'الأقسام': ('manager', 'secretary'),
    'الجلسات': ('manager', 'secretary'),
    'المخزون': ('manager',),
    'مستحقات الطبيب': ('manager',),
    'المصاريف': ('manager',),
    'العروض والمناسبات': ('manager', 'secretary'),
    'الإيراد والتقارير': ('manager',),
    'تقييمات المرضى': ('manager',),
    'الرسائل التلقائية': ('manager', 'secretary'),
    'المستخدمون والصلاحيات': ('manager',),
    'حضور الموظفين': ('manager', 'secretary'),
    'المراكز': ('manager',),
    'الغرف / القاعات': ('manager', 'secretary'),
    'الإعدادات': ('manager',),
}


NAV_DOC = [('مواعيدي', 'cal', '/doctor'), ('تسجيل جلسة', 'file', '/session/new'),
           ('جلساتي', 'clock', '/my-sessions'), ('ملفي', 'user', '/doctors/me'),
           ('المريضات', 'users', '/patients'), ('الجلسات', 'file', '/queue')]
NAV_DOC_ROLES = {'المريضات': ('manager', 'secretary'), 'الجلسات': ('manager', 'secretary')}

# كل لينك في القائمة → الموديول اللي بيتحكم في ظهوره
NAV_MODULE = {'/patients': 'patients', '/appointments': 'appointments', '/queue': 'sessions',
              '/today': 'appointments', '/upcoming': 'appointments', '/packages': 'packages',
              '/doctors': 'doctors', '/services': 'services', '/departments': 'departments',
              '/inventory': 'inventory', '/dues': 'dues', '/expenses': 'expenses', '/offers': 'offers',
              '/reports': 'reports', '/ratings/dashboard': 'ratings', '/messages': 'messages',
              '/settings': 'settings', '/permissions': 'users', '/centers': 'centers', '/rooms': 'rooms', '/hr': 'users',
              '/hr/attendance': 'users', '/lapsed': 'patients'}
ALLOWED_MODULES = None


def sidebar(active, user, brand, centers=1, brand_en='Candles Clinics'):
    nav = ''
    role = (user or {}).get('role', '')
    for item in (NAV_DOC if role == 'doctor' else NAV):
        if item[0] == '__':
            nav += '<li class="cap">%s</li>' % item[1]
            continue
        label, icon, href = item
        if href == '/doctors/me':
            href = '/doctors/%s' % ((user or {}).get('doctor_id') or 0)
        _mod = NAV_MODULE.get(href)
        if _mod:
            # الموديول اللي له صلاحيات: الصلاحية هي الحاكم الوحيد للظهور
            if ALLOWED_MODULES is not None and _mod not in ALLOWED_MODULES:
                continue
        else:
            allowed = (NAV_DOC_ROLES if role == 'doctor' else NAV_ROLES).get(label)
            if allowed and role not in allowed:
                continue
        on = ' on' if label == active else ''
        nav += ('<li class="%s"><a href="%s" title="%s" aria-label="%s" style="display:flex;align-items:center;'
                'gap:10px;color:inherit;text-decoration:none;width:100%%">%s<span class="nlbl">%s</span></a></li>'
                % (on.strip(), href, label, label, ic(icon, 17), label))
    chev = ('<a href="/centers" title="تبديل المركز" style="margin-right:auto;color:var(--rose);display:flex">%s</a>'
            % ic('chev', 13)) if centers > 1 else ''
    return Markup(
      '<aside class="side"><div class="brand"><div class="logo%s" style="width:56px;height:38px">%s</div>'
      '<div style="min-width:0"><div style="font-family:\'Noto Kufi Arabic\';font-size:12px;font-weight:600;line-height:1.5">%s</div>'
      '<div style="font-size:8.5px;color:#948B90;font-weight:400">%s</div></div>%s</div>'
      '<ul class="nav">%s</ul>'
      '<div class="user" style="margin-top:auto;display:flex;align-items:center;gap:9px;border-top:1px solid var(--line2);padding-top:12px">'
      '<div class="ava">%s</div><div><div style="font-size:11px;font-weight:600">%s</div><div style="font-size:9px;color:var(--muted)">%s</div></div>'
      '</div></aside>'
      % (' has-img' if 'brandmark' in str(LOGO) else '', LOGO, _esc(brand), _esc(brand_en), chev, nav,
         _esc(user['ini']), _esc(user['name']), _esc(user['role_ar'])))

def topbar(title, date_ar, name, alerts=0):
    """هيدر الصفحة: العنوان والتاريخ في ناحية، وكل الأيقونات في صف واحد في الناحية التانية."""
    return Markup(
      '<div class="top">'
      '<div class="ttl"><div class="pg">%s</div><div class="dt num">%s</div></div>'
      '<div class="acts">'
      '<form class="search" method="get" action="/search" style="margin:0">%s'
      '<input name="q" placeholder="بحث عن مريضة أو موعد" style="border:0;background:none;outline:none;font-family:Cairo;font-size:11px;width:100%%;color:inherit"></form>'
      '<div class="uname" title="%s">%s</div>'
      '<a class="iconbtn" href="/alerts" title="التنبيهات">%s%s</a>'
      '<a class="iconbtn" href="/logout" title="خروج">%s</a>'
      '<button type="button" class="burger" id="navToggle" aria-label="القائمة">%s</button>'
      '</div></div>'
      % (_esc(str(title)), _esc(str(date_ar)), ic('search', 14),
         _esc(str(name)), _esc(str(name)),
         ic('bell', 15), ('<span class="dotn">%d</span>' % alerts) if alerts else '',
         ic('logout', 15), ic('list', 18)))

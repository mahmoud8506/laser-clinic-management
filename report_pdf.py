# -*- coding: utf-8 -*-
"""تقرير آخر اليوم: ملف PDF جاهز للطباعة (عربي RTL بخط Cairo) + ملف CSV يفتح في Excel."""
import os
import io
import csv
import math
import datetime

try:
    from fpdf import FPDF
    from fpdf.fonts import FontFace
    from fpdf.enums import TableCellFillMode
    PDF_OK = True
    PDF_ERROR = ''
except Exception as _e:      # المكتبة مش متسطبة — التطبيق يشتغل عادي والـPDF بس هو اللي بيقول
    FPDF = FontFace = TableCellFillMode = None
    PDF_OK = False
    PDF_ERROR = str(_e) or type(_e).__name__


class PdfUnavailable(Exception):
    pass

import db as DB

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIR = os.path.join(HERE, 'static', 'fonts')
LOGO_DIR = os.path.join(HERE, 'static', 'logo')

W = 182.0                      # عرض المساحة القابلة للطباعة (مم)
BRAND = (180, 120, 138)
BRAND_D = (142, 85, 103)
HEAD_BG = (247, 233, 236)
ZEBRA = (252, 248, 246)
LINE = (231, 217, 211)
INK = (58, 47, 43)
MUTED = (138, 123, 116)
GOLD = (211, 152, 40)
GOLD_L = (235, 226, 210)
GREEN = (74, 133, 100)
RED = (185, 82, 82)


def _fmt(n):
    try:
        n = float(n or 0)
    except Exception:
        return '0'
    if abs(n - round(n)) < 0.005:
        return '{:,}'.format(int(round(n)))
    return '{:,.2f}'.format(n)


def _stamp_now():
    """ختم وقت الطباعة بالعربي: «31 ديسمبر 2026 — 11:39 م»."""
    d = datetime.datetime.now()
    h = d.hour % 12 or 12
    suf = 'ص' if d.hour < 12 else 'م'
    return '%d %s %d — %d:%02d %s' % (d.day, DB.MONTHS[d.month - 1], d.year, h, d.minute, suf)


def _ar_dt(ts):
    """وقت من قاعدة البيانات (ISO) بالعربي: «31 ديسمبر 2026 — 9:20 ص»."""
    t = str(ts or '').strip()
    if not t:
        return '—'
    try:
        d = datetime.datetime.fromisoformat(t.replace('Z', '')[:19])
    except Exception:
        try:
            d = datetime.datetime.combine(datetime.date.fromisoformat(t[:10]), datetime.time())
        except Exception:
            return t
    h = d.hour % 12 or 12
    suf = 'ص' if d.hour < 12 else 'م'
    if (d.hour, d.minute) == (0, 0):
        return '%d %s %d' % (d.day, DB.MONTHS[d.month - 1], d.year)
    return '%d %s %d — %d:%02d %s' % (d.day, DB.MONTHS[d.month - 1], d.year, h, d.minute, suf)


def _clip(text, n=58):
    """يقص النص لسطرين بالكتير في جدول الطباعة."""
    t = ' '.join(str(text or '').split())
    return t if len(t) <= n else t[:n - 1].rstrip() + '…'


def _logo_path(logo_path):
    for p in ([logo_path] if logo_path else []) + [os.path.join(LOGO_DIR, 'default.png')]:
        if p and os.path.exists(p):
            return p
    return None


class _Rep(FPDF if PDF_OK else object):
    def __init__(self, meta):
        FPDF.__init__(self, orientation='P', unit='mm', format='A4')
        self.meta = meta
        self.set_margins(14, 12, 14)
        self.set_auto_page_break(True, 18)
        self.alias_nb_pages()
        self.add_font('Cairo', '', os.path.join(FONT_DIR, 'Cairo-Regular.ttf'))
        self.add_font('Cairo', 'B', os.path.join(FONT_DIR, 'Cairo-Bold.ttf'))
        self.set_font('Cairo', '', 9)
        self.set_text_shaping(True)
        self.set_line_width(0.3)

    # ---------- الترويسة والتذييل ----------
    def header(self):
        if self.page_no() == 1:
            lg = self.meta.get('logo')
            if lg:
                try:
                    self.image(lg, x=196 - 27, y=11, w=27)
                except Exception:
                    pass
            self.set_text_color(*INK)
            self.set_font('Cairo', 'B', 17)
            self.set_xy(14, 11.5)
            self.cell(150, 8, self.meta['center'], align='R')
            self.set_text_color(*BRAND_D)
            self.set_font('Cairo', 'B', 11)
            self.set_xy(14, 21)
            self.cell(150, 6, self.meta.get('title', 'تقرير آخر اليوم'), align='R')
            self.set_text_color(*MUTED)
            self.set_font('Cairo', '', 9.5)
            self.set_xy(14, 27.5)
            self.cell(150, 5, self.meta['day'], align='R')
            self.set_fill_color(*BRAND)
            self.rect(14, 35, W, 1.6, style='F')
            self.set_y(40)
        else:
            self.set_text_color(*INK)
            self.set_font('Cairo', 'B', 9.5)
            self.set_xy(14, 9)
            self.cell(120, 5, self.meta['center'], align='R')
            self.set_text_color(*MUTED)
            self.set_font('Cairo', '', 8.5)
            self.set_xy(14, 9)
            self.cell(W, 5, self.meta.get('title', 'تقرير آخر اليوم') + ' · ' + self.meta['day'], align='L')
            self.set_draw_color(*LINE)
            self.line(14, 15.4, 14 + W, 15.4)
            self.set_y(19.5)

    def footer(self):
        if getattr(self, '_no_footer', False):
            return
        y = 297 - 13
        self.set_draw_color(*LINE)
        self.line(14, y, 14 + W, y)
        self.set_text_color(*MUTED)
        self.set_font('Cairo', '', 7.5)
        self.set_xy(14, y + 1.5)
        self.cell(W * 0.62, 4, self.meta.get('footer') or self.meta['stamp'], align='R')
        self.set_font('Cairo', 'B', 7.5)
        self.cell(W * 0.38, 4, '%d / {nb}' % self.page_no(), align='L')


# ---------- عناصر مساعدة ----------
def _per(d):
    """هل التقرير لفترة (مش يوم واحد)؟"""
    try:
        return bool(d.get('range_end')) and d.get('range_end') != (
            (datetime.date.fromisoformat(d['range_start']) + datetime.timedelta(days=1)).isoformat()
            if d.get('range_start') else None)
    except Exception:
        return bool(d.get('range_end'))


def _per_word(d, day_word='اليوم', per_word='الفترة'):
    return per_word if _per(d) else day_word


def _sec(pdf, title):
    if pdf.get_y() > 232:
        pdf.add_page()
    y = pdf.get_y()
    pdf.set_fill_color(*BRAND)
    pdf.rect(14, y, W, 7.4, style='F', round_corners=True, corner_radius=1.6)
    pdf.set_font('Cairo', 'B', 9.8)
    pdf.set_text_color(255, 255, 255)
    pdf.set_xy(16.5, y + 1.2)
    pdf.cell(W - 5, 5, title, align='R')
    pdf.set_y(y + 9.8)


def _none(pdf, text):
    pdf.set_font('Cairo', '', 8.2)
    pdf.set_text_color(*MUTED)
    y = pdf.get_y()
    pdf.set_xy(16, y)
    pdf.cell(W - 4, 6, str(text or ''), align='R')
    pdf.set_y(y + 10)


def _tbl(pdf, header, rows, widths, aligns=None, total_rows=0, size=8.2, lh=5.6, pad=(1.5, 2.6)):
    aligns = aligns or ['RIGHT'] * len(header)
    head = FontFace(emphasis='BOLD', size_pt=size, color=BRAND_D, fill_color=HEAD_BG)
    pdf.set_draw_color(*LINE)
    pdf.set_text_color(*INK)
    pdf.set_fill_color(*ZEBRA)
    has_head = bool(header)
    with pdf.table(col_widths=tuple(widths[::-1]), text_align=tuple(aligns[::-1]),
                   headings_style=head, line_height=lh, first_row_as_headings=has_head,
                   borders_layout='HORIZONTAL_LINES', cell_fill_color=ZEBRA,
                   cell_fill_mode=TableCellFillMode.EVEN_ROWS, padding=pad) as t:
        if has_head:
            hr = t.row()
            for c in list(header)[::-1]:
                hr.cell('' if c is None else str(c))
        for i, row in enumerate(rows):
            r = t.row()
            is_total = bool(total_rows) and i >= len(rows) - total_rows
            st = FontFace(emphasis='BOLD', fill_color=HEAD_BG, size_pt=size) if is_total else FontFace(size_pt=size)
            for c in row[::-1]:
                r.cell('' if c is None else str(c), style=st)
    pdf.set_y(pdf.get_y() + 1.6)


def _star_pts(cx, cy, r):
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rad = r if i % 2 == 0 else r * 0.44
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    return pts


def _stars(pdf, x, y, score, size=1.6):
    """يرسم ٥ نجوم من اليسار لليمين عند (x,y)."""
    n = int(round(score or 0))
    for i in range(5):
        cx = x + size + i * size * 2.35
        if i < n:
            pdf.set_fill_color(*GOLD)
        else:
            pdf.set_fill_color(*GOLD_L)
        pdf.polygon(_star_pts(cx, y, size), style='F')


def _kpis(pdf, cards, cur):
    gap = 2.6
    n = max(1, len(cards))
    cw = (W - gap * (n - 1)) / float(n)
    y = pdf.get_y()
    for i, (label, val, unit) in enumerate(cards):
        x = 14 + W - cw - i * (cw + gap)
        pdf.set_fill_color(255, 255, 255)
        pdf.set_draw_color(*LINE)
        pdf.rect(x, y, cw, 19, style='DF', round_corners=True, corner_radius=2.2)
        pdf.set_fill_color(*BRAND)
        pdf.rect(x, y, cw, 1.4, style='F', round_corners=True, corner_radius=0.7)
        pdf.set_font('Cairo', '', 7.4)
        pdf.set_text_color(*MUTED)
        pdf.set_xy(x + 1.5, y + 3.2)
        pdf.cell(cw - 3, 4, label, align='R')
        _vs = 11.6
        if len(str(val)) > 13:
            _vs = 9.4
        if len(str(val)) > 22:
            _vs = 8.2
        pdf.set_font('Cairo', 'B', _vs)
        pdf.set_text_color(*INK)
        pdf.set_xy(x + 1.5, y + 8)
        pdf.cell(cw - 3, 6.5, val, align='R')
        if unit:
            pdf.set_font('Cairo', '', 6.8)
            pdf.set_text_color(*MUTED)
            pdf.set_xy(x + 1.5, y + 14)
            pdf.cell(cw - 3, 3.6, unit, align='R')
    pdf.set_y(y + 24)


def _money_section(pdf, d, cur):
    def m(v):
        return '%s %s' % (_fmt(v), cur)

    _sec(pdf, 'الفلوس في ' + ('الفترة' if _per(d) else 'آخر اليوم'))
    _tbl(pdf, ['البند', 'القيمة'], [
        ['إجمالي الإيراد (بعد الخصم)', m(d['gross'])],
        ['المحصّل فعليًا', m(d['collected'])],
        ['قيمة مواعيد مفتوحة في الفترة (لسه ماتنفذتش)', m(d['remaining'])],
        ['تكلفة المستهلكات المصروفة', '− ' + m(d['cost'])],
        ['مستحقات الأطباء', '− ' + m(d['dues_day_total'])],
        ['مصاريف الفترة', '− ' + m(d.get('expenses_total') or 0)],
        ['صافي الإيراد بعد المستهلكات والمستحقات والمصاريف', m(d['net_rev'])],
    ], [W - 60, 60], ['RIGHT', 'LEFT'], total_rows=1)
    pdf.set_fill_color(*ZEBRA)
    y = pdf.get_y() + 1.5
    pdf.rect(14, y, W, 8, style='F', round_corners=True, corner_radius=1.6)
    pdf.set_font('Cairo', '', 8)
    pdf.set_text_color(*MUTED)
    pdf.set_xy(16, y + 1.6)
    pdf.cell(W - 4, 5, 'الحساب: %s − %s − %s − %s = %s' %
             (m(d['gross']), m(d['cost']), m(d['dues_day_total']),
              m(d.get('expenses_total') or 0), m(d['net_rev'])), align='R')
    pdf.set_y(y + 11)


def _dues_section(pdf, d, cur):
    def m(v):
        return '%s %s' % (_fmt(v), cur)
    _sec(pdf, 'مستحقات الأطباء')
    if not d['dues_day']:
        _none(pdf, 'مفيش مستحقات مسجلة اليوم.')
        return
    mm = {x['name']: x['due'] for x in d['dues_month']}
    rows = [[r['name'], m(r['due']), m(mm.get(r['name'], 0)), r['method']] for r in d['dues_day']]
    rows.append(['إجمالي ' + _per_word(d), m(d['dues_day_total']), m(d['dues_total']), ''])
    _tbl(pdf, ['الطبيب', 'مستحق ' + _per_word(d), 'مستحق الشهر', 'طريقة الحساب'], rows,
         [W - 132, 40, 40, 52], ['RIGHT', 'LEFT', 'LEFT', 'RIGHT'], total_rows=1)


def _activity(pdf, d):
    _sec(pdf, 'نشاط ' + _per_word(d))
    _rows = [['حجوزات جديدة', str(d['made'])]]
    for _s in (d.get('sources') or []):
        _rows.append(['حجوزات ' + _s['label'], str(_s['n'])])
    _rows += [
        ['مواعيد مؤكدة', str(d['confirmed'])],
        ['إلغاء', str(d['cancelled'])],
        ['تأجيل', str(d['resched'])],
        ['تأكيدات من لينك المريضة', str(d['confirm_clicks'])],
        ['مواعيد مجتش', str(d['no_show'])],
        ['باقات محتاجة تجديد', str(d['renew'])],
    ]
    _tbl(pdf, ['البند', 'العدد'], _rows, [W - 45, 45], ['RIGHT', 'LEFT'])


def _logins(pdf, d):
    _sec(pdf, 'تسجيل الدخول')
    if not d['logins']:
        _none(pdf, 'مفيش تسجيل دخول مسجل اليوم.')
        return
    _roles = {'manager': 'مدير', 'secretary': 'سكرتيرة', 'doctor': 'طبيب/طبيبة'}
    _tbl(pdf, ['المستخدم', 'الدور', 'الوقت'],
         [[r['user_name'], _roles.get(r['role'], r['role'] or ''), r['ts'][11:16]] for r in d['logins']],
         [W - 92, 52, 40], ['RIGHT', 'RIGHT', 'CENTER'])


def _per_doc(pdf, d, cur):
    def m(v):
        return '%s %s' % (_fmt(v), cur)
    _sec(pdf, 'الجلسات لكل طبيب')
    if not d['per_doc']:
        _none(pdf, 'مفيش جلسات اليوم.')
        return
    rows = [[r['dname'], str(r['n']), m(r['gross'])] for r in d['per_doc']]
    rows.append(['الإجمالي', str(d['sessions']), m(d['gross'])])
    _tbl(pdf, ['الطبيب', 'عدد الجلسات', 'الإيراد'], rows,
         [W - 100, 42, 58], ['RIGHT', 'CENTER', 'LEFT'], total_rows=1)


def _per_svc(pdf, d, cur):
    def m(v):
        return '%s %s' % (_fmt(v), cur)
    _sec(pdf, 'الجلسات لكل خدمة')
    if not d['per_svc']:
        _none(pdf, 'مفيش جلسات اليوم.')
        return
    rows = [[r['sname'], str(r['n']), m(r['gross'])] for r in d['per_svc']]
    rows.append(['الإجمالي', str(d['sessions']), m(d['gross'])])
    _tbl(pdf, ['الخدمة', 'عدد الجلسات', 'الإيراد'], rows,
         [W - 100, 42, 58], ['RIGHT', 'CENTER', 'LEFT'], total_rows=1)


def _consumables(pdf, d, cur):
    def m(v):
        return '%s %s' % (_fmt(v), cur)
    _sec(pdf, 'المستهلكات المصروفة')
    if not d['cons_used']:
        _none(pdf, 'مفيش صرف مستهلكات اليوم.')
        return
    rows = [[r['name'], _fmt(r['qty']), r['unit'], m(r['cost'])] for r in d['cons_used']]
    rows.append(['الإجمالي', '', '', m(d['cost'])])
    _tbl(pdf, ['الصنف', 'الكمية', 'الوحدة', 'التكلفة'], rows,
         [W - 122, 36, 32, 54], ['RIGHT', 'CENTER', 'CENTER', 'LEFT'], total_rows=1)


def _stock(pdf, d):
    _sec(pdf, 'تنبيهات المخزون')
    if d['stock_out']:
        pdf.set_font('Cairo', 'B', 8.4)
        pdf.set_text_color(*RED)
        pdf.set_x(16)
        pdf.cell(W - 2, 6, 'أصناف خلصت خلاص (%d)' % len(d['stock_out']), align='R')
        pdf.set_y(pdf.get_y() + 6.5)
        _tbl(pdf, ['الصنف', 'الوحدة', 'الحد الأدنى'],
             [[r['name'], r['unit'], _fmt(r['min_qty'])] for r in d['stock_out']],
             [W - 90, 45, 45], ['RIGHT', 'CENTER', 'CENTER'], lh=5.6)
        pdf.set_y(pdf.get_y() + 2)
    if d['stock_low']:
        pdf.set_font('Cairo', 'B', 8.4)
        pdf.set_text_color(*BRAND_D)
        pdf.set_x(16)
        pdf.cell(W - 2, 6, 'أصناف عند الحد الأدنى (%d)' % len(d['stock_low']), align='R')
        pdf.set_y(pdf.get_y() + 6.5)
        _tbl(pdf, ['الصنف', 'المتاح', 'الحد الأدنى', 'الوحدة'],
             [[r['name'], _fmt(r['qty']), _fmt(r['min_qty']), r['unit']] for r in d['stock_low']],
             [W - 118, 36, 40, 42], ['RIGHT', 'CENTER', 'CENTER', 'CENTER'], lh=5.6)
        pdf.set_y(pdf.get_y() + 2)
    if not d['stock_out'] and not d['stock_low']:
        _none(pdf, 'كل الأصناف فوق الحد الأدنى.')


def _stock_alert_sec(pdf, d):
    """قسم تنبيهات المخزون — الأصناف اللي وصلت حد التنبيه."""
    _sec(pdf, 'تنبيهات المخزون')
    rows = d.get('stock_alert_rows') or []
    if not rows:
        _none(pdf, 'مفيش أصناف تحت حد التنبيه.')
        return
    body = []
    for c in rows:
        lm = _ar_dt(c['last_move'])
        body.append([c['name'], '%s %s' % (_fmt(c['qty']), c['unit'] or ''),
                     '%s %s' % (_fmt(c['min_qty']), c['unit'] or ''), lm[:16]])
    _tbl(pdf, ['الصنف', 'الكمية الحالية', 'حد التنبيه', 'آخر حركة'], body,
         [W - 120, 40, 40, 40], ['RIGHT', 'LEFT', 'LEFT', 'LEFT'], size=8.2)


def _perf(pdf, d, cur):
    def m(v):
        return '%s %s' % (_fmt(v), cur)
    _sec(pdf, 'أداء الأطباء')
    if not d['perf']:
        _none(pdf, 'مفيش بيانات أداء.')
        return
    _tbl(pdf, ['الطبيب', 'جلسات', 'الإيراد', 'مجتش', 'التقييم'],
         [[p['name'], str(p['sessions']), m(p['gross']), str(p['noshow']),
           ('%s/5' % p['rating']) if p['rating'] else '—'] for p in d['perf']],
         [W - 138, 28, 52, 28, 30], ['RIGHT', 'CENTER', 'LEFT', 'CENTER', 'CENTER'])


def _tomorrow(pdf, d):
    _sec(pdf, 'مواعيد ' + ('بكرة' if not _per(d) else 'اليوم اللي بعد الفترة'))
    _tbl(pdf, ['البند', 'العدد'], [
        ['إجمالي المواعيد', str(len(d['tmr_rows']))],
        ['مؤكدة', str(d['tmr_conf'])],
        ['لسه مش مؤكدة', str(len(d['tmr_unconf']))],
    ], [W - 45, 45], ['RIGHT', 'LEFT'], lh=5.6)
    pdf.set_y(pdf.get_y() + 2)
    if d['tmr_rows']:
        rows = [[r['time'], r['pname'], r['sname'], r['dname'],
                 'مؤكد' if r['confirmed'] else 'غير مؤكد'] for r in d['tmr_rows']]
        _tbl(pdf, ['الوقت', 'المريضة', 'الخدمة', 'الطبيب', 'الحالة'], rows,
             [22, W - 140, 52, 42, 24], ['CENTER', 'RIGHT', 'RIGHT', 'RIGHT', 'CENTER'], lh=5.6)
        pdf.set_y(pdf.get_y() + 2)
    if d['tmr_unconf']:
        pdf.set_font('Cairo', 'B', 8.4)
        pdf.set_text_color(*RED)
        pdf.set_x(16)
        pdf.cell(W - 2, 6, 'مواعيد محتاجة تأكيد (%d)' % len(d['tmr_unconf']), align='R')
        pdf.set_y(pdf.get_y() + 6.5)
        _tbl(pdf, ['الوقت', 'المريضة', 'التليفون', 'الخدمة', 'الطبيب'],
             [[r['time'], r['pname'], r['pphone'] or '—', r['sname'], r['dname']]
              for r in d['tmr_unconf']],
             [20, W - 150, 36, 50, 44], ['CENTER', 'RIGHT', 'CENTER', 'RIGHT', 'RIGHT'], lh=5.6)
    elif not d['tmr_rows']:
        _none(pdf, 'مفيش مواعيد في اليوم ده.')


def _ratings(pdf, d):
    _sec(pdf, 'تقييمات ' + _per_word(d) + ' (%d)' % len(d['ratings']))
    if not d['ratings']:
        _none(pdf, 'مفيش تقييمات اليوم.')
        return
    y = pdf.get_y()
    pdf.set_font('Cairo', '', 8.6)
    pdf.set_text_color(*MUTED)
    pdf.set_xy(52, y)
    pdf.cell(W - 38, 6, 'المتوسط العام %s من 5' % d['avg_rating'], align='R')
    _stars(pdf, 18, y + 3, d['avg_rating'], 1.9)
    pdf.set_y(y + 8)
    for i, r in enumerate(d['ratings']):
        y = pdf.get_y()
        has_note = bool(r['note'])
        h = 13.4 if has_note else 9.0
        if y + h > 276:
            pdf.add_page()
            y = pdf.get_y()
        if i % 2 == 0:
            pdf.set_fill_color(*ZEBRA)
            pdf.rect(14, y, W, h, style='F')
        avg = (r['r_session'] + r['r_staff'] + r['r_place'] + r['r_treatment']) / 4.0
        pdf.set_font('Cairo', 'B', 8.6)
        pdf.set_text_color(*INK)
        pdf.set_xy(60, y + 1.0)
        pdf.cell(W - 46, 4.6, r['pname'], align='R')
        pdf.set_font('Cairo', '', 7.6)
        pdf.set_text_color(*MUTED)
        pdf.set_xy(60, y + 5.6)
        pdf.cell(W - 46, 4.0, 'جلسة %d · طاقم %d · مكان %d · معاملة %d' %
                 (r['r_session'], r['r_staff'], r['r_place'], r['r_treatment']), align='R')
        if has_note:
            pdf.set_font('Cairo', '', 7.4)
            pdf.set_text_color(*INK)
            pdf.set_xy(16, y + 9.4)
            pdf.cell(W - 2, 4.0, 'ملاحظة: ' + r['note'], align='R')
        _stars(pdf, 18, y + 4.6, avg, 1.55)
        pdf.set_y(y + h)
    pdf.set_y(pdf.get_y() + 2)


def _profit_section(pdf, d, cur):
    def m(v):
        return '%s %s' % (_fmt(v), cur)
    _sec(pdf, 'الأرباح')
    rows = [
        ['إجمالي الإيراد (بالجلسات + المواعيد المفتوحة)', m(d.get('total_rev', d['gross']))],
        ['المحصّل من الجلسات المغلقة', m(d['collected'])],
        ['المتبقي على المريضات', m(d['remaining'])],
        ['المستهلكات', m(d['cost'])],
        ['مستحقات الأطباء', m(d['dues_day_total'])],
        ['المصاريف الأخرى', m(d.get('expenses_total', 0))],
        ['الصافي بعد المستحقات والمصاريف', m(d['net_rev'])],
        ['عدد الجلسات', str(d['sessions'])],
        ['عدد الخدمات', str(len(d.get('per_svc') or []))],
    ]
    _tbl(pdf, ['البند', 'القيمة'], rows, [W - 70, 70], ['RIGHT', 'LEFT'], size=8.4)


def _cats_section(pdf, d, cur):
    def m(v):
        return '%s %s' % (_fmt(v), cur)
    cats = d.get('cats') or []
    _sec(pdf, 'تفصيل الأقسام')
    if not cats:
        _none(pdf, 'مفيش جلسات في الفترة.')
        return
    def mg(rev, cost):
        return ('%d%%' % round(100.0 * (rev - cost) / rev)) if rev else '—'
    rows = [[c['cat'] or '—', str(c['n']), m(c['rev']), m(c['cost']), m(c['rev'] - c['cost']),
             mg(c['rev'], c['cost'])] for c in cats]
    rows.append(['الإجمالي', str(d['sessions']), m(d['gross']), m(d['cost']), m(d['gross'] - d['cost']),
                 mg(d['gross'], d['cost'])])
    _tbl(pdf, ['القسم', 'خدمات', 'الإيراد', 'المستهلكات', 'الصافي', 'هامش'], rows,
         [W - 165, 22, 38, 38, 38, 29], ['RIGHT', 'CENTER', 'LEFT', 'LEFT', 'LEFT', 'CENTER'], total_rows=1)


def _expenses_section(pdf, d, cur):
    def m(v):
        return '%s %s' % (_fmt(v), cur)
    cats = d.get('exp_cats') or []
    _sec(pdf, 'المصاريف الأخرى')
    if not cats:
        _none(pdf, 'مفيش مصاريف مسجلة في الفترة.')
        return
    rows = [[c['cat'] or '—', str(c['n']), m(c['v'])] for c in cats]
    rows.append(['الإجمالي', str(d.get('expenses_n', 0)), m(d.get('expenses_total', 0))])
    _tbl(pdf, ['الفئة', 'عدد', 'المبلغ'], rows, [W - 90, 26, 64], ['RIGHT', 'CENTER', 'LEFT'], total_rows=1)


def _compare_range(pdf, d, cur):
    p = d['prev']
    _sec(pdf, 'مقارنة بالفترة السابقة (%s)' % d.get('prev_label', ''))
    rows = [
        _cmp_row('الإيراد', d['gross'], p['gross'], cur, True),
        _cmp_row('عدد الجلسات', d['sessions'], p['sessions'], cur),
        _cmp_row('المستهلكات', d['cost'], p['cost'], cur, True),
        _cmp_row('مستحقات الأطباء', d['dues_total'], p['dues_total'], cur, True),
        _cmp_row('المصاريف الأخرى', d.get('expenses_total', 0), p.get('expenses', 0), cur, True),
        _cmp_row('صافي الإيراد', d['net_rev'], p['net_rev'], cur, True),
        _cmp_row('مجتش + إلغاء', d['no_show'] + d['cancelled'], p['noshow'], cur),
        _cmp_row('متوسط التقييم', d['avg_rating'], p['avg_rating'], cur),
    ]
    _tbl(pdf, ['البند', 'الفترة', 'الفترة السابقة', 'الفرق'], rows,
         [W - 108, 44, 44, 20], ['RIGHT', 'LEFT', 'LEFT', 'CENTER'])

def _charts_first(pdf, d, cur):
    """الصفحة الأولى: رسوم أعمدة بعرض الصفحة، لكل رسم عنوانه. بترجع True لو اترسمت."""
    try:
        import charts as CH
    except Exception:
        return False
    if not getattr(CH, 'TEXT_OK', False):
        return False
    CW, CH_H = 900, 200          # نسبة العرض للارتفاع — 182مم × 40مم على الورق
    blocks = []
    days = d.get('days') or []
    if days:
        labs = [x['label'] for x in days]
        blocks.append(('الإيراد اليومي', CH.bars(labs, [x['rev'] for x in days], w=CW, h=CH_H, unit=cur, money=True)))
        blocks.append(('عدد الجلسات في اليوم',
                       CH.bars(labs, [x['n'] for x in days], w=CW, h=CH_H, color=BRAND_D)))
    cats = []
    for _c in (d.get('cats') or []):
        try:
            _r = dict(_c)
        except Exception:
            continue
        if (_r.get('rev') or 0) > 0:
            cats.append(_r)
    cats = cats[:6]
    if cats:
        blocks.append(('الإيراد حسب القسم',
                       CH.bars([c.get('cat') or 'بدون قسم' for c in cats],
                               [c['rev'] for c in cats], w=CW, h=CH_H, unit=cur, money=True)))
    blocks.append(('الإيراد والتكاليف',
                   CH.bars(['الإيراد', 'المستهلكات', 'المستحقات', 'المصاريف'],
                           [d['gross'], d['cost'], d['dues_day_total'], d.get('expenses_total') or 0],
                           w=CW, h=CH_H, color=BRAND, money=True)))
    if not blocks:
        return False
    ih = W * CH_H / float(CW)
    y = pdf.get_y()
    for t, blob in blocks[:4]:
        pdf.set_fill_color(*HEAD_BG)
        pdf.rect(14, y, W, 6.6, style='F', round_corners=True, corner_radius=1.4)
        pdf.set_font('Cairo', 'B', 9)
        pdf.set_text_color(*BRAND_D)
        pdf.set_xy(16, y + 1.2)
        pdf.cell(W - 4, 4.6, t, align='R')
        try:
            pdf.image(io.BytesIO(blob), x=14, y=y + 7.2, w=W)
        except Exception:
            pass
        y += 7.2 + ih + 4.2
    pdf.set_y(y)
    return True


def build(d, center_name='', currency='ج.م', day_label='', logo_path=None, stamp='', title='تقرير آخر اليوم',
          sessions_label='جلسات اليوم', profit=False, charts_first=False):
    """يرجع بايتات PDF لتقرير اليوم."""
    if not PDF_OK:
        raise PdfUnavailable('مكتبة توليد PDF مش متسطبة (%s) — شغّلي start.bat عشان تتسطب من مجلد wheels'
                             % PDF_ERROR)
    meta = {'center': center_name or '',
            'day': day_label or d.get('day', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': title}
    pdf = _Rep(meta)
    cur = currency or ''
    pdf.add_page()
    _kpis(pdf, [
        (sessions_label, str(d['sessions']), ''),
        ('الإيراد', _fmt(d['gross']), cur),
        ('المحصّل', _fmt(d['collected']), cur),
        ('المتبقي', _fmt(d['remaining']), cur),
        ('مجتش + إلغاء', str(d['no_show'] + d['cancelled']), ''),
        ('متوسط التقييم', ('%s/5' % d['avg_rating']) if d['avg_rating'] else '—', ''),
    ], cur)
    if charts_first and _charts_first(pdf, d, cur):
        pdf.add_page()
    _money_section(pdf, d, cur)
    if profit:
        _profit_section(pdf, d, cur)
        _cats_section(pdf, d, cur)
        _expenses_section(pdf, d, cur)
        if d.get('prev'):
            _compare_range(pdf, d, cur)
    _activity(pdf, d)
    _logins(pdf, d)
    _per_doc(pdf, d, cur)
    _per_svc(pdf, d, cur)
    _consumables(pdf, d, cur)
    _stock_alert_sec(pdf, d)
    _dues_section(pdf, d, cur)
    _perf(pdf, d, cur)
    _tomorrow(pdf, d)
    _ratings(pdf, d)
    # الرسوم البيانية بعد الجداول
    imgs = {} if charts_first else (d.get('charts') or {})
    if not imgs and d.get('charts_note') and not charts_first:
        _sec(pdf, 'رسوم بيانية')
        _none(pdf, d.get('charts_note'))
    if imgs:
        if pdf.get_y() > 150:
            pdf.add_page()
        _sec(pdf, 'رسوم بيانية')
        for key, px_h in (('rev', 360), ('docs', 360), ('bad', 360), ('rating', 330)):
            if key not in imgs:
                continue
            ih = W * px_h / 900.0
            y = pdf.get_y()
            if y + ih + 4 > 280:
                pdf.add_page()
                y = pdf.get_y()
            try:
                pdf.image(io.BytesIO(imgs[key]), x=14, y=y, w=W)
                pdf.set_y(y + ih + 3)
            except Exception:
                pass
    pdf.set_font('Cairo', '', 7.8)
    pdf.set_text_color(*MUTED)
    pdf.set_x(16)
    pdf.cell(W - 2, 6, '— تقرير تلقائي من نظام %s' % (center_name or ''), align='R')
    return bytes(pdf.output())


def build_csv(d, center_name='', currency='ج.م', day_label=''):
    """CSV بترميز UTF-8 مع BOM — صف لكل سجل، بيفتح عربي صح في Excel."""
    cur = currency or ''
    day = d.get('day', '')
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator='\r\n')
    w.writerow(['القسم', 'البند', 'القيمة', 'الوحدة', 'تفاصيل', 'التاريخ'])

    def row(sec, item, val='', unit='', detail=''):
        w.writerow([sec, item, val, unit, detail, day])

    row('التقرير', 'المركز', center_name, '', day_label)
    # الإجماليات
    row('الإجماليات', 'الجلسات المنفذة', d['sessions'])
    row('الإجماليات', 'إجمالي الإيراد', _fmt(d['gross']), cur)
    row('الإجماليات', 'المحصّل', _fmt(d['collected']), cur)
    row('الإجماليات', 'المتبقي', _fmt(d['remaining']), cur)
    row('الإجماليات', 'تكلفة المستهلكات', _fmt(d['cost']), cur)
    row('الإجماليات', 'مستحقات الأطباء (اليوم)', _fmt(d['dues_day_total']), cur)
    row('الإجماليات', 'مستحقات الأطباء (الشهر)', _fmt(d['dues_total']), cur)
    row('الإجماليات', 'صافي الإيراد', _fmt(d['net_rev']), cur,
        'الإيراد − المستهلكات − مستحقات الأطباء')
    row('الإجماليات', 'مواعيد مجتش', d['no_show'])
    row('الإجماليات', 'إلغاء', d['cancelled'])
    row('الإجماليات', 'باقات محتاجة تجديد', d['renew'])
    row('الإجماليات', 'متوسط التقييم', d['avg_rating'], 'من 5')
    # إحصائيات
    row('إحصائيات', 'متوسط قيمة الجلسة', _fmt(d.get('avg_ticket', 0)), cur)
    row('إحصائيات', 'أكتر ساعة', (str(d.get('busiest') or '') + ':00') if d.get('busiest') else '—',
        'جلسة', '%s جلسة' % d.get('busiest_n', 0))
    row('إحصائيات', 'أعلى خدمة', (d['top_service']['sname'] if d.get('top_service') else '—'), '',
        '%s جلسة · %s %s' % ((d['top_service']['n'], _fmt(d['top_service']['gross']), cur) if d.get('top_service') else ('', '', '')))
    row('إحصائيات', 'أعلى طبيبة', (d['top_doc']['dname'] if d.get('top_doc') else '—'), '',
        '%s جلسة · %s %s' % ((d['top_doc']['n'], _fmt(d['top_doc']['gross']), cur) if d.get('top_doc') else ('', '', '')))
    # آخر 7 أيام
    for wk in (d.get('week') or []):
        row('آخر 7 أيام', wk['label'], _fmt(wk['rev']), cur,
            '%d جلسة · مجتش %d · إلغاء %d · تقييم %s' % (wk['n'], wk['no_show'], wk['cancelled'], wk['rating'] or '—'))
    # النشاط
    row('نشاط اليوم', 'حجوزات جديدة', d['made'])
    for _s in (d.get('sources') or []):
        row('نشاط اليوم', 'حجوزات ' + _s['label'], _s['n'])
    row('نشاط اليوم', 'مواعيد مؤكدة', d['confirmed'])
    row('نشاط اليوم', 'إلغاء', d['cancelled'])
    row('نشاط اليوم', 'تأجيل', d['resched'])
    row('نشاط اليوم', 'تأكيدات من لينك المريضة', d['confirm_clicks'])
    # الدخول
    for r in d['logins']:
        row('تسجيل الدخول', r['user_name'], r['ts'][11:16], '', r['role'])
    # الأطباء
    for r in d['per_doc']:
        row('الجلسات لكل طبيب', r['dname'], r['n'], 'جلسة', '%s %s' % (_fmt(r['gross']), cur))
    for r in d['per_svc']:
        row('الجلسات لكل خدمة', r['sname'], r['n'], 'جلسة', '%s %s' % (_fmt(r['gross']), cur))
    for r in d['cons_used']:
        row('المستهلكات', r['name'], _fmt(r['qty']), r['unit'], '%s %s' % (_fmt(r['cost']), cur))
    for r in d['stock_out']:
        row('تنبيهات المخزون', r['name'], 'خلص', r['unit'], 'الحد الأدنى %s' % _fmt(r['min_qty']))
    for r in d['stock_low']:
        row('تنبيهات المخزون', r['name'], _fmt(r['qty']), r['unit'],
            'عند الحد الأدنى %s' % _fmt(r['min_qty']))
    mm = {x['name']: x['due'] for x in d['dues_month']}
    for r in d['dues_day']:
        row('مستحقات الأطباء', r['name'], _fmt(r['due']), cur,
            'الشهر %s %s · %s' % (_fmt(mm.get(r['name'], 0)), cur, r['method']))
    for p in d['perf']:
        row('أداء الأطباء', p['name'], p['sessions'], 'جلسة',
            'إيراد %s %s · مجتش %d · تقييم %s' % (_fmt(p['gross']), cur, p['noshow'], p['rating'] or '—'))
    for r in d['tmr_rows']:
        row('مواعيد بكرة', r['pname'], r['time'], '', '%s · %s · %s' %
            (r['sname'], r['dname'], 'مؤكد' if r['confirmed'] else 'غير مؤكد'))
    for r in d['ratings']:
        row('تقييمات', r['pname'], (r['r_session'] + r['r_staff'] + r['r_place'] + r['r_treatment']) / 4.0,
            'من 5', 'جلسة %d · طاقم %d · مكان %d · معاملة %d · %s' %
            (r['r_session'], r['r_staff'], r['r_place'], r['r_treatment'], r['note'] or 'بدون ملاحظة'))
    return buf.getvalue().encode('utf-8-sig')


# ===================== التقرير الشهري =====================
def _cmp_row(label, cur_v, prev_v, cur, money=False):
    if money:
        c, p = '%s %s' % (_fmt(cur_v), cur), '%s %s' % (_fmt(prev_v), cur)
    else:
        c, p = str(cur_v), str(prev_v)
    try:
        if prev_v:
            d = (float(cur_v) - float(prev_v)) / float(prev_v) * 100.0
            diff = '%+.1f%%' % d
        else:
            diff = '—'
    except Exception:
        diff = '—'
    return [label, c, p, diff]


def _compare(pdf, d, cur):
    p = d['prev']
    _sec(pdf, 'مقارنة بالشهر السابق (%s)' % d['prev_label'])
    rows = [
        _cmp_row('الإيراد', d['gross'], p['gross'], cur, True),
        _cmp_row('عدد الجلسات', d['sessions'], p['sessions'], cur),
        _cmp_row('المستهلكات', d['cost'], p['cost'], cur, True),
        _cmp_row('مستحقات الأطباء', d['dues_total'], p['dues_total'], cur, True),
        _cmp_row('صافي الإيراد', d['net_rev'], p['net_rev'], cur, True),
        _cmp_row('مواعيد مجتش + إلغاء', d['no_show'] + d['cancelled'], p['no_show'] + p['cancelled'], cur),
        _cmp_row('متوسط التقييم', d['avg_rating'], p['avg_rating'], cur),
    ]
    _tbl(pdf, ['البند', 'الشهر الحالي', 'الشهر السابق', 'الفرق'], rows,
         [W - 108, 44, 44, 20], ['RIGHT', 'LEFT', 'LEFT', 'CENTER'])


def _month_dues(pdf, d, cur):
    def m(v):
        return '%s %s' % (_fmt(v), cur)
    _sec(pdf, 'مستحقات الأطباء عن الشهر')
    if not d['dues_month']:
        _none(pdf, 'مفيش مستحقات مسجلة.')
        return
    rows = [[r['name'], str(r['sessions']), m(r['gross']), m(r['due']), r['method']]
            for r in d['dues_month'] if r['due'] or r['sessions']]
    if not rows:
        _none(pdf, 'مفيش مستحقات مسجلة.')
        return
    rows.append(['الإجمالي', str(d['sessions']), m(d['gross']), m(d['dues_total']), ''])
    _tbl(pdf, ['الطبيب', 'جلسات', 'الإيراد', 'مستحق الشهر', 'طريقة الحساب'], rows,
         [W - 150, 26, 44, 44, 36], ['RIGHT', 'CENTER', 'LEFT', 'LEFT', 'RIGHT'], total_rows=1)


def build_monthly(d, center_name='', currency='ج.م', month_label='', logo_path=None, stamp=''):
    """يرجع بايتات PDF للتقرير الشهري."""
    if not PDF_OK:
        raise PdfUnavailable('مكتبة توليد PDF مش متسطبة (%s) — شغّلي start.bat عشان تتسطب من مجلد wheels'
                             % PDF_ERROR)
    meta = {'center': center_name or '',
            'title': 'التقرير الشهري',
            'day': month_label or d.get('label', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path)}
    pdf = _Rep(meta)
    cur = currency or ''
    pdf.add_page()
    _kpis(pdf, [
        ('جلسات الشهر', str(d['sessions']), ''),
        ('إيراد الشهر', _fmt(d['gross']), cur),
        ('المحصّل', _fmt(d['gross']), cur),
        ('متبقي (مواعيد مفتوحة)', _fmt(d['open_value']), cur),
        ('مجتش + إلغاء', str(d['no_show'] + d['cancelled']), ''),
        ('متوسط التقييم', ('%s/5' % d['avg_rating']) if d['avg_rating'] else '—', ''),
    ], cur)
    _compare(pdf, d, cur)

    # الفلوس
    _sec(pdf, 'فلوس الشهر')
    _tbl(pdf, ['البند', 'القيمة'], [
        ['إجمالي الإيراد (بعد الخصم)', '%s %s' % (_fmt(d['gross']), cur)],
        ['المحصّل من الجلسات', '%s %s' % (_fmt(d['gross']), cur)],
        ['متبقي في مواعيد مفتوحة (لسه)', '%s %s' % (_fmt(d['open_value']), cur)],
        ['تكلفة المستهلكات المصروفة', '− %s %s' % (_fmt(d['cost']), cur)],
        ['مستحقات الأطباء', '− %s %s' % (_fmt(d['dues_total']), cur)],
        ['صافي إيراد الشهر', '%s %s' % (_fmt(d['net_rev']), cur)],
    ], [W - 62, 62], ['RIGHT', 'LEFT'], total_rows=1)
    pdf.set_fill_color(*ZEBRA)
    y = pdf.get_y() + 1.5
    pdf.rect(14, y, W, 8, style='F', round_corners=True, corner_radius=1.6)
    pdf.set_font('Cairo', '', 8)
    pdf.set_text_color(*MUTED)
    pdf.set_xy(16, y + 1.6)
    pdf.cell(W - 4, 5, 'الحساب: %s − %s − %s = %s %s' %
             (_fmt(d['gross']), _fmt(d['cost']), _fmt(d['dues_total']), _fmt(d['net_rev']), cur), align='R')
    pdf.set_y(y + 11)

    # النشاط
    _sec(pdf, 'نشاط الشهر')
    _tbl(pdf, ['البند', 'العدد'], [
        ['حجوزات جديدة', str(d['made'])],
        ['مواعيد مؤكدة', str(d['confirmed'])],
        ['إلغاء', str(d['cancelled'])],
        ['مواعيد مجتش', str(d['no_show'])],
        ['تأجيل من لينك المريضة', str(d['resched'])],
        ['تأكيدات من لينك المريضة', str(d['confirm_clicks'])],
        ['تسجيل دخول للنظام', str(d['logins_n'])],
        ['باقات محتاجة تجديد (دلوقتي)', str(d['renew'])],
    ], [W - 45, 45], ['RIGHT', 'LEFT'])

    # الجلسات
    _sec(pdf, 'الجلسات لكل طبيب')
    if d['per_doc']:
        rows = [[r['dname'], str(r['n']), '%s %s' % (_fmt(r['gross']), cur)] for r in d['per_doc']]
        rows.append(['الإجمالي', str(d['sessions']), '%s %s' % (_fmt(d['gross']), cur)])
        _tbl(pdf, ['الطبيب', 'عدد الجلسات', 'الإيراد'], rows, [W - 100, 42, 58],
             ['RIGHT', 'CENTER', 'LEFT'], total_rows=1)
    else:
        _none(pdf, 'مفيش جلسات الشهر الحالي.')

    _sec(pdf, 'الجلسات لكل خدمة')
    if d['per_svc']:
        rows = [[r['sname'], str(r['n']), '%s %s' % (_fmt(r['gross']), cur)] for r in d['per_svc']]
        rows.append(['الإجمالي', str(d['sessions']), '%s %s' % (_fmt(d['gross']), cur)])
        _tbl(pdf, ['الخدمة', 'عدد الجلسات', 'الإيراد'], rows, [W - 100, 42, 58],
             ['RIGHT', 'CENTER', 'LEFT'], total_rows=1)
    else:
        _none(pdf, 'مفيش جلسات الشهر الحالي.')

    # المستهلكات
    _sec(pdf, 'استهلاك المستهلكات في الشهر')
    if d['cons_used']:
        rows = [[r['name'], _fmt(r['qty']), r['unit'], '%s %s' % (_fmt(r['cost']), cur)]
                for r in d['cons_used']]
        rows.append(['الإجمالي', '', '', '%s %s' % (_fmt(d['cost']), cur)])
        _tbl(pdf, ['الصنف', 'الكمية', 'الوحدة', 'التكلفة'], rows, [W - 122, 36, 32, 54],
             ['RIGHT', 'CENTER', 'CENTER', 'LEFT'], total_rows=1)
    else:
        _none(pdf, 'مفيش صرف مستهلكات الشهر الحالي.')

    _stock(pdf, d)
    _month_dues(pdf, d, cur)

    # أداء الأطباء
    _sec(pdf, 'أداء الأطباء في الشهر')
    if d['perf']:
        _tbl(pdf, ['الطبيب', 'جلسات', 'الإيراد', 'مجتش', 'التقييم'],
             [[p['name'], str(p['sessions']), '%s %s' % (_fmt(p['gross']), cur), str(p['noshow']),
               ('%s/5' % p['rating']) if p['rating'] else '—'] for p in d['perf']],
             [W - 138, 28, 52, 28, 30], ['RIGHT', 'CENTER', 'LEFT', 'CENTER', 'CENTER'])
    else:
        _none(pdf, 'مفيش بيانات أداء.')

    # التقييمات
    _sec(pdf, 'تقييمات الشهر (%d)' % len(d['ratings']))
    if d['ratings']:
        y = pdf.get_y()
        pdf.set_font('Cairo', '', 8.6)
        pdf.set_text_color(*MUTED)
        pdf.set_xy(52, y)
        pdf.cell(W - 38, 6, 'المتوسط العام %s من 5' % d['avg_rating'], align='R')
        _stars(pdf, 18, y + 3, d['avg_rating'], 1.9)
        pdf.set_y(y + 8)
        for i, r in enumerate(d['ratings']):
            y = pdf.get_y()
            has_note = bool(r['note'])
            h = 13.4 if has_note else 9.0
            if y + h > 276:
                pdf.add_page()
                y = pdf.get_y()
            if i % 2 == 0:
                pdf.set_fill_color(*ZEBRA)
                pdf.rect(14, y, W, h, style='F')
            avg = (r['r_session'] + r['r_staff'] + r['r_place'] + r['r_treatment']) / 4.0
            pdf.set_font('Cairo', 'B', 8.6)
            pdf.set_text_color(*INK)
            pdf.set_xy(60, y + 1.0)
            pdf.cell(W - 46, 4.6, '%s · %s' % (r['pname'], r['created_at'][:10]), align='R')
            pdf.set_font('Cairo', '', 7.6)
            pdf.set_text_color(*MUTED)
            pdf.set_xy(60, y + 5.6)
            pdf.cell(W - 46, 4.0, 'جلسة %d · طاقم %d · مكان %d · معاملة %d' %
                     (r['r_session'], r['r_staff'], r['r_place'], r['r_treatment']), align='R')
            if has_note:
                pdf.set_font('Cairo', '', 7.4)
                pdf.set_text_color(*INK)
                pdf.set_xy(16, y + 9.4)
                pdf.cell(W - 2, 4.0, 'ملاحظة: ' + r['note'], align='R')
            _stars(pdf, 18, y + 4.6, avg, 1.55)
            pdf.set_y(y + h)
    else:
        _none(pdf, 'مفيش تقييمات الشهر الحالي.')

    pdf.set_font('Cairo', '', 7.8)
    pdf.set_text_color(*MUTED)
    pdf.set_x(16)
    pdf.cell(W - 2, 6, '— تقرير تلقائي من نظام %s' % (center_name or ''), align='R')
    return bytes(pdf.output())


def build_csv_monthly(d, center_name='', currency='ج.م', month_label=''):
    cur = currency or ''
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator='\r\n')
    w.writerow(['القسم', 'البند', 'القيمة', 'الوحدة', 'تفاصيل', 'الشهر'])

    def row(sec, item, val='', unit='', detail=''):
        w.writerow([sec, item, val, unit, detail, d.get('month', '')])

    row('التقرير', 'المركز', center_name, '', month_label)
    row('الإجماليات', 'الجلسات', d['sessions'])
    row('الإجماليات', 'إجمالي الإيراد', _fmt(d['gross']), cur)
    row('الإجماليات', 'المتبقي في مواعيد مفتوحة', _fmt(d['open_value']), cur)
    row('الإجماليات', 'تكلفة المستهلكات', _fmt(d['cost']), cur)
    row('الإجماليات', 'مستحقات الأطباء', _fmt(d['dues_total']), cur)
    row('الإجماليات', 'صافي الإيراد', _fmt(d['net_rev']), cur, 'الإيراد − المستهلكات − المستحقات')
    row('الإجماليات', 'متوسط التقييم', d['avg_rating'], 'من 5')
    row('الإجماليات', 'عدد التقييمات', len(d['ratings']))
    p = d['prev']
    for lbl, a, b in (('الإيراد', d['gross'], p['gross']), ('الجلسات', d['sessions'], p['sessions']),
                      ('المستهلكات', d['cost'], p['cost']), ('مستحقات الأطباء', d['dues_total'], p['dues_total']),
                      ('صافي الإيراد', d['net_rev'], p['net_rev']), ('متوسط التقييم', d['avg_rating'], p['avg_rating'])):
        row('مقارنة بالشهر السابق', lbl, _fmt(a), cur, 'الشهر السابق %s' % _fmt(b))
    row('نشاط الشهر', 'حجوزات جديدة', d['made'])
    row('نشاط الشهر', 'مواعيد مؤكدة', d['confirmed'])
    row('نشاط الشهر', 'إلغاء', d['cancelled'])
    row('نشاط الشهر', 'مواعيد مجتش', d['no_show'])
    row('نشاط الشهر', 'تأجيل من لينك المريضة', d['resched'])
    row('نشاط الشهر', 'تأكيدات من لينك المريضة', d['confirm_clicks'])
    row('نشاط الشهر', 'تسجيل دخول', d['logins_n'])
    for r in d['per_doc']:
        row('الجلسات لكل طبيب', r['dname'], r['n'], 'جلسة', '%s %s' % (_fmt(r['gross']), cur))
    for r in d['per_svc']:
        row('الجلسات لكل خدمة', r['sname'], r['n'], 'جلسة', '%s %s' % (_fmt(r['gross']), cur))
    for r in d['cons_used']:
        row('المستهلكات', r['name'], _fmt(r['qty']), r['unit'], '%s %s' % (_fmt(r['cost']), cur))
    for r in d['stock_out']:
        row('تنبيهات المخزون', r['name'], 'خلص', r['unit'], 'الحد الأدنى %s' % _fmt(r['min_qty']))
    for r in d['stock_low']:
        row('تنبيهات المخزون', r['name'], _fmt(r['qty']), r['unit'], 'عند الحد الأدنى %s' % _fmt(r['min_qty']))
    for r in d['dues_month']:
        row('مستحقات الأطباء', r['name'], _fmt(r['due']), cur,
            '%d جلسة · إيراد %s %s · %s' % (r['sessions'], _fmt(r['gross']), cur, r['method']))
    for p2 in d['perf']:
        row('أداء الأطباء', p2['name'], p2['sessions'], 'جلسة',
            'إيراد %s %s · مجتش %d · تقييم %s' % (_fmt(p2['gross']), cur, p2['noshow'], p2['rating'] or '—'))
    for r in d['ratings']:
        row('تقييمات', r['pname'], (r['r_session'] + r['r_staff'] + r['r_place'] + r['r_treatment']) / 4.0,
            'من 5', '%s · جلسة %d · طاقم %d · مكان %d · معاملة %d · %s' %
            (r['created_at'][:10], r['r_session'], r['r_staff'], r['r_place'], r['r_treatment'],
             r['note'] or 'بدون ملاحظة'))
    return buf.getvalue().encode('utf-8-sig')


# ================= فاتورة / كشف حساب / تعليمات بعد الجلسة =================

def _para(pdf, text, size=8.6, lh=5.4):
    pdf.set_font('Cairo', '', size)
    pdf.set_text_color(*INK)
    pdf.set_x(16)
    pdf.multi_cell(W - 4, lh, str(text or ''), align='R')
    pdf.set_y(pdf.get_y() + 1.6)


def _box(pdf, text, size=8.6):
    """بلوك نص متعدد السطور بخلفية فاتحة."""
    y = pdf.get_y()
    pdf.set_text_color(*INK)
    pdf.set_fill_color(*HEAD_BG)
    pdf.set_draw_color(*LINE)
    pdf.set_font('Cairo', '', size)
    pdf.set_xy(14, y)
    pdf.multi_cell(W, 5.4, str(text or ''), align='R', fill=True, border=1)
    pdf.set_y(pdf.get_y() + 3)


def build_invoice(inv, center_name='', currency='ج.م', logo_path=None, stamp=''):
    """فاتورة/إيصال جلسة."""
    meta = {'center': center_name or '', 'day': inv.get('date_label', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'فاتورة / إيصال'}
    pdf = _Rep(meta)
    cur = currency or ''
    pdf.add_page()
    _kpis(pdf, [('الإجمالي', _fmt(inv.get('total')), cur),
                ('المدفوع', _fmt(inv.get('paid')), cur),
                ('المتبقي', _fmt(inv.get('due')), cur)], cur)
    _sec(pdf, 'بيانات الإيصال')
    _tbl(pdf, ['البند', 'التفاصيل'], [
        ['رقم الإيصال', inv.get('no', '')],
        ['التاريخ', inv.get('date_label', '')],
        ['المريضة', inv.get('patient', '')],
        ['ملف المريضة', inv.get('code', '')],
        ['الطبيبة', inv.get('doctor', '')],
        ['طريقة الدفع', inv.get('method', '')],
    ], [W - 78, 78], ['RIGHT', 'RIGHT'])
    _sec(pdf, 'الخدمات')
    rows = [[r['name'], str(r['qty']), _fmt(r['amount'])] for r in inv.get('lines', [])]
    rows.append(['الإجمالي بعد الخصم', '', _fmt(inv.get('total'))])
    _tbl(pdf, ['الخدمة', 'العدد', 'المبلغ'], rows, [W - 104, 26, 78],
         ['RIGHT', 'CENTER', 'LEFT'], total_rows=1)
    if inv.get('discount'):
        _sec(pdf, 'الخصم والتحصيل')
        _tbl(pdf, ['البند', 'المبلغ'], [
            ['قبل الخصم', _fmt(inv.get('gross'))],
            ['الخصم', _fmt(inv.get('discount'))],
            ['الإجمالي', _fmt(inv.get('total'))],
            ['المدفوع', _fmt(inv.get('paid'))],
            ['المتبقي', _fmt(inv.get('due'))],
        ], [W - 70, 70], ['RIGHT', 'LEFT'])
    if inv.get('note'):
        _sec(pdf, 'ملاحظات')
        _para(pdf, inv.get('note'))
    return bytes(pdf.output())


def build_statement(st, center_name='', currency='ج.م', logo_path=None, stamp=''):
    """كشف حساب المريضة عن فترة."""
    meta = {'center': center_name or '', 'day': st.get('period_label', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'كشف حساب'}
    pdf = _Rep(meta)
    cur = currency or ''
    pdf.add_page()
    _kpis(pdf, [('عدد الجلسات', str(st.get('n', 0)), ''),
                ('الإجمالي', _fmt(st.get('total')), cur),
                ('المدفوع', _fmt(st.get('paid')), cur),
                ('مستحق عليها', _fmt(st.get('due')), cur)], cur)
    _sec(pdf, 'بيانات المريضة')
    _tbl(pdf, ['البند', 'التفاصيل'], [
        ['المريضة', st.get('patient', '')],
        ['ملف المريضة', st.get('code', '')],
        ['الموبايل', st.get('phone', '')],
        ['الفترة', st.get('period_label', '')],
    ], [W - 78, 78], ['RIGHT', 'RIGHT'])
    _sec(pdf, 'الجلسات في الفترة')
    rows = [[r['date'], r['service'], r['doctor'], _fmt(r['total']), _fmt(r['paid']), _fmt(r['due'])]
            for r in st.get('rows', [])]
    if not rows:
        _none(pdf, 'مفيش جلسات في الفترة دي.')
    else:
        rows.append(['الإجمالي', '', '', _fmt(st.get('sess_total')), _fmt(st.get('paid')),
                     _fmt(st.get('sess_due'))])
        _tbl(pdf, ['التاريخ', 'الخدمة', 'الطبيبة', 'الإجمالي', 'المدفوع', 'المتبقي'], rows,
             [40, 46, 30, 24, 24, 18], ['RIGHT', 'RIGHT', 'RIGHT', 'LEFT', 'LEFT', 'LEFT'], lh=5.2,
             total_rows=1)
    if st.get('open_rows'):
        _sec(pdf, 'مواعيد لسه ما اتحولتش لجلسة')
        orows = [[r['date'], r['service'], r['doctor'], _fmt(r['total'])] for r in st['open_rows']]
        orows.append(['الإجمالي', '', '', _fmt(st.get('unbilled_total'))])
        _tbl(pdf, ['التاريخ', 'الخدمة', 'الطبيبة', 'القيمة'], orows,
             [46, 56, 32, 48], ['RIGHT', 'RIGHT', 'RIGHT', 'LEFT'], total_rows=1)
        _para(pdf, 'دي مواعيد متسجلة ولسه ما اتحولتش لجلسة، عشان كده مش في جدول الجلسات فوق، '
                   'وقيمتها محسوبة ضمن «مستحق عليها».')
    _para(pdf, 'مستحق عليها = متبقي الجلسات %s %s + قيمة المواعيد اللي لسه ما اتحولتش لجلسة %s %s = %s %s.'
          % (_fmt(st.get('sess_due')), cur, _fmt(st.get('unbilled_total')), cur,
             _fmt(st.get('due')), cur))
    return bytes(pdf.output())


def build_doctor_dues(d, center_name='', currency='ج.م', logo_path=None, stamp=''):
    """تقرير مستحقات الطبيبة عن فترة: الجلسات، نصيبها في كل جلسة، المدفوع، والمتبقي."""
    meta = {'center': center_name or '', 'day': d.get('period_label', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'تقرير الإدارة — مستحقات الطبيبة'}
    pdf = _Rep(meta)
    cur = currency or ''
    pdf.add_page()
    _kpis(pdf, [('عدد الجلسات', str(d.get('n', 0)), ''),
                ('المستحق في الفترة', _fmt(d.get('due')), cur),
                ('المدفوع في الفترة', _fmt(d.get('paid')), cur),
                ('المتبقي', _fmt(d.get('balance')), cur)], cur)
    _sec(pdf, 'بيانات الطبيبة')
    _tbl(pdf, ['البند', 'التفاصيل'], [
        ['الطبيبة', d.get('name', '')],
        ['التخصص', d.get('specialty', '') or '—'],
        ['طريقة الحساب', d.get('method', '')],
        ['الفترة', d.get('period_label', '')],
    ], [W - 78, 78], ['RIGHT', 'RIGHT'])
    _sec(pdf, 'الجلسات في الفترة')
    rows = [[r['date'], r['patient'], r['service'], _fmt(r['price']), _fmt(r['cost']), _fmt(r['share'])]
            for r in d.get('rows', [])]
    if not rows:
        _none(pdf, 'مفيش جلسات مسجّلة في الفترة دي.')
    else:
        rows.append(['الإجمالي', '', '', _fmt(d.get('gross')), _fmt(d.get('cost')), _fmt(d.get('due'))])
        _tbl(pdf, ['التاريخ', 'المريضة', 'الخدمة', 'السعر', 'المستهلكات', 'نصيب الطبيبة'], rows,
             [30, 40, 46, 24, 22, 20], ['RIGHT', 'RIGHT', 'RIGHT', 'LEFT', 'LEFT', 'LEFT'],
             total_rows=1)
    _sec(pdf, 'الدفعات المسجّلة للطبيبة')
    prows = [[p['date'], _fmt(p['amount']), p['note'] or '—'] for p in d.get('payouts', [])]
    if not prows:
        _none(pdf, 'مفيش دفعات مسجّلة في الفترة دي.')
    else:
        prows.append(['الإجمالي', _fmt(d.get('paid')), ''])
        _tbl(pdf, ['التاريخ', 'المبلغ', 'ملاحظة'], prows, [40, 34, W - 74],
             ['RIGHT', 'LEFT', 'RIGHT'], total_rows=1)
    _pf = d.get('perf') or {}
    if _pf:
        _sec(pdf, 'الأداء والتقييم')
        _at = _pf.get('att') or {}
        _tbl(pdf, ['البند', 'القيمة'], [
            ['تقييم المريضات', '%s من 5  (%s تقييم)' % (_fmt(_pf.get('rating_avg')), _pf.get('rating_n', 0))],
            ['جلسات مكتملة', str(_pf.get('sessions', 0))],
            ['حضور / مجتش / إلغاء', '%s / %s / %s' % (_pf.get('arrived', 0), _pf.get('noshow', 0),
                                                      _pf.get('cancelled', 0))],
            ['نسبة الحضور من المواعيد', '%s%%' % _pf.get('attend_pct', 0)],
            ['عدد تأجيلات المواعيد', str(_pf.get('moves', 0))],
            ['ساعات الحضور', '%s ساعة في %s يوم' % (_fmt(_at.get('hours')), _at.get('days', 0))],
            ['أيام اعتذار', str(_at.get('excused_days', 0))],
        ], [W - 78, 78], ['RIGHT', 'RIGHT'], size=8.0, lh=5.0)
    _sec(pdf, 'الملخص')
    _tbl(pdf, ['البند', 'المبلغ'], [
        ['إجمالي الخدمات في الفترة', '%s %s' % (_fmt(d.get('gross')), cur)],
        ['المستهلكات', '%s %s' % (_fmt(d.get('cost')), cur)],
        ['الأساس (الخدمات − المستهلكات)', '%s %s' % (_fmt(d.get('base')), cur)],
        ['المستحق في الفترة', '%s %s' % (_fmt(d.get('due')), cur)],
        ['المدفوع في الفترة', '%s %s' % (_fmt(d.get('paid')), cur)],
        ['المتبقي في الفترة', '%s %s' % (_fmt(d.get('balance')), cur)],
        ['الرصيد المتراكم حتى نهاية الفترة', '%s %s' % (_fmt(d.get('all_balance')), cur)],
    ], [W - 60, 60], ['RIGHT', 'LEFT'], total_rows=1)
    _para(pdf, 'الرصيد المتراكم = كل المستحقات من بداية العمل − كل المدفوعات المسجّلة حتى نهاية الفترة (%s).' % d.get('period_label', ''))
    return bytes(pdf.output())


def build_aftercare(ac, center_name='', logo_path=None, stamp=''):
    """ورقة تعليمات ما بعد الجلسة."""
    meta = {'center': center_name or '', 'day': ac.get('date_label', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'تعليمات بعد الجلسة'}
    pdf = _Rep(meta)
    pdf.add_page()
    _sec(pdf, 'بيانات الجلسة')
    _tbl(pdf, ['البند', 'التفاصيل'], [
        ['المريضة', ac.get('patient', '')],
        ['الخدمة', ac.get('service', '')],
        ['الطبيبة', ac.get('doctor', '')],
        ['التاريخ', ac.get('date_label', '')],
    ], [W - 78, 78], ['RIGHT', 'RIGHT'])
    _sec(pdf, 'تعليمات الجلسة')
    if ac.get('aftercare'):
        _box(pdf, ac['aftercare'])
    else:
        _none(pdf, 'مفيش تعليمات مسجلة للجلسة دي.')
    if ac.get('general'):
        _sec(pdf, 'تعليمات عامة')
        _box(pdf, ac['general'])
    if ac.get('next_label'):
        _sec(pdf, 'الجلسة القادمة')
        _para(pdf, ac['next_label'])
    return bytes(pdf.output())


def build_salaries(rows, month_label='', center_name='', currency='ج.م', logo_path=None, stamp=''):
    """جدول مرتبات الموظفين."""
    meta = {'center': center_name or '', 'day': month_label or '',
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'المرتبات'}
    pdf = _Rep(meta)
    cur = currency or ''
    pdf.add_page()
    total = sum(r.get('salary') or 0 for r in rows)
    net = sum(r.get('net') or 0 for r in rows)
    _adv = sum(r.get('adv') or 0 for r in rows)
    _ded = sum(r.get('ded') or 0 for r in rows)
    _late = sum(r.get('late') or 0 for r in rows)
    _kpis(pdf, [('عدد الموظفين', str(len(rows)), ''), ('إجمالي المرتبات', _fmt(total), cur),
                ('السلف', _fmt(_adv), cur), ('الخصومات', _fmt(_ded), cur),
                ('التأخير', _fmt(_late), 'دقيقة'), ('صافي المستحق', _fmt(net), cur)], cur)
    _sec(pdf, 'المرتبات')
    body = [[r['name'], _fmt(r['salary']), str(r['day']), str(r.get('days', 0)),
             str(r.get('late', 0)), _fmt(r.get('adv', 0)), _fmt(r.get('ded', 0)), _fmt(r.get('net', 0))]
            for r in rows]
    body.append(['الإجمالي', _fmt(total), '', '', '', '', '', _fmt(net)])
    _tbl(pdf, ['الموظف', 'المرتب', 'يوم الاستلام', 'حضور', 'تأخير', 'سلف', 'خصم', 'الصافي'],
         body, [44, 22, 26, 14, 14, 18, 20, 24],
         ['RIGHT', 'LEFT', 'CENTER', 'CENTER', 'CENTER', 'LEFT', 'LEFT', 'LEFT'], total_rows=1)
    return bytes(pdf.output())


def build_payslip(d, center_name='', currency='ج.م', logo_path=None, stamp=''):
    """كشف مرتب موظف واحد مع توقيع."""
    meta = {'center': center_name or '', 'day': d.get('month', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'كشف مرتب'}
    pdf = _Rep(meta)
    cur = currency or ''
    pdf.add_page()
    _kpis(pdf, [('المرتب الأساسي', _fmt(d.get('salary')), cur),
                ('الصافي', _fmt(d.get('net')), cur),
                ('أيام الحضور', str(d.get('days', 0)), '')], cur)
    _sec(pdf, 'بيانات الموظف')
    _tbl(pdf, ['البند', 'التفاصيل'], [
        ['الموظف', d.get('name', '')],
        ['الوظيفة', d.get('role', '')],
        ['الموبايل', d.get('phone', '') or '—'],
        ['الشهر', d.get('month', '')],
        ['يوم الاستلام', str(d.get('day', ''))],
    ], [W - 78, 78], ['RIGHT', 'RIGHT'])
    _sec(pdf, 'المستحقات والخصومات')
    _rows = [['المرتب الأساسي', _fmt(d.get('salary'))]]
    if d.get('late'):
        _rows.append(['دقايق التأخير', str(d.get('late'))])
    if d.get('leaves'):
        _rows.append(['إجازات/أذونات', str(d.get('leaves'))])
    if float(d.get('adv') or 0):
        _rows.append(['سلف', _fmt(d.get('adv'))])
    if float(d.get('ded') or 0):
        _rows.append(['خصومات', _fmt(d.get('ded'))])
    _rows.append(['الصافي المستحق', _fmt(d.get('net'))])
    _tbl(pdf, ['البند', 'القيمة'], _rows, [W - 70, 70], ['RIGHT', 'LEFT'], total_rows=1)
    if d.get('note'):
        _sec(pdf, 'ملاحظات')
        _para(pdf, d['note'])
    _sec(pdf, 'التوقيعات')
    _tbl(pdf, ['الموظف', 'الإدارة'], [['', '']], [W / 2, W / 2], ['CENTER', 'CENTER'])
    return bytes(pdf.output())


def build_salary_voucher(d, center_name='', currency='ج.م', logo_path=None, stamp=''):
    """فاتورة صرف مرتب: الموظف، الشهر، الحساب، طريقة الصرف، مين صرف وامتى، والتوقيعات."""
    meta = {'center': center_name or '', 'day': d.get('month_label', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'سند صرف مرتب'}
    pdf = _Rep(meta)
    cur = currency or ''
    pdf.add_page()
    _kpis(pdf, [('المرتب الأساسي', _fmt(d.get('salary')), cur),
                ('الصافي المصروف', _fmt(d.get('net')), cur),
                ('رقم السند', str(d.get('no', '')), '')], cur)
    _sec(pdf, 'بيانات السند')
    _tbl(pdf, ['البند', 'التفاصيل'], [
        ['رقم السند', '#%s' % d.get('no', '')],
        ['الموظف', d.get('name', '')],
        ['الوظيفة', d.get('role', '') or '—'],
        ['الشهر', d.get('month_label', '')],
        ['تاريخ الصرف', d.get('paid_at', '') or '—'],
        ['اللي صرف', d.get('by', '') or '—'],
        ['طريقة الصرف', d.get('method', '') or '—'],
    ], [W - 78, 78], ['RIGHT', 'RIGHT'])
    _sec(pdf, 'الحساب')
    _rows = [['المرتب الأساسي', '%s %s' % (_fmt(d.get('salary')), cur)]]
    if float(d.get('deductions') or 0):
        _rows.append(['الخصومات (تأخير/غياب/خصومات)', '%s %s' % (_fmt(d.get('deductions')), cur)])
    if float(d.get('advances') or 0):
        _rows.append(['السلف', '%s %s' % (_fmt(d.get('advances')), cur)])
    _rows.append(['الصافي المصروف', '%s %s' % (_fmt(d.get('net')), cur)])
    _tbl(pdf, ['البند', 'القيمة'], _rows, [W - 70, 70], ['RIGHT', 'LEFT'], total_rows=1)
    if d.get('note'):
        _sec(pdf, 'ملاحظات')
        _para(pdf, d['note'])
    _sec(pdf, 'التوقيعات')
    _tbl(pdf, ['الموظف', 'الإدارة', 'المستلم'], [['', '', '']],
         [W / 3, W / 3, W / 3], ['CENTER', 'CENTER', 'CENTER'])
    return bytes(pdf.output())


def build_patient_file(d, center_name='', currency='ج.م', logo_path=None, stamp='', show_money=True):
    """ملف المريضة كامل: بيانات، باقات، جلسات، مواعيد، تقييمات، سجل متابعة."""
    meta = {'center': center_name or '', 'day': d.get('date_label', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'ملف المريضة'}
    pdf = _Rep(meta)
    cur = currency or ''
    pdf.add_page()
    _cards = [('عدد الجلسات', str(d.get('n_sessions', 0)), '')]
    if show_money:
        _cards.append(('إجمالي قيمة الجلسات', _fmt(d.get('sessions_total')), cur))
    _cards.append(('آخر زيارة', d.get('last_visit') or '—', ''))
    if d.get('rating_label'):
        _cards.append(('التقييم', d['rating_label'], ''))
    _kpis(pdf, _cards, cur)
    _sec(pdf, 'بيانات المريضة')
    _tbl(pdf, ['البند', 'التفاصيل'], [
        ['المريضة', d.get('patient', '')],
        ['ملف المريضة', d.get('code', '')],
        ['الموبايل', d.get('phone', '')],
        ['القسم', d.get('category', '')],
        ['تاريخ الميلاد', d.get('birth_date') or '—'],
        ['أول زيارة', d.get('first_visit') or '—'],
        ['آخر زيارة', d.get('last_visit') or '—'],
        ['التاريخ المرضي', d.get('allergies') or 'لا يوجد'],
    ], [W - 78, 78], ['RIGHT', 'RIGHT'])

    _sec(pdf, 'الباقات')
    rows = [[r['name'], r['service'], '%s / %s' % (r['used'], r['total']), str(r['left'])] for r in d.get('pkgs', [])]
    if not rows:
        _none(pdf, 'مفيش باقات مفتوحة.')
    else:
        _tbl(pdf, ['الباقة', 'الخدمة', 'المستخدم / الإجمالي', 'فاضل'], rows,
             [62, 52, 40, 28], ['RIGHT', 'RIGHT', 'LEFT', 'LEFT'], size=7.8, lh=5.0)

    _sec(pdf, 'الجلسات')
    sess = d.get('sessions', [])
    if not sess:
        _none(pdf, 'مفيش جلسات مسجلة.')
    else:
        cols = [('date', 'التاريخ', 36, 'RIGHT'),
                ('svc', 'الخدمة / الطبيبة', 46, 'RIGHT')]
        if show_money:
            cols.append(('acc', 'الحساب', 54, 'RIGHT'))
        cols.append(('notes', 'ملاحظات / روشتة', 30, 'RIGHT'))
        _fixed = sum(c[2] for c in cols[:-1])
        cols[-1] = ('notes', 'ملاحظات / روشتة', max(24, W - _fixed), 'RIGHT')
        rows = []
        for r in sess:
            _due = max(0.0, float(r['net'] or 0) - float(r['paid'] or 0))
            _acc = '%s' % _fmt(r['price'])
            if float(r.get('charge') or 0):
                _acc += ' · مستهلكات %s' % _fmt(r['charge'])
            if float(r.get('discount') or 0):
                _acc += ' · خصم %s' % _fmt(r['discount'])
            _acc += '\nصافي %s · مدفوع %s · %s' % (
                _fmt(r['net']), _fmt(r['paid']),
                ('متبقي %s' % _fmt(_due)) if _due > 0.01 else 'مدفوعة')
            _note = ''
            if r.get('rating'):
                _note = 'تقييم %s/5' % r['rating']
            _rep = _clip(r.get('report'), 40)
            if _rep:
                _note = (_note + ' · ' if _note else '') + _rep
            _rx = ('، '.join(r.get('meds', [])[:3]) + ('…' if len(r.get('meds', [])) > 3 else '')) \
                if r.get('meds') else ''
            if _rx:
                _note = (_note + '\n' if _note else '') + 'روشتة: ' + _rx
            vals = {'date': r['date'], 'svc': r['service'] + ((' · ' + r['doctor']) if r['doctor'] else ''),
                    'acc': _acc, 'notes': _note}
            rows.append([vals[c[0]] for c in cols])
        _tbl(pdf, [c[1] for c in cols], rows, [c[2] for c in cols], [c[3] for c in cols],
             size=7.4, lh=5.0)
        _sum = lambda k: sum(float(r.get(k) or 0) for r in sess)
        if show_money:
          _tbl(pdf, [], [
            ['إجمالي الخدمات', '%s %s' % (_fmt(_sum('price')), cur)],
            ['المستهلكات', '%s %s' % (_fmt(_sum('charge')), cur)],
            ['الخصم', '%s %s' % (_fmt(_sum('discount')), cur)],
            ['الصافي', '%s %s' % (_fmt(_sum('net')), cur)],
            ['المدفوع', '%s %s' % (_fmt(d.get('paid_total')), cur)],
            ['المتبقي', '%s %s' % (_fmt(d.get('due_total')), cur)],
          ], [W - 60, 60], ['RIGHT', 'LEFT'], total_rows=1)

    _sec(pdf, 'المواعيد القادمة')
    rows = [[r['date'], r['time'], r['service'], r['doctor']] for r in d.get('upcoming', [])]
    if not rows:
        _none(pdf, 'مفيش مواعيد قادمة.')
    else:
        _tbl(pdf, ['اليوم', 'الوقت', 'الخدمة', 'الطبيبة'], rows,
             [50, 26, 58, W - 134], ['RIGHT', 'LEFT', 'RIGHT', 'RIGHT'])

    _sec(pdf, 'تقييمات المريضة')
    rows = [[r['date'], r['service'], '%s/5' % r['avg'], (r['comment'] or '')[:90]] for r in d.get('ratings', [])]
    if not rows:
        _none(pdf, 'مفيش تقييمات لسه.')
    else:
        _tbl(pdf, ['التاريخ', 'الخدمة', 'التقييم', 'تعليق'], rows,
             [46, 46, 22, W - 114], ['RIGHT', 'RIGHT', 'LEFT', 'RIGHT'], size=7.6, lh=5.2)

    _sec(pdf, 'سجل المتابعة')
    notes = d.get('notes', [])
    if not notes:
        _none(pdf, 'مفيش ملاحظات متابعة.')
    else:
        for n in notes:
            _para(pdf, '%s · %s — %s' % (n['at'], n['by'] or '', n['body']))
    return bytes(pdf.output())


def build_consumables(d, center_name='', currency='ج.م', logo_path=None, stamp=''):
    """تقرير المستهلكات: كل صنف استُخدم — الكمية، سعر التوريد، سعر المستهلك، والربح."""
    meta = {'center': center_name or '', 'day': d.get('label', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'تقرير المستهلكات'}
    pdf = _Rep(meta)
    cur = currency or ''
    pdf.add_page()
    tot = d.get('tot') or {}
    _kpis(pdf, [('عدد الأصناف', str(len(d.get('rows') or [])), ''),
                ('قيمة التوريد', _fmt(tot.get('supply')), cur),
                ('قيمة المستهلك', _fmt(tot.get('consumer')), cur),
                ('الربح', _fmt(tot.get('profit')), cur)], cur)
    _sec(pdf, 'الفترة')
    _tbl(pdf, ['البند', 'التفاصيل'], [
        ['الفترة', d.get('label', '')],
        ['القسم', d.get('dept') or 'كل الأقسام'],
        ['إجمالي الكمية المستخدمة', _fmt(tot.get('qty'))],
    ], [W - 78, 78], ['RIGHT', 'RIGHT'])
    _sec(pdf, 'تفصيل الأصناف')
    rows = [[r['name'], r['cat'] or '—', '%s %s' % (_fmt(r['qty_used']), r['unit'] or ''),
             _fmt(r['supply_unit']), _fmt(r['consumer_unit']), _fmt(r['supply_total']),
             _fmt(r['consumer_total']), _fmt(r['profit'])] for r in d.get('rows') or []]
    if not rows:
        _none(pdf, 'مفيش مستهلكات مستخدمة في الفترة دي.')
    else:
        rows.append(['الإجمالي', '', _fmt(tot.get('qty')), '', '',
                     _fmt(tot.get('supply')), _fmt(tot.get('consumer')), _fmt(tot.get('profit'))])
        _tbl(pdf, ['الصنف', 'القسم', 'الكمية', 'سعر التوريد', 'سعر المستهلك',
                   'إجمالي التوريد', 'إجمالي المستهلك', 'الربح'],
             rows, [40, 20, 20, 18, 18, 22, 24, 20],
             ['RIGHT', 'RIGHT', 'RIGHT', 'LEFT', 'LEFT', 'LEFT', 'LEFT', 'LEFT'],
             total_rows=1, size=7.6)
    _sec(pdf, 'الملخص')
    _tbl(pdf, ['البند', 'المبلغ'], [
        ['قيمة المستهلكات بسعر التوريد', '%s %s' % (_fmt(tot.get('supply')), cur)],
        ['قيمة المستهلكات بسعر المستهلك (المحصّل من المريضات)', '%s %s' % (_fmt(tot.get('consumer')), cur)],
        ['الربح من المستهلكات', '%s %s' % (_fmt(tot.get('profit')), cur)],
    ], [W - 78, 78], ['RIGHT', 'RIGHT'])
    return bytes(pdf.output())


def build_doctor_self(d, center_name='', currency='ج.م', logo_path=None, stamp=''):
    """تقرير الطبيبة عن نفسها: جلساتها ونصيبها بس — من غير أي أرقام داخلية للعيادة."""
    meta = {'center': center_name or '', 'day': d.get('period_label', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'تقرير الطبيبة — مستحقاتها'}
    pdf = _Rep(meta)
    cur = currency or ''
    pdf.add_page()
    _kpis(pdf, [('عدد الجلسات', str(d.get('n', 0)), ''),
                ('المستحق في الفترة', _fmt(d.get('due')), cur),
                ('المدفوع في الفترة', _fmt(d.get('paid')), cur),
                ('المتبقي', _fmt(d.get('balance')), cur)], cur)
    _sec(pdf, 'بيانات الطبيبة')
    _tbl(pdf, ['البند', 'التفاصيل'], [
        ['الطبيبة', d.get('name', '')],
        ['التخصص', d.get('specialty', '') or '—'],
        ['طريقة الحساب', d.get('method', '')],
        ['الفترة', d.get('period_label', '')],
    ], [W - 78, 78], ['RIGHT', 'RIGHT'])
    _sec(pdf, 'جلسات الفترة')
    _names = bool(d.get('show_names'))
    if _names:
        rows = [[r['date'], r['service'], r.get('patient') or '',
                 _fmt(r['share']) if r.get('share') is not None else '']
                for r in d.get('rows', [])]
    else:
        rows = [[r['date'], r['service'],
                 _fmt(r['share']) if r.get('share') is not None else '']
                for r in d.get('rows', [])]
    if not rows:
        _none(pdf, 'مفيش جلسات مسجّلة في الفترة دي.')
    else:
        if _names:
            rows.append(['الإجمالي', '', '', _fmt(d.get('due'))])
            _tbl(pdf, ['التاريخ', 'الجلسة / الخدمة', 'المريضة', 'نصيب الطبيبة'], rows,
                 [28, 58, 52, 44], ['RIGHT', 'RIGHT', 'RIGHT', 'LEFT'],
                 total_rows=1, size=8.4)
        else:
            rows.append(['الإجمالي', '', _fmt(d.get('due'))])
            _tbl(pdf, ['التاريخ', 'الجلسة / الخدمة', 'نصيب الطبيبة'], rows,
                 [32, W - 32 - 44, 44], ['RIGHT', 'RIGHT', 'LEFT'],
                 total_rows=1, size=8.6)
    _sec(pdf, 'الحساب الكامل للفترة')
    _tbl(pdf, ['البند', 'القيمة'], [
        ['عدد الجلسات', str(d.get('n', 0))],
        ['إجمالي نصيب الطبيبة في الفترة', '%s %s' % (_fmt(d.get('due')), cur)],
        ['المدفوع في الفترة', '%s %s' % (_fmt(d.get('paid')), cur)],
        ['المتبقي في الفترة', '%s %s' % (_fmt(d.get('balance')), cur)],
    ], [W - 78, 78], ['RIGHT', 'RIGHT'], size=8.0, lh=5.4)
    # التوقيع في آخر الصفحة الحالية (من غير صفحة زيادة)
    try:
        pdf.set_y(-46)
        pdf.set_font('Cairo', '', 8.5)
        pdf.set_text_color(*INK)
        pdf.cell(W / 2, 10, 'توقيع الطبيبة', align='C')
        pdf.cell(W / 2, 10, 'توقيع الإدارة', align='C')
        pdf.ln(4)
        pdf.set_draw_color(*LINE)
        _y = pdf.get_y()
        pdf.line(14 + W / 2 + 8, _y, 14 + W - 8, _y)
        pdf.line(14 + 8, _y, 14 + W / 2 - 8, _y)
    except Exception:
        pass
    return bytes(pdf.output())


def build_handover(d, center_name='', currency='ج.م', logo_path=None, stamp=''):
    """فاتورة تسليم مستحقات الطبيبة: الفترة، عدد الجلسات، الإجمالي، المبلغ المسلّم، التاريخ، والتوقيعات."""
    _per = d.get('period_label') or d.get('date') or ''
    meta = {'center': center_name or '', 'day': _per,
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'سند تسليم مستحقات الطبيبة'}
    pdf = _Rep(meta)
    cur = currency or ''
    pdf.add_page()
    _kpis(pdf, [('المبلغ المسلّم', _fmt(d.get('amount')), cur),
                ('إجمالي المستحق للفترة', _fmt(d.get('total_due')), cur),
                ('عدد الجلسات', str(d.get('n', 0)), ''),
                ('المتبقي بعد التسليم', _fmt(d.get('balance')), cur)], cur)
    _sec(pdf, 'بيانات التسليم')
    _tbl(pdf, ['البند', 'التفاصيل'], [
        ['الطبيبة', d.get('name', '')],
        ['التخصص', d.get('specialty', '') or '—'],
        ['الفترة', _per],
        ['تاريخ التسليم', d.get('date', '')],
        ['رقم السند', '#%s' % d.get('id', '')],
    ], [W - 78, 78], ['RIGHT', 'RIGHT'])
    _sec(pdf, 'الحساب')
    _tbl(pdf, ['البند', 'المبلغ'], [
        ['إجمالي المستحق عن الفترة', '%s %s' % (_fmt(d.get('total_due')), cur)],
        ['المبلغ المسلّم للطبيبة', '%s %s' % (_fmt(d.get('amount')), cur)],
        ['المتبقي في حساب الطبيبة بعد التسليم', '%s %s' % (_fmt(d.get('balance')), cur)],
    ], [W - 78, 78], ['RIGHT', 'RIGHT'])
    if d.get('note'):
        _sec(pdf, 'ملاحظات')
        _para(pdf, d['note'])
    try:
        pdf.set_y(-46)
        pdf.set_font('Cairo', '', 8.5)
        pdf.set_text_color(*INK)
        pdf.cell(W / 2, 10, 'توقيع الطبيبة', align='C')
        pdf.cell(W / 2, 10, 'توقيع الإدارة', align='C')
        pdf.ln(4)
        pdf.set_draw_color(*LINE)
        _y = pdf.get_y()
        pdf.line(14 + W / 2 + 8, _y, 14 + W - 8, _y)
        pdf.line(14 + 8, _y, 14 + W / 2 - 8, _y)
    except Exception:
        pass
    return bytes(pdf.output())


def _card(pdf, x, y, w, h, fill=HEAD_BG, border=LINE, r=3.2):
    pdf.set_fill_color(*fill)
    pdf.set_draw_color(*border)
    pdf.rect(x, y, w, h, style='DF', round_corners=True, corner_radius=r)


def _sechead(pdf, title, y=None):
    """عنوان قسم بشريط ماروني رفيع."""
    if y is not None:
        pdf.set_y(y)
    y = pdf.get_y()
    pdf.set_fill_color(*BRAND_D)
    pdf.rect(14, y, 2.2, 7, style='F')
    pdf.set_font('Cairo', 'B', 11)
    pdf.set_text_color(*BRAND_D)
    pdf.set_xy(18, y)
    pdf.cell(W - 4, 7, title, align='R')
    pdf.set_y(y + 9)


def build_session_report(d, center_name='', currency='ج.م', logo_path=None, stamp=''):
    """تقرير جلسة أنيق A4 — ترويسة العيادة والطبيبة، كارت بيانات، أقسام، والموعد القادم بارز."""
    meta = {'center': center_name or '', 'day': d.get('date_label', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'تقرير جلسة',
            'footer': (center_name or '') + (('  ·  ' + (d.get('center_phone') or '')) if d.get('center_phone') else '')}
    pdf = _Rep(meta)
    pdf.add_page()
    # شريط الطبيبة والتخصص تحت الترويسة
    y = pdf.get_y()
    _card(pdf, 14, y, W, 13, fill=ZEBRA, border=LINE)
    pdf.set_font('Cairo', 'B', 10)
    pdf.set_text_color(*INK)
    pdf.set_xy(18, y + 1.6)
    pdf.cell(W - 8, 5, d.get('doctor', '') or '', align='R')
    pdf.set_font('Cairo', '', 8.4)
    pdf.set_text_color(*MUTED)
    pdf.set_xy(18, y + 6.6)
    pdf.cell(W - 8, 5, (d.get('specialty', '') or '') + (('  ·  ' + d.get('center_line', '')) if d.get('center_line') else ''), align='R')
    y += 17

    # كارت بيانات المريضة
    _card(pdf, 14, y, W, 34, fill=(255, 252, 250), border=LINE)
    rows = [('اسم المريضة', d.get('patient', '')), ('ملف', d.get('code', '') or '—'),
            ('التاريخ', d.get('date_label', '')), ('الخدمة', d.get('service', ''))]
    yy = y + 4
    for i in range(0, 4, 2):
        xr = 14 + W - 6
        for j in (0, 1):
            if i + j >= len(rows):
                continue
            lbl, val = rows[i + j]
            bw = (W - 12) / 2.0
            x0 = xr - bw * (j + 1)
            pdf.set_font('Cairo', '', 7.6)
            pdf.set_text_color(*MUTED)
            pdf.set_xy(x0, yy)
            pdf.cell(bw - 4, 4.4, lbl, align='R')
            pdf.set_font('Cairo', 'B', 10)
            pdf.set_text_color(*INK)
            pdf.set_xy(x0, yy + 4.4)
            pdf.cell(bw - 4, 5.4, str(val or ''), align='R')
        yy += 14
    pdf.set_y(y + 38)

    def _body(title, text, empty='—'):
        _sechead(pdf, title)
        if (text or '').strip():
            _box(pdf, text)
        else:
            _none(pdf, empty)

    # تنبيه الحساسية / التحذيرات من التاريخ المرضي
    _al = d.get('alerts') or []
    if _al:
        txt = ' · '.join('%s: %s' % (a.get('kind', ''), a.get('text', '')) for a in _al)
        y = pdf.get_y()
        pdf.set_fill_color(253, 240, 240)
        pdf.set_draw_color(226, 170, 170)
        pdf.set_font('Cairo', 'B', 9.5)
        pdf.set_text_color(*RED)
        pdf.set_xy(14, y)
        pdf.multi_cell(W, 6, '⚠ تنبيه طبي: ' + txt, align='R', fill=True, border=1)
        pdf.set_y(pdf.get_y() + 3)

    _body('ملاحظات الجلسة', d.get('notes', ''), 'مفيش ملاحظات مسجلة.')
    if (d.get('laser') or '').strip():
        _body('معاملات جهاز الليزر', d.get('laser', ''))
    _body('العلاج / الأدوية', d.get('treatment', ''), 'مفيش علاج مسجل.')
    _body('تقرير الجلسة', d.get('report', ''), 'مفيش تقرير مسجل.')
    _body('تعليمات ما بعد الجلسة', d.get('aftercare', ''), 'مفيش تعليمات مسجلة.')

    # الموعد القادم — بارز
    y = pdf.get_y() + 1
    nxt = (d.get('next_label') or '').strip()
    _card(pdf, 14, y, W, 20, fill=(252, 246, 232), border=(226, 205, 160))
    pdf.set_font('Cairo', 'B', 9)
    pdf.set_text_color(*GOLD)
    pdf.set_xy(18, y + 3)
    pdf.cell(W - 8, 5, 'الموعد القادم', align='R')
    pdf.set_font('Cairo', 'B', 13)
    pdf.set_text_color(*INK)
    pdf.set_xy(18, y + 8.5)
    pdf.cell(W - 8, 7, nxt or 'مفيش موعد قادم متسجل', align='R')
    pdf.set_y(y + 24)

    if d.get('general'):
        _sechead(pdf, 'تعليمات عامة')
        _box(pdf, d['general'])
    return bytes(pdf.output())


def build_drugs_usage(d, center_name='', currency='ج.م', logo_path=None, stamp=''):
    """تقرير استخدام الأدوية في فترة."""
    meta = {'center': center_name or '', 'day': d.get('label', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'استخدام الأدوية'}
    pdf = _Rep(meta)
    pdf.add_page()
    _kpis(pdf, [('إجمالي الاستخدام', str(d.get('total_uses', 0)), ''),
                ('عدد الأدوية', str(len(d.get('rows', []))), ''),
                ('مريضات', str(d.get('patients', 0)), '')], '')
    _sec(pdf, 'الأدوية الأكثر استخداماً')
    rows = [[r['nm'] or '', str(r['uses']), str(r['pats']), r['doc_names'] or '',
             DB.day_ar(datetime.date.fromisoformat(r['last_date'])) if r.get('last_date') else '',
             ('—' if r.get('stock_qty') is None else '%s %s' % (_fmt(r['stock_qty']), r.get('stock_unit') or '')),
             ('—' if r.get('stock_cost') is None else _fmt(r['stock_cost']))]
            for r in (d.get('rows') or [])]
    if rows:
        _tbl(pdf, ['الدوا', 'مرات', 'مريضات', 'الطبيبات', 'آخر استخدام', 'المخزون', 'سعر الوحدة'], rows,
             [W - 138, 18, 20, 36, 18, 24, 22],
             ['RIGHT', 'CENTER', 'CENTER', 'RIGHT', 'CENTER', 'CENTER', 'CENTER'])
    else:
        _none(pdf, 'مفيش أدوية اتكتبت في الفترة دي.')
    return bytes(pdf.output())


def build_ref_doctor(d, center_name='', currency='ج.م', logo_path=None, stamp='', handover=False):
    """مستحقات طبيب محوّل من برة العيادة (أو فاتورة تسليم)."""
    meta = {'center': center_name or '', 'day': d.get('label', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path),
            'title': ('سند تسليم — حالات محوّلة' if handover else 'مستحقات طبيب محوّل'),
            'footer': (center_name or '')}
    pdf = _Rep(meta)
    pdf.add_page()
    _sec(pdf, 'الطبيب المحوّل')
    _tbl(pdf, ['البند', 'التفاصيل'], [
        ['الاسم', d.get('name', '')],
        ['النوع', 'طبيب من برة العيادة (حالات محوّلة)'],
        ['الفترة', d.get('label', '')],
    ], [W - 90, 90], ['RIGHT', 'RIGHT'])
    _kpis(pdf, [('عدد الحالات', str(len(d.get('rows', []))), ''),
                ('قيمة الجلسات', _fmt(d.get('total_base', 0)), ''),
                ('المستحق', _fmt(d.get('total_due', 0)), '')], '')
    _sec(pdf, 'الحالات')
    rows = [[DB.day_ar(datetime.date.fromisoformat(r['date'])), r['pname'] or '',
             r['sname'] or '', _fmt(r['base']), ('%g%%' % r['pct']), _fmt(r['due'])] for r in d.get('rows', [])]
    if rows:
        _tbl(pdf, ['التاريخ', 'المريضة', 'الخدمة', 'قيمة الجلسة', 'النسبة', 'المستحق'], rows,
             [W - 118, 34, 34, 22, 14, 24], ['CENTER', 'RIGHT', 'RIGHT', 'CENTER', 'CENTER', 'CENTER'],
             total_rows=1)
        pdf.set_font('Cairo', 'B', 9)
        pdf.set_text_color(*INK)
        pdf.cell(W, 7, 'إجمالي المستحق: %s %s' % (_fmt(d.get('total_due', 0)), currency), align='R')
        pdf.ln(6)
    else:
        _none(pdf, 'مفيش حالات محوّلة للطبيب في الفترة دي.')
    return bytes(pdf.output())


def build_prescription(d, center_name='', logo_path=None, stamp=''):
    """روشتة علاج A4 — ترويسة العيادة، سطر بيانات واحد، وأدوية كبلوكات مرقّمة. من غير أسعار."""
    meta = {'center': center_name or '', 'day': d.get('date_label', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'روشتة علاج',
            'footer': (center_name or '')}
    pdf = _Rep(meta)
    pdf.add_page()

    # سطر بيانات واحد مرتّب: الاسم · التاريخ · الطبيبة
    y = pdf.get_y()
    _card(pdf, 14, y, W, 13, fill=(255, 252, 250), border=LINE)
    pdf.set_font('Cairo', 'B', 10.5)
    pdf.set_text_color(*INK)
    pdf.set_xy(18, y + 3.4)
    pdf.cell(W - 8, 6, 'الاسم: %s' % (d.get('patient', '') or ''), align='R')
    pdf.set_font('Cairo', '', 9)
    pdf.set_text_color(*MUTED)
    pdf.set_xy(18, y + 3.4)
    pdf.cell(W - 8, 6, '%s   ·   %s' % (d.get('date_label', '') or '', d.get('doctor', '') or ''), align='L')
    pdf.set_y(y + 19)

    _sechead(pdf, 'العلاج / الأدوية')
    meds = d.get('meds') or []
    if not meds:
        _none(pdf, 'مفيش أدوية مكتوبة في الجلسة دي.')
    for i, m in enumerate(meds, 1):
        y = pdf.get_y()
        # بلوك الدوا
        pdf.set_font('Cairo', 'B', 11)
        pdf.set_text_color(*INK)
        pdf.set_xy(18, y)
        pdf.cell(W - 8, 6, '%d.  %s' % (i, m.get('name', '')), align='R')
        yy = y + 7.2
        # الجرعة والتكرار والمدة: ثلاث خانات مرتّبة جنب بعض بدل جملة واحدة
        _cols = [('الجرعة', m.get('dose')), ('التكرار', m.get('freq')), ('المدة', m.get('dur'))]
        if any(v for _, v in _cols):
            _inner = W - 14
            _cw = _inner / 3.0
            for _i, (_lab, _val) in enumerate(_cols):
                _x = 24 + _inner - (_cw * (_i + 1))
                pdf.set_font('Cairo', '', 7.6)
                pdf.set_text_color(*MUTED)
                pdf.set_xy(_x, yy)
                pdf.cell(_cw - 2, 4.4, _lab, align='R')
                pdf.set_font('Cairo', 'B', 9.2)
                pdf.set_text_color(*INK)
                pdf.set_xy(_x, yy + 4.4)
                pdf.cell(_cw - 2, 5.0, (_val or '—'), align='R')
            yy += 10.6
        if m.get('usage'):
            pdf.set_font('Cairo', '', 8.8)
            pdf.set_text_color(*MUTED)
            pdf.set_xy(24, yy)
            pdf.cell(W - 14, 5.2, 'التعليمات: ' + m['usage'], align='R')
            yy += 5.6
        pdf.set_font('Cairo', '', 7.8)
        pdf.set_text_color(*(GREEN if m.get('in_clinic') else MUTED))
        pdf.set_xy(24, yy)
        pdf.cell(W - 14, 4.8, 'متوفر بالعيادة' if m.get('in_clinic') else 'يُشترى من الخارج', align='R')
        yy += 6.2
        pdf.set_draw_color(240, 232, 228)
        pdf.line(20, yy, 14 + W - 4, yy)
        pdf.set_y(yy + 5.5)

    # ---- إقرار المريضة: نص + توقيع وتاريخ وشاهد من العيادة ----
    _cons = (d.get('consent') or '').strip()
    if _cons:
        _need = 46
        if pdf.get_y() > pdf.h - 34 - _need:
            pdf.add_page()
        y = pdf.get_y() + 4
        _card(pdf, 14, y, W, 12, fill=(252, 245, 246), border=(226, 195, 203))
        pdf.set_font('Cairo', 'B', 9.6)
        pdf.set_text_color(*BRAND_D)
        pdf.set_xy(18, y + 1.8)
        pdf.cell(W - 8, 5, 'إقرار المريضة', align='R')
        pdf.set_font('Cairo', '', 8.4)
        pdf.set_text_color(*INK)
        pdf.set_xy(18, y + 13)
        pdf.multi_cell(W - 8, 4.9, _cons, align='R')
        yy = pdf.get_y() + 9
        _inner = W - 8
        _cw = _inner / 3.0
        for _i, _lab in enumerate(['توقيع المريضة', 'التاريخ', 'شاهد من العيادة']):
            _x = 18 + _inner - (_cw * (_i + 1))
            pdf.set_draw_color(196, 186, 190)
            pdf.set_line_width(0.2)
            pdf.line(_x + 4, yy + 9, _x + _cw - 6, yy + 9)
            pdf.set_font('Cairo', '', 7.4)
            pdf.set_text_color(*MUTED)
            pdf.set_xy(_x, yy + 10)
            pdf.cell(_cw - 2, 4.4, _lab, align='R')
        pdf.set_y(yy + 17)

    if d.get('next_label'):
        y = pdf.get_y() + 2
        _card(pdf, 14, y, W, 14, fill=(252, 246, 232), border=(226, 205, 160))
        pdf.set_font('Cairo', 'B', 9)
        pdf.set_text_color(*GOLD)
        pdf.set_xy(18, y + 1.6)
        pdf.cell(W - 8, 5, 'الموعد القادم', align='R')
        pdf.set_font('Cairo', 'B', 11)
        pdf.set_text_color(*INK)
        pdf.set_xy(18, y + 6.4)
        pdf.cell(W - 8, 6, d['next_label'], align='R')
        pdf.set_y(y + 18)
    return bytes(pdf.output())


def _presc_meta(d, center_name, logo_path, stamp, title='روشتة علاج'):
    return {'center': center_name or '', 'day': d.get('date_label', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': title, 'footer': (center_name or '')}


class _RepPresc(_Rep):
    """نسخة من الـPDF من غير الترويسة الافتراضية — الترويسة بتترسم جوه الروشتة نفسها."""

    def __init__(self, meta, orientation='P', fmt='A4', scale=1.0):
        self._fscale = 1.0
        FPDF.__init__(self, orientation=orientation, unit='mm', format=fmt)
        self.meta = meta
        self.set_margins(14, 12, 14)
        self.set_auto_page_break(True, 18)
        self.alias_nb_pages()
        self.add_font('Cairo', '', os.path.join(FONT_DIR, 'Cairo-Regular.ttf'))
        self.add_font('Cairo', 'B', os.path.join(FONT_DIR, 'Cairo-Bold.ttf'))
        self.set_font('Cairo', '', 9)
        self.set_text_shaping(True)
        self.set_line_width(0.3)
        try:
            sc = float(scale or 1.0)
        except Exception:
            sc = 1.0
        if abs(sc - 1.0) > 1e-6:
            # مساحة الرسم تفضل بمقاس A4 (210×297) والمقاس الفيزيائي هو اللي بيصغر
            self.k = self.k * sc
            self.w = self.w_pt / self.k
            self.h = self.h_pt / self.k
            self._fscale = sc

    def set_font(self, family=None, style='', size=0):
        try:
            if size and getattr(self, '_fscale', 1.0) != 1.0:
                size = float(size) * self._fscale
        except Exception:
            pass
        return FPDF.set_font(self, family, style, size)

    def header(self):
        pass

    def footer(self):
        if getattr(self, '_no_footer', False):
            return
        y = 297 - 13
        self.set_draw_color(*LINE)
        self.line(14, y, 14 + W, y)
        self.set_text_color(*MUTED)
        self.set_font('Cairo', '', 7.5)
        self.set_xy(14, y + 1.5)
        self.cell(W * 0.62, 4, self.meta.get('footer') or self.meta['stamp'], align='R')
        self.set_font('Cairo', 'B', 7.5)
        self.cell(W * 0.38, 4, '%d / {nb}' % self.page_no(), align='L')


def build_prescription_a(d, center_name='', logo_path=None, stamp=''):
    """الاختيار أ — ترويسة عيادة كلاسيكية: شريط ماروني، لوجو، اسم العيادة، سطر بيانات، أدوية مرقّمة."""
    pdf = _RepPresc(_presc_meta(d, center_name, logo_path, stamp))
    pdf.add_page()
    lg = _logo_path(logo_path)
    # شريط ماروني علوي
    pdf.set_fill_color(*BRAND_D)
    pdf.rect(0, 0, 210, 3.2, style='F')
    if lg:
        try:
            pdf.image(lg, x=14, y=10, w=30)
        except Exception:
            pass
    pdf.set_font('Cairo', 'B', 16)
    pdf.set_text_color(*INK)
    pdf.set_xy(50, 10)
    pdf.cell(W - 36, 8, center_name or '', align='R')
    pdf.set_font('Cairo', 'B', 10)
    pdf.set_text_color(*BRAND_D)
    pdf.set_xy(50, 18)
    pdf.cell(W - 36, 5, 'روشتة علاج', align='R')
    pdf.set_draw_color(*BRAND)
    pdf.set_line_width(0.7)
    pdf.line(14, 29, 14 + W, 29)
    pdf.set_line_width(0.25)
    pdf.set_draw_color(*GOLD)
    pdf.line(14, 31, 14 + W, 31)
    # سطر البيانات
    pdf.set_font('Cairo', 'B', 11)
    pdf.set_text_color(*INK)
    pdf.set_xy(14, 36)
    pdf.cell(W, 6, 'الاسم: %s' % (d.get('patient', '') or ''), align='R')
    pdf.set_font('Cairo', '', 9.4)
    pdf.set_text_color(*INK)
    pdf.set_xy(14, 42.5)
    pdf.cell(W, 5, 'الطبيب المعالج: %s' % (d.get('doctor', '') or ''), align='R')
    pdf.set_font('Cairo', '', 8.8)
    pdf.set_text_color(*MUTED)
    pdf.set_xy(14, 48)
    pdf.cell(W, 5, d.get('date_label', '') or '', align='R')
    y = 58
    pdf.set_font('Cairo', 'B', 10.5)
    pdf.set_text_color(*BRAND_D)
    pdf.set_xy(14, y)
    pdf.cell(W, 6, 'العلاج / الأدوية', align='R')
    pdf.set_draw_color(*LINE)
    pdf.line(14, y + 7, 14 + W, y + 7)
    y += 12
    meds = d.get('meds') or []
    if not meds:
        pdf.set_font('Cairo', '', 9)
        pdf.set_text_color(*MUTED)
        pdf.set_xy(14, y)
        pdf.cell(W, 6, 'مفيش أدوية مكتوبة في الجلسة دي.', align='R')
        y += 10
    for i, m in enumerate(meds, 1):
        pdf.set_font('Cairo', 'B', 12)
        pdf.set_text_color(*INK)
        pdf.set_xy(14, y)
        pdf.cell(W, 6.5, '%d.  %s' % (i, m.get('name', '')), align='R')
        y += 7.5
        l2 = '   ·   '.join([x for x in [m.get('dose'), m.get('freq'), m.get('dur')] if x])
        if l2:
            pdf.set_font('Cairo', '', 9.4)
            pdf.set_text_color(*INK)
            pdf.set_xy(22, y)
            pdf.cell(W - 8, 5.4, l2, align='R')
            y += 5.8
        if m.get('usage'):
            pdf.set_font('Cairo', '', 9)
            pdf.set_text_color(*MUTED)
            pdf.set_xy(22, y)
            pdf.cell(W - 8, 5.4, 'التعليمات: ' + m['usage'], align='R')
            y += 5.8
        pdf.set_font('Cairo', '', 8)
        pdf.set_text_color(*(GREEN if m.get('in_clinic') else MUTED))
        pdf.set_xy(22, y)
        pdf.cell(W - 8, 5, 'متوفر بالعيادة' if m.get('in_clinic') else 'يُشترى من الخارج', align='R')
        y += 9.5
    if d.get('next_label'):
        _card(pdf, 14, y, W, 14, fill=(252, 246, 232), border=(226, 205, 160))
        pdf.set_font('Cairo', 'B', 9)
        pdf.set_text_color(*GOLD)
        pdf.set_xy(18, y + 1.8)
        pdf.cell(W - 8, 5, 'الموعد القادم', align='R')
        pdf.set_font('Cairo', 'B', 11)
        pdf.set_text_color(*INK)
        pdf.set_xy(18, y + 6.6)
        pdf.cell(W - 8, 6, d['next_label'], align='R')
    return bytes(pdf.output())


PRESC_LABELS = {
    'ar': {'name': 'الاسم', 'doctor': 'الطبيب المعالج', 'title': 'روشتة علاج', 'drugs': 'العلاج / الأدوية',
           'notes': 'تعليمات عامة', 'next': 'الموعد القادم', 'usage': 'التعليمات',
           'in_clinic': 'متوفر بالعيادة', 'outside': 'يُشترى من الخارج', 'empty': 'مفيش أدوية مكتوبة في الجلسة دي.',
           'session': 'جلسة', 'printed': 'طُبعت', 'presc': 'روشتة رقم'},
    'en': {'name': 'Name', 'doctor': 'Treating doctor', 'title': 'Prescription', 'drugs': 'Medication',
           'notes': 'General instructions', 'next': 'Next appointment', 'usage': 'Instructions',
           'in_clinic': 'Available at the clinic', 'outside': 'To be purchased outside',
           'empty': 'No medication recorded for this session.',
           'session': 'Session', 'printed': 'Printed', 'presc': 'Prescription no.'},
}


def _presc_labels(lang):
    return PRESC_LABELS.get((lang or 'ar')[:2], PRESC_LABELS['ar'])


class _RepPresc(_Rep):
    """نسخة من الـPDF من غير الترويسة الافتراضية — الترويسة بتترسم جوه الروشتة نفسها."""

    def __init__(self, meta, orientation='P', fmt='A4', scale=1.0):
        self._fscale = 1.0
        FPDF.__init__(self, orientation=orientation, unit='mm', format=fmt)
        self.meta = meta
        self.set_margins(14, 12, 14)
        self.set_auto_page_break(True, 18)
        self.alias_nb_pages()
        self.add_font('Cairo', '', os.path.join(FONT_DIR, 'Cairo-Regular.ttf'))
        self.add_font('Cairo', 'B', os.path.join(FONT_DIR, 'Cairo-Bold.ttf'))
        self.set_font('Cairo', '', 9)
        self.set_text_shaping(True)
        self.set_line_width(0.3)
        try:
            sc = float(scale or 1.0)
        except Exception:
            sc = 1.0
        if abs(sc - 1.0) > 1e-6:
            # مساحة الرسم تفضل A4 (210×297) والمقاس الفيزيائي هو اللي بيصغر
            self.k = self.k * sc
            self.w = self.w_pt / self.k
            self.h = self.h_pt / self.k
            self._fscale = sc

    def set_font(self, family=None, style='', size=0):
        try:
            if size and getattr(self, '_fscale', 1.0) != 1.0:
                size = float(size) * self._fscale
        except Exception:
            pass
        return FPDF.set_font(self, family, style, size)

    def header(self):
        if self.page_no() > 1:
            # ترويسة صغيرة لصفحات التكملة
            self.set_text_color(*MUTED)
            self.set_font('Cairo', 'B', 9)
            self.set_xy(14, 9)
            self.cell(W, 5, self.meta.get('center') or '', align='R')
            self.set_font('Cairo', '', 8)
            self.set_xy(14, 9)
            self.cell(W, 5, self.meta.get('title') or '', align='L')
            self.set_draw_color(*LINE)
            self.line(14, 15.4, 14 + W, 15.4)
            self.set_y(20)

    def footer(self):
        if getattr(self, '_no_footer', False):
            return
        y = 297 - 15
        self.set_draw_color(*LINE)
        self.line(14, y, 14 + W, y)
        self.set_text_color(*MUTED)
        self.set_font('Cairo', '', 7.2)
        self.set_xy(14, y + 1.2)
        self.cell(W * 0.55, 4, self.meta.get('footer') or '', align='R')
        self.set_font('Cairo', '', 7.2)
        self.cell(W * 0.25, 4, self.meta.get('footer2') or '', align='L')
        self.set_font('Cairo', 'B', 7.2)
        self.cell(W * 0.20, 4, '%d / {nb}' % self.page_no(), align='L')
        qp = self.meta.get('qr')
        if qp:
            try:
                self.image(qp, x=16, y=y - 15, w=15)
            except Exception:
                pass
        _rl = self.meta.get('rate') or ''
        if _rl:
            self.set_font('Cairo', '', 6.4)
            self.set_text_color(*MUTED)
            self.set_xy(33, y - 7.5)
            self.cell(W - 40, 3.6, _rl, align='R')
        sp = self.meta.get('sign')
        if sp:
            try:
                self.image(sp, x=14 + W - 34, y=y - 17, w=26)
            except Exception:
                pass


def _presc_body(pdf, d, L, meta, y0=42, allow_break=True):
    """يرسم ترويسة الروشتة + كارت المريضة + الأدوية + التعليمات + الموعد. بيرجع آخر y."""
    lg = meta.get('logo')
    pdf.set_fill_color(250, 244, 236)
    pdf.rect(0, 0, 210, 34, style='F')
    pdf.set_fill_color(*BRAND_D)
    pdf.rect(0, 34, 210, 1.6, style='F')
    if lg:
        try:
            pdf.image(lg, x=14, y=9, w=28)
        except Exception:
            pass
    pdf.set_font('Cairo', 'B', 16)
    pdf.set_text_color(*INK)
    pdf.set_xy(48, 9)
    pdf.cell(W - 34, 8, meta.get('center') or '', align='R')
    pdf.set_font('Cairo', 'B', 9.5)
    pdf.set_text_color(*GOLD)
    pdf.set_xy(48, 17.5)
    pdf.cell(W - 34, 5, L['title'], align='R')
    y = y0
    _card(pdf, 14, y, W, 19, fill=(255, 252, 250), border=LINE)
    pdf.set_font('Cairo', 'B', 11)
    pdf.set_text_color(*INK)
    pdf.set_xy(18, y + 2.6)
    pdf.cell(W - 8, 6, '%s: %s' % (L['name'], d.get('patient', '') or ''), align='R')
    pdf.set_font('Cairo', '', 9.2)
    pdf.set_text_color(*INK)
    pdf.set_xy(18, y + 8.6)
    pdf.cell(W - 8, 5, '%s: %s' % (L['doctor'], d.get('doctor', '') or ''), align='R')
    pdf.set_font('Cairo', '', 8.6)
    pdf.set_text_color(*MUTED)
    pdf.set_xy(18, y + 13.2)
    pdf.cell(W - 8, 4.6, d.get('date_label', '') or '', align='R')
    y += 25
    meds = d.get('meds') or []

    def _need(h):
        nonlocal y
        if y + h > 268 and allow_break:
            pdf.add_page()
            y = 24

    if not meds:
        _need(12)
        pdf.set_font('Cairo', '', 9)
        pdf.set_text_color(*MUTED)
        pdf.set_xy(14, y)
        pdf.cell(W, 6, L['empty'], align='R')
        y += 10
    for i, m in enumerate(meds, 1):
        lines = 1 + (1 if (m.get('dose') or m.get('freq') or m.get('dur')) else 0)                   + (1 if m.get('usage') else 0)
        h = 9 + lines * 5.2
        _need(h + 5)
        _card(pdf, 14, y, W, h, fill=(255, 255, 255), border=LINE, r=3.4)
        pdf.set_fill_color(*BRAND_D)
        pdf.rect(14 + W - 2.2, y + 1.6, 2.2, h - 3.2, style='F')
        pdf.set_font('Cairo', 'B', 11.5)
        pdf.set_text_color(*INK)
        pdf.set_xy(18, y + 2.4)
        _nm = m.get('name', '') or ''
        if not m.get('in_clinic'):
            _nm = (_nm + ' *').strip()
        pdf.cell(W - 10, 6, '%d.  %s' % (i, _nm), align='R')
        yy = y + 8.4
        _cols = [(L.get('dose', 'الجرعة'), m.get('dose')), (L.get('freq', 'التكرار'), m.get('freq')),
                 (L.get('dur', 'المدة'), m.get('dur'))]
        if any(v for _, v in _cols):
            _inner = W - 14
            _cw = _inner / 3.0
            for _i, (_lab, _val) in enumerate(_cols):
                _x = 20 + _inner - (_cw * (_i + 1))
                pdf.set_font('Cairo', '', 7.4)
                pdf.set_text_color(*MUTED)
                pdf.set_xy(_x, yy)
                pdf.cell(_cw - 2, 3.8, _lab, align='R')
                pdf.set_font('Cairo', 'B', 9.2)
                pdf.set_text_color(*INK)
                pdf.set_xy(_x, yy + 3.8)
                pdf.cell(_cw - 2, 5, (_val or '—'), align='R')
            yy += 9.6
        if m.get('usage'):
            pdf.set_font('Cairo', '', 8.8)
            pdf.set_text_color(*MUTED)
            pdf.set_xy(20, yy)
            pdf.cell(W - 12, 5, '%s: %s' % (L['usage'], m['usage']), align='R')
            yy += 5.2
        y += h + 4.5
    notes = (d.get('notes') or '').strip()
    if notes:
        pdf.set_font('Cairo', '', 8.6)
        _tw = pdf.multi_cell(W - 12, 5, notes, align='R', split_only=True)
        nh = 12 + max(1, len(_tw)) * 5
        _need(nh)
        _card(pdf, 14, y, W, nh, fill=(250, 246, 240), border=LINE)
        pdf.set_font('Cairo', 'B', 9)
        pdf.set_text_color(*BRAND_D)
        pdf.set_xy(18, y + 2)
        pdf.cell(W - 8, 5, L['notes'], align='R')
        pdf.set_font('Cairo', '', 8.6)
        pdf.set_text_color(*INK)
        pdf.set_xy(18, y + 7)
        pdf.multi_cell(W - 8, 5, notes, align='R')
        y += nh + 5
    # ---- إقرار المريضة (نفس ورقة الروشتة) ----
    _cons = (d.get('consent') or '').strip()
    if _cons:
        _tw2 = pdf.multi_cell(W - 12, 4.9, _cons, align='R', split_only=True)
        _ch = 12 + max(1, len(_tw2)) * 4.9 + 22
        _need(_ch)
        _card(pdf, 14, y, W, _ch, fill=(252, 245, 246), border=(226, 195, 203))
        pdf.set_font('Cairo', 'B', 9.4)
        pdf.set_text_color(*BRAND_D)
        pdf.set_xy(18, y + 2.2)
        pdf.cell(W - 8, 5, 'إقرار المريضة', align='R')
        pdf.set_font('Cairo', '', 8.4)
        pdf.set_text_color(*INK)
        pdf.set_xy(18, y + 8)
        pdf.multi_cell(W - 8, 4.9, _cons, align='R')
        _sy = y + _ch - 16
        _inner2 = W - 8
        _cw2 = _inner2 / 3.0
        for _i, _lab in enumerate(['توقيع المريضة', 'التاريخ', 'شاهد من العيادة']):
            _x = 18 + _inner2 - (_cw2 * (_i + 1))
            pdf.set_draw_color(196, 186, 190)
            pdf.set_line_width(0.2)
            pdf.line(_x + 4, _sy + 7, _x + _cw2 - 6, _sy + 7)
            pdf.set_font('Cairo', '', 7.2)
            pdf.set_text_color(*MUTED)
            pdf.set_xy(_x, _sy + 8)
            pdf.cell(_cw2 - 2, 4.2, _lab, align='R')
        y += _ch + 6

    if d.get('next_label'):
        _need(20)
        y += 2
        _card(pdf, 14, y, W, 14, fill=(252, 246, 232), border=(226, 205, 160))
        pdf.set_font('Cairo', 'B', 9)
        pdf.set_text_color(*GOLD)
        pdf.set_xy(18, y + 1.8)
        pdf.cell(W - 8, 5, L['next'], align='R')
        pdf.set_font('Cairo', 'B', 11)
        pdf.set_text_color(*INK)
        pdf.set_xy(18, y + 6.6)
        pdf.cell(W - 8, 6, d['next_label'], align='R')
        y += 14
    return y


def build_prescription_b(d, center_name='', logo_path=None, stamp='', lang='ar',
                         qr_path=None, sign_path=None, size='A4', copies=1, footer_line='',
                         rate_line=''):
    """الروشتة المعتمدة (B). size: A4 أو A5. copies=2: نسختين على ورقة A4 عرضية."""
    L = _presc_labels(lang)
    meta = {'center': center_name or '', 'day': d.get('date_label', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': L['title'], 'footer': (center_name or ''),
            'footer2': '', 'qr': qr_path, 'sign': sign_path, 'rate': rate_line}
    _sno = d.get('session_no') or ''
    _pdate = _stamp_now()
    _pno = d.get('presc_no') or ''
    meta['footer2'] = (footer_line or '')
    size = (size or 'A4').upper()
    scale = (148.0 / 210.0) if size == 'A5' else 1.0

    # نسختين: لو المحتوى مش هياخد صفحة واحدة نرجع لنسخة واحدة بدل ما نضيّع نص
    if copies == 2:
        probe = _RepPresc(dict(meta))
        probe.add_page()
        _y_end = _presc_body(probe, d, L, meta, allow_break=False)
        if _y_end > 262:
            copies = 1

    if copies == 2:
        scale = 148.0 / 210.0   # كل نسخة بمقاس A5 جانب التانية على ورقة A4 عرضية
        pdf = _RepPresc(dict(meta), orientation='L', fmt='A4', scale=scale)
        pdf._no_footer = True
        pdf.set_auto_page_break(False)
        pdf.add_page()
        from fpdf.drawing import Transform
        for i in range(2):
            with pdf.transform(Transform.translation(210.0 * i, 0)):
                _presc_body(pdf, d, L, meta, allow_break=False)
                _presc_footer_at(pdf, meta)
        pdf.set_draw_color(*LINE)
        pdf.set_dash_pattern(dash=1.2, gap=1.2)
        pdf.line(210.0, 4, 210.0, pdf.h - 4)
        pdf.set_dash_pattern()
        return bytes(pdf.output())

    pdf = _RepPresc(dict(meta), orientation='P', fmt=('A5' if size == 'A5' else 'A4'), scale=scale)
    pdf.add_page()
    _presc_body(pdf, d, L, meta)
    return bytes(pdf.output())


def _presc_footer_at(pdf, meta, y=None):
    """تذييل نسخة واحدة (يُستخدم في وضع النسختين)."""
    yy = 297 - 13 if y is None else y
    pdf.set_draw_color(*LINE)
    pdf.line(14, yy, 14 + W, yy)
    pdf.set_text_color(*MUTED)
    pdf.set_font('Cairo', '', 7.5)
    pdf.set_xy(14, yy + 1.5)
    _ftxt = '  ·  '.join([x for x in [(meta.get('footer') or ''), (meta.get('footer2') or '')] if x])
    pdf.cell(W, 4, _ftxt, align='R')
    qp = meta.get('qr')
    if qp:
        try:
            pdf.image(qp, x=16, y=yy - 15, w=15)
        except Exception:
            pass
    rl = meta.get('rate') or ''
    if rl:
        pdf.set_font('Cairo', '', 6.2)
        pdf.set_text_color(*MUTED)
        pdf.set_xy(34, yy - 6)
        pdf.cell(W - 40, 3.4, rl, align='R')
    sp = meta.get('sign')
    if sp:
        try:
            pdf.image(sp, x=14 + W - 34, y=yy - 17, w=26)
        except Exception:
            pass

def build_dues_table(rows, label='', center_name='', currency='ج.م', logo_path=None, stamp=''):
    """جدول مستحقات الأطباء: مستحق/مصروف/رصيد سابق/الباقي + إجمالي."""
    meta = {'center': center_name or '', 'day': label or '',
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'مستحقات الأطباء'}
    pdf = _Rep(meta)
    cur = currency or ''
    pdf.add_page()
    tot_due = sum(r.get('due') or 0 for r in rows)
    tot_paid = sum(r.get('paid') or 0 for r in rows)
    tot_bal = sum(r.get('balance') or 0 for r in rows)
    _kpis(pdf, [('إجمالي المستحق', _fmt(tot_due), cur), ('المصروف', _fmt(tot_paid), cur),
                ('الباقي', _fmt(tot_bal), cur)], cur)
    _sec(pdf, 'تفاصيل المستحقات')
    body = [[r['name'], str(r.get('sessions', 0)), _fmt(r.get('gross')), _fmt(r.get('cost')),
             _fmt(r.get('base')), str(r.get('pct', '')), _fmt(r.get('due')), _fmt(r.get('paid')),
             _fmt(r.get('opening')), _fmt(r.get('balance'))] for r in rows]
    body.append(['الإجمالي', str(sum(r.get('sessions') or 0 for r in rows)),
                 _fmt(sum(r.get('gross') or 0 for r in rows)), _fmt(sum(r.get('cost') or 0 for r in rows)),
                 _fmt(sum(r.get('base') or 0 for r in rows)), '', _fmt(tot_due), _fmt(tot_paid),
                 _fmt(sum(r.get('opening') or 0 for r in rows)), _fmt(tot_bal)])
    _tbl(pdf, ['الطبيب', 'جلسات', 'إجمالي', 'مستهلكات', 'الأساس', 'النسبة', 'المستحق', 'المصروف',
               'سابق', 'الباقي'], body, [26, 13, 21, 18, 17, 15, 21, 18, 16, 17],
         ['RIGHT', 'CENTER', 'LEFT', 'LEFT', 'LEFT', 'CENTER', 'LEFT', 'LEFT', 'LEFT', 'LEFT'],
         total_rows=1, size=7.2, lh=4.6, pad=(1.0, 1.2))
    return bytes(pdf.output())


def build_payout_voucher(d, center_name='', currency='ج.م', logo_path=None, stamp=''):
    """سند صرف مستحقات طبيبة — فاتورة صرف برقم مسلسل وتوقيع."""
    meta = {'center': center_name or '', 'day': d.get('date', ''),
            'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'سند صرف مستحقات'}
    pdf = _Rep(meta)
    cur = currency or ''
    pdf.add_page()
    _kpis(pdf, [('المبلغ المصروف', _fmt(d.get('amount')), cur),
                ('الباقي بعد الصرف', _fmt(d.get('balance')), cur),
                ('رقم السند', str(d.get('no', '')), '')], cur)
    _sec(pdf, 'بيانات السند')
    _tbl(pdf, ['البند', 'التفاصيل'], [
        ['رقم السند', '#%s' % d.get('no', '')],
        ['الطبيبة', d.get('doctor', '')],
        ['التخصص', d.get('spec', '') or '—'],
        ['الفترة', d.get('period', '') or '—'],
        ['عدد الجلسات', str(d.get('sessions', 0))],
        ['المستحق الكلي', _fmt(d.get('due_total'))],
        ['المصروف الكلي (بعد السند)', _fmt(d.get('paid_total'))],
        ['الباقي', _fmt(d.get('balance'))],
        ['التاريخ', d.get('date', '')],
        ['ملاحظة', d.get('note', '') or '—'],
    ], [W - 90, 90], ['RIGHT', 'RIGHT'])
    _sec(pdf, 'التوقيعات')
    _tbl(pdf, ['الطبيبة', 'الإدارة', 'المستلم'], [['', '', '']],
         [W / 3, W / 3, W / 3], ['CENTER', 'CENTER', 'CENTER'])
    return bytes(pdf.output())


def build_ratings(d, center_name='', logo_path=None, stamp='', fields=None):
    """تقرير تقييمات المرضى: المتوسطات + قايمة التقييمات في الفترة."""
    fields = fields or [('r_session', 'الجلسة'), ('r_staff', 'الطاقم'),
                        ('r_place', 'المكان'), ('r_treatment', 'العلاج')]
    _lbl = d.get('label') or ''
    if not _lbl:
        _f, _t = (d.get('frm') or ''), (d.get('to') or '')
        _lbl = ('من %s إلى %s' % (_f, _t)) if (_f or _t) else 'كل الفترات'
    meta = {'center': center_name or '', 'day': _lbl, 'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'تقرير تقييمات المرضى'}
    pdf = _Rep(meta)
    pdf.add_page()
    avg = d.get('avg') or {}
    _kpis(pdf, [('عدد التقييمات', str(d.get('n') or 0), '')] +
                [(lbl, str(avg.get(k, 0)), 'من 5') for k, lbl in fields] +
                [('المتوسط العام', str(d.get('overall') or 0), 'من 5')], '')
    _sec(pdf, 'الفترة')
    _tbl(pdf, ['البند', 'التفاصيل'], [['الفترة', _lbl],
                                     ['عدد التقييمات', str(d.get('n') or 0)]],
         [W - 78, 78], ['RIGHT', 'RIGHT'])
    _sec(pdf, 'التقييمات')
    rows = [[r['pname'], r['sname'] or '', str(r['sdate'] or '')] +
            [str(r[k] if r[k] is not None else '') for k, _ in fields] +
            [(r['note'] or '—'), (r['created_at'] or '')[:10]] for r in (d.get('rows') or [])]
    if not rows:
        _none(pdf, 'لا توجد تقييمات في هذه الفترة.')
    else:
        _tbl(pdf, ['المريضة', 'الخدمة', 'تاريخ الجلسة'] + [l for _, l in fields] +
                  ['ملاحظة', 'تاريخ التقييم'],
             rows, [34, 34, 22] + [16] * len(fields) + [40, 22], ['RIGHT'] * (5 + len(fields)))
    return bytes(pdf.output())


def build_presc_report(d, center_name='', logo_path=None, stamp=''):
    """تقرير الروشتات المكتوبة في فترة (مع فلترة اختيارية بالدواء)."""
    meta = {'center': center_name or '', 'day': d.get('label') or '', 'stamp': stamp or _stamp_now(),
            'logo': _logo_path(logo_path), 'title': 'تقرير الروشتات'}
    pdf = _Rep(meta); pdf.add_page()
    _kpis(pdf, [('عدد الروشتات', str(d.get('n') or 0), ''),
                ('الفترة', d.get('label') or '', ''),
                ('الدواء', (d.get('drug') or 'كل الأدوية'), '')], '')
    _sec(pdf, 'الروشتات')
    rows = [[r['date'] or '', r['pname'], r['pcode'] or '', r['sname'] or '', r['dname'] or '',
             (r['meds'] or '—'), str(r['nmeds'] or 0)] for r in (d.get('rows') or [])]
    if not rows:
        _none(pdf, 'لا توجد روشتات في هذه الفترة.')
    else:
        _tbl(pdf, ['التاريخ', 'المريضة', 'ملف', 'الخدمة', 'الطبيبة', 'الأدوية', 'العدد'],
             rows, [22, 34, 16, 30, 30, 48, 14], ['RIGHT'] * 7)
    return bytes(pdf.output())

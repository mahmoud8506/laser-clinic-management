# -*- coding: utf-8 -*-
"""رسوم بيانية للتقرير — بتترسم سيرفر سايد بـPillow (عربي RTL بخط Noto Kufi)."""
import io
import os
import math

from PIL import Image, ImageDraw, ImageFont, features as pil_features
try:
    import arabic_reshaper
    from bidi.algorithm import get_display
    TEXT_OK = True
    TEXT_ERROR = ''
except Exception as _e:          # من غير مكتبة التشكيل العربي النص بيطلع معكوس
    arabic_reshaper = None
    get_display = None
    TEXT_OK = False
    TEXT_ERROR = str(_e) or type(_e).__name__

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIR = os.path.join(HERE, 'static', 'fonts')

BRAND = (180, 120, 138)
BRAND_D = (142, 85, 103)
GRID = (232, 222, 216)
INK = (58, 47, 43)
MUTED = (138, 123, 116)
GREEN = (110, 168, 130)
AMBER = (214, 158, 46)
RED = (190, 100, 100)

_RS = arabic_reshaper.ArabicReshaper(configuration={'delete_harakat': False, 'support_ligatures': True}) if TEXT_OK else None

# Pillow مبني بـRaqm؟ ساعتها هو اللي بيشكّل ويعكس — منعملش الشغل مرتين
try:
    RAQM = bool(pil_features.check('raqm'))
except Exception:
    RAQM = False


def _has_ar(t):
    return any('\u0600' <= ch <= '\u06FF' or '\uFB50' <= ch <= '\uFEFF' for ch in t)


def ar(t):
    t = '' if t is None else str(t)
    if not TEXT_OK:
        return t
    if _has_ar(t):
        try:
            return get_display(_RS.reshape(t))
        except Exception:
            return t
    return t


def _font(size, bold=False):
    if RAQM:
        name = 'Cairo-Bold.ttf' if bold else 'Cairo-Regular.ttf'
    else:
        name = 'NotoKufiArabic-Bold.ttf' if bold else 'NotoKufiArabic-Regular.ttf'
    try:
        return ImageFont.truetype(os.path.join(FONT_DIR, name), size)
    except Exception:
        return ImageFont.load_default()


def _num(v, whole=False):
    try:
        v = float(v or 0)
    except Exception:
        return '0'
    if whole:
        return '{:,}'.format(int(round(v)))
    if abs(v - round(v)) < 0.005:
        return '{:,}'.format(int(round(v)))
    return '{:,.1f}'.format(v)


def _tw(d, t, font):
    t = '' if t is None else str(t)
    if RAQM:
        try:
            return d.textlength(t, font=font, direction='rtl', language='ar')
        except Exception:
            return d.textlength(t, font=font)
    return d.textlength(ar(t), font=font)


def _text(d, xy, t, font, fill, anchor=None):
    t = '' if t is None else str(t)
    if RAQM:
        try:
            d.text(xy, t, font=font, fill=fill, direction='rtl', language='ar')
            return
        except Exception:
            pass
    d.text(xy, ar(t), font=font, fill=fill)


def _canvas(w, h):
    img = Image.new('RGB', (w, h), (255, 255, 255))
    return img, ImageDraw.Draw(img)


def _png(img):
    b = io.BytesIO()
    img.save(b, format='PNG', optimize=True)
    return b.getvalue()


def bars(labels, values, title='', color=BRAND, w=900, h=360, money=False, unit=''):
    """أعمدة من اليمين للشمال."""
    img, d = _canvas(w, h)
    f_title = _font(21, True)
    f_lab = _font(15)
    f_val = _font(14, True)
    top = 84 if title else 30
    bottom = h - 52
    _disp = ('%s (%s)' % (title, unit)) if (len(values) > 10 and unit and title) else title
    if _disp:
        tw = _tw(d, _disp, f_title)
        _text(d, (w - 24 - tw, 20), _disp, f_title, INK)
    n = max(1, len(values))
    vmax = max([abs(float(v or 0)) for v in values] + [1.0])
    slot = (w - 60) / float(n)
    bw = min(120 if n <= 3 else 64, slot * 0.55)
    # سلسلة طويلة (٣١ يوم): الأرقام على كل عمود كانت بتركب على بعض.
    # بنكتب القيمة على كل عمود ن من الأعمدة، والعملة مرة واحدة في العنوان بدل كل عمود.
    dense = n > 10
    _u = '' if dense else unit
    vwid = max([_tw(d, _num(v, money) + (' ' + _u if _u else ''), f_val) for v in values] + [1])
    lwid = max([_tw(d, str(lab), f_lab) for lab in labels] + [1])
    vstep = max(1, int(math.ceil((vwid + 8) / slot)))
    lstep = max(1, int(math.ceil((lwid + 6) / slot)))
    d.line((24, bottom, w - 24, bottom), fill=GRID, width=2)
    for i, (lab, val) in enumerate(zip(labels, values)):
        cx = w - 30 - slot * (i + 0.5)
        bh = (bottom - top) * (abs(float(val or 0)) / vmax)
        x0 = cx - bw / 2
        d.rounded_rectangle([x0, bottom - bh, x0 + bw, bottom], radius=8, fill=color)
        if i % vstep == 0:
            vt = _num(val, money) + (' ' + _u if _u else '')
            vw = _tw(d, vt, f_val)
            _text(d, (min(max(cx - vw / 2, 2), w - vw - 2), bottom - bh - 24), vt, f_val, INK)
        if i % lstep == 0:
            lw = _tw(d, lab, f_lab)
            _text(d, (min(max(cx - lw / 2, 2), w - lw - 2), bottom + 12), lab, f_lab, MUTED)
    return _png(img)


def line(labels, values, title='', color=BRAND, w=900, h=330, ymax=None, ymin=0, unit='', money=False):
    """خط بياني (اتجاه) من اليمين للشمال."""
    img, d = _canvas(w, h)
    f_title = _font(21, True)
    f_lab = _font(15)
    f_val = _font(14, True)
    top = 84 if title else 30
    bottom = h - 52
    _disp = ('%s (%s)' % (title, unit)) if (len(values) > 10 and unit and title) else title
    if _disp:
        tw = _tw(d, _disp, f_title)
        _text(d, (w - 24 - tw, 20), _disp, f_title, INK)
    n = max(1, len(values))
    hi = float(ymax if ymax is not None else (max(values + [1]) or 1))
    lo = float(ymin)
    if hi <= lo:
        hi = lo + 1
    for k in range(4):
        y = top + (bottom - top) * k / 3.0
        d.line((24, y, w - 24, y), fill=(244, 238, 234), width=1)
    pts = []
    slot = (w - 60) / float(n)
    dense = n > 10
    _u = '' if dense else unit
    vwid = max([_tw(d, _num(v, money) + (' ' + _u if _u else ''), f_val) for v in values] + [1])
    lwid = max([_tw(d, str(lab), f_lab) for lab in labels] + [1])
    vstep = max(1, int(math.ceil((vwid + 8) / slot)))
    lstep = max(1, int(math.ceil((lwid + 6) / slot)))
    for i, v in enumerate(values):
        cx = w - 30 - slot * (i + 0.5)
        y = bottom - (bottom - top) * ((float(v or 0) - lo) / (hi - lo))
        pts.append((cx, y))
    if len(pts) > 1:
        d.line(pts, fill=color, width=4, joint='curve')
    for i, ((cx, y), v, lab) in enumerate(zip(pts, values, labels)):
        d.ellipse([cx - 7, y - 7, cx + 7, y + 7], fill=(255, 255, 255), outline=color, width=3)
        if i % vstep == 0:
            vt = _num(v, money) + (' ' + _u if _u else '')
            vw = _tw(d, vt, f_val)
            _text(d, (min(max(cx - vw / 2, 2), w - vw - 2), y - 30), vt, f_val, INK)
        if i % lstep == 0:
            lw = _tw(d, lab, f_lab)
            _text(d, (min(max(cx - lw / 2, 2), w - lw - 2), bottom + 12), lab, f_lab, MUTED)
    return _png(img)


def stacked(labels, series, title='', w=900, h=360):
    """أعمدة متراكبة: series = [(label, values, color), ...] — من اليمين للشمال."""
    img, d = _canvas(w, h)
    f_title = _font(21, True)
    f_lab = _font(15)
    f_val = _font(13, True)
    f_leg = _font(14)
    top = 84 if title else 30
    bottom = h - 52
    if title:
        tw = _tw(d, title, f_title)
        _text(d, (w - 24 - tw, 20), title, f_title, INK)
    # مفتاح
    x = 26
    for lab, vals, col in series:
        d.rounded_rectangle([x, 30, x + 16, 46], radius=4, fill=col)
        _text(d, (x + 22, 24), lab, f_leg, MUTED)
        x += 22 + _tw(d, lab, f_leg) + 22
    n = max(1, len(labels))
    totals = [sum(float(s[1][i] or 0) for s in series) for i in range(n)]
    vmax = max(totals + [1.0])
    slot = (w - 60) / float(n)
    bw = min(64, slot * 0.55)
    d.line((24, bottom, w - 24, bottom), fill=GRID, width=2)
    for i in range(n):
        cx = w - 30 - slot * (i + 0.5)
        y = bottom
        for lab, vals, col in series:
            v = float(vals[i] or 0)
            bh = (bottom - top) * (v / vmax)
            if bh > 0:
                d.rectangle([cx - bw / 2, y - bh, cx + bw / 2, y], fill=col)
            y -= bh
        vt = _num(totals[i])
        vw = _tw(d, vt, f_val)
        _text(d, (cx - vw / 2, y - 22), vt, f_val, INK)
        lw = _tw(d, labels[i], f_lab)
        _text(d, (cx - lw / 2, bottom + 12), labels[i], f_lab, MUTED)
    return _png(img)

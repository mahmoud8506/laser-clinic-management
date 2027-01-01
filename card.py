# -*- coding: utf-8 -*-
"""كارت المريضة — وش واحد: لوجو واسم المركز، اسم المريضة ورقم الملف، بيانات الدخول، و QR."""
import io, os
from PIL import Image, ImageDraw, ImageFont, features
import qrcode

try:
    import arabic_reshaper
    from bidi.algorithm import get_display
except Exception:
    arabic_reshaper = None

BASE = os.path.dirname(os.path.abspath(__file__))
FONTS = {'regular': os.path.join(BASE, 'static', 'fonts', 'Cairo-Regular.ttf'),
         'semibold': os.path.join(BASE, 'static', 'fonts', 'Cairo-SemiBold.ttf'),
         'bold': os.path.join(BASE, 'static', 'fonts', 'Cairo-Bold.ttf')}

ROSE = (160, 92, 110)
ROSE_D = (124, 67, 86)
ROSE_L = (247, 233, 236)
INK = (46, 42, 44)
MUTED = (148, 139, 144)
LINE = (238, 230, 223)
BG = (250, 246, 242)
HAS_RAQM = features.check('raqm')


def ar(text):
    text = text or ''
    if HAS_RAQM or arabic_reshaper is None:
        return text
    return get_display(arabic_reshaper.reshape(text))


CUR = {'regular': FONTS['regular'], 'semibold': FONTS['semibold'], 'bold': FONTS['bold']}


COL = {}
LOGO_FILE = {'path': None}


def set_logo(path):
    LOGO_FILE['path'] = path if path and os.path.exists(path) else None


def set_colors(colors):
    if colors:
        COL.update(colors)


def C(name):
    return COL.get(name, {'rose': ROSE, 'rose_d': ROSE_D, 'rose_l': ROSE_L, 'ink': INK,
                          'muted': MUTED, 'line': LINE, 'bg': BG}.get(name, ROSE))


def set_family(family=None, files=None):
    """بيخلي الكارت يستخدم خط البرنامج المختار."""
    if not files:
        return
    base = os.path.join(BASE, 'static', 'fonts')
    for k, w in (('regular', 'Regular'), ('semibold', 'SemiBold'), ('bold', 'Bold')):
        fn = files.get(w) or files.get('Regular')
        if fn:
            CUR[k] = os.path.join(base, fn)


def font(size, weight='regular'):
    return ImageFont.truetype(CUR.get(weight, CUR['regular']), size)


def txt(d, xy, text, f, fill, anchor='ra'):
    kw = {'font': f, 'fill': fill, 'anchor': anchor}
    if HAS_RAQM:
        kw['direction'] = 'rtl'
        kw['language'] = 'ar'
    d.text(xy, ar(text), **kw)


def ltr(d, xy, text, f, fill, anchor='ra'):
    d.text(xy, text, font=f, fill=fill, anchor=anchor)


def build(patient, center_name, center_en, username, password, link, phone='', address=''):
    W, H = 1000, 600
    img = Image.new('RGB', (W, H), C("bg"))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((24, 24, W - 24, H - 24), radius=30, fill=(255, 255, 255), outline=LINE, width=2)
    d.rounded_rectangle((24, 24, W - 24, 34), radius=5, fill=C("rose"))

    # اللوجو واسم المركز
    d.rounded_rectangle((W - 148, 60, W - 60, 148), radius=26, fill=C("rose_l"), outline=(239, 217, 222), width=2)
    if LOGO_FILE['path']:
        try:
            lg = Image.open(LOGO_FILE['path']).convert('RGBA')
            lg.thumbnail((78, 78))
            img.paste(lg, (W - 148 + (88 - lg.width) // 2, 60 + (88 - lg.height) // 2), lg)
            LOGO_FILE['drawn'] = True
        except Exception:
            LOGO_FILE['drawn'] = False
    cx, cy, r = (None, None, None) if LOGO_FILE.get('drawn') else (W - 104, 104, 30)
    if cx is not None:
        d.polygon([(cx, cy - r), (cx + r * 0.28, cy - r * 0.28), (cx + r, cy),
               (cx + r * 0.28, cy + r * 0.28), (cx, cy + r),
                   (cx - r * 0.28, cy + r * 0.28), (cx - r, cy),
                   (cx - r * 0.28, cy - r * 0.28)], fill=C("rose"))
        d.polygon([(cx + r * 0.72, cy + r * 0.66), (cx + r * 0.9, cy + r * 0.95),
                   (cx + r * 0.58, cy + r * 0.95), (cx + r * 0.52, cy + r * 0.8)], fill=C("rose"))

    txt(d, (W - 168, 70), center_name, font(28), INK)
    ltr(d, (W - 168, 112), center_en, font(15), MUTED)
    if address:
        txt(d, (W - 168, 142), address, font(14), MUTED)
    d.line([(60, 178), (W - 60, 178)], fill=C("line"), width=2)

    # اسم المريضة ورقم الملف
    txt(d, (W - 60, 200), 'كارت المريضة', font(17), ROSE_D)
    txt(d, (W - 60, 232), patient['name'], font(38), INK)
    txt(d, (W - 60, 296), 'رقم الملف', font(19), MUTED)
    ltr(d, (W - 200, 298), str(patient['code']), font(19), INK)

    # بيانات الدخول
    d.rounded_rectangle((60, 356, 560, 436), radius=18, fill=C("rose_l"), outline=(239, 217, 222), width=1)
    txt(d, (540, 368), 'اسم المستخدم', font(14), MUTED)
    ltr(d, (540, 394), username, font(24), INK)

    d.rounded_rectangle((60, 452, 560, 532), radius=18, fill=C("rose_l"), outline=(239, 217, 222), width=1)
    txt(d, (540, 464), 'كلمة المرور', font(14), MUTED)
    ltr(d, (540, 490), password, font(24), INK)

    # QR
    qr = qrcode.QRCode(box_size=6, border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(link)
    qr.make(fit=True)
    qimg = qr.make_image(fill_color='#2E2A2C', back_color='white').convert('RGB').resize((196, 196))
    img.paste(qimg, (W - 268, 344))
    txt(d, (W - 288, 544), 'امسحي الكود تفتح صفحة جلساتك', font(15), MUTED)

    ltr(d, (60, 544), link, font(13), ROSE_D, anchor='la')
    out = io.BytesIO()
    img.save(out, 'PNG', optimize=True)
    return out.getvalue()

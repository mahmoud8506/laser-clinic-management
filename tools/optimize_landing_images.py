"""صور اللاندنج: نسخ WebP مضغوطة + تصغير/إعادة ضغط الـJPEG الأصلي.

الاستخدام:
    python3 tools/optimize_landing_images.py static/landing --webp     # يعمل opt/*.webp بس (الافتراضي للنشر)
    python3 tools/optimize_landing_images.py static/landing --jpeg     # يضغط الـJPEG الأصلي (بيحفظ نسخة في landing_src_backup)

الـWebP بيتحفظ في static/landing/opt/ بنفس الاسم، و app.py بيقدّمه لوحده
للمتصفحات اللي بتقبل image/webp — نفس مسار الصورة الأصلي، فمفيش أي تعديل في البيانات.
"""
import os
import shutil
import sys

from PIL import Image

BIG = ('banner', 'gal-', 'team-')
MAX_BIG = 1000
MAX_SMALL = 520


def max_width(name):
    return MAX_BIG if any(name.startswith(p) for p in BIG) else MAX_SMALL


def main():
    folder = sys.argv[1] if len(sys.argv) > 1 else 'static/landing'
    mode = 'webp'
    for flag in ('--webp', '--jpeg'):
        if flag in sys.argv:
            mode = flag[2:]
    quality = 74 if mode == 'webp' else 78
    folder = os.path.abspath(folder)
    src_dir = os.path.abspath(os.path.join(folder, '..', 'landing_src_backup'))
    opt_dir = os.path.join(folder, 'opt')
    os.makedirs(opt_dir, exist_ok=True)
    os.makedirs(src_dir, exist_ok=True)

    before = after = 0
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if not os.path.isfile(path) or not name.lower().endswith(('.jpg', '.jpeg')):
            continue
        backup = os.path.join(src_dir, name)
        if mode == 'jpeg' and not os.path.exists(backup):
            shutil.copy2(path, backup)
        src = backup if (mode == 'jpeg' and os.path.exists(backup)) else path
        size = os.path.getsize(src)
        before += size
        im = Image.open(src)
        w, h = im.size
        limit = max_width(name)
        if w > limit:
            im = im.resize((limit, round(h * limit / w)), Image.LANCZOS)
        if mode == 'webp':
            out = os.path.join(opt_dir, os.path.splitext(name)[0] + '.webp')
            im.convert('RGB').save(out, 'WEBP', quality=quality, method=6)
        else:
            out = path
            im.convert('RGB').save(out, 'JPEG', quality=quality, optimize=True, progressive=True)
        new = os.path.getsize(out)
        after += new
        print('%-22s %6dK -> %6dK %dx%d' % (name, size // 1024, new // 1024,
                                             im.size[0], im.size[1]))
    print('%s TOTAL %dK -> %dK' % (mode, before // 1024, after // 1024))


if __name__ == '__main__':
    main()

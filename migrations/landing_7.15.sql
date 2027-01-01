-- ============================================================
-- 7.15 — الصفحة التعريفية: قوالب + صور
-- ترحيل إضافي بحت: جدولين جداد فقط. مفيش أي تغيير في أي جدول أو عمود موجود.
-- آمن للتشغيل أكثر من مرة (IF NOT EXISTS / INSERT OR IGNORE).
-- ============================================================

CREATE TABLE IF NOT EXISTS landing_templates(
  id          INTEGER PRIMARY KEY,
  code        TEXT UNIQUE NOT NULL,          -- t1 / t2 / t3 / t4 / newyear / ramadan / ...
  name        TEXT NOT NULL,                 -- الاسم اللي يظهر في اللوحة
  kind        TEXT DEFAULT 'base',           -- base = قالب أساسي | season = قالب مناسبة
  is_default  INTEGER DEFAULT 0,             -- القالب الأساسي الحالي (واحد بس)
  active      INTEGER DEFAULT 1,             -- متاح في المكتبة
  auto        INTEGER DEFAULT 1,             -- تفعيل تلقائي في الفترة (للمناسبات)
  from_md     TEXT,                          -- 'MM-DD' بداية الفترة
  to_md       TEXT,                          -- 'MM-DD' نهاية الفترة (يقبل اللف على آخر السنة)
  sort        INTEGER DEFAULT 0,
  created_at  TEXT
);

CREATE TABLE IF NOT EXISTS landing_images(
  id          INTEGER PRIMARY KEY,
  slot        TEXT UNIQUE NOT NULL,          -- banner | gal-1..4 | ba1-before | ba2-after | svc-<service_id>
  path        TEXT,                          -- مسار نسبي تحت static/ (مثال: landing/banner.jpg)
  alt         TEXT,
  service_id  INTEGER,                       -- لو الصورة خاصة بخدمة
  sort        INTEGER DEFAULT 0,
  updated_at  TEXT
);

-- القوالب: 4 أساسية + 8 مناسبات
INSERT OR IGNORE INTO landing_templates(code, name, kind, is_default, active, auto, from_md, to_md, sort, created_at) VALUES
  ('newyear', 'رأس السنة',        'season', 0, 1, 1, '12-25', '01-07', 10, datetime('now')),
  ('ramadan', 'رمضان',            'season', 0, 1, 1, '2027-02-08', '2027-03-08', 20, datetime('now')),
  ('fitr',    'عيد الفطر',        'season', 0, 1, 1, '2027-03-09', '2027-03-11', 30, datetime('now')),
  ('adha',    'عيد الأضحى',       'season', 0, 1, 1, '2027-05-16', '2027-05-18', 40, datetime('now')),
  ('sham',    'شم النسيم',        'season', 0, 1, 1, '2027-05-02', '2027-05-03', 50, datetime('now')),
  ('mawlid',  'المولد النبوي',    'season', 0, 1, 1, '2027-08-14', '2027-08-15', 60, datetime('now')),
  ('women',   'يوم المرأة',       'season', 0, 1, 1, '03-08', '03-08', 70, datetime('now')),
  ('mother',  'عيد الأم',         'season', 0, 1, 1, '03-21', '03-21', 80, datetime('now')),
  ('champagne','شامبانيا — كريمي وذهبي','base', 1, 1, 0, NULL, NULL, 0, datetime('now')),
  ('t1',      'وردي وذهبي فخم',   'base',   0, 1, 0, NULL, NULL, 1, datetime('now')),
  ('t2',      'أبيض نظيف واسع',   'base',   0, 1, 0, NULL, NULL, 2, datetime('now')),
  ('t3',      'غامق أنيق بذهبي',  'base',   0, 1, 0, NULL, NULL, 3, datetime('now')),
  ('t4',      'بطاقات كبيرة بالصور','base', 0, 1, 0, NULL, NULL, 4, datetime('now'));

-- القالب الأساسي المعتمد: شامبانيا (واحد بس)
UPDATE landing_templates SET is_default = CASE WHEN code = 'champagne' THEN 1 ELSE 0 END
  WHERE kind = 'base';

-- الصور الافتراضية (تتبدل من اللوحة)
INSERT OR IGNORE INTO landing_images(slot, path, alt, sort, updated_at) VALUES
  ('banner',    'landing/banner.jpg',    'صورة العيادة',        1, datetime('now')),
  ('gal-1',     'landing/gal-1.jpg',     'استقبال العيادة',     2, datetime('now')),
  ('gal-2',     'landing/gal-2.jpg',     'جلسة ليزر',           3, datetime('now')),
  ('gal-3',     'landing/gal-3.jpg',     'أجهزة العيادة',       4, datetime('now')),
  ('gal-4',     'landing/gal-4.jpg',     'داخل العيادة',        5, datetime('now')),
  ('ba1-before','landing/ba1-before.jpg','قبل — تنعيم البشرة',  5, datetime('now')),
  ('ba1-after', 'landing/ba1-after.jpg', 'بعد — تنعيم البشرة',  6, datetime('now')),
  ('ba2-before','landing/ba2-before.jpg','قبل — فيلر الشفاه',   7, datetime('now')),
  ('ba2-after', 'landing/ba2-after.jpg', 'بعد — فيلر الشفاه',   8, datetime('now')),
  ('svc-default','landing/svc-derma.jpg','صورة خدمة افتراضية',  9, datetime('now'));

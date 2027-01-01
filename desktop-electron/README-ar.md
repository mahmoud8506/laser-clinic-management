# غلاف الويندوز (Electron) — نسخة محفوظة داخل المستودع

المشروع الأصلي للغلاف في مجلد منفصل على جهاز التطوير:
`CandlesClinic-System/web-desktop-app/`

الملفات هنا نسخة من `electron/` بعد تعديل «واتساب جوه البرنامج»، عشان التعديل ما يضيعش لو الجهاز اتصفّر.

## اللي اتغير في main.cjs
- أي رابط واتساب (`wa.me` أو `web.whatsapp.com`) بقى يفتح في **نافذة داخلية** جوه البرنامج (BrowserWindow بعنوان «واتساب») بدل المتصفح الخارجي.
- دالة `toWhatsAppWeb(url)` بتحوّل `https://wa.me/<رقم>?text=...` إلى
  `https://web.whatsapp.com/send?phone=<رقم>&text=...`.
- باقي الروابط الخارجية زي ما هي: `shell.openExternal`.

## إزاي ترجّع التعديل على مشروع الديسكتوب
```
cp desktop-electron/main.cjs      <مشروع الديسكتوب>/electron/main.cjs
cp desktop-electron/preload.cjs   <مشروع الديسكتوب>/electron/preload.cjs
```
وبعد كده بناء الويندوز كالمعتاد (`npm run desktop:dist`).

ملاحظة: ده غلاف الديسكتوب بس. نسخة الموبايل (APK) في مجلد `android/` في نفس المستودع.

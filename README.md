# RR

موقع محادثات عربي مباشر مع حسابات، حالة اتصال وكتابة، حظر وكتم، ولوحة إدارة للمطوّر.

## التشغيل على Windows

```powershell
cd RR
py -m pip install -r requirements.txt
$env:RR_SECRET_KEY = "ضع-هنا-نصا-عشوائيا-طويلا"
py app.py
```

ثم افتح: `http://localhost:5000`

## حساب المطوّر الافتراضي

- الاسم: `RR`
- كلمة المرور: `i love you R`

غيّر كلمة المرور قبل نشر الموقع للعامة. لا تُحفظ كلمات المرور كنص واضح؛ التطبيق يستخدم تشفير `scrypt`.

## النشر والمشاركة

التطبيق جاهز لمنصة تدعم Python واتصالات WebSocket مثل Render أو Railway:

- أمر التثبيت: `pip install -r requirements.txt`
- أمر التشغيل: `gunicorn --worker-class gthread -w 1 --threads 100 -b 0.0.0.0:$PORT app:app`
- متغير مطلوب: `RR_SECRET_KEY` بقيمة عشوائية طويلة
- استخدم قرصًا دائمًا واحفظ قاعدة البيانات عليه عبر `RR_DATABASE`
- فعّل `RR_SECURE_COOKIES=1` عند استخدام HTTPS

زر «مشاركة» يشارك رابط الموقع المنشور أو ينسخه تلقائيًا.

## ملاحظات

- البيانات محفوظة في SQLite داخل `rr.db` افتراضيًا.
- شغّل نسخة خادم واحدة مع SQLite وحالة الاتصال الحالية.
- للنشر واسع النطاق، انقل البيانات إلى PostgreSQL وحالة Socket.IO إلى Redis.

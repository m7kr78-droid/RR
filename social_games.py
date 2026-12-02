"""Social media and game APIs registered by :func:`register_social_games`.

The module deliberately depends only on Flask, Werkzeug and the helpers supplied
by the main application.  All game state is stored as JSON in SQLite and is
changed only by authenticated server-side actions.
"""

import json
import mimetypes
import secrets
import shutil
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import jsonify, request, send_from_directory
from werkzeug.utils import secure_filename


IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
VIDEO_TYPES = {
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
    "video/3gpp": ".3gp",
    "video/3gp": ".3gp",
}
AUDIO_TYPES = {
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/m4a": ".m4a",
    "audio/aac": ".aac",
    "audio/x-aac": ".aac",
    "audio/aacp": ".aac",
    "audio/ogg": ".ogg",
    "audio/opus": ".ogg",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
    "audio/webm": ".webm",
    "audio/3gpp": ".3gp",
    "audio/3gp": ".3gp",
    "audio/amr": ".amr",
    "audio/flac": ".flac",
    "audio/x-flac": ".flac",
    "audio/x-caf": ".caf",
}
GENERIC_MIME = {"", "application/octet-stream", "binary/octet-stream", "application/binary"}
IMAGE_EXT = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".webp": "image/webp", ".gif": "image/gif",
}
VIDEO_EXT = {
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm",
    ".mov": "video/quicktime", ".3gp": "video/3gpp",
}
AUDIO_EXT = {
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac",
    ".ogg": "audio/ogg", ".oga": "audio/ogg", ".opus": "audio/ogg",
    ".wav": "audio/wav", ".webm": "audio/webm", ".3gp": "audio/3gpp",
    ".amr": "audio/amr", ".flac": "audio/flac", ".caf": "audio/x-caf",
}
SOCIAL_ROLES = {"user", "developer", "helper"}
GAME_TYPES = {"xo", "uno", "seenjeem", "baloot"}


SEEN_POINTS = (100, 200, 400, 600)
SEEN_ICONS = {
    "عامة": "general",
    "سيارات": "cars",
    "تاريخ": "history",
    "جغرافيا": "geo",
    "علوم": "science",
    "رياضة": "sport",
    "تقنية": "tech",
    "حيوانات": "animals",
    "طبخ": "cooking",
    "فضاء": "space",
    "أفلام": "films",
    "ألغاز": "puzzles",
    "إسلام": "islam",
    "السعودية": "saudi",
    "أدب": "books",
    "طبيعة": "nature",
    "كرة": "football",
    "لغات": "languages",
    "طقس": "weather",
    "فنون": "arts",
    "بيت": "home",
}
SEEN_TOPICS = {
    "عامة": ("معلومات", "حول العالم"),
    "سيارات": ("على الطريق", "الشركات"),
    "تاريخ": ("إسلامي", "عالمي"),
    "جغرافيا": ("مدن", "عالم"),
    "علوم": ("حياة", "فيزياء"),
    "رياضة": ("ملعب", "بطولات"),
    "تقنية": ("أجهزة", "شبكات"),
    "حيوانات": ("أليفة", "برية"),
    "طبخ": ("مطبخ", "أكلات"),
    "فضاء": ("كواكب", "رحلات"),
    "أفلام": ("رسوم", "سينما"),
    "ألغاز": ("حساب", "فوازير"),
    "إسلام": ("عبادات", "قرآن"),
    "السعودية": ("مدن", "دولة"),
    "أدب": ("شعر", "كتب"),
    "طبيعة": ("أرض", "سماء"),
    "كرة": ("أساسيات", "بطولات"),
    "لغات": ("عربية", "عالمية"),
    "طقس": ("جو", "فصول"),
    "فنون": ("رسم", "معارض"),
    "بيت": ("البيت", "اليوم"),
}
SEEN_QUESTIONS = {
    "عامة": [
        (100, "كم يوماً في الأسبوع؟", "سبعة"),
        (100, "ما اسم الشهر الذي يأتي بعد رمضان؟", "شوال"),
        (200, "ما عاصمة المملكة العربية السعودية؟", "الرياض"),
        (200, "كم لوناً ظاهراً في علم السعودية؟", "اثنان"),
        (400, "ما اللغة الرسمية في البرازيل؟", "البرتغالية"),
        (400, "من رسم لوحة الموناليزا؟", "ليوناردو دا فينشي"),
        (600, "ما اسم أقدم جامعة ما زالت تعمل في العالم؟", "جامعة القرويين"),
        (600, "في أي عام تأسست الأمم المتحدة؟", "1945"),
    ],
    "سيارات": [
        (100, "كم عجلة للسيارة العادية؟", "أربع"),
        (100, "ما لون إشارة التوقف؟", "أحمر"),
        (200, "ما الشركة التي تصنع سيارة كامري؟", "تويوتا"),
        (200, "ماذا نسمّي المكان المخصص لإيقاف السيارات؟", "موقف"),
        (400, "في أي دولة تأسست شركة مرسيدس بنز؟", "ألمانيا"),
        (400, "ماذا يعني الاختصار ABS في السيارة؟", "نظام منع انغلاق المكابح"),
        (600, "من اخترع أول سيارة عملية بمحرك بنزين؟", "كارل بنز"),
        (600, "ما اسم أول سيارة إنتاجية هجينة واسعة الانتشار؟", "تويوتا بريوس"),
    ],
    "تاريخ": [
        (100, "في أي مدينة وُلد النبي محمد صلى الله عليه وسلم؟", "مكة"),
        (100, "ما اسم أول مسجد بُني في الإسلام؟", "مسجد قباء"),
        (200, "من هو أول الخلفاء الراشدين؟", "أبو بكر الصديق"),
        (200, "في أي شهر هجري وقعت غزوة بدر؟", "رمضان"),
        (400, "من أسس الدولة السعودية الأولى؟", "الإمام محمد بن سعود"),
        (400, "في أي عام انتهت الحرب العالمية الثانية؟", "1945"),
        (600, "ما اسم المعاهدة التي أنهت الحرب العالمية الأولى؟", "معاهدة فرساي"),
        (600, "من قاد المسلمين في معركة حطين؟", "صلاح الدين الأيوبي"),
    ],
    "جغرافيا": [
        (100, "ما عاصمة مصر؟", "القاهرة"),
        (100, "في أي قارة تقع السعودية؟", "آسيا"),
        (200, "ما أكبر قارة في العالم؟", "آسيا"),
        (200, "ما البحر الذي يفصل السعودية عن مصر؟", "البحر الأحمر"),
        (400, "ما أطول نهر في أوروبا؟", "نهر الفولغا"),
        (400, "ما عاصمة أستراليا؟", "كانبرا"),
        (600, "ما الدولة التي يمر بها خط الاستواء ومدار الجدي؟", "البرازيل"),
        (600, "ما أعمق نقطة معروفة في محيطات العالم؟", "خندق ماريانا"),
    ],
    "علوم": [
        (100, "ما أقرب نجم إلى الأرض؟", "الشمس"),
        (100, "ما الغاز الذي يتنفسه الإنسان؟", "الأكسجين"),
        (200, "ما الكوكب المعروف بالكوكب الأحمر؟", "المريخ"),
        (200, "كم قلباً في جسم الإنسان؟", "واحد"),
        (400, "ما وحدة قياس المقاومة الكهربائية؟", "الأوم"),
        (400, "كم عدد الكروموسومات لدى الإنسان؟", "46"),
        (600, "ما العنصر الذي رمزه الكيميائي W؟", "التنغستن"),
        (600, "ما اسم العملية التي تنقسم فيها الخلية إلى خليتين متماثلتين؟", "الانقسام المتساوي"),
    ],
    "رياضة": [
        (100, "بأي جزء تُلعب كرة القدم غالباً؟", "القدم"),
        (100, "كم حلقة في شعار الأولمبياد؟", "خمس"),
        (200, "كم لاعباً في فريق كرة القدم داخل الملعب؟", "11"),
        (200, "كم شوطاً في مباراة كرة السلة؟", "أربعة"),
        (400, "ما الدولة التي استضافت كأس العالم 2022؟", "قطر"),
        (400, "كم يبلغ طول سباق الماراثون تقريباً بالكيلومتر؟", "42.195"),
        (600, "من أول منتخب فاز بكأس العالم لكرة القدم؟", "الأوروغواي"),
        (600, "ما الرياضة التي تستخدم مصطلح بيردي وإيغل؟", "الغولف"),
    ],
    "تقنية": [
        (100, "ما الجهاز الصغير الذي نحمله للاتصال؟", "الجوال"),
        (100, "ماذا نسمّي الشبكة التي تربط العالم؟", "الإنترنت"),
        (200, "من الشركة التي صنعت نظام ويندوز؟", "مايكروسوفت"),
        (200, "ما اسم الشاشة التي نلمسها بالإصبع؟", "شاشة لمس"),
        (400, "ماذا يعني الاختصار CPU؟", "وحدة المعالجة المركزية"),
        (400, "في أي عام أُطلق أول آيفون؟", "2007"),
        (600, "من كتبت أول خوارزمية مخصصة للآلة؟", "آدا لوفليس"),
        (600, "ما البروتوكول الأساسي لنقل صفحات الويب؟", "HTTP"),
    ],
    "حيوانات": [
        (100, "ما الحيوان الملقّب بسفينة الصحراء؟", "الجمل"),
        (100, "كم رجلاً للقط؟", "أربع"),
        (200, "ما أسرع حيوان بري؟", "الفهد"),
        (200, "ما الحيوان صاحب أطول رقبة؟", "الزرافة"),
        (400, "ما أكبر حيوان يعيش على الأرض؟", "الحوت الأزرق"),
        (400, "كم حجرة في معدة الجمل؟", "ثلاث"),
        (600, "ما أصغر طائر معروف؟", "طائر النحلة الطنان"),
        (600, "أي حيوان يملك أكبر دماغ؟", "حوت العنبر"),
    ],
    "طبخ": [
        (100, "ما المكوّن الأساسي للخبز؟", "الدقيق"),
        (100, "من أي حبوب تُصنع القهوة؟", "البن"),
        (200, "ما الدولة التي تشتهر بالسوشي؟", "اليابان"),
        (200, "ما درجة غليان الماء المئوية عند سطح البحر؟", "100"),
        (400, "ما الجبنة الإيطالية البيضاء الطرية شائعة الاستخدام؟", "موتزاريلا"),
        (400, "من أي نبات يأتي زيت الزيتون؟", "الزيتون"),
        (600, "ما أغلى توابل العالم وزناً في العادة؟", "الزعفران"),
        (600, "من أي جزء في نبات الفانيلا تُستخرج نكهتها؟", "القرون"),
    ],
    "فضاء": [
        (100, "ما اسم كوكبنا؟", "الأرض"),
        (100, "ماذا نسمّي القمر عندما يكتمل نوره؟", "بدر"),
        (200, "كم قمراً طبيعياً للأرض؟", "واحد"),
        (200, "ما الكوكب الأقرب إلى الشمس؟", "عطارد"),
        (400, "من أول إنسان مشى على القمر؟", "نيل أرمسترونغ"),
        (400, "كم تستغرق الأرض تقريباً للدوران حول الشمس؟", "سنة"),
        (600, "ما اسم المجرة التي تقع فيها الأرض؟", "درب التبانة"),
        (600, "ما الكوكب صاحب أكبر عدد معروف من الأقمار؟", "زحل"),
    ],
    "أفلام": [
        (100, "ماذا نسمّي من يؤدي دوراً في فيلم؟", "ممثل"),
        (100, "أين تُعرض الأفلام على شاشة كبيرة؟", "السينما"),
        (200, "ما اسم الشبل في فيلم الأسد الملك؟", "سيمبا"),
        (200, "من أخرج فيلم تايتنك؟", "جيمس كاميرون"),
        (400, "في أي عام عُرض فيلم مغني الجاز؟", "1927"),
        (400, "ما جنسية المخرج هاياو ميازاكي؟", "ياباني"),
        (600, "ما أول فيلم رسوم طويل أنتجته ديزني؟", "بيضاء الثلج والأقزام السبعة"),
        (600, "من أدى دور الجوكر في فيلم فارس الظلام؟", "هيث ليدجر"),
    ],
    "ألغاز": [
        (100, "كم يساوي 5 + 5؟", "10"),
        (100, "ما الذي يكتب ولا يقرأ؟", "القلم"),
        (200, "أطير بلا جناح وأبكي بلا عين، فمن أنا؟", "السحاب"),
        (200, "ما العدد الذي إذا ضُرب في نفسه صار 81؟", "9"),
        (400, "لي مدن بلا بيوت وأنهار بلا ماء، فما أنا؟", "الخريطة"),
        (400, "عدد إذا أضفت إليه 12 ثم قسمته على 4 صار 8، فما هو؟", "20"),
        (600, "ما الذي كلما زاد نقص؟", "العمر"),
        (600, "تجاوزت صاحب المركز الثاني في السباق، ففي أي مركز أصبحت؟", "الثاني"),
    ],
    "إسلام": [
        (100, "كم عدد أركان الإسلام؟", "خمسة"),
        (100, "ما اسم كتاب الله؟", "القرآن"),
        (200, "في أي شهر نزل القرآن؟", "رمضان"),
        (200, "كم ركعة في صلاة الفجر؟", "ركعتان"),
        (400, "ما أول سورة في المصحف؟", "الفاتحة"),
        (400, "من هو خاتم الأنبياء؟", "محمد صلى الله عليه وسلم"),
        (600, "ما السورة التي تعدل ثلث القرآن؟", "الإخلاص"),
        (600, "كم سورة في القرآن الكريم؟", "114"),
    ],
    "السعودية": [
        (100, "ما عاصمة السعودية؟", "الرياض"),
        (100, "ما لون علم السعودية؟", "أخضر"),
        (200, "على أي بحر تقع جدة؟", "البحر الأحمر"),
        (200, "ما العملة الرسمية في السعودية؟", "الريال"),
        (400, "في أي مدينة يوجد المسجد النبوي؟", "المدينة المنورة"),
        (400, "ما اسم البرج المعروف في وسط الرياض؟", "برج المملكة"),
        (600, "في أي عام هجري تأسست الدولة السعودية الأولى؟", "1139"),
        (600, "ما المنطقة التي تقع فيها مدينة أبها؟", "عسير"),
    ],
    "أدب": [
        (100, "ماذا نسمّي كلمات القصيدة المرتبة؟", "أبياتاً"),
        (100, "من يكتب الرواية؟", "روائي"),
        (200, "ما جمع كلمة بيت في الشعر؟", "أبيات"),
        (200, "ما البحر الشعري المشهور بوزن مفاعيلن؟", "الهزج"),
        (400, "من صاحب معلقة «قفا نبكِ»؟", "امرؤ القيس"),
        (400, "من كتب رواية مدن الملح؟", "عبد الرحمن منيف"),
        (600, "من صاحب كتاب البيان والتبيين؟", "الجاحظ"),
        (600, "ما اسم القافية إذا توحّد حرفها الأخير؟", "الروي"),
    ],
    "طبيعة": [
        (100, "ما الذي يسقط من السحاب مطراً؟", "الماء"),
        (100, "ما لون ورق الشجر غالباً؟", "أخضر"),
        (200, "ما أكبر محيط على الأرض؟", "المحيط الهادئ"),
        (200, "ماذا نسمّي مكان عيش الأسد غالباً؟", "السافانا"),
        (400, "ما أعلى قمة جبلية في العالم؟", "إفرست"),
        (400, "ما الغاز الأكثر وجوداً في الهواء؟", "النيتروجين"),
        (600, "ما اسم الظاهرة التي تلوّن السماء ليلاً قرب القطب؟", "الشفق القطبي"),
        (600, "ما أطول سلسلة جبال في العالم؟", "جبال الأنديز"),
    ],
    "كرة": [
        (100, "بأي قدم تُلعب كرة القدم؟", "القدم"),
        (100, "كم مرمى في ملعب كرة القدم؟", "اثنان"),
        (200, "كم دقيقة في الشوط الواحد عادة؟", "45"),
        (200, "ما اسم من يحرس المرمى؟", "حارس المرمى"),
        (400, "كم تبديلاً كان مسموحاً قديماً في أغلب البطولات قبل التوسيع؟", "ثلاثة"),
        (400, "ما الدولة التي فازت بكأس العالم 2018؟", "فرنسا"),
        (600, "من سجّل هدف اليد الشهير في نهائي 1986؟", "دييغو مارادونا"),
        (600, "ما النادي الذي يلقّب بالملكي في إسبانيا؟", "ريال مدريد"),
    ],
    "لغات": [
        (100, "ما اللغة التي نتحدث بها الآن؟", "العربية"),
        (100, "بأي اتجاه تُكتب العربية؟", "من اليمين إلى اليسار"),
        (200, "كم حرفاً في الأبجدية العربية؟", "28"),
        (200, "ما اللغة الرسمية في فرنسا؟", "الفرنسية"),
        (400, "ما اللغة التي تُكتب بالمقاطع اليابانية والكانجي؟", "اليابانية"),
        (400, "ما أكثر لغة أمّ يتحدث بها الناس في العالم؟", "الصينية الماندرين"),
        (600, "من أي عائلة لغوية تنحدر العربية؟", "اللغات السامية"),
        (600, "ما الحرف العربي الذي لا يتصل بما بعده؟", "ا د ذ ر ز و"),
    ],
    "طقس": [
        (100, "ما لون السماء في النهار الصافي؟", "أزرق"),
        (100, "ماذا نسمّي نزول الماء من السحاب؟", "مطر"),
        (200, "كم فصلاً في السنة؟", "أربعة"),
        (200, "ما الفصل الذي يأتي بعد الشتاء؟", "الربيع"),
        (400, "ماذا نسمّي الجهاز الذي يقيس الحرارة؟", "ميزان الحرارة"),
        (400, "ما اسم الرياح المحمّلة بالغبار؟", "عاصفة ترابية"),
        (600, "ما اسم القوس الملون الذي يظهر بعد المطر؟", "قوس قزح"),
        (600, "من أي جهة تشرق الشمس؟", "الشرق"),
    ],
    "فنون": [
        (100, "بماذا يلوّن الرسام لوحته غالباً؟", "الفرشاة"),
        (100, "أين تُعرض اللوحات للجمهور؟", "في المعرض"),
        (200, "ما اللوحة التي تُخلط عليها الألوان؟", "لوحة الألوان"),
        (200, "ماذا نسمّي الشكل المصنوع من الحجر أو المعدن؟", "تمثال"),
        (400, "من رسم لوحة ليلة النجوم؟", "فينسنت فان غوخ"),
        (400, "ما اسم فن طي الورق الياباني؟", "أوريغامي"),
        (600, "في أي مدينة يقع متحف اللوفر؟", "باريس"),
        (600, "ماذا نسمّي الصورة المكوّنة من قطع صغيرة ملونة؟", "فسيفساء"),
    ],
    "بيت": [
        (100, "أين ننام في البيت؟", "على السرير"),
        (100, "ماذا نفتح لنخرج من الغرفة؟", "الباب"),
        (200, "ما اسم مكان الطبخ في البيت؟", "المطبخ"),
        (200, "ما الذي يضيء الغرفة في الليل؟", "المصباح"),
        (400, "كم دقيقة في الساعة الواحدة؟", "60"),
        (400, "كم ساعة في اليوم؟", "24"),
        (600, "ما الجهاز الذي يبرّد هواء الغرفة؟", "المكيف"),
        (600, "ماذا نسمّي الماء إذا تجمّد ثم تساقط؟", "الثلج"),
    ],
}

_EXTRA_SEEN = {
    "عامة": [
        (100, "كم فصلاً في السنة؟", "أربعة"),
        (100, "ما لون السماء في النهار الصافي؟", "أزرق"),
        (200, "كم شهراً في السنة الميلادية؟", "12"),
        (200, "ما عاصمة الإمارات؟", "أبوظبي"),
        (400, "ما أصغر قارة؟", "أستراليا"),
        (400, "كم عظماً تقريباً في جسم الإنسان البالغ؟", "206"),
        (600, "ما اسم الخط الذي يقسم الأرض إلى شمال وجنوب؟", "خط الاستواء"),
        (600, "في أي قارة تقع صحراء أتاكاما؟", "أمريكا الجنوبية"),
    ],
    "سيارات": [
        (100, "ماذا نسمّي مقود السيارة؟", "الدركسيون"),
        (100, "ما الذي يضيء الطريق ليلاً في السيارة؟", "الأنوار"),
        (200, "ما الشركة التي تصنع سيارة باترول؟", "نيسان"),
        (200, "ماذا نضع في خزان السيارة لتسير؟", "الوقود"),
        (400, "ما اسم الإطار الاحتياطي الصغير أحياناً؟", "الإطار الاحتياطي"),
        (400, "في أي دولة صُنعت علامة بي إم دبليو؟", "ألمانيا"),
        (600, "ماذا يعني نظام ESP في السيارة؟", "نظام الثبات الإلكتروني"),
        (600, "في أي عام صنع كارل بنز سيارته الأولى؟", "1886"),
    ],
    "تاريخ": [
        (100, "ما اسم القبلتين؟", "المسجد الأقصى ثم الكعبة"),
        (100, "أين هاجر النبي إلى المدينة؟", "من مكة"),
        (200, "من بنى الكعبة مع ابنه في الرواية المعروفة؟", "إبراهيم"),
        (200, "ما اسم والدة النبي؟", "آمنة"),
        (400, "في أي عام ميلادي توحدت المملكة العربية السعودية على اسمها الحالي؟", "1932"),
        (400, "من كان قائد المسلمين في القادسية؟", "سعد بن أبي وقاص"),
        (600, "ما اسم الحضارة التي بنت الأهرامات؟", "الحضارة المصرية"),
        (600, "في أي عام سقطت غرناطة؟", "1492"),
    ],
    "جغرافيا": [
        (100, "ما عاصمة الكويت؟", "الكويت"),
        (100, "ما البحر الذي يحدّ السعودية شرقاً؟", "الخليج العربي"),
        (200, "ما أطول نهر في العالم غالباً في التصنيف الشائع؟", "النيل"),
        (200, "في أي قارة تقع المغرب؟", "أفريقيا"),
        (400, "ما عاصمة كندا؟", "أوتاوا"),
        (400, "ما المضيق الذي يفصل آسيا عن أمريكا؟", "مضيق بيرنغ"),
        (600, "ما أكبر دولة عربية من حيث المساحة؟", "الجزائر"),
        (600, "ما أكبر صحراء حارة في العالم؟", "الصحراء الكبرى"),
    ],
    "علوم": [
        (100, "ما حالة الماء عندما يتجمد؟", "صلبة"),
        (100, "ماذا نرى في السماء ليلاً غير القمر؟", "النجوم"),
        (200, "ما الكوكب الأكبر في المجموعة الشمسية؟", "المشتري"),
        (200, "ما العضو الذي يضخ الدم؟", "القلب"),
        (400, "ما سرعة الضوء التقريبية في الفراغ بالكيلومتر في الثانية؟", "300000"),
        (400, "ما الرمز الكيميائي للذهب؟", "Au"),
        (600, "ما اسم القوة التي تُبقي الكواكب في مداراتها؟", "الجاذبية"),
        (600, "ما وحدة قياس القوة؟", "النيوتن"),
    ],
    "رياضة": [
        (100, "ما الرياضة التي تستخدم مضرباً وكرة صفراء صغيرة؟", "التنس"),
        (100, "كم لاعباً أساسياً في فريق كرة السلة داخل الملعب؟", "5"),
        (200, "في أي رياضة يُستخدم مصطلح الضربة القاضية؟", "الملاكمة"),
        (200, "كم شوطاً في مباراة كرة الطائرة عادة حتى الفوز؟", "ثلاثة من خمسة"),
        (400, "ما الدولة التي اخترعت رياضة الجودو؟", "اليابان"),
        (400, "كم حلقة في العلم الأولمبي؟", "خمس"),
        (600, "من الرياضي الذي لُقّب بالبرق في الجري؟", "يوسين بولت"),
        (600, "في أي مدينة أُقيمت أول دورة أولمبية حديثة؟", "أثينا"),
    ],
    "تقنية": [
        (100, "ماذا نسمّي الرسالة القصيرة في الجوال؟", "رسالة"),
        (100, "ما الجهاز الذي نكتب عليه بحروف؟", "لوحة المفاتيح"),
        (200, "ما الشركة التي صنعت أندرويد؟", "جوجل"),
        (200, "ماذا يعني زر الإرسال في المحادثات؟", "إرسال الرسالة"),
        (400, "ما اسم الذاكرة المؤقتة السريعة في الحاسب؟", "رام"),
        (400, "ماذا يعني HTTPS زيادة على HTTP؟", "اتصال مشفّر"),
        (600, "من أسّس شركة أبل مع ستيف وزنياك؟", "ستيف جوبز"),
        (600, "ما لغة البرمجة التي سُمّيت على اسم ثعبان؟", "بايثون"),
    ],
    "حيوانات": [
        (100, "ما صوت الأسد؟", "زئير"),
        (100, "أين يعيش السمك؟", "الماء"),
        (200, "ما الطائر الذي لا يطير ويعيش في القطب؟", "البطريق"),
        (200, "ما الحيوان الذي يُضرب به المثل في البطء؟", "السلحفاة"),
        (400, "كم جناحاً للنحلة؟", "أربعة"),
        (400, "ما أكبر قطة برية؟", "الببر"),
        (600, "ما الحيوان الذي ينام وعيناه مفتوحتان غالباً؟", "الدولفين"),
        (600, "ما الحيوان الذي يغيّر لون جلده؟", "الحرباء"),
    ],
    "طبخ": [
        (100, "ما الذي نضيفه للشاهي ليحلو؟", "السكر"),
        (100, "من أي حيوان يأتي الحليب غالباً؟", "البقرة"),
        (200, "ما الطبق السعودي المشهور من الأرز واللحم؟", "الكبسة"),
        (200, "ماذا نسمّي خبز التنور الرقيق؟", "خبز"),
        (400, "ما الدولة التي تشتهر بالمكرونة؟", "إيطاليا"),
        (400, "من أي حبة يُصنع الخبز الأبيض غالباً؟", "القمح"),
        (600, "ما درجة حرارة فرن البيتزا الحطبية تقريباً؟", "عالية جداً فوق 300 مئوية"),
        (600, "ما التخمير الذي ينفخ العجين؟", "الخميرة"),
    ],
    "فضاء": [
        (100, "هل الشمس نجم أم كوكب؟", "نجم"),
        (100, "متى نرى القمر غالباً؟", "في الليل"),
        (200, "ما اسم مركبة رواد الفضاء؟", "صاروخ أو مركبة فضائية"),
        (200, "كم كوكباً أساسياً في المجموعة الشمسية؟", "ثمانية"),
        (400, "ما الكوكب الذي له حلقات ظاهرة؟", "زحل"),
        (400, "من أول رائد فضاء دار حول الأرض؟", "يوري غاغارين"),
        (600, "ما اسم التلسكوب الفضائي الشهير الذي أُطلق عام 1990؟", "هابل"),
        (600, "ما الوحدة التي تُقاس بها المسافات بين النجوم؟", "السنة الضوئية"),
    ],
    "أفلام": [
        (100, "ماذا نسمّي قصة الفيلم المكتوبة؟", "سيناريو"),
        (100, "من يحرّك الكاميرا في التصوير؟", "المصوّر"),
        (200, "ما اسم السمكة في فيلم نيمو؟", "نيمو"),
        (200, "في أي مدينة تدور أحداث أغلب أفلام هوليوود إنتاجاً؟", "لوس أنجلوس"),
        (400, "من أخرج فيلم الأب الروحي؟", "فرانسيس فورد كوبولا"),
        (400, "من أخرج فيلم إنسبشن؟", "كريستوفر نولان"),
        (600, "ما أول فيلم ناطق مشهور عام 1927؟", "مغني الجاز"),
        (600, "ما الاستوديو الذي أنتج سلسلة توي ستوري؟", "بيكسار"),
    ],
    "ألغاز": [
        (100, "كم يساوي 7 + 3؟", "10"),
        (100, "ما الشيء الذي يكبر ولا يمشي؟", "العمر"),
        (200, "له أوراق وما هو بشجر، فما هو؟", "الكتاب"),
        (200, "ما العدد التالي في 2 4 6؟", "8"),
        (400, "أمشي بلا قدمين وأشير بلا يدين، فما أنا؟", "الساعة"),
        (400, "إذا كان عندك 3 تفاحات وأخذت اثنتين، كم معك؟", "اثنتان"),
        (600, "ما الذي تراه ولا يراك؟", "خيالك أو الصورة"),
        (600, "ما الذي يجري بلا قدمين؟", "الماء"),
    ],
}
for _name, _items in _EXTRA_SEEN.items():
    SEEN_QUESTIONS.setdefault(_name, []).extend(_items)


def topic_key(category, topic):
    return f"{category} / {topic}"


def seen_topic_bank():
    bank = {}
    for category, items in SEEN_QUESTIONS.items():
        topics = SEEN_TOPICS[category]
        grouped = {topic: [] for topic in topics}
        by_points = {}
        for points, question, answer in items:
            by_points.setdefault(points, []).append((question, answer))
        for points in SEEN_POINTS:
            for index, pair in enumerate(by_points.get(points, [])):
                grouped[topics[index % len(topics)]].append((points, pair[0], pair[1]))
        bank[category] = grouped
    return bank


def seen_catalog():
    return [
        {
            "name": category,
            "image": f"/static/seen/{SEEN_ICONS[category]}.jpg",
            "questions": [
                {"points": points, "slot": slot}
                for points in SEEN_POINTS
                for slot in (0, 1)
            ],
            "topics": [
                {"name": topic, "key": topic_key(category, topic)}
                for topic in SEEN_TOPICS[category]
            ],
        }
        for category in SEEN_QUESTIONS
    ]


BALOOT_RULES = {
    "name": "البلوت السعودي",
    "players": 4,
    "teams": 2,
    "team_seats": [[0, 2], [1, 3]],
    "deck": {
        "cards": 32,
        "suits": ["سباتي", "هاص", "ديمن", "شيريا"],
        "ranks": ["7", "8", "9", "10", "ولد", "بنت", "شايب", "إكة"],
    },
    "modes": {
        "sun": {
            "arabic": "صن",
            "rank_order": ["إكة", "10", "شايب", "بنت", "ولد", "9", "8", "7"],
            "card_points": {"إكة": 11, "10": 10, "شايب": 4, "بنت": 3, "ولد": 2, "9": 0, "8": 0, "7": 0},
            "total_card_points": 130,
        },
        "hokm": {
            "arabic": "حكم",
            "trump_order": ["ولد", "9", "إكة", "10", "شايب", "بنت", "8", "7"],
            "trump_points": {"ولد": 20, "9": 14, "إكة": 11, "10": 10, "شايب": 4, "بنت": 3, "8": 0, "7": 0},
            "plain_points": {"إكة": 11, "10": 10, "شايب": 4, "بنت": 3, "ولد": 2, "9": 0, "8": 0, "7": 0},
            "total_card_points": 162,
        },
    },
    "deal": {
        "first_round": 3,
        "second_round": 2,
        "description": "يوزع لكل لاعب 3 ورقات ثم ورقتان، وتستكمل الأوراق بعد المزايدة.",
    },
    "target_score": 152,
    "projects": {
        "الحكم": "سرا 2، خمسين 5، مائة 10، بلوت 2، ولا توجد أربعمائة",
        "الصن": "سرا 4، خمسين 10، مائة 20، أربعمائة 40، ولا يوجد بلوت",
    },
    "notes": [
        "يلزم أربعة لاعبين، وكل لاعبين متقابلين فريق واحد.",
        "يجب اتباع نوع الورقة المفتوحة متى كان ذلك ممكناً.",
        "في الحكم تطبق أولوية وقوة أوراق الحكم وفق القواعد السعودية.",
        "الفريق الذي يصل إلى 152 نقطة يفوز بالمباراة، مع تطبيق قواعد التكويش والمشاريع المتفق عليها.",
        "هذه الواجهة توفر اللوبي والقواعد والدردشة فقط؛ محرك لعب الأوراق غير مفعّل بعد.",
    ],
}


def register_social_games(
    app,
    socketio,
    get_db,
    current_user,
    require_auth,
    now,
    database_path,
    upload_root,
    update_streak=None,
):
    """Initialize storage and attach all social/game routes to ``app``."""
    if app.extensions.get("social_games_registered"):
        return
    app.extensions["social_games_registered"] = True

    upload_root = Path(upload_root)
    media_root = upload_root / "social"
    sound_root = upload_root / "sounds"
    chat_root = upload_root / "chat"
    media_root.mkdir(parents=True, exist_ok=True)
    sound_root.mkdir(parents=True, exist_ok=True)
    chat_root.mkdir(parents=True, exist_ok=True)
    Path(database_path).parent.mkdir(parents=True, exist_ok=True)

    schema = """
    PRAGMA foreign_keys = ON;
    CREATE TABLE IF NOT EXISTS social_streak_posts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sender_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        media_name TEXT NOT NULL,
        media_type TEXT NOT NULL CHECK(media_type IN ('photo','video','audio')),
        mime_type TEXT NOT NULL,
        origin TEXT NOT NULL CHECK(origin IN ('camera','gallery')),
        audience TEXT NOT NULL CHECK(audience IN ('global','direct')),
        caption TEXT NOT NULL DEFAULT '',
        sent_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS social_streak_recipients (
        post_id INTEGER NOT NULL REFERENCES social_streak_posts(id) ON DELETE CASCADE,
        recipient_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        PRIMARY KEY(post_id, recipient_id)
    );
    CREATE INDEX IF NOT EXISTS idx_social_streak_sender ON social_streak_posts(sender_id, id DESC);
    CREATE INDEX IF NOT EXISTS idx_social_streak_recipient ON social_streak_recipients(recipient_id, post_id DESC);
    CREATE TABLE IF NOT EXISTS social_streak_views (
        story_key TEXT NOT NULL,
        viewer_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        seen_at TEXT NOT NULL,
        saved_at TEXT,
        PRIMARY KEY (story_key, viewer_id)
    );
    CREATE TABLE IF NOT EXISTS social_streak_saves (
        viewer_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        post_id INTEGER NOT NULL,
        message_id INTEGER NOT NULL,
        PRIMARY KEY (viewer_id, post_id)
    );

    CREATE TABLE IF NOT EXISTS social_sounds (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        creator_name TEXT,
        file_name TEXT NOT NULL,
        mime_type TEXT NOT NULL,
        visibility TEXT NOT NULL CHECK(visibility IN ('public','private')),
        created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS social_sound_saves (
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        sound_id INTEGER NOT NULL REFERENCES social_sounds(id) ON DELETE CASCADE,
        saved_at TEXT NOT NULL,
        PRIMARY KEY (user_id, sound_id)
    );

    CREATE TABLE IF NOT EXISTS social_shortcuts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS social_shortcut_members (
        shortcut_id INTEGER NOT NULL REFERENCES social_shortcuts(id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        PRIMARY KEY(shortcut_id, user_id)
    );

    CREATE TABLE IF NOT EXISTS social_game_rooms (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        game_type TEXT NOT NULL CHECK(game_type IN ('xo','uno','seenjeem','baloot')),
        visibility TEXT NOT NULL CHECK(visibility IN ('public','private')),
        host_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        status TEXT NOT NULL DEFAULT 'lobby',
        max_players INTEGER NOT NULL,
        state_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS social_game_players (
        room_id INTEGER NOT NULL REFERENCES social_game_rooms(id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        seat INTEGER NOT NULL,
        joined_at TEXT NOT NULL,
        PRIMARY KEY(room_id, user_id),
        UNIQUE(room_id, seat)
    );
    CREATE TABLE IF NOT EXISTS social_game_chat (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        room_id INTEGER NOT NULL REFERENCES social_game_rooms(id) ON DELETE CASCADE,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        body TEXT NOT NULL,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS social_seen_questions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT NOT NULL,
        points INTEGER NOT NULL,
        question TEXT NOT NULL,
        answer TEXT NOT NULL,
        UNIQUE(category, points, question)
    );
    CREATE TABLE IF NOT EXISTS social_seen_asked (
        category TEXT NOT NULL,
        points INTEGER NOT NULL,
        question TEXT NOT NULL,
        asked_at TEXT NOT NULL,
        PRIMARY KEY (category, points, question)
    );
    """
    init_connection = sqlite3.connect(str(database_path))
    try:
        init_connection.executescript(schema)
        streak_columns = {
            row[1] for row in init_connection.execute("PRAGMA table_info(social_streak_posts)")
        }
        if "sound_id" not in streak_columns:
            init_connection.execute("ALTER TABLE social_streak_posts ADD COLUMN sound_id INTEGER")
        if "group_id" not in streak_columns:
            init_connection.execute("ALTER TABLE social_streak_posts ADD COLUMN group_id TEXT")
        if "sound_x" not in streak_columns:
            init_connection.execute("ALTER TABLE social_streak_posts ADD COLUMN sound_x REAL")
        if "sound_y" not in streak_columns:
            init_connection.execute("ALTER TABLE social_streak_posts ADD COLUMN sound_y REAL")
        if "video_volume" not in streak_columns:
            init_connection.execute("ALTER TABLE social_streak_posts ADD COLUMN video_volume REAL")
        room_columns = {
            row[1] for row in init_connection.execute("PRAGMA table_info(social_game_rooms)")
        }
        if "closes_at" not in room_columns:
            init_connection.execute("ALTER TABLE social_game_rooms ADD COLUMN closes_at TEXT")
        init_connection.execute("DELETE FROM social_seen_questions")
        for category, topics in seen_topic_bank().items():
            for topic, questions in topics.items():
                init_connection.executemany(
                    """INSERT INTO social_seen_questions
                       (category, points, question, answer) VALUES (?, ?, ?, ?)""",
                    [
                        (topic_key(category, topic), points, question, answer)
                        for points, question, answer in questions
                    ],
                )
        init_connection.commit()
    finally:
        init_connection.close()

    def error(message, status=400):
        return jsonify(error=message), status

    def user_id():
        return int(current_user()["id"])

    def role_allowed():
        user = current_user()
        role = user["role"] if "role" in user.keys() else "user"
        return role in SOCIAL_ROLES

    def require_social_role():
        if not role_allowed():
            return error("هذا النوع من الحسابات غير مسموح له بتنفيذ العملية", 403)
        return None

    def json_body():
        return request.get_json(silent=True) or {}

    def valid_user_ids(values, exclude=None):
        if not isinstance(values, list) or len(values) > 100:
            return None
        try:
            ids = sorted({int(value) for value in values if int(value) != exclude})
        except (TypeError, ValueError):
            return None
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        rows = get_db().execute(
            f"SELECT id, role FROM users WHERE id IN ({placeholders}) AND is_banned = 0", ids
        ).fetchall()
        if current_user()["role"] != "developer":
            rows = [row for row in rows if row["role"] != "helper"]
        return ids if len(rows) == len(ids) else None

    def cached_media(directory, filename, mime):
        response = send_from_directory(directory, filename, mimetype=mime, conditional=True, max_age=86400)
        response.cache_control.public = False
        response.cache_control.private = True
        response.cache_control.max_age = 86400
        response.headers["Accept-Ranges"] = "bytes"
        return response

    def save_upload(storage, allowed, folder):
        if storage is None:
            return None
        mime = (storage.mimetype or "").split(";")[0].strip().lower()
        suffix = allowed.get(mime)
        ext = Path(storage.filename or "").suffix.lower()
        extensions = (
            IMAGE_EXT if allowed is IMAGE_TYPES
            else VIDEO_EXT if allowed is VIDEO_TYPES
            else AUDIO_EXT if allowed is AUDIO_TYPES
            else {}
        )
        if suffix is None and ext in extensions and (
            mime in GENERIC_MIME or mime.startswith(("audio/", "video/", "image/"))
        ):
            mime = extensions[ext]
            suffix = ".jpg" if ext == ".jpeg" else ext
        if suffix is None and allowed is AUDIO_TYPES and (
            mime.startswith("video/") or ext in {".mp4", ".mov", ".m4v"}
        ):
            suffix, mime = ".m4a", "audio/mp4"
        if suffix is None and allowed is AUDIO_TYPES and mime.startswith("audio/"):
            if "wav" in mime:
                suffix, mime = ".wav", "audio/wav"
            elif "webm" in mime:
                suffix, mime = ".webm", "audio/webm"
            elif "ogg" in mime or "opus" in mime:
                suffix, mime = ".ogg", "audio/ogg"
            elif "mpeg" in mime or "mp3" in mime:
                suffix, mime = ".mp3", "audio/mpeg"
            elif "3gp" in mime:
                suffix, mime = ".3gp", "audio/3gpp"
            else:
                suffix, mime = ".m4a", "audio/mp4"
        if suffix is None:
            return None
        generated = secure_filename(f"{uuid.uuid4().hex}{suffix}")
        storage.save(folder / generated)
        return generated, mime

    def classify_media(upload):
        mime = (upload.mimetype or "").split(";")[0].strip().lower()
        ext = Path(upload.filename or "").suffix.lower()
        if mime in IMAGE_TYPES or (ext in IMAGE_EXT and mime in GENERIC_MIME):
            return "photo", IMAGE_TYPES
        if mime in VIDEO_TYPES or mime.startswith("video/") or (
            ext in VIDEO_EXT and mime in GENERIC_MIME
        ):
            return "video", VIDEO_TYPES
        if mime in AUDIO_TYPES or mime.startswith("audio/") or (
            ext in AUDIO_EXT and mime in GENERIC_MIME
        ):
            return "audio", AUDIO_TYPES
        return None, None

    def post_payload(row):
        item = dict(row)
        recipients = get_db().execute(
            """SELECT r.recipient_id AS id, u.username
               FROM social_streak_recipients r
               JOIN users u ON u.id = r.recipient_id
               WHERE r.post_id = ? ORDER BY u.username""",
            (row["id"],),
        ).fetchall()
        item["recipients"] = [dict(recipient) for recipient in recipients]
        item["media_url"] = f"/api/social/media/{item.pop('media_name')}"
        avatar_name = item.pop("sender_avatar", None)
        if avatar_name:
            item["avatar_url"] = f"/api/avatars/{avatar_name}"
        if item.get("sound_id"):
            sound = get_db().execute(
                "SELECT id, name FROM social_sounds WHERE id = ?", (item["sound_id"],)
            ).fetchone()
            if sound:
                item["sound_name"] = sound["name"]
                item["sound_url"] = f"/api/social/sounds/{sound['id']}/file"
        return item

    def group_story_rows(rows):
        groups = []
        by_key = {}
        for row in rows:
            key = row["group_id"] or f"single-{row['id']}"
            if key not in by_key:
                item = post_payload(row)
                item["group_id"] = row["group_id"]
                item["slides"] = []
                by_key[key] = item
                groups.append(item)
            by_key[key]["slides"].insert(0, {
                "id": row["id"],
                "media_url": f"/api/social/media/{row['media_name']}",
                "media_type": row["media_type"],
                "mime_type": row["mime_type"],
                "video_volume": row["video_volume"] if "video_volume" in row.keys() else None,
            })
        for item in groups:
            if not item["slides"]:
                continue
            item["media_url"] = item["slides"][0]["media_url"]
            item["media_type"] = item["slides"][0]["media_type"]
        return groups

    def emit_to_users(event, payload, ids):
        for target in set(ids):
            socketio.emit(event, payload, to=f"user_{target}")

    def room_row(room_id):
        return get_db().execute(
            """SELECT r.*, u.username AS host_name
               FROM social_game_rooms r JOIN users u ON u.id = r.host_id
               WHERE r.id = ?""",
            (room_id,),
        ).fetchone()

    def room_players(room_id):
        return get_db().execute(
            """SELECT p.user_id AS id, u.username, p.seat, p.joined_at
               FROM social_game_players p JOIN users u ON u.id = p.user_id
               WHERE p.room_id = ? ORDER BY p.seat""",
            (room_id,),
        ).fetchall()

    def membership(room_id, uid):
        return get_db().execute(
            "SELECT * FROM social_game_players WHERE room_id = ? AND user_id = ?",
            (room_id, uid),
        ).fetchone()

    def load_state(room):
        try:
            state = json.loads(room["state_json"])
            return state if isinstance(state, dict) else {}
        except (TypeError, json.JSONDecodeError):
            return {}

    def public_state(room, state, viewer_id):
        clean = json.loads(json.dumps(state, ensure_ascii=False))
        if room["game_type"] == "uno":
            hands = clean.pop("hands", {})
            clean["hand_counts"] = {key: len(value) for key, value in hands.items()}
            clean["your_hand"] = hands.get(str(viewer_id), [])
            clean.pop("deck", None)
        if room["game_type"] == "seenjeem":
            clean["catalog"] = seen_catalog()
            active = clean.get("active_question")
            if active and not active.get("revealed") and room["host_id"] != viewer_id:
                active.pop("answer", None)
        return clean

    def room_payload(room, viewer_id, include_chat=True):
        players = room_players(room["id"])
        state = public_state(room, load_state(room), viewer_id)
        payload = {
            "id": room["id"],
            "code": room["code"] if room["host_id"] == viewer_id or membership(room["id"], viewer_id) else None,
            "name": room["name"],
            "game_type": room["game_type"],
            "visibility": room["visibility"],
            "host": {"id": room["host_id"], "username": room["host_name"]},
            "status": room["status"],
            "max_players": room["max_players"],
            "players": [dict(player) for player in players],
            "state": state,
            "player_count": len(players),
            "closes_at": room["closes_at"] if "closes_at" in room.keys() else None,
            "created_at": room["created_at"],
            "updated_at": room["updated_at"],
        }
        if room["game_type"] == "baloot":
            payload["rules"] = BALOOT_RULES
        if include_chat:
            if room["game_type"] == "seenjeem" and membership(room["id"], viewer_id):
                viewer_seat = membership(room["id"], viewer_id)["seat"]
                chats = get_db().execute(
                    """SELECT c.id, c.user_id, u.username, c.body, c.created_at
                       FROM social_game_chat c
                       JOIN users u ON u.id = c.user_id
                       JOIN social_game_players p
                         ON p.room_id = c.room_id AND p.user_id = c.user_id
                       WHERE c.room_id = ? AND (p.seat % 2) = ?
                       ORDER BY c.id DESC LIMIT 100""",
                    (room["id"], viewer_seat % 2),
                ).fetchall()
            else:
                chats = get_db().execute(
                    """SELECT c.id, c.user_id, u.username, c.body, c.created_at
                       FROM social_game_chat c JOIN users u ON u.id = c.user_id
                       WHERE c.room_id = ? ORDER BY c.id DESC LIMIT 100""",
                    (room["id"],),
                ).fetchall()
            payload["chat"] = [dict(chat) for chat in reversed(chats)]
        return payload

    def save_room_state(room_id, state, status=None):
        if status is None:
            get_db().execute(
                "UPDATE social_game_rooms SET state_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(state, ensure_ascii=False), now(), room_id),
            )
        else:
            get_db().execute(
                """UPDATE social_game_rooms
                   SET state_json = ?, status = ?, updated_at = ? WHERE id = ?""",
                (json.dumps(state, ensure_ascii=False), status, now(), room_id),
            )

    def sync_room_lifetime(room_id):
        count = get_db().execute(
            "SELECT COUNT(*) AS total FROM social_game_players WHERE room_id = ?",
            (room_id,),
        ).fetchone()["total"]
        if count >= 2:
            get_db().execute(
                "UPDATE social_game_rooms SET closes_at = NULL WHERE id = ?",
                (room_id,),
            )
            return
        current = get_db().execute(
            "SELECT closes_at FROM social_game_rooms WHERE id = ?",
            (room_id,),
        ).fetchone()
        if current and current["closes_at"]:
            return
        deadline = (datetime.now(timezone.utc) + timedelta(seconds=20)).isoformat(timespec="seconds")
        get_db().execute(
            "UPDATE social_game_rooms SET closes_at = ? WHERE id = ?",
            (deadline, room_id),
        )

    def close_lonely_rooms():
        connection = sqlite3.connect(str(database_path), timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        closed = []
        try:
            due = connection.execute(
                """SELECT id, visibility FROM social_game_rooms
                   WHERE closes_at IS NOT NULL AND closes_at <= ?""",
                (now(),),
            ).fetchall()
            for row in due:
                players = connection.execute(
                    "SELECT user_id FROM social_game_players WHERE room_id = ?",
                    (row["id"],),
                ).fetchall()
                connection.execute("DELETE FROM social_game_rooms WHERE id = ?", (row["id"],))
                closed.append((row["id"], [player["user_id"] for player in players]))
            if closed:
                connection.commit()
        finally:
            connection.close()
        if not closed:
            return []
        with app.app_context():
            for room_id, player_ids in closed:
                for target in player_ids:
                    socketio.emit("room-closed", {"id": room_id}, to=f"user_{target}")
                socketio.emit("room-updated", {"id": room_id, "status": "closed", "removed": True})
        return [room_id for room_id, _players in closed]

    def broadcast_room(room_id):
        room = room_row(room_id)
        if room is None:
            return
        ids = [row["id"] for row in room_players(room_id)]
        for uid in ids:
            socketio.emit(
                "room-updated",
                room_payload(room, uid, include_chat=False),
                to=f"user_{uid}",
            )
        if room["visibility"] == "public":
            socketio.emit(
                "room-updated",
                {"id": room_id, "status": room["status"], "game_type": room["game_type"]},
            )

    def room_access(room_id, host_only=False):
        room = room_row(room_id)
        if room is None:
            return None, error("غرفة اللعبة غير موجودة", 404)
        uid = user_id()
        if membership(room_id, uid) is None:
            return None, error("يجب الانضمام إلى الغرفة أولاً", 403)
        if host_only and room["host_id"] != uid:
            return None, error("هذه العملية متاحة لمضيف الغرفة فقط", 403)
        return room, None

    def story_key_for(row):
        return row["group_id"] or f"single-{row['id']}"

    def stamp_age(value):
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - stamp

    def streak_allowed(row, uid):
        sender = get_db().execute(
            "SELECT role FROM users WHERE id = ?", (row["sender_id"],)
        ).fetchone()
        viewer = current_user()
        if sender and sender["role"] == "helper" and viewer["role"] != "developer" and row["sender_id"] != uid:
            return False
        if row["sender_id"] == uid or row["audience"] == "global":
            return True
        match = get_db().execute(
            "SELECT 1 FROM social_streak_recipients WHERE post_id = ? AND recipient_id = ?",
            (row["id"], uid),
        ).fetchone()
        return match is not None

    def attach_views(posts, uid):
        if not posts:
            return []
        keys = [item["story_key"] for item in posts]
        placeholders = ",".join("?" * len(keys))
        view_rows = get_db().execute(
            f"""SELECT v.story_key, v.viewer_id, v.seen_at, v.saved_at, u.username
                FROM social_streak_views v JOIN users u ON u.id = v.viewer_id
                WHERE v.story_key IN ({placeholders})
                ORDER BY v.seen_at""",
            keys,
        ).fetchall()
        grouped = {}
        for view in view_rows:
            grouped.setdefault(view["story_key"], []).append(view)
        visible = []
        for item in posts:
            views = grouped.get(item["story_key"], [])
            if item["sender_id"] == uid:
                item["viewers"] = [
                    {
                        "username": view["username"],
                        "seen_at": view["seen_at"],
                        "saved": bool(view["saved_at"]),
                    }
                    for view in views
                ]
                visible.append(item)
                continue
            mine = next((view for view in views if view["viewer_id"] == uid), None)
            if mine is None:
                visible.append(item)
                continue
            if mine["saved_at"]:
                continue
            item["seen"] = True
            item["saved"] = False
            if stamp_age(mine["seen_at"]) < timedelta(hours=1):
                visible.append(item)
        return visible

    @app.get("/api/social/streaks")
    @require_auth
    def social_streak_feed():
        uid = user_id()
        rows = get_db().execute(
            """SELECT DISTINCT p.*, u.username AS sender_name, u.role AS sender_role,
                      u.avatar_name AS sender_avatar
               FROM social_streak_posts p
               JOIN users u ON u.id = p.sender_id
               LEFT JOIN social_streak_recipients r ON r.post_id = p.id
               WHERE p.sender_id = ? OR p.audience = 'global' OR r.recipient_id = ?
               ORDER BY p.id DESC LIMIT 100""",
            (uid, uid),
        ).fetchall()
        posts = group_story_rows(rows)
        for item in posts:
            item["story_key"] = item.get("group_id") or f"single-{item['id']}"
        viewer = current_user()
        if viewer["role"] != "developer":
            posts = [
                item for item in posts
                if item.get("sender_role") != "helper" or item["sender_id"] == uid
            ]
        return jsonify(posts=attach_views(posts, uid))

    @app.post("/api/social/streaks/<int:post_id>/view")
    @require_auth
    def social_streak_view(post_id):
        row = get_db().execute(
            "SELECT * FROM social_streak_posts WHERE id = ?", (post_id,)
        ).fetchone()
        uid = user_id()
        if row is None or not streak_allowed(row, uid):
            return error("الستريك غير موجود", 404)
        if row["sender_id"] == uid:
            return jsonify(ok=True)
        key = story_key_for(row)
        get_db().execute(
            """INSERT INTO social_streak_views (story_key, viewer_id, seen_at)
               VALUES (?, ?, ?)
               ON CONFLICT(story_key, viewer_id) DO NOTHING""",
            (key, uid, now()),
        )
        get_db().commit()
        viewer = current_user()
        socketio.emit(
            "streak-viewed",
            {"story_key": key, "username": viewer["username"], "saved": False},
            to=f"user_{row['sender_id']}",
        )
        return jsonify(ok=True)

    @app.post("/api/social/streaks/<int:post_id>/save")
    @require_auth
    def social_streak_save(post_id):
        db = get_db()
        row = db.execute(
            "SELECT * FROM social_streak_posts WHERE id = ?", (post_id,)
        ).fetchone()
        uid = user_id()
        if row is None or not streak_allowed(row, uid) or row["sender_id"] == uid:
            return error("ما تقدر تحفظ هذا الستريك", 404)
        key = story_key_for(row)
        db.execute(
            """INSERT INTO social_streak_views (story_key, viewer_id, seen_at)
               VALUES (?, ?, ?)
               ON CONFLICT(story_key, viewer_id) DO NOTHING""",
            (key, uid, now()),
        )
        if row["group_id"]:
            slides = db.execute(
                "SELECT * FROM social_streak_posts WHERE group_id = ? ORDER BY id",
                (row["group_id"],),
            ).fetchall()
        else:
            slides = [row]
        sender = db.execute("SELECT role FROM users WHERE id = ?", (row["sender_id"],)).fetchone()
        message_id = None
        stored = None
        created = False
        for slide in slides:
            existing = db.execute(
                "SELECT message_id FROM social_streak_saves WHERE viewer_id = ? AND post_id = ?",
                (uid, slide["id"]),
            ).fetchone()
            if existing is not None:
                message_id = existing["message_id"]
                continue
            source = media_root / slide["media_name"]
            if not source.is_file():
                return error("الصورة ما عادت موجودة", 404)
            stored = f"{uuid.uuid4().hex}{source.suffix.lower()}"
            shutil.copyfile(source, chat_root / stored)
            body = (slide["caption"] or "").strip() or "ستريك محفوظ"
            cursor = db.execute(
                """INSERT INTO messages
                   (sender_id, recipient_id, body, is_developer, created_at, image_name,
                    sound_id, sound_x, sound_y, video_volume)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    slide["sender_id"],
                    uid,
                    body,
                    int(sender and sender["role"] in {"developer", "helper"}),
                    now(),
                    stored,
                    slide["sound_id"],
                    slide["sound_x"],
                    slide["sound_y"],
                    slide["video_volume"] if slide["media_type"] == "video" else None,
                ),
            )
            message_id = cursor.lastrowid
            created = True
            db.execute(
                "INSERT INTO social_streak_saves (viewer_id, post_id, message_id) VALUES (?, ?, ?)",
                (uid, slide["id"], message_id),
            )
        db.execute(
            """UPDATE social_streak_views SET saved_at = ?
               WHERE story_key = ? AND viewer_id = ?""",
            (now(), key, uid),
        )
        db.commit()
        if not created or stored is None:
            return jsonify(saved=False, message_id=message_id)
        message = db.execute(
            """SELECT m.*, u.username sender_name, u.role sender_role
               FROM messages m JOIN users u ON u.id = m.sender_id
               WHERE m.id = ?""",
            (message_id,),
        ).fetchone()
        payload = dict(message)
        payload["image_url"] = f"/api/message-images/{stored}"
        if payload.get("sound_id"):
            sound = db.execute(
                "SELECT id, name FROM social_sounds WHERE id = ?",
                (payload["sound_id"],),
            ).fetchone()
            if sound is not None:
                payload["sound_name"] = sound["name"]
                payload["sound_url"] = f"/api/social/sounds/{sound['id']}/file"
        socketio.emit("message:new", payload, to=f"user_{uid}")
        socketio.emit("message:sent", payload, to=f"user_{row['sender_id']}")
        viewer = current_user()
        socketio.emit(
            "streak-viewed",
            {"story_key": key, "username": viewer["username"], "saved": True},
            to=f"user_{row['sender_id']}",
        )
        return jsonify(saved=created, message_id=message_id)

    @app.post("/api/social/streaks")
    @require_auth
    def social_streak_create():
        denied = require_social_role()
        if denied:
            return denied
        uploads = [item for item in request.files.getlist("media") if item and item.filename]
        if not uploads or len(uploads) > 10:
            return error("اختر من صورة إلى عشر صور")
        prepared = []
        for upload in uploads:
            kind, allowed = classify_media(upload)
            if kind is None:
                return error("كل الملفات يجب أن تكون صورة أو فيديو أو تسجيلاً صوتياً")
            prepared.append((upload, kind, allowed))
        origin = str(request.form.get("origin", "")).strip().lower()
        audience = str(request.form.get("audience", "")).strip().lower()
        caption = str(request.form.get("caption", "")).strip()
        sound_id = request.form.get("sound_id", type=int)
        sound_x = request.form.get("sound_x", type=float)
        sound_y = request.form.get("sound_y", type=float)
        if sound_x is None or sound_y is None or sound_id is None:
            sound_x = None
            sound_y = None
        else:
            sound_x = min(100.0, max(0.0, sound_x))
            sound_y = min(100.0, max(0.0, sound_y))
        video_volume = request.form.get("video_volume", type=float)
        if video_volume is None:
            video_volume = 1.0
        video_volume = min(1.0, max(0.0, video_volume))
        if origin not in {"camera", "gallery"}:
            return error("مصدر الملف يجب أن يكون الكاميرا أو المعرض")
        if audience not in {"global", "direct"}:
            return error("حدد جمهور المنشور: عام أو مباشر")
        if len(caption) > 500:
            return error("وصف المنشور طويل جداً")
        raw_recipients = request.form.get("recipients", "[]")
        try:
            parsed_recipients = json.loads(raw_recipients)
        except json.JSONDecodeError:
            return error("قائمة المستلمين غير صالحة")
        recipients = valid_user_ids(parsed_recipients, user_id())
        if recipients is None or (audience == "direct" and not recipients):
            return error("اختر مستلمين صالحين للمنشور المباشر")
        if audience == "global":
            recipients = []
        if sound_id:
            sound = get_db().execute(
                """SELECT id FROM social_sounds
                   WHERE id = ? AND (visibility = 'public' OR owner_id = ?)""",
                (sound_id, user_id()),
            ).fetchone()
            if sound is None:
                return error("الصوت المحدد غير متاح")
        saved_files = []
        for upload, kind, allowed in prepared:
            saved = save_upload(upload, allowed, media_root)
            if saved is None:
                for name, _kind, _mime in saved_files:
                    (media_root / name).unlink(missing_ok=True)
                return error("نوع الملف غير مدعوم")
            filename, mime = saved
            saved_files.append((filename, kind, mime))
        group_id = uuid.uuid4().hex
        db = get_db()
        post_id = None
        try:
            sent_at = now()
            for filename, kind, mime in saved_files:
                cursor = db.execute(
                    """INSERT INTO social_streak_posts
                       (sender_id, media_name, media_type, mime_type, origin, audience,
                        caption, sent_at, sound_id, group_id, sound_x, sound_y, video_volume)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        user_id(), filename, kind, mime, origin, audience, caption, sent_at,
                        sound_id, group_id, sound_x, sound_y,
                        video_volume if kind == "video" else None,
                    ),
                )
                post_id = cursor.lastrowid
                db.executemany(
                    "INSERT INTO social_streak_recipients (post_id, recipient_id) VALUES (?, ?)",
                    [(post_id, recipient) for recipient in recipients],
                )
            if audience == "direct" and update_streak:
                for recipient in recipients:
                    update_streak(db, user_id(), recipient)
            db.commit()
        except Exception:
            for filename, _kind, _mime in saved_files:
                (media_root / filename).unlink(missing_ok=True)
            raise
        payload = {"id": post_id, "sender_id": user_id(), "audience": audience}
        if audience == "global":
            socketio.emit("social-post-new", payload)
        else:
            emit_to_users("social-post-new", payload, recipients + [user_id()])
        return jsonify(ok=True, id=post_id), 201

    @app.delete("/api/social/streaks/<int:post_id>")
    @require_auth
    def social_streak_delete(post_id):
        row = get_db().execute(
            "SELECT * FROM social_streak_posts WHERE id = ?", (post_id,)
        ).fetchone()
        if row is None:
            return error("الستريك غير موجود", 404)
        actor = current_user()
        if row["sender_id"] != actor["id"] and actor["role"] != "developer":
            return error("لا تملك صلاحية حذف هذا الستريك", 403)
        if row["group_id"]:
            rows = get_db().execute(
                "SELECT * FROM social_streak_posts WHERE group_id = ?", (row["group_id"],)
            ).fetchall()
        else:
            rows = [row]
        ids = [item["id"] for item in rows]
        placeholders = ",".join("?" for _ in ids)
        get_db().execute(
            f"DELETE FROM social_streak_posts WHERE id IN ({placeholders})", ids
        )
        get_db().commit()
        for item in rows:
            (media_root / item["media_name"]).unlink(missing_ok=True)
        return jsonify(ok=True)

    @app.get("/api/social/media/<filename>")
    @require_auth
    def social_media_file(filename):
        safe = secure_filename(filename)
        if safe != filename:
            return error("اسم الملف غير صالح", 404)
        row = get_db().execute(
            "SELECT * FROM social_streak_posts WHERE media_name = ?", (safe,)
        ).fetchone()
        if row is None:
            return error("الملف غير موجود", 404)
        uid = user_id()
        allowed = row["audience"] == "global" or row["sender_id"] == uid
        if not allowed:
            allowed = get_db().execute(
                """SELECT 1 FROM social_streak_recipients
                   WHERE post_id = ? AND recipient_id = ?""",
                (row["id"], uid),
            ).fetchone() is not None
        if not allowed:
            return error("لا تملك صلاحية مشاهدة هذا الملف", 403)
        return cached_media(media_root, safe, row["mime_type"])

    @app.get("/api/social/sounds")
    @require_auth
    def social_sound_list():
        uid = user_id()
        rows = get_db().execute(
            """SELECT s.id, s.owner_id, u.username AS owner_name, s.name, s.creator_name,
                      s.file_name, s.mime_type, s.visibility, s.created_at,
                      EXISTS(
                        SELECT 1 FROM social_sound_saves v
                        WHERE v.sound_id = s.id AND v.user_id = ?
                      ) AS saved
               FROM social_sounds s JOIN users u ON u.id = s.owner_id
               WHERE s.visibility = 'public' OR s.owner_id = ?
               ORDER BY s.id DESC LIMIT 200""",
            (uid, uid),
        ).fetchall()
        sounds = []
        for row in rows:
            item = dict(row)
            item["saved"] = bool(item.pop("saved"))
            item["audio_url"] = f"/api/social/sounds/{item['id']}/file"
            item.pop("file_name", None)
            sounds.append(item)
        return jsonify(sounds=sounds)

    @app.post("/api/social/sounds/<int:sound_id>/save")
    @require_auth
    def social_sound_save(sound_id):
        row = get_db().execute(
            "SELECT * FROM social_sounds WHERE id = ?", (sound_id,)
        ).fetchone()
        uid = user_id()
        if row is None or (row["visibility"] != "public" and row["owner_id"] != uid):
            return error("الصوت غير موجود", 404)
        existing = get_db().execute(
            "SELECT 1 FROM social_sound_saves WHERE user_id = ? AND sound_id = ?",
            (uid, sound_id),
        ).fetchone()
        if existing:
            get_db().execute(
                "DELETE FROM social_sound_saves WHERE user_id = ? AND sound_id = ?",
                (uid, sound_id),
            )
            saved = False
        else:
            get_db().execute(
                "INSERT INTO social_sound_saves (user_id, sound_id, saved_at) VALUES (?, ?, ?)",
                (uid, sound_id, now()),
            )
            saved = True
        get_db().commit()
        return jsonify(saved=saved)

    @app.post("/api/social/sounds")
    @require_auth
    def social_sound_create():
        denied = require_social_role()
        if denied:
            return denied
        name = str(request.form.get("name", "")).strip()
        creator = str(request.form.get("creator_name", "")).strip() or None
        visibility = str(request.form.get("visibility", "public")).strip().lower()
        if not name or len(name) > 100 or (creator and len(creator) > 100):
            return error("اسم الصوت أو اسم المنشئ غير صالح")
        if visibility not in {"public", "private"}:
            return error("خصوصية الصوت غير صالحة")
        saved = save_upload(request.files.get("audio"), AUDIO_TYPES, sound_root)
        if saved is None:
            return error("الصيغة ما انقبلت. استخدم mp3 أو m4a أو aac، أو سجّل الصوت من داخل RR")
        filename, mime = saved
        try:
            cursor = get_db().execute(
                """INSERT INTO social_sounds
                   (owner_id, name, creator_name, file_name, mime_type, visibility, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (user_id(), name, creator, filename, mime, visibility, now()),
            )
            get_db().commit()
        except Exception:
            (sound_root / filename).unlink(missing_ok=True)
            raise
        if visibility == "public":
            socketio.emit("sound-library-updated", {"id": cursor.lastrowid})
        else:
            socketio.emit("sound-library-updated", {"id": cursor.lastrowid}, to=f"user_{user_id()}")
        return jsonify(ok=True, id=cursor.lastrowid), 201

    @app.get("/api/social/sounds/<int:sound_id>/file")
    @require_auth
    def social_sound_file(sound_id):
        row = get_db().execute(
            "SELECT * FROM social_sounds WHERE id = ?", (sound_id,)
        ).fetchone()
        if row is None:
            return error("الصوت غير موجود", 404)
        uid = user_id()
        allowed = row["visibility"] == "public" or row["owner_id"] == uid
        if not allowed:
            posts = get_db().execute(
                """SELECT p.* FROM social_streak_posts p
                   LEFT JOIN social_streak_recipients r ON r.post_id = p.id
                   WHERE p.sound_id = ?
                     AND (p.sender_id = ? OR p.audience = 'global' OR r.recipient_id = ?)""",
                (sound_id, uid, uid),
            ).fetchall()
            allowed = any(streak_allowed(post, uid) for post in posts)
        if not allowed:
            allowed = get_db().execute(
                """SELECT 1 FROM messages
                   WHERE sound_id = ? AND (sender_id = ? OR recipient_id = ?)""",
                (sound_id, uid, uid),
            ).fetchone() is not None
        if not allowed:
            return error("لا تملك صلاحية تشغيل هذا الصوت", 403)
        return cached_media(sound_root, row["file_name"], row["mime_type"])

    @app.delete("/api/social/sounds/<int:sound_id>")
    @require_auth
    def social_sound_delete(sound_id):
        row = get_db().execute(
            "SELECT * FROM social_sounds WHERE id = ?", (sound_id,)
        ).fetchone()
        if row is None:
            return error("الصوت غير موجود", 404)
        actor = current_user()
        if row["owner_id"] != actor["id"] and actor["role"] != "developer":
            return error("لا تملك صلاحية حذف هذا الصوت", 403)
        get_db().execute("DELETE FROM social_sounds WHERE id = ?", (sound_id,))
        get_db().commit()
        (sound_root / row["file_name"]).unlink(missing_ok=True)
        return jsonify(ok=True)

    def shortcut_payload(shortcut):
        members = get_db().execute(
            """SELECT u.id, u.username FROM social_shortcut_members m
               JOIN users u ON u.id = m.user_id WHERE m.shortcut_id = ?
               ORDER BY u.username""",
            (shortcut["id"],),
        ).fetchall()
        item = dict(shortcut)
        item["members"] = [dict(member) for member in members]
        return item

    @app.get("/api/social/shortcuts")
    @require_auth
    def social_shortcut_list():
        rows = get_db().execute(
            "SELECT * FROM social_shortcuts WHERE owner_id = ? ORDER BY name",
            (user_id(),),
        ).fetchall()
        return jsonify(shortcuts=[shortcut_payload(row) for row in rows])

    @app.post("/api/social/shortcuts")
    @require_auth
    def social_shortcut_create():
        denied = require_social_role()
        if denied:
            return denied
        data = json_body()
        name = str(data.get("name", "")).strip()
        members = valid_user_ids(data.get("members"), user_id())
        if not name or len(name) > 80:
            return error("اسم الاختصار غير صالح")
        if members is None or not members:
            return error("أضف عضواً صالحاً واحداً على الأقل")
        cursor = get_db().execute(
            """INSERT INTO social_shortcuts (owner_id, name, created_at, updated_at)
               VALUES (?, ?, ?, ?)""",
            (user_id(), name, now(), now()),
        )
        get_db().executemany(
            "INSERT INTO social_shortcut_members (shortcut_id, user_id) VALUES (?, ?)",
            [(cursor.lastrowid, member) for member in members],
        )
        get_db().commit()
        return jsonify(ok=True, id=cursor.lastrowid), 201

    @app.put("/api/social/shortcuts/<int:shortcut_id>")
    @require_auth
    def social_shortcut_update(shortcut_id):
        row = get_db().execute(
            "SELECT * FROM social_shortcuts WHERE id = ? AND owner_id = ?",
            (shortcut_id, user_id()),
        ).fetchone()
        if row is None:
            return error("الاختصار غير موجود", 404)
        data = json_body()
        name = str(data.get("name", "")).strip()
        members = valid_user_ids(data.get("members"), user_id())
        if not name or len(name) > 80 or members is None or not members:
            return error("اسم الاختصار أو أعضاؤه غير صالحين")
        get_db().execute(
            "UPDATE social_shortcuts SET name = ?, updated_at = ? WHERE id = ?",
            (name, now(), shortcut_id),
        )
        get_db().execute(
            "DELETE FROM social_shortcut_members WHERE shortcut_id = ?", (shortcut_id,)
        )
        get_db().executemany(
            "INSERT INTO social_shortcut_members (shortcut_id, user_id) VALUES (?, ?)",
            [(shortcut_id, member) for member in members],
        )
        get_db().commit()
        return jsonify(ok=True)

    @app.delete("/api/social/shortcuts/<int:shortcut_id>")
    @require_auth
    def social_shortcut_delete(shortcut_id):
        cursor = get_db().execute(
            "DELETE FROM social_shortcuts WHERE id = ? AND owner_id = ?",
            (shortcut_id, user_id()),
        )
        get_db().commit()
        if not cursor.rowcount:
            return error("الاختصار غير موجود", 404)
        return jsonify(ok=True)

    @app.get("/api/social/rooms")
    @require_auth
    def social_room_list():
        close_lonely_rooms()
        uid = user_id()
        rows = get_db().execute(
            """SELECT DISTINCT r.*, u.username AS host_name, u.role AS host_role,
                      p.user_id AS joined_id
               FROM social_game_rooms r
               JOIN users u ON u.id = r.host_id
               LEFT JOIN social_game_players p ON p.room_id = r.id AND p.user_id = ?
               WHERE r.visibility = 'public' OR p.user_id IS NOT NULL
               ORDER BY r.updated_at DESC LIMIT 100""",
            (uid,),
        ).fetchall()
        viewer = current_user()
        if viewer["role"] != "developer":
            rows = [
                row for row in rows
                if row["host_role"] != "helper" or row["host_id"] == uid or row["joined_id"]
            ]
        return jsonify(rooms=[room_payload(row, uid, include_chat=False) for row in rows])

    @app.post("/api/social/rooms")
    @require_auth
    def social_room_create():
        denied = require_social_role()
        if denied:
            return denied
        data = json_body()
        name = str(data.get("name", "")).strip()
        game_type = str(data.get("game_type", "")).strip().lower()
        visibility = str(data.get("visibility", "public")).strip().lower()
        if not name or len(name) > 80:
            return error("اسم الغرفة غير صالح")
        if game_type not in GAME_TYPES:
            return error("نوع اللعبة غير مدعوم")
        if visibility not in {"public", "private"}:
            return error("خصوصية الغرفة غير صالحة")
        maximum = {"xo": 2, "uno": 4, "seenjeem": 12, "baloot": 4}[game_type]
        state = {"phase": "lobby"}
        if game_type == "xo":
            state.update(board=[None] * 9, turn=None, winner=None)
        elif game_type == "uno":
            state.update(hands={}, deck=[], discard=[], direction=1, turn_index=0, current_color=None, winner=None)
        elif game_type == "seenjeem":
            state.update(teams=[], categories=[], used=[], turn=0, active_question=None)
        else:
            state.update(seats=[None] * 4, teams={"الفريق الأول": [0, 2], "الفريق الثاني": [1, 3]}, engine_available=False)
        code = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8].upper()
        uid = user_id()
        cursor = get_db().execute(
            """INSERT INTO social_game_rooms
               (code, name, game_type, visibility, host_id, status, max_players,
                state_json, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, 'lobby', ?, ?, ?, ?)""",
            (code, name, game_type, visibility, uid, maximum, json.dumps(state, ensure_ascii=False), now(), now()),
        )
        room_id = cursor.lastrowid
        get_db().execute(
            """INSERT INTO social_game_players (room_id, user_id, seat, joined_at)
               VALUES (?, ?, 0, ?)""",
            (room_id, uid, now()),
        )
        if game_type == "baloot":
            state["seats"][0] = uid
            save_room_state(room_id, state)
        sync_room_lifetime(room_id)
        get_db().commit()
        broadcast_room(room_id)
        return jsonify(ok=True, id=room_id, code=code), 201

    @app.post("/api/social/rooms/<int:room_id>/join")
    @require_auth
    def social_room_join(room_id):
        denied = require_social_role()
        if denied:
            return denied
        room = room_row(room_id)
        if room is None:
            return error("غرفة اللعبة غير موجودة", 404)
        uid = user_id()
        if membership(room_id, uid):
            return jsonify(ok=True, room=room_payload(room, uid))
        if room["status"] != "lobby":
            return error("بدأت اللعبة ولا يمكن الانضمام الآن", 409)
        if room["visibility"] == "private":
            supplied = str(json_body().get("code", "")).strip().upper()
            if not secrets.compare_digest(supplied, room["code"]):
                return error("رمز الغرفة الخاصة غير صحيح", 403)
        players = room_players(room_id)
        if len(players) >= room["max_players"]:
            return error("الغرفة مكتملة", 409)
        occupied = {player["seat"] for player in players}
        seat = next(index for index in range(room["max_players"]) if index not in occupied)
        get_db().execute(
            """INSERT INTO social_game_players (room_id, user_id, seat, joined_at)
               VALUES (?, ?, ?, ?)""",
            (room_id, uid, seat, now()),
        )
        if room["game_type"] == "baloot":
            state = load_state(room)
            state["seats"][seat] = uid
            save_room_state(room_id, state)
        sync_room_lifetime(room_id)
        get_db().commit()
        broadcast_room(room_id)
        return jsonify(ok=True, seat=seat)

    @app.post("/api/social/rooms/<int:room_id>/leave")
    @require_auth
    def social_room_leave(room_id):
        room, failure = room_access(room_id)
        if failure:
            return failure
        uid = user_id()
        get_db().execute(
            "DELETE FROM social_game_players WHERE room_id = ? AND user_id = ?",
            (room_id, uid),
        )
        remaining = room_players(room_id)
        if room["game_type"] == "baloot":
            state = load_state(room)
            seats = state.get("seats") or [None, None, None, None]
            state["seats"] = [None if seat == uid else seat for seat in seats]
            save_room_state(room_id, state)
        if remaining and room["host_id"] == uid:
            get_db().execute(
                "UPDATE social_game_rooms SET host_id = ? WHERE id = ?",
                (remaining[0]["id"], room_id),
            )
        sync_room_lifetime(room_id)
        get_db().commit()
        broadcast_room(room_id)
        return jsonify(ok=True)

    @app.post("/api/social/rooms/join")
    @require_auth
    def social_room_join_by_code():
        code = str(json_body().get("code", "")).strip().upper()
        if not code or len(code) > 16:
            return error("رمز الغرفة غير صالح")
        row = get_db().execute(
            "SELECT id FROM social_game_rooms WHERE code = ?", (code,)
        ).fetchone()
        if row is None:
            return error("رمز الغرفة غير موجود", 404)
        return social_room_join(row["id"])

    @app.get("/api/social/rooms/<int:room_id>")
    @require_auth
    def social_room_get(room_id):
        room = room_row(room_id)
        if room is None:
            return error("غرفة اللعبة غير موجودة", 404)
        uid = user_id()
        if room["visibility"] == "private" and membership(room_id, uid) is None:
            return error("هذه غرفة خاصة", 403)
        return jsonify(room=room_payload(room, uid))

    @app.post("/api/social/rooms/<int:room_id>/chat")
    @require_auth
    def social_room_chat(room_id):
        room, failure = room_access(room_id)
        if failure:
            return failure
        body = str(json_body().get("body", "")).strip()
        if not body or len(body) > 500:
            return error("نص الرسالة غير صالح")
        cursor = get_db().execute(
            """INSERT INTO social_game_chat (room_id, user_id, body, created_at)
               VALUES (?, ?, ?, ?)""",
            (room_id, user_id(), body, now()),
        )
        get_db().commit()
        message = {
            "id": cursor.lastrowid,
            "room_id": room_id,
            "user_id": user_id(),
            "username": current_user()["username"],
            "body": body,
            "created_at": now(),
        }
        players = room_players(room_id)
        if room["game_type"] == "seenjeem":
            sender_seat = membership(room_id, user_id())["seat"]
            recipients = [p["id"] for p in players if p["seat"] % 2 == sender_seat % 2]
        else:
            recipients = [p["id"] for p in players]
        emit_to_users("room-chat-new", message, recipients)
        return jsonify(ok=True, message=message), 201

    def uno_deck():
        deck = []
        for color in ("red", "yellow", "green", "blue"):
            deck.append({"color": color, "value": "0"})
            for value in [str(number) for number in range(1, 10)] + ["skip", "reverse", "draw2"]:
                deck.extend([{"color": color, "value": value}, {"color": color, "value": value}])
        for _ in range(4):
            deck.extend([{"color": "wild", "value": "wild"}, {"color": "wild", "value": "draw4"}])
        secrets.SystemRandom().shuffle(deck)
        return deck

    @app.post("/api/social/rooms/<int:room_id>/start")
    @require_auth
    def social_room_start(room_id):
        room, failure = room_access(room_id, host_only=True)
        if failure:
            return failure
        if room["status"] != "lobby":
            return error("اللعبة بدأت بالفعل", 409)
        players = room_players(room_id)
        state = load_state(room)
        if room["game_type"] == "xo":
            if len(players) != 2:
                return error("تحتاج لعبة XO إلى لاعبين اثنين")
            state = {
                "phase": "playing",
                "board": [None] * 9,
                "turn": players[0]["id"],
                "marks": {str(players[0]["id"]): "X", str(players[1]["id"]): "O"},
                "winner": None,
            }
        elif room["game_type"] == "uno":
            if not 2 <= len(players) <= 4:
                return error("تحتاج أونو إلى لاعبين وحتى أربعة")
            deck = uno_deck()
            hands = {str(player["id"]): [deck.pop() for _ in range(7)] for player in players}
            first = deck.pop()
            while first["value"] in {"wild", "draw4", "draw2", "skip", "reverse"}:
                deck.insert(0, first)
                first = deck.pop()
            state = {
                "phase": "playing",
                "player_order": [player["id"] for player in players],
                "hands": hands,
                "deck": deck,
                "discard": [first],
                "direction": 1,
                "turn_index": 0,
                "current_color": first["color"],
                "winner": None,
            }
        elif room["game_type"] == "seenjeem":
            return error("ابدأ سين جيم من خلال إعداد الفرق والتصنيفات")
        else:
            if len(players) != 4:
                return error("تحتاج البلوت إلى أربعة لاعبين")
            state["phase"] = "ready"
        save_room_state(room_id, state, "playing")
        get_db().commit()
        broadcast_room(room_id)
        return jsonify(ok=True)

    @app.post("/api/social/rooms/<int:room_id>/xo/move")
    @require_auth
    def social_xo_move(room_id):
        room, failure = room_access(room_id)
        if failure:
            return failure
        if room["game_type"] != "xo":
            return error("هذه ليست غرفة XO")
        state = load_state(room)
        uid = user_id()
        if room["status"] != "playing" or state.get("phase") != "playing":
            return error("اللعبة غير نشطة", 409)
        if state.get("turn") != uid:
            return error("ليس دورك الآن", 409)
        position = json_body().get("position")
        if not isinstance(position, int) or not 0 <= position <= 8:
            return error("موضع الحركة يجب أن يكون بين 0 و8")
        if state["board"][position] is not None:
            return error("هذا المربع مستخدم")
        state["board"][position] = state["marks"][str(uid)]
        lines = [(0,1,2),(3,4,5),(6,7,8),(0,3,6),(1,4,7),(2,5,8),(0,4,8),(2,4,6)]
        status = "playing"
        if any(state["board"][a] == state["board"][b] == state["board"][c] != None for a,b,c in lines):
            state.update(phase="finished", winner=uid)
            status = "finished"
        elif all(cell is not None for cell in state["board"]):
            state.update(phase="finished", winner="draw")
            status = "finished"
        else:
            ids = [player["id"] for player in room_players(room_id)]
            state["turn"] = next(player for player in ids if player != uid)
        save_room_state(room_id, state, status)
        get_db().commit()
        broadcast_room(room_id)
        return jsonify(ok=True, state=public_state(room, state, uid))

    def uno_advance(state, steps=1):
        count = len(state["player_order"])
        state["turn_index"] = (state["turn_index"] + state["direction"] * steps) % count

    def uno_refill(state):
        if state["deck"]:
            return True
        if len(state["discard"]) <= 1:
            return False
        top = state["discard"].pop()
        state["deck"] = state["discard"]
        secrets.SystemRandom().shuffle(state["deck"])
        state["discard"] = [top]
        return True

    def uno_draw_cards(state, player_id, count):
        hand = state["hands"][str(player_id)]
        for _ in range(count):
            if not uno_refill(state):
                break
            hand.append(state["deck"].pop())

    @app.post("/api/social/rooms/<int:room_id>/uno/action")
    @require_auth
    def social_uno_action(room_id):
        room, failure = room_access(room_id)
        if failure:
            return failure
        if room["game_type"] != "uno":
            return error("هذه ليست غرفة أونو")
        state = load_state(room)
        uid = user_id()
        if room["status"] != "playing" or state.get("phase") != "playing":
            return error("اللعبة غير نشطة", 409)
        order = state["player_order"]
        if order[state["turn_index"]] != uid:
            return error("ليس دورك الآن", 409)
        data = json_body()
        action = data.get("action")
        if action == "draw":
            uno_draw_cards(state, uid, 1)
            uno_advance(state)
        elif action == "play":
            index = data.get("card_index")
            hand = state["hands"][str(uid)]
            if not isinstance(index, int) or not 0 <= index < len(hand):
                return error("الورقة المحددة غير صالحة")
            card = hand[index]
            top = state["discard"][-1]
            playable = (
                card["color"] == "wild"
                or card["color"] == state["current_color"]
                or card["value"] == top["value"]
            )
            if not playable:
                return error("لا يمكن لعب هذه الورقة على الورقة الحالية")
            if card["value"] == "draw4" and any(
                candidate["color"] == state["current_color"]
                for position, candidate in enumerate(hand)
                if position != index
            ):
                return error("لا يجوز لعب اسحب أربعة مع وجود ورقة من اللون الحالي")
            chosen = str(data.get("color", "")).lower()
            if card["color"] == "wild" and chosen not in {"red", "yellow", "green", "blue"}:
                return error("اختر لوناً للورقة البرية")
            hand.pop(index)
            state["discard"].append(card)
            state["current_color"] = chosen if card["color"] == "wild" else card["color"]
            if not hand:
                state.update(phase="finished", winner=uid)
                save_room_state(room_id, state, "finished")
                get_db().commit()
                broadcast_room(room_id)
                return jsonify(ok=True, winner=uid)
            value = card["value"]
            if value == "reverse":
                state["direction"] *= -1
                uno_advance(state, 2 if len(order) == 2 else 1)
            elif value == "skip":
                uno_advance(state, 2)
            elif value in {"draw2", "draw4"}:
                uno_advance(state)
                victim = order[state["turn_index"]]
                uno_draw_cards(state, victim, 2 if value == "draw2" else 4)
                uno_advance(state)
            else:
                uno_advance(state)
        else:
            return error("إجراء أونو غير معروف")
        save_room_state(room_id, state)
        get_db().commit()
        broadcast_room(room_id)
        return jsonify(ok=True, state=public_state(room, state, uid))

    @app.post("/api/social/rooms/<int:room_id>/seenjeem/setup")
    @require_auth
    def social_seen_setup(room_id):
        room, failure = room_access(room_id, host_only=True)
        if failure:
            return failure
        if room["game_type"] != "seenjeem":
            return error("هذه ليست غرفة سين جيم")
        data = json_body()
        team_names = data.get("teams")
        categories = data.get("categories")
        if not isinstance(team_names, list) or len(team_names) != 2:
            return error("أدخل اسم فريقين")
        team_names = [str(name).strip() for name in team_names]
        if any(not name or len(name) > 50 for name in team_names) or team_names[0] == team_names[1]:
            return error("أسماء الفرق غير صالحة أو متطابقة")
        if not isinstance(categories, list):
            return error("اختر فئات سين جيم")
        categories = list(dict.fromkeys(str(category).strip() for category in categories if str(category).strip()))
        if not 1 <= len(categories) <= len(SEEN_QUESTIONS):
            return error("اختر فئة واحدة على الأقل")
        if any(category not in SEEN_QUESTIONS for category in categories):
            return error("أحد تصنيفات سين جيم غير موجود")
        state = {
            "phase": "playing",
            "teams": [{"name": team_names[0], "score": 0}, {"name": team_names[1], "score": 0}],
            "categories": categories,
            "used": [],
            "turn": 0,
            "active_question": None,
        }
        save_room_state(room_id, state, "playing")
        get_db().commit()
        broadcast_room(room_id)
        return jsonify(ok=True)

    @app.post("/api/social/rooms/<int:room_id>/seenjeem/select")
    @require_auth
    def social_seen_select(room_id):
        room, failure = room_access(room_id)
        if failure:
            return failure
        if room["game_type"] != "seenjeem":
            return error("هذه ليست غرفة سين جيم")
        state = load_state(room)
        if state.get("phase") != "playing" or state.get("active_question"):
            return error("لا يمكن اختيار سؤال الآن", 409)
        data = json_body()
        category = str(data.get("category", "")).strip()
        topic = str(data.get("topic", "")).strip()
        points = data.get("points")
        slot = data.get("slot", 0)
        if " / " in category:
            category, topic = [part.strip() for part in category.split(" / ", 1)]
        if (
            category not in state.get("categories", [])
            or category not in SEEN_TOPICS
            or points not in SEEN_POINTS
            or not isinstance(slot, int)
            or slot not in {0, 1}
            or (topic and topic not in SEEN_TOPICS[category])
        ):
            return error("التصنيف أو قيمة السؤال غير صالحة")
        key = f"{category}:{points}:{slot}"
        if key in state.get("used", []):
            return error("تم استخدام هذا السؤال")
        topic_names = (topic,) if topic else SEEN_TOPICS[category]
        row = None
        chosen_topic = topic
        for name in topic_names:
            row = get_db().execute(
                """SELECT q.* FROM social_seen_questions q
                   WHERE q.category = ? AND q.points = ?
                     AND NOT EXISTS (
                       SELECT 1 FROM social_seen_asked a
                       WHERE a.category = q.category AND a.points = q.points AND a.question = q.question
                     )
                   ORDER BY q.id LIMIT 1""",
                (topic_key(category, name), points),
            ).fetchone()
            if row is not None:
                chosen_topic = name
                break
        if row is None:
            return error("خلصت أسئلة هذه الخانة، وما نعيد السؤال")
        get_db().execute(
            """INSERT INTO social_seen_asked (category, points, question, asked_at)
               VALUES (?, ?, ?, ?)""",
            (row["category"], row["points"], row["question"], now()),
        )
        state["used"].append(key)
        state["active_question"] = {
            "id": row["id"],
            "category": category,
            "topic": chosen_topic,
            "points": points,
            "slot": slot,
            "question": row["question"],
            "answer": row["answer"],
            "answering_team": state["turn"],
            "passed": False,
            "revealed": False,
            "deadline": (datetime.now(timezone.utc) + timedelta(seconds=60)).isoformat(timespec="seconds"),
        }
        save_room_state(room_id, state)
        get_db().commit()
        broadcast_room(room_id)
        return jsonify(ok=True, state=public_state(room, state, user_id()))

    @app.post("/api/social/rooms/<int:room_id>/seenjeem/reveal")
    @require_auth
    def social_seen_reveal(room_id):
        room, failure = room_access(room_id, host_only=True)
        if failure:
            return failure
        if room["game_type"] != "seenjeem":
            return error("هذه ليست غرفة سين جيم")
        state = load_state(room)
        active = state.get("active_question")
        if not active:
            return error("لا يوجد سؤال نشط", 409)
        active["revealed"] = True
        save_room_state(room_id, state)
        get_db().commit()
        broadcast_room(room_id)
        return jsonify(ok=True, answer=active.get("answer"))

    @app.post("/api/social/rooms/<int:room_id>/seenjeem/pass")
    @require_auth
    def social_seen_pass(room_id):
        room, failure = room_access(room_id)
        if failure:
            return failure
        if room["game_type"] != "seenjeem":
            return error("هذه ليست غرفة سين جيم")
        state = load_state(room)
        active = state.get("active_question")
        if not active:
            return error("لا يوجد سؤال نشط", 409)
        try:
            expired = datetime.fromisoformat(active["deadline"]) <= datetime.now(timezone.utc)
        except (KeyError, TypeError, ValueError):
            expired = True
        if active.get("passed"):
            return error("تم تمرير السؤال مسبقاً", 409)
        active["answering_team"] = 1 - int(active["answering_team"])
        active["passed"] = True
        active["deadline"] = (
            datetime.now(timezone.utc) + timedelta(seconds=60)
        ).isoformat(timespec="seconds")
        save_room_state(room_id, state)
        get_db().commit()
        broadcast_room(room_id)
        return jsonify(ok=True)

    @app.post("/api/social/rooms/<int:room_id>/seenjeem/resolve")
    @require_auth
    def social_seen_resolve(room_id):
        room, failure = room_access(room_id, host_only=True)
        if failure:
            return failure
        if room["game_type"] != "seenjeem":
            return error("هذه ليست غرفة سين جيم")
        state = load_state(room)
        active = state.get("active_question")
        if not active:
            return error("لا يوجد سؤال نشط", 409)
        awarded = json_body().get("team")
        if awarded is not None and (not isinstance(awarded, int) or awarded not in {0, 1}):
            return error("الفريق الفائز غير صالح")
        try:
            expired = datetime.fromisoformat(active["deadline"]) <= datetime.now(timezone.utc)
        except (KeyError, TypeError, ValueError):
            expired = True
        if expired and awarded is not None:
            return error("انتهت مهلة السؤال؛ أغلقه من دون منح نقاط", 409)
        if awarded is not None:
            state["teams"][awarded]["score"] += int(active["points"])
        state["turn"] = 1 - int(state["turn"])
        state["active_question"] = None
        total = len(state["categories"]) * len(SEEN_POINTS) * 2
        status = "playing"
        if len(state["used"]) >= total:
            state["phase"] = "finished"
            scores = [team["score"] for team in state["teams"]]
            state["winner"] = "draw" if scores[0] == scores[1] else scores.index(max(scores))
            status = "finished"
        save_room_state(room_id, state, status)
        get_db().commit()
        broadcast_room(room_id)
        return jsonify(ok=True, state=public_state(room, state, user_id()))

    @app.get("/api/social/seenjeem/categories")
    @require_auth
    def social_seen_categories():
        return jsonify(categories=seen_catalog())

    @app.get("/api/social/baloot/rules")
    @require_auth
    def social_baloot_rules():
        return jsonify(rules=BALOOT_RULES)

    @socketio.on("game-voice:signal")
    def game_voice_signal(data):
        user = current_user()
        if user is None or user["is_banned"] or not isinstance(data, dict):
            return
        room_id = data.get("room_id")
        target_id = data.get("target_id")
        kind = data.get("kind")
        if kind not in {"offer", "answer", "ice"}:
            return
        if not isinstance(room_id, int) or not isinstance(target_id, int) or target_id == user["id"]:
            return
        if membership(room_id, int(user["id"])) is None or membership(room_id, target_id) is None:
            return
        socketio.emit(
            "game-voice:signal",
            {
                "room_id": room_id,
                "user_id": int(user["id"]),
                "username": user["username"],
                "kind": kind,
                "payload": data.get("payload"),
            },
            to=f"user_{target_id}",
        )

    def sweep_lonely_rooms():
        while True:
            time.sleep(2)
            try:
                close_lonely_rooms()
            except Exception:
                continue

    threading.Thread(target=sweep_lonely_rooms, name="rr-room-sweeper", daemon=True).start()


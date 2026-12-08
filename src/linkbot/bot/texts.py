from linkbot.models import ContentTooLong, ContentType, Draft, LinkMode
from linkbot.services.links import DisableResult, QuotaProblem

COMMANDS = (
    ("start", "بدء البوت"),
    ("links", "إدارة روابطك"),
    ("disable", "تعطيل رابط برمزه"),
    ("help", "كيف يعمل البوت"),
    ("forget", "حذف كل بياناتك"),
)

BUTTON_BACK = "رجوع"
BUTTON_CREATE = "إنشاء رابط"
BUTTON_MY_LINKS = "روابطي"
BUTTON_HELP = "المساعدة"
BUTTON_DEVELOPER = "المطوّر"
BUTTON_CONTACT = "تواصل"
BUTTON_PERMANENT = "رابط دائم"
BUTTON_ONCE = "رابط لمرة واحدة"
BUTTON_COPY = "نسخ الرابط"
BUTTON_DISABLE_LINK = "تعطيل الرابط"
BUTTON_PREVIEW = "معاينة"
BUTTON_DISABLE = "تعطيل"
BUTTON_PREVIOUS = "السابق"
BUTTON_NEXT = "التالي"
BUTTON_FORGET = "نعم، احذف كل شيء"
BUTTON_CANCEL = "إلغاء"
BUTTON_OPEN_CHAT = "فتح المحادثة"
BUTTON_CLOSE = "إغلاق"
BUTTON_MUTE = "كتم إشعارات الرابط"
BUTTON_UNMUTE = "تفعيل الإشعارات"

DEVELOPER_LINKS = (
    ("عبق الحياة", "https://t.me/Rio_Ayham"),
    ("خلف السطور", "https://t.me/Alsotor_Ayham"),
    ("دليلك", "https://t.me/sshhnbh"),
)

TYPE_LABELS: dict[ContentType, str] = {
    ContentType.TEXT: "نص",
    ContentType.PHOTO: "صورة",
    ContentType.VIDEO: "فيديو",
    ContentType.AUDIO: "مقطع صوتي",
    ContentType.VOICE: "رسالة صوتية",
    ContentType.DOCUMENT: "ملف",
    ContentType.ANIMATION: "صورة متحركة",
    ContentType.VIDEO_NOTE: "رسالة فيديو",
    ContentType.STICKER: "ملصق",
}

MODE_LABELS: dict[LinkMode, str] = {
    LinkMode.PERMANENT: "دائم",
    LinkMode.ONCE: "لمرة واحدة",
}

NOT_AVAILABLE = "هذا المحتوى غير متاح."
ALREADY_USED = "هذا الرابط استُخدم مسبقًا."
TRY_AGAIN = "تعذّر إرسال المحتوى الآن. حاول مرة أخرى بعد قليل."
PREVIEW_FAILED = "تعذّرت المعاينة"
ONCE_FAILED = (
    "حدث خلل أثناء إرسال المحتوى، وقد لا يكون وصلك. هذا الرابط كان لمرة واحدة فلم يعد "
    "صالحًا، فإن لم يصلك المحتوى اطلب رابطًا جديدًا من صاحبه."
)
SLOW_DOWN = "تفتح الروابط بسرعة كبيرة. انتظر قليلًا ثم حاول مرة أخرى."
ERROR = "حدث خطأ ما. حاول مرة أخرى."
ERROR_SHORT = "حدث خطأ ما"
FAILED = "حدث خطأ ما."
UNKNOWN_COMMAND = "لا أعرف هذا الأمر."
DEVELOPER = "حسابات المطوّر وقنواته، اختر ما تريد فتحه."
NO_LINKS = "ليس لديك أي روابط نشطة."
LINK_GONE = "الرابط غير متاح"
SEND_AGAIN = "أرسل المحتوى مرة أخرى."

CHOOSE_MODE = (
    "اختر نوع الرابط.\n\n"
    "الرابط الدائم يعمل لكل من يفتحه حتى تعطّله.\n\n"
    "الرابط لمرة واحدة يعمل لأول ضغطة فقط، ثم يتعطل ويُمسح محتواه من البوت. "
    "هذا يشملك أنت أيضًا، فإن أردت رؤية المحتوى استخدم «معاينة» من «روابطي».\n\n"
    "«قفل الحفظ والتوجيه» يمنع من يفتح الرابط من حفظ المحتوى أو إعادة توجيهه داخل "
    "تيليجرام، ويمكنك تغييره لاحقًا من «روابطي»."
)

_KINDS = (
    "نصًا أو صورة أو فيديو أو مقطعًا صوتيًا أو رسالة صوتية أو رسالة فيديو "
    "أو صورة متحركة أو ملصقًا أو ملفًا"
)

_ACCEPTED = f"يقبل البوت {_KINDS}."

UNSUPPORTED = f"لا أستطيع تخزين هذا النوع من المحتوى. أرسل {_KINDS}."

DISABLE_USAGE = (
    "أرسل رمز الرابط مع الأمر، مثال:\n"
    "/disable AbCdEfGh\n\n"
    "الرمز هو الجزء الذي يلي ‏?start=‏ في رابطك، وزر «روابطي» يعرض روابطك "
    "كلها مع زر لكل واحد منها."
)

QUOTA = {
    QuotaProblem.TOO_MANY_ACTIVE: (
        "وصلت إلى الحد الأقصى من الروابط النشطة. عطّل بعض روابطك قبل إنشاء المزيد."
    ),
    QuotaProblem.TOO_MANY_TODAY: "أنشأت عددًا كبيرًا من الروابط اليوم. حاول لاحقًا.",
}

DISABLE_REPLY = {
    DisableResult.DISABLED: "تم تعطيل الرابط.",
    DisableResult.ALREADY_DISABLED: "هذا الرابط معطّل مسبقًا.",
    DisableResult.NOT_FOUND: "لا يوجد لديّ رابط نشط بهذا الرمز.",
}

DISABLE_TOAST = {
    DisableResult.DISABLED: "تم التعطيل",
    DisableResult.ALREADY_DISABLED: "معطّل مسبقًا",
    DisableResult.NOT_FOUND: "الرابط غير موجود",
}

LINK_DISABLED = "تم تعطيل هذا الرابط."

FORGET_CONFIRM = (
    "سأحذف كل روابطك ومحتواها من البوت نهائيًا، الدائمة والتي لمرة واحدة، ولن يعمل "
    "بعدها أي رابط أرسلته لغيرك.\n\n"
    "لا يمكن التراجع عن هذا. هل أنت متأكد؟"
)
FORGET_DONE = "تم حذف كل روابطك ومحتواها من البوت."
FORGET_EXPIRED = "انتهت مهلة التأكيد"
NO_CHAT_LINK = "لا يسمح هذا الحساب بفتح محادثته."
ONCE_CLOSED = "تم تعطيل الرابط وحذف المحتوى من البوت."
ONCE_UNSURE = (
    "حدث خلل أثناء الإرسال، وقد لا يكون المحتوى وصله. تم تعطيل الرابط وحذف المحتوى "
    "من البوت، فإن لم يصله أنشئ له رابطًا جديدًا."
)
MUTED = "لن تصلك إشعارات هذا الرابط"
UNMUTED = "ستصلك إشعارات هذا الرابط"
LOCKED = "لن يستطيع أحد حفظ محتوى هذا الرابط أو توجيهه"
UNLOCKED = "أصبح حفظ محتوى هذا الرابط وتوجيهه مسموحًا"

_FIELD_NAMES = {"caption": "التعليق"}

_COUNTED = {3: "ثلاث", 4: "أربع", 5: "خمس", 6: "ست", 7: "سبع", 8: "ثماني", 9: "تسع", 10: "عشر"}


_SECONDS = ("ثانية واحدة", "ثانيتين", "ثوانٍ", "ثانية")
_MINUTES = ("دقيقة واحدة", "دقيقتين", "دقائق", "دقيقة")
_HOURS = ("ساعة واحدة", "ساعتين", "ساعات", "ساعة")
_TIMES = ("مرة واحدة", "مرتين", "مرات", "مرة")


def duration(seconds: float) -> str:
    n = max(1, round(seconds))
    if n % 3600 == 0:
        return _counted(n // 3600, _HOURS)
    if n % 60 == 0:
        return _counted(n // 60, _MINUTES)
    return _counted(n, _SECONDS)


def _counted(n: int, forms: tuple[str, str, str, str]) -> str:
    one, two, few, many = forms
    if n == 1:
        return one
    if n == 2:
        return two
    if n in _COUNTED:
        return f"{_COUNTED[n]} {few}"
    return f"{n} {many}"


def awaiting(mode: LinkMode) -> str:
    if mode == LinkMode.ONCE:
        intro = "أرسل الآن المحتوى الذي تريد إنشاء رابط لمرة واحدة له."
    else:
        intro = "أرسل الآن المحتوى الذي تريد إنشاء رابط له."
    return f"{intro}\n\n{_ACCEPTED}"


def welcome(delete_after: float) -> str:
    return (
        "أرسل أي محتوى واحصل على رابط له، دائم أو لمرة واحدة.\n"
        f"كل من يفتح الرابط يستلم نسخة تُحذف بعد {duration(delete_after)}.\n\n"
        "اختر من الأزرار بالأسفل."
    )


def help_text(delete_after: float) -> str:
    saving = (
        "«قفل الحفظ والتوجيه» يمنع حفظ النسخة أو إعادة توجيهها من داخل تيليجرام، "
        "وتختاره لكل رابط عند إنشائه أو من «روابطي». القفل لا يمنع تصوير الشاشة، "
        "والحذف يزيل النسخة من المحادثة فقط، ولا يستردّ ما حُفظ أو صُوّر."
    )
    return "\n\n".join(
        (
            "اضغط «إنشاء رابط» واختر نوعه، ثم أرسل رسالة واحدة تحمل المحتوى.",
            "الرابط الدائم: في كل مرة يفتحه أحد يستلم نسخته الخاصة، وأحذف تلك "
            f"النسخة بعد {duration(delete_after)} تقريبًا.",
            "الرابط لمرة واحدة: أول ضغطة عليه تعطّله فورًا، حتى لو كانت منك، ثم أرسل "
            "المحتوى وأمسحه من عندي. من يضغط بعدها يعرف أن الرابط استُخدم.",
            saving,
            "زر «روابطي» يعرض روابطك النشطة، ويتيح معاينة أي رابط أو تعطيله في أي وقت.",
            "أحذف رسالتك بعد حفظ محتواها لتبقى المحادثة نظيفة.",
            "الأمر /forget يحذف كل روابطك ومحتواها من البوت نهائيًا.",
        )
    )


def too_long(error: ContentTooLong) -> str:
    name = _FIELD_NAMES.get(error.field, error.field)
    return (
        f"طول {name} {error.actual} حرفًا، وتيليجرام لا يسمح لي بإرسال أكثر "
        f"من {error.limit} حرفًا. اختصره وأعد المحاولة."
    )


def lock_button(protected: bool) -> str:
    return f"قفل الحفظ والتوجيه: {'مفعّل' if protected else 'معطّل'}"


def protection_line(protected: bool) -> str:
    return f"الحفظ والتوجيه: {'مقفول' if protected else 'مسموح'}"


def link_created(url: str, draft: Draft, from_album: bool) -> str:
    if draft.mode == LinkMode.ONCE:
        text = (
            f"تم إنشاء رابط لمرة واحدة:\n\n<code>{url}</code>\n\n"
            "لا تفتحه بنفسك، أول ضغطة عليه تستهلكه."
        )
    else:
        text = f"تم إنشاء الرابط:\n\n<code>{url}</code>"
    text += f"\n\n{protection_line(draft.protected)}"
    if from_album:
        text += "\n\nهذه مجموعة وسائط، وقد أنشأت رابطًا للعنصر الأول فقط."
    return text


def type_label(kind: ContentType) -> str:
    return TYPE_LABELS[kind]


def mode_label(mode: LinkMode) -> str:
    return MODE_LABELS[mode]


def link_button(number: int) -> str:
    return f"رابط {number}"


def links_header(total: int) -> str:
    return f"الروابط النشطة: {total}"


def links_row(number: int, kind: ContentType, mode: LinkMode, created: str) -> str:
    label = type_label(kind)
    if mode == LinkMode.ONCE:
        label += f"، {mode_label(mode)}"
    return f"{number}. {label} — {created}"


def link_detail(
    number: int,
    kind: ContentType,
    mode: LinkMode,
    created: str,
    url: str,
    protected: bool,
    notified: bool | None,
) -> str:
    lines = [
        link_button(number),
        "",
        f"النوع: {type_label(kind)}",
        f"الصلاحية: {mode_label(mode)}",
        f"التاريخ: {created}",
        protection_line(protected),
    ]
    if notified is not None:
        lines.append(f"الإشعارات: {'مفعّلة' if notified else 'مكتومة'}")
    lines += ["", f"<code>{url}</code>"]
    return "\n".join(lines)


def link_opened(
    name: str, kind: ContentType, created: str, token: str, single_use: bool, delivered: bool
) -> str:
    lines = [
        f"تم فتح الرابط من قِبل \u2068{name}\u2069",
        "",
        f"النوع: {type_label(kind)}",
        f"الرمز: {token[:4]}…",
        f"التاريخ: {created}",
    ]
    if not delivered:
        lines += ["", ONCE_UNSURE]
    elif single_use:
        lines += ["", ONCE_CLOSED]
    return "\n".join(lines)


def opens_held(count: int) -> str:
    return (
        f"فُتحت روابطك {_counted(count, _TIMES)} بعد آخر إشعار، ولم أرسل إشعارًا لكل مرة "
        "حتى لا تمتلئ المحادثة.\n\n"
        "يمكنك كتم إشعارات أي رابط دائم من الزر الذي تحت إشعاره، أو من «روابطي»."
    )

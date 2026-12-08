from html import escape

from linkbot.models import Content, ContentTooLong, ContentType, Link, LinkMode, LinkSummary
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
BUTTON_FINISH = "إنشاء"
BUTTON_CONFIRM_DISABLE = "نعم، عطّله"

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
    ContentType.LIVE_PHOTO: "صورة حية",
    ContentType.ALBUM: "ألبوم",
}

MODE_LABELS: dict[LinkMode, str] = {
    LinkMode.PERMANENT: "دائم",
    LinkMode.ONCE: "لمرة واحدة",
}

NOT_AVAILABLE = "هذا المحتوى غير متاح."
ALREADY_USED = "هذا الرابط استُخدم مسبقًا."
TRY_AGAIN = "تعذّر إرسال المحتوى الآن. حاول مرة أخرى بعد قليل."
PREVIEW_FAILED = "تعذّرت المعاينة"
PREVIEW_SLOW = "انتظر قليلًا ثم جرّب المعاينة مرة أخرى"
NO_VOICE = (
    "حسابك لا يستقبل الرسائل الصوتية ورسائل الفيديو من هذا البوت. اسمح بها من إعدادات "
    "الخصوصية في تيليجرام، ثم افتح الرابط مرة أخرى."
)
STALE_OPEN = "كان البوت متوقفًا حين فتحت الرابط، فلم أرسل المحتوى. افتح الرابط مرة أخرى الآن."
CREATE_FIRST = "لإنشاء رابط اضغط «إنشاء رابط» واختر نوعه أولًا، ثم أرسل المحتوى."
WAIT_EXPIRED = "انتهت مهلة انتظار المحتوى فلم أنشئ رابطًا. اضغط «إنشاء رابط» من جديد."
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
    "نصًا أو صورة أو صورة حية أو فيديو أو مقطعًا صوتيًا أو رسالة صوتية أو رسالة فيديو "
    "أو صورة متحركة أو ملصقًا أو ملفًا أو ألبومًا"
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
SAVED = "تم حفظ المحتوى."
ASK_NAME = "أرسل اسمًا للرابط لتمييزه (اختياري)، أو اضغط «إنشاء» لعرض الرابط."
NAME_NOT_TEXT = "الاسم يجب أن يكون نصًا."
EXTRA_IGNORED = "وصلني أكثر من رسالة، فأنشأت الرابط للأولى فقط، والبقية لم تُضف إليه."
CONFIRM_DISABLE = (
    "سيتوقف الرابط عن العمل ويُحذف محتواه من البوت نهائيًا، ولا يمكن التراجع عن ذلك. هل تريد تعطيله؟"
)
LOCKED = "سيُمنع حفظ النسخ القادمة من هذا الرابط وتوجيهها"
UNLOCKED = "سيُسمح بحفظ النسخ القادمة من هذا الرابط وتوجيهها"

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
        "اضغط «إنشاء رابط» ثم أرسل أي محتوى لتحصل على رابط له، دائم أو لمرة واحدة.\n"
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
            "اضغط «إنشاء رابط» واختر نوعه، ثم أرسل رسالة واحدة أو ألبومًا، وسمِّ الرابط إن أردت.",
            "الرابط الدائم: في كل مرة يفتحه أحد يستلم نسخته الخاصة، وأحذف تلك "
            f"النسخة بعد {duration(delete_after)} تقريبًا.",
            "الرابط لمرة واحدة: أول ضغطة عليه تعطّله فورًا، حتى لو كانت منك، ثم أرسل "
            "المحتوى وأمسحه من عندي. من يضغط بعدها يعرف أن الرابط استُخدم.",
            saving,
            "زر «روابطي» يعرض روابطك النشطة، ويتيح معاينة أي رابط أو تعطيله في أي وقت.",
            "حين يفتح أحد روابطك يصلك إشعار باسمه، ويمكنك كتم إشعارات أي رابط دائم من "
            "الإشعار نفسه أو من «روابطي».",
            "أحذف رسالتك بعد حفظ محتواها لتبقى المحادثة نظيفة.",
            "الأمر /forget يحذف كل روابطك ومحتواها من البوت نهائيًا.",
        )
    )


def too_long(error: ContentTooLong) -> str:
    name = _FIELD_NAMES.get(error.field, error.field)
    if error.item is not None:
        name = f"{name} في العنصر {error.item}"
    return (
        f"عدد أحرف {name} {error.actual}، والحد الذي يسمح به تيليجرام {error.limit}. "
        "اختصره وأعد المحاولة."
    )


def lock_button(protected: bool) -> str:
    return f"قفل الحفظ والتوجيه: {'مفعّل' if protected else 'معطّل'}"


def protection_line(protected: bool) -> str:
    return f"الحفظ والتوجيه: {'مُقفل' if protected else 'مسموح'}"


def name_too_long(limit: int) -> str:
    return f"الاسم أطول من {limit} حرفًا."


def link_created(url: str, link: Link) -> str:
    if link.single_use:
        text = (
            f"تم إنشاء رابط لمرة واحدة:\n\n<code>{url}</code>\n\n"
            "لا تفتحه بنفسك، أول ضغطة عليه تستهلكه."
        )
    else:
        text = f"تم إنشاء الرابط:\n\n<code>{url}</code>"
    lines = [f"الاسم: {escape(link.name)}"] if link.name else []
    lines.append(protection_line(link.protected))
    return "\n\n".join([text, "\n".join(lines)])


def type_label(kind: ContentType) -> str:
    return TYPE_LABELS[kind]


def content_label(content: Content) -> str:
    if content.kind is ContentType.ALBUM:
        return f"{TYPE_LABELS[ContentType.ALBUM]} ({items_label(_album_size(content))})"
    return TYPE_LABELS[content.kind]


def items_label(count: int) -> str:
    return "عنصران" if count == 2 else f"{count} عناصر"


def saved(content: Content) -> str:
    if content.kind is ContentType.ALBUM:
        return f"تم حفظ الألبوم ({items_label(_album_size(content))})."
    return SAVED


def _album_size(content: Content) -> int:
    items = content.meta.get("items")
    return len(items) if isinstance(items, list) else 0


def mode_label(mode: LinkMode) -> str:
    return MODE_LABELS[mode]


def link_button(number: int) -> str:
    return f"رابط {number}"


def links_header(total: int) -> str:
    return f"الروابط النشطة: {total}"


def links_row(number: int, item: LinkSummary, created: str) -> str:
    parts = [item.name] if item.name else []
    parts.append(type_label(item.kind))
    if item.mode == LinkMode.ONCE:
        parts.append(mode_label(item.mode))
    return f"{number}. {'، '.join(parts)} — {created}"


def list_button(number: int, item: LinkSummary) -> str:
    return f"{link_button(number)} · {item.name or type_label(item.kind)}"


def link_detail(number: int, link: Link, created: str, url: str, notified: bool | None) -> str:
    lines = [link_button(number), ""]
    if link.name:
        lines.append(f"الاسم: {escape(link.name)}")
    lines += [
        f"النوع: {content_label(link.content)}",
        f"نوع الرابط: {mode_label(link.mode)}",
        f"تاريخ الإنشاء: {created}",
    ]
    if not link.single_use:
        lines.append(f"مرات الفتح: {link.opens}")
    lines.append(protection_line(link.protected))
    if notified is not None:
        lines.append(f"الإشعارات: {'مفعّلة' if notified else 'مكتومة'}")
    lines += ["", f"<code>{url}</code>"]
    return "\n".join(lines)


def link_opened(viewer: str, link: Link, created: str, delivered: bool) -> str:
    which = f"الرابط: \u2068{link.name}\u2069" if link.name else f"الرمز: {link.token[:4]}…"
    lines = [
        f"تم فتح الرابط من قِبل \u2068{viewer}\u2069",
        "",
        which,
        f"النوع: {content_label(link.content)}",
        f"تاريخ الإنشاء: {created}",
    ]
    if not delivered:
        lines += ["", ONCE_UNSURE]
    elif link.single_use:
        lines += ["", ONCE_CLOSED]
    return "\n".join(lines)


def opens_held(count: int) -> str:
    return (
        f"فُتحت روابطك {_counted(count, _TIMES)} بعد آخر إشعار، ولم أرسل إشعارًا لكل مرة "
        "حتى لا تمتلئ المحادثة.\n\n"
        "يمكنك كتم إشعارات أي رابط دائم من الزر الذي تحت إشعاره، أو من «روابطي»."
    )

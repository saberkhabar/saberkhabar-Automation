import re
import os
import json
import hashlib
import time
from datetime import date, datetime
import requests
from difflib import SequenceMatcher

from bale_news_search import search_news, extract_full_article, translate_to_persian, is_international_source, is_usable_image_url, classify_news_region, normalize_text

TOKEN = os.environ.get("BALE_TOKEN")
CHANNEL = "@nbzkhabar"
STATE_FILE = "sent_news.json"
TOPIC_STATE_FILE = "sent_topics.json"
PENDING_REVIEW_FILE = "pending_news.json"
REVIEWED_STATE_FILE = "reviewed_news.json"

if not TOKEN:
    raise ValueError("BALE_TOKEN پیدا نشد.")

BASE_URL = f"https://tapi.bale.ai/bot{TOKEN}"


def get_news_id(news):
    link = (news.get("link") or "").strip()

    if link:
        raw = link
    else:
        raw = (
            (news.get("title") or "").strip()
            + "|"
            + (news.get("date_text") or "").strip()
        )

    return hashlib.sha256(
        raw.encode("utf-8")
    ).hexdigest()


def load_state():
    if not os.path.exists(STATE_FILE):
        return None

    with open(STATE_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_state(ids):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(ids[-3000:], f, ensure_ascii=False, indent=2)


def load_topic_state():
    if not os.path.exists(TOPIC_STATE_FILE):
        return []
    try:
        with open(TOPIC_STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_topic_state(topics):
    with open(TOPIC_STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(topics[-1000:], f, ensure_ascii=False, indent=2)



def json_safe_default(value):
    """Convert date/time values from RSS extraction into JSON-safe ISO strings."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def load_json_list(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            value = json.load(f)
        return value if isinstance(value, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def queue_for_review(news, news_id):
    admin_chat_id = os.environ.get("BALE_ADMIN_CHAT_ID", "").strip()
    if not admin_chat_id:
        raise RuntimeError("Secret BALE_ADMIN_CHAT_ID تنظیم نشده است؛ برای جلوگیری از ارسال بدون تأیید، خبر به صف بررسی فرستاده نشد.")

    pending = load_json_list(PENDING_REVIEW_FILE)
    reviewed = set(load_json_list(REVIEWED_STATE_FILE))
    if news_id in reviewed or any(item.get("news_id") == news_id for item in pending):
        return False

    short_id = news_id[:16]
    pending.append({"news_id": news_id, "short_id": short_id, "news": news})
    with open(PENDING_REVIEW_FILE, "w", encoding="utf-8") as f:
        json.dump(pending[-200:], f, ensure_ascii=False, indent=2, default=json_safe_default)

    keyboard = {"inline_keyboard": [[
        {"text": "✅ تأیید انتشار", "callback_data": "a:" + short_id},
        {"text": "❌ رد خبر", "callback_data": "r:" + short_id}
    ]]}
    response = requests.post(
        f"{BASE_URL}/sendMessage",
        json={"chat_id": admin_chat_id, "text": make_caption(news), "reply_markup": keyboard},
        timeout=30
    )
    result = response.json()
    if not result.get("ok"):
        pending = [item for item in pending if item.get("news_id") != news_id]
        with open(PENDING_REVIEW_FILE, "w", encoding="utf-8") as f:
            json.dump(pending, f, ensure_ascii=False, indent=2, default=json_safe_default)
        raise RuntimeError(f"ارسال پیش‌نمایش برای تأیید ناموفق بود: {result}")
    print("خبر برای تأیید مدیر ارسال شد:", news.get("title", ""))
    return True

def normalize_topic(title):
    title = (title or "").replace("ي", "ی").replace("ك", "ک")
    title = re.sub(r"[^\w\s]", " ", title.lower())
    words = title.split()
    stop_words = {
        "از", "به", "در", "با", "برای", "و", "که", "را", "این",
        "آن", "یک", "شد", "شود", "است", "هست", "اعلام", "کرد",
        "کرده", "می", "استان", "فردا", "امروز", "دیروز",
        "شنبه", "یکشنبه", "دوشنبه", "سهشنبه", "چهارشنبه",
        "پنجشنبه", "جمعه"
    }
    synonyms = {
        "مدرسه": "مدارس",
        "غیرحضوری": "تعطیلی_آموزشی",
        "تعطیل": "تعطیلی_آموزشی",
        "تعطیلی": "تعطیلی_آموزشی",
        "gaza": "غزه",
        "hamas": "حماس",
        "israel": "اسرائیل",
        "israeli": "اسرائیل",
        "ukraine": "اوکراین",
        "russia": "روسیه",
        "killed": "کشته",
        "kill": "کشته",
        "strike": "حمله",
        "strikes": "حمله",
    }
    return {
        synonyms.get(word, word)
        for word in words
        if word not in stop_words and len(word) > 1
    }


def extract_explicit_dates(title):
    title = (title or "").replace("ي", "ی").replace("ك", "ک")
    month_names = (
        "فروردین|اردیبهشت|خرداد|تیر|مرداد|شهریور|مهر|آبان|آذر|دی|بهمن|اسفند|"
        "ژانویه|فوریه|مارس|آوریل|مه|ژوئن|ژوئیه|اوت|سپتامبر|اکتبر|نوامبر|دسامبر"
    )
    numbers = re.findall(r"(?<!\w)\d{1,4}(?!\w)", title)
    months = re.findall(month_names, title)
    return set(numbers + months)


def is_material_update(title, old_title):
    new_dates = extract_explicit_dates(title)
    old_dates = extract_explicit_dates(old_title)
    if new_dates and old_dates and new_dates != old_dates:
        return True
    update_words = {
        "لغو", "تمدید", "اصلاح", "تغییر", "تصویب", "تکذیب",
        "مجدد", "نهایی", "بهروزرسانی"
    }
    normalized = (title or "").replace("ي", "ی").replace("ك", "ک")
    return any(word in normalized for word in update_words)


def is_same_topic(title, old_title):
    new_words = normalize_topic(title)
    old_words = normalize_topic(old_title)
    if len(new_words) < 2 or len(old_words) < 2:
        return False
    overlap = len(new_words & old_words) / min(len(new_words), len(old_words))
    similarity = SequenceMatcher(
        None, " ".join(sorted(new_words)), " ".join(sorted(old_words))
    ).ratio()
    return overlap >= 0.48 or similarity >= 0.76


def is_topic_already_sent(title, topics):
    for old in topics:
        old_title = old.get("title", "") if isinstance(old, dict) else str(old)
        if is_material_update(title, old_title):
            continue
        if is_same_topic(title, old_title):
            return True
    return False

def trim_at_sentence(description, limit=900):
    description = (description or "").strip()
    if len(description) <= limit:
        return description
    if limit <= 0:
        return ""
    endings = list(re.finditer(
        r"""[.!?؟۔](?:["»”')\]]*)?(?=\s|$)""",
        description
    ))
    valid = [m.end() for m in endings if m.end() <= limit]
    if valid:
        return description[:valid[-1]].strip()
    # اگر جمله‌ای در محدوده جا نشد، متن را در مرز کلمه و با سه‌نقطه می‌بندیم.
    clipped = description[:max(1, limit - 1)].rsplit(" ", 1)[0].strip()
    return (clipped or description[:max(1, limit - 1)].strip()) + "…"

def make_complete_title(title, description):
    title = (title or "").strip()
    description = (description or "").strip()

    # اگر تیتر با حرف اضافه یا رابط ناتمام مانده باشد،
    # از نخستین جمله کامل توضیحات به‌عنوان تیتر استفاده می‌کنیم.
    dangling_endings = {
        "در", "با", "برای", "از", "به", "و", "که",
        "تا", "اما", "یا", "بر", "پس", "اگر", "همچنین"
    }

    last_word = re.sub(r"[،؛:…\-]+$", "", title).split()
    if last_word and last_word[-1] in dangling_endings:
        match = re.search(r".*?[.!?؟۔](?=\s|$)", description)
        if match and len(match.group(0).strip()) >= 15:
            title = match.group(0).strip()

    return title or "خبر جدید"


def needs_translation(text):
    text = text or ""
    latin_count = len(re.findall(r"[A-Za-z]", text))
    persian_count = len(re.findall(r"[\u0600-\u06FF]", text))
    # وجود نام‌ها یا اصطلاحات انگلیسی در متن فارسی به‌تنهایی دلیل ترجمه نیست.
    return latin_count >= 20 and latin_count > persian_count


def translate_long_text(text):
    text = (text or "").strip()
    if not text:
        return text
    parts = []
    first_part = True
    while text:
        # قطعه‌های کوتاه‌تر برای جلوگیری از خطای 400 در درخواست ترجمه
        piece = text[:1000]
        if len(text) > 1000:
            cut = max(piece.rfind("۔"), piece.rfind("."), piece.rfind("!"),
                      piece.rfind("?"), piece.rfind("\n"), piece.rfind(" "))
            if cut > 400:
                piece = text[:cut + 1]

        # فاصله کوتاه بین درخواست‌ها احتمال محدودیت تعداد درخواست را کاهش می‌دهد.
        translated = translate_to_persian(piece)
        first_part = False

        if needs_translation(translated):
            return translated
        parts.append(translated)
        text = text[len(piece):].lstrip()
    return "\n".join(parts)


def clean_publication_attribution(text):
    """Remove explicit outlet credits/bylines without deleting outlet names mentioned in the story."""
    text = (text or "").strip()
    outlets = (
        r"(?:خبرگزاری\s+)?(?:ایرنا|IRNA|ایسنا|ISNA|فارس|Fars|مهر|Mehr|تسنیم|Tasnim|"
        r"ایلنا|ILNA|رکنا|خبرآنلاین|همشهری آنلاین|تابناک|انتخاب|عصر ایران|ایمنا|پانا|"
        r"اقتصادآنلاین|تجارت نیوز|دنیای اقتصاد|باشگاه خبرنگاران جوان|مشرق|جماران|نورنیوز|"
        r"صداوسیما|سازمان صدا و سیما|شبکه خبر|دانشجو|خبرگزاری دانشجو|ایسکانیوز|"
        r"شفقنا|خبرگزاری کار ایران|کار ایران|خبرگزاری برنا|برنا|خبرگزاری آریا|آریا|"
        r"خبرگزاری مهر|خبرگزاری میزان|میزان|خبرگزاری جمهوری اسلامی|"
        r"Reuters|رویترز|Associated\s+Press|AP\s+News|AFP|خبرگزاری فرانسه|"
        r"BBC(?:\s+News)?|بی‌بی‌سی|CNN|The\s+Guardian|گاردین|Sky\s+News|"
        r"NPR|France\s+24|Euronews|Deutsche\s+Welle|DW|Bloomberg|بلومبرگ|"
        r"Financial\s+Times|فایننشال تایمز|The\s+New\s+York\s+Times|"
        r"نیویورک تایمز|The\s+Washington\s+Post|واشنگتن پست|"
        r"CNBC|NBC|ABC\s+News|CBS\s+News|Politico|Axios|"
        r"Al\s+Jazeera|الجزیره|Middle\s+East\s+Eye|Al-Monitor|"
        r"Anadolu|آناتولی|TASS|تاس|RT|Russia\s+Today)"
    )
    source_prefix = (
        r"(?:(?:به\s+گزارش|بر\s+اساس\s+گزارش|بنا\s+بر\s+گزارش|طبق\s+گزارش|"
        r"به\s+نقل\s+از|به\s+نوشته|به\s+گفته)\s+"
        r"(?:(?:خبرنگار|گزارشگر)\s+)?"
        r"(?:خبرگزاری\s+)?"
        + outlets
        + r"|(?:خبرگزاری|پایگاه\s+خبری)\s+" + outlets + r")"
    )
    patterns = (
        # Attribution at the start of a sentence or paragraph.
        rf"(?im)(?<!\w){source_prefix}\s*[،؛,:：\-–—|]?\s*",
        # Outlet followed by a reporting verb.
        rf"(?i)(?<!\w){outlets}\s+(?:گزارش\s+داد(?:ه)?|اعلام\s+کرد(?:ه)?|نوشت|خبر\s+داد|"
        rf"منتشر\s+کرد(?:ه)?|reported|reports|says|said|writes)\s*[:،؛：\-–—]?\s*",
        # Explicit source labels, including English labels.
        rf"(?im)^\s*(?:منبع(?:\s+خبر)?|منابع|source|sources|via)\s*[:：\-–—]\s*{outlets}\s*[،؛,.\n]*",
        rf"(?i)\s*[（(]\s*(?:منبع|source)\s*[:：]\s*{outlets}\s*[）)]",
        # Dateline format used by Iranian feeds: "تهران- ایرنا- متن خبر".
        # Remove the city/dateline and outlet together, but keep the actual story.
        rf"(?im)^\\s*[^\\n،؛:：|–—-]{2,35}\\s*[-–—]\s*(?:خبرگزاری\\s+)?{outlets}\\s*[-–—:：|،؛,]?\\s*",
        # Leading outlet/byline fragments, including outlet | reporter - story.
        rf"(?im)^\s*(?:خبرگزاری\s+)?{outlets}\s*(?:[؛،,|:：\-–—]\s*)"
        rf"(?:(?:خبرنگار|گزارشگر)\s+)?[^.!؟?\n]{{1,90}}?\s*[-–—]\s*",
        rf"(?im)^\s*(?:خبرگزاری\s+)?{outlets}\s*[-–—|:：]\s*",
        rf"(?im)^\s*(?:خبرنگار|گزارشگر)\s*[:：\-]\s*(?:خبرگزاری\s+)?{outlets}\s*",
        # Outlet in parentheses or as a trailing source tag.
        rf"\s*[（(]\s*(?:خبرگزاری\s+)?{outlets}\s*[）)]",
        rf"(?im)\s*[-|–—]\s*(?:منبع:\s*)?(?:خبرگزاری\s+)?{outlets}\s*$",
        # Remove bare metadata lines, not ordinary mentions in story sentences.
        rf"(?im)^\s*(?:خبرگزاری|منبع خبر|منبع|گزارش از)\s*[:：\-]?\s*{outlets}\s*$",
    )
    for pattern in patterns:
        text = re.sub(pattern, " ", text, flags=re.IGNORECASE)
    text = re.sub(r"(?m)^\s*(?:[-|–—]\s*)?(?:خبرنگار|گزارشگر)\s*[:：\-]\s*[^.!؟?\n]{1,90}\s*$", "", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\s+([،؛,.!?؟])", r"\1", text)
    text = re.sub(r"([،؛])\s*([،؛])", r"\1", text)
    text = re.sub(r"\n[ \t]*\n[ \t]*\n+", "\n\n", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip(" \t،؛:|-–—")
def bale_plain_text(text):
    """Keep ordinary text from accidentally activating Bale Markdown formatting."""
    return (
        (text or "")
        .replace("\\", "／")
        .replace("*", "＊")
        .replace("_", "＿")
        .replace("[", "［")
        .replace("]", "］")
    )

def headline_emoji(title, description=""):
    """Choose a restrained topic emoji to make the headline easier to scan."""
    text = normalize_text((title or "") + " " + (description or ""))
    groups = (
        (("فوری", "زلزله", "سیل", "انفجار", "حمله", "جنگ", "آتش بس", "هشدار", "تعطیلی"), "🚨"),
        (("دلار", "طلا", "سکه", "ارز", "تورم", "اقتصاد", "قیمت", "بازار", "بورس"), "💰"),
        (("هوش مصنوعی", "فناوری", "ربات", "اینترنت", "موبایل", "اپل", "گوگل"), "🤖"),
        (("کشف", "علمی", "ناسا", "فضا", "سیاره", "پژوهش", "اختراع", "شگفت"), "🔬"),
        (("عجیب", "باورنکردنی", "رکورد", "برای نخستین بار", "نجات"), "😮"),
        (("فوتبال", "ورزش", "قهرمان", "قهرمانی", "المپیک", "مسابقه"), "🏆"),
        (("سلامت", "پزشکی", "بیمارستان", "دارو", "واکسن"), "🩺"),
        (("مدرسه", "دانشگاه", "آموزش", "جامعه", "خانواده"), "🌍"),
    )
    for keywords, emoji in groups:
        if any(normalize_text(keyword) in text for keyword in keywords):
            return emoji
    return "📰"


def make_caption(news):
    description = (news.get("description", "") or "").strip()
    title = make_complete_title(news.get("title", ""), description)
    title = title.replace("یادواره شهدای خانگی", "یادواره خانگی شهدا")
    title = clean_publication_attribution(title)
    title = trim_at_sentence(title, 180)
    description = clean_publication_attribution(trim_at_sentence(description, 850))

    # اگر لید RSS همان تیتر را دوباره تکرار کرده باشد، فقط یک‌بار نمایش داده شود.
    first_line = re.split(r"(?<=[.!?؟۔])\s+|\n+", description, maxsplit=1)[0].strip()
    if first_line and SequenceMatcher(None, re.sub(r"\W+", "", first_line.lower()), re.sub(r"\W+", "", title.lower())).ratio() >= 0.82:
        description = description[len(first_line):].lstrip(" \n:؛،-")

    # امضای ثابت کانال در انتهای همه خبرها
    def build_caption(body):
        emoji = headline_emoji(title, body)
        result = f"{emoji} *{bale_plain_text(title)}* "
        if body:
            result += "\n\n" + bale_plain_text(body)
        result += "\n\n📡 *نبض خبر* \n🔗 ble.ir/nbzkhabar"
        return result

    caption = build_caption(description)
    # حاشیه امن برای محدودیت کپشن عکس در API بله؛ هر خبر فقط یک پیام می‌ماند.
    while len(caption) > 950 and description:
        new_limit = max(0, len(description) - max(30, len(caption) - 950))
        description = trim_at_sentence(description, new_limit)
        caption = build_caption(description)

    if len(caption) > 950:
        # در تیترهای غیرعادی بلند، تیتر را هم کوتاه می‌کنیم؛ لینک کانال حفظ می‌شود.
        title = trim_at_sentence(title, max(40, len(title) - (len(caption) - 950)))
        caption = build_caption(description)

    return caption


def send_news(news):
    caption = make_caption(news)
    image_url = news.get("image_url", "")

    # هر خبر فقط یک پست دارد: عکس همراه تیتر و خلاصه در کپشن.
    if image_url.startswith(("https://", "http://")):
        try:
            img = requests.get(image_url, timeout=25)
            img.raise_for_status()
            content_type = img.headers.get("Content-Type", "").split(";")[0].lower()
            if not content_type.startswith("image/") or not img.content or len(img.content) > 8 * 1024 * 1024:
                raise ValueError("فایل تصویر معتبر نیست.")
            response = requests.post(
                f"{BASE_URL}/sendPhoto",
                data={"chat_id": CHANNEL, "caption": caption},
                files={"photo": ("news-image", img.content, content_type)},
                timeout=60
            )
            result = response.json()
            if result.get("ok"):
                print("خبر به‌صورت یک پست تصویری ارسال شد:", news.get("title", ""))
                return
            print("ارسال عکس ناموفق بود؛ ارسال متن جایگزین:", result)
        except Exception as error:
            print("تصویر ارسال نشد؛ ارسال متن جایگزین:", error)

    response = requests.post(
        f"{BASE_URL}/sendMessage",
        json={"chat_id": CHANNEL, "text": caption},
        timeout=30
    )
    result = response.json()
    if not result.get("ok"):
        raise RuntimeError(f"خطا در ارسال خبر به بله: {result}")
    print("خبر به‌صورت یک پست متنی ارسال شد:", news.get("title", ""))


def is_generic_statement_without_action(title, description=""):
    """فیلتر محافظه‌کارانه برای اظهارنظرهای کلی؛ خبرهای دارای تصمیم یا رویداد حفظ می‌شوند."""
    text = normalize_text((title or "") + " " + (description or ""))
    statement_markers = (
        "تاکید کرد", "تاکید کردند", "تاکید می کند", "تاکید می کنند",
        "اظهار داشت", "خواستار شد", "خواستار شدند",
        "باید نقش", "باید تقویت شود", "ضرورت تقویت", "نقش آفرین باشند",
        "پیام استاندار", "پیام رئیس", "پیام مدیرکل", "پیام فرماندار",
        "دانشگاه باید", "دانشجویان باید", "مسئولیت پذیری دانشجویان",
        "آینده کشور با", "آینده صنعت با", "در مسیر پیشرفت",
        "در هیچ دولتی تا این اندازه در اولویت نبوده",
        "چاره ای جز یکپارچه سازی سامانه",
        "چاره‌ای جز یکپارچه‌سازی سامانه",
        "بزرگداشت دهه بصیرت و مقاومت توطئه های دشمن را خنثی می کند",
        "بزرگداشت دهه بصیرت و مقاومت توطئه‌های دشمن را خنثی می‌کند",
        "سه دهه مطالبه گری بخش خصوصی",
        "سه دهه مطالبه‌گری بخش خصوصی",
        "به پیشران پیشرفت کشور تبدیل شده است",
        "مطالبات دانشجویان در حوزه رفاهی و آموزشی پیگیری می شود",
        "مطالبات دانشجویان در حوزه رفاهی و آموزشی پیگیری میشود",
        "اکنون بیش از هر زمان دیگری باید اختلافات را کنار بگذاریم",
        "مباحث مربوط به انتخابات آینده را از نظر دور داشته باشیم"
    )
    concrete_action_markers = (
        "تصویب", "ابلاغ", "اجرا", "آغاز شد", "افتتاح شد", "لغو شد",
        "استعفا", "برکنار", "بازداشت", "دستگیر", "محکوم شد",
        "امضا شد", "توافق کرد", "توافقنامه", "تفاهم نامه",
        "اختصاص یافت", "پرداخت شد", "توزیع شد", "راه اندازی شد",
        "بهره برداری", "اعلام تعطیلی", "تعطیل شد", "هشدار داد",
        "زلزله", "سیل", "آتش سوزی", "انفجار", "تصادف",
        "کشته", "مصدوم", "نجات", "حمله", "انتخاب شد",
        "شناسایی منشأ", "شناسایی منشا", "برخورد با واحد آلاینده",
        "طرح فروش فوری", "کاهش قیمت", "افزایش قیمت"
    )
    has_statement = any(normalize_text(x) in text for x in statement_markers)
    has_action = any(normalize_text(x) in text for x in concrete_action_markers)
    return has_statement and not has_action



def has_suspicious_entity_role_claim(title, body=""):
    """Reject a known title/role mismatch rather than publishing an unverified translation."""
    text = normalize_text((title or "") + " " + (body or ""))
    andy_burnham = "اندی برنهام" in text or "andy burnham" in text
    uk_prime_minister = (
        "نخست وزیر بریتانیا" in text
        or "نخست وزیر انگلیس" in text
        or "uk prime minister" in text
        or "british prime minister" in text
    )
    if andy_burnham and uk_prime_minister:
        return True
    return False

def has_suspicious_translation(title, body=""):
    """Reject obvious machine-translation fragments instead of exposing them to readers."""
    text = normalize_text((title or "") + " " + (body or ""))
    bad_patterns = (
        r"در پست هرمز شد",
        r"در پست [\w]+ شد",
        r"پس از اینکه .{0,35} در پست .{0,35} شد",
        r"اوضاع ممکن است سخت تر شود و از این رو",
    )
    return any(re.search(pattern, text) for pattern in bad_patterns)


def is_low_value_press_release(title, body):
    combined = normalize_text((title or "") + " " + (body or ""))
    markers = (
        "جنبش‌های دانشجویی در حل مسائل جامعه نقش‌آفرین باشند",
        "جنبش های دانشجویی در حل مسائل جامعه نقش آفرین باشند",
        "آینده صنعت فضایی با دانش، خلاقیت و همت دانشجویان ساخته می‌شود",
        "آینده صنعت فضایی با دانش خلاقیت و همت دانشجویان ساخته می شود",
        "هویت ملی و مسئولیت‌پذیری دانشجویان در کنار آموزش تقویت شود",
        "هویت ملی و مسئولیت پذیری دانشجویان در کنار آموزش تقویت شود",
        "در کنار پویایی علمی و ارتقای دانش",
        "دانشگاه از مهم‌ترین نهادهای تربیت‌کننده نیروی انسانی",
        "دانشگاه از مهمترین نهادهای تربیت کننده نیروی انسانی",
        "دانشگاه ها باید با قدرت مسیر پیشرفت علمی کشور را طی کنند",
        "دانشگاه ها باید با قدرت مسیر پیشرفت علمی کشور را طی کنند",
        "رسانه ها نقش موثری در آگاهی بخشی دارند",
        "رسانه ها نقش مؤثری در آگاهی بخشی دارند",
        "خواهان حمایت جدی مسئولان از مراکز علمی",
        "تداوم حرکت کشور در عرصه تولید علم و فناوری",
        "دانشجویان و دفاع مقدس سوم",
        "فناوری هسته‌ای به پیشران پیشرفت کشور تبدیل شده است",
        "فناوری هسته ای به پیشران پیشرفت کشور تبدیل شده است",
        "در مراسم روز دانشجو", "مراسم روز دانشجو",
        "در آیین گرامیداشت روز دانشجو",
        "سه دهه مطالبه گری بخش خصوصی برای توسعه صادرات غیرنفتی",
        "محمودی بزرگداشت دهه بصیرت و مقاومت توطئه های دشمن را خنثی می کند",
        "کاظمی آموزش و پرورش در هیچ دولتی تا این اندازه در اولویت نبوده است",
        "خزانه دار کل کشور چاره ای جز یکپارچه سازی سامانه های متعدد دستگاه های اجرایی نداریم",
        "مدارس سیستان و بلوچستان به پایگاه ترویج فرهنگ مصرف بهینه انرژی تبدیل می شوند",
    )
    return any(normalize_text(marker) in combined for marker in markers)


def is_roundup_or_multi_story(title, body):
    combined = normalize_text((title or "") + " " + (body or ""))
    markers = (
        "اخبار آلمان:", "اخبار امروز:", "مروری بر اخبار",
        "خلاصه اخبار روز", "بسته خبری", "بسته خبری روزانه",
        "خبرهای روز در یک نگاه", "آنچه امروز گذشت",
        "top stories", "morning briefing", "daily briefing",
        "news roundup", "weekly roundup",
        "here are the top stories", "here's what you need to know",
        "what you need to know", "in case you missed it",
        "morning news brief", "news brief", "daily news brief",
        "liveblog", "live blog", "live updates", "as it happened",
        "minute by minute", "rolling coverage", "live coverage",
        "mideast live", "middle east live", "breaking live",
        "این خلاصه ای از داستان هایی است که",
        "خلاصه ای از داستان هایی است که",
        "داستان هایی است که در آلمان"
    )
    if any(normalize_text(marker) in combined for marker in markers):
        return True
    bullet_lines = re.findall(r"(?m)^\s*(?:[-•▪]|\d+[.)])\s+", body or "")
    return len(bullet_lines) >= 2


def main():
    print("در حال دریافت خبرها...")

    news_list = search_news()

    if not news_list:
        print("خبری پیدا نشد.")
        return

    state = load_state()

    # اجرای اول: ثبت خبرهای فعلی بدون انتشار
    if state is None:
        initial_ids = [
            get_news_id(news)
            for news in news_list
        ]

        save_state(initial_ids)

        print("فهرست اولیه خبرها ثبت شد.")
        print("در این اجرای اول هیچ خبری منتشر نمی‌شود.")
        return

    sent_ids = set(state)
    topic_history = load_topic_state()
    # خبرهای در انتظار تأیید هم موقتاً وارد تاریخچه می‌شوند تا از صف‌شدن تکراری جلوگیری شود.
    for pending_item in load_json_list(PENDING_REVIEW_FILE):
        pending_news = pending_item.get("news") or {}
        if pending_news.get("title"):
            topic_history.append({"title": pending_news.get("title", ""), "date_text": pending_news.get("date_text", "")})

    # خبرهای رتبه‌بندی‌شده به‌صورت ذخیره انتخاب می‌شوند؛ اگر متن یک مورد ناقص باشد،
    # مورد بعدی همان منطقه جایگزین می‌شود تا سهمیه خبرهای باکیفیت خالی نماند.
    published_count = 0
    dry_run_count = 0
    max_per_run = 15
    region_counts = {"ایران": 0, "جهان": 0}
    max_per_region = 8

    for news in news_list:
        if published_count + dry_run_count >= max_per_run:
            break

        region = news.get("trend_region") or classify_news_region(news)
        if region in region_counts and region_counts[region] >= max_per_region:
            continue

        news_id = get_news_id(news)

        if news_id in sent_ids:
            continue

        # جلوگیری از انتشار دوباره یک رویداد با تیتر یا منبع متفاوت
        if is_topic_already_sent(news.get("title", ""), topic_history):
            print("خبر تکراری از نظر موضوعی رد شد:", news.get("title", ""))
            state.append(news_id)
            sent_ids.add(news_id)
            save_state(state)
            continue

        # فقط خبرهایی که واقعاً قرار است منتشر شوند، از صفحه اصلی استخراج می‌شوند.
        extract_full_article(news)
        # تصویرهای رهگیری، لوگو و placeholder نباید به پیش‌نمایش یا کانال برسند.
        if not is_usable_image_url(news.get("image_url", "")):
            news["image_url"] = ""
        title_text = news.get("title", "") or ""
        body_text = news.get("description", "") or ""

        # گزارش زنده، بولتن و بیانیه‌های تشریفاتیِ بدون اقدام مشخص رد می‌شوند.
        if is_roundup_or_multi_story(title_text, body_text):
            print("خبر زنده/بولتن چندموضوعی در مرحله انتخاب رد شد:", title_text)
            continue
        if is_low_value_press_release(title_text, body_text):
            print("خبر تشریفاتی/موضع‌گیری عمومی بدون اقدام مشخص رد شد:", title_text)
            continue
        normalized_local = normalize_text(title_text + " " + body_text)
        routine_visit_markers = (
            "سفر معاون رئیس جمهور به", "سفر معاون رئیس جمهور",
            "سفر استاندار به", "سفر فرماندار به",
            "بازدید معاون رئیس جمهور از", "بازدید مدیرکل از",
            "دیدار مدیرکل با", "بازدید فرماندار از", "بازدید استاندار از"
        )
        substantive_visit_markers = (
            "تصویب", "ابلاغ", "اختصاص اعتبار", "اختصاص یافت", "افتتاح شد",
            "بهره برداری", "توافق", "امضا شد", "آغاز عملیات", "لغو شد",
            "بازداشت", "استعفا", "زلزله", "سیل", "هشدار"
        )
        if (
            any(normalize_text(x) in normalized_local for x in routine_visit_markers)
            and not any(normalize_text(x) in normalized_local for x in substantive_visit_markers)
        ):
            print("سفر یا بازدید تشریفاتی بدون خروجی مشخص رد شد:", title_text)
            continue
        if is_generic_statement_without_action(title_text, body_text):
            print("اظهارنظر کلی بدون تصمیم یا رویداد مشخص رد شد:", title_text)
            continue

        if has_suspicious_entity_role_claim(title_text, body_text):
            print("خبر به دلیل ناسازگاری شناخته‌شده میان نام و سمت شخص رد شد:", title_text)
            continue

        # ترجمه متن انگلیسی باید پیش از سنجش تعداد نویسه‌های فارسی انجام شود.
        # نسخه‌های قبلی، متن کامل انگلیسی را به‌اشتباه به‌دلیل فارسی‌نبودن رد می‌کردند.
        if needs_translation(title_text + " " + body_text):
            translated_title = translate_long_text(title_text)
            translated_body = translate_long_text(body_text)

            if (
                not translated_title or not translated_body
                or needs_translation(translated_title + " " + translated_body)
                or len(re.findall(r"[\u0600-\u06FF]", translated_body)) < 45
            ):
                print("خبر به دلیل ناموفق‌بودن یا ناقص‌بودن ترجمه رد شد:", title_text)
                continue

            # اصلاح چند برگردان تحت‌اللفظی شناخته‌شده در متن‌های خبری.
            translated_title = translated_title.replace("سوخت ابولا", "شیوع ابولا")
            translated_body = translated_body.replace("سوخت ابولا", "شیوع ابولا")
            translated_body = translated_body.replace("سوخت نیازهای بشردوستانه", "افزایش نیازهای بشردوستانه")
            news["title"] = translated_title
            news["description"] = translated_body
            title_text = translated_title
            body_text = translated_body
            print("ترجمه فارسی خبر خارجی انجام شد.")

        # بسته‌های مروری و چندخبره حتی اگر ترجمه شده باشند، منتشر نمی‌شوند.
        if is_roundup_or_multi_story(title_text, body_text):
            print("خبر به دلیل بسته‌ای/چندموضوعی بودن رد شد:", title_text)
            continue
        if is_low_value_press_release(title_text, body_text):
            print("خبر تشریفاتی پس از ترجمه نیز رد شد:", title_text)
            continue
        if is_generic_statement_without_action(title_text, body_text):
            print("اظهارنظر کلی پس از ترجمه نیز رد شد:", title_text)
            continue

        if has_suspicious_entity_role_claim(title_text, body_text):
            print("خبر ترجمه‌شده به دلیل ناسازگاری شناخته‌شده میان نام و سمت شخص رد شد:", title_text)
            continue

        if has_suspicious_translation(title_text, body_text):
            print("خبر به دلیل وجود عبارت نامفهوم در ترجمه رد شد:", title_text)
            continue

        # پس از ترجمه، تیترهای زبان‌های مختلف با تاریخچه موضوعی فارسی هم مقایسه می‌شوند.
        if is_topic_already_sent(title_text, topic_history):
            print("خبر تکراری پس از ترجمه و از نظر موضوعی رد شد:", title_text)
            continue

        if needs_translation(title_text + " " + body_text):
            print("خبر به دلیل باقی‌ماندن متن انگلیسی رد شد:", title_text)
            continue

        # خلاصه یک‌جمله‌ایِ کامل هم می‌تواند پذیرفته شود؛
        # متن‌های خیلی کوتاه و تکه‌تیترهای فاقد توضیح همچنان رد می‌شوند.
        persian_chars = len(re.findall(r"[\u0600-\u06FF]", body_text))
        minimum_body_length = 100
        sentence_count = len(re.findall(r"[.!?؟۔]+", body_text))
        urgent_or_material = any(term in (title_text + " " + body_text) for term in (
            "فوری", "زلزله", "سیل", "هشدار", "تعطیلی", "قطعی", "تصویب",
            "لغو", "درگذشت", "بازداشت", "افزایش", "کاهش", "کشف", "امضا شد"
        ))
        if (
            (len(body_text.strip()) < minimum_body_length and not (urgent_or_material and len(body_text.strip()) >= 65))
            or persian_chars < 45
            or (sentence_count < 1 and len(body_text.strip()) < 180)
        ):
            print(
                f"خبر به دلیل ناکافی‌بودن متن "
                f"(طول={len(body_text.strip())}، جمله={sentence_count}):",
                title_text
            )
            continue

        if os.environ.get("REVIEW_ENABLED", "false").lower() == "true":
            if queue_for_review(news, news_id):
                topic_history.append({
                    "title": news.get("title", ""),
                    "date_text": news.get("date_text", "")
                })
                dry_run_count += 1
                if region in region_counts:
                    region_counts[region] += 1
        else:
            print("حالت آزمایشی: این خبر ارسال نمی‌شود و در سابقه انتشار هم ثبت نخواهد شد.")
            print(make_caption(news))
            # جلوگیری از نمایش چندباره یک رویداد از رسانه‌های مختلف در همین اجرای آزمایشی
            topic_history.append({
                "title": news.get("title", ""),
                "date_text": news.get("date_text", "")
            })
            dry_run_count += 1
            if region in region_counts:
                region_counts[region] += 1

    if published_count:
        print(f"انتشار {published_count} خبر جدید تمام شد.")
    elif dry_run_count and os.environ.get("REVIEW_ENABLED", "false").lower() == "true":
        print(f"{dry_run_count} خبر برای بررسی و تأیید مدیر در بله ارسال شد؛ هیچ خبری بدون تأیید در کانال منتشر نشد.")
    elif dry_run_count:
        print(f"پیش‌نمایش {dry_run_count} خبر آماده شد؛ هیچ خبری به کانال ارسال یا به‌عنوان منتشرشده ثبت نشد.")
    else:
        print("خبر جدیدی برای انتشار وجود ندارد.")


if __name__ == "__main__":
    main()

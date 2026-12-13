
import os
import re
import html
import json
import time
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
from difflib import SequenceMatcher
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse, parse_qs, urljoin, quote_plus


# =====================================================
# نسخه 68 - فیلتر سخت‌گیرانه انتشار فقط اخبار سیاسی
# انتشار خودکار غیرفعال است.
# =====================================================

VERSION = 68
DAYS_BACK = 2
MAX_ITEMS_PER_RSS = 8
MAX_ITEMS_PER_BING = 5
MAX_FINAL_NEWS = 15
HEADERS = {"User-Agent": "Mozilla/5.0"}

HTTP_SESSION = requests.Session()
HTTP_RETRY = Retry(total=2, connect=2, read=2, status=2, backoff_factor=0.7, status_forcelist=(429, 500, 502, 503, 504), allowed_methods=frozenset({"GET"}), respect_retry_after_header=True)
HTTP_ADAPTER = HTTPAdapter(max_retries=HTTP_RETRY, pool_connections=20, pool_maxsize=20)
HTTP_SESSION.mount("https://", HTTP_ADAPTER)
HTTP_SESSION.mount("http://", HTTP_ADAPTER)

def google_news_rss(query, region="US", language="en"):
    encoded = quote_plus(query)
    return (
        "https://news.google.com/rss/search?q="
        + encoded
        + f"&hl={language}-{region}&gl={region}&ceid={region}:{language}"
    )


RSS_SOURCES = {
    # خبرگزاری‌ها و رسانه‌های سراسری ایران
    "ایسنا": "https://www.isna.ir/rss",
    "خبرگزاری مهر": "https://www.mehrnews.com/rss",
    "صداوسیما": "https://www.irib-news.ir/fa/rss/allnews?",
    "باشگاه خبرنگاران جوان": "https://www.yjc.ir/fa/rss/allnews",
    "تابناک": "https://www.tabnak.ir/fa/rss/allnews",
    "خبرآنلاین": "https://www.khabaronline.ir/rss",
    "عصر ایران": "https://www.asriran.com/fa/rss/allnews",
    "انتخاب": "https://www.entekhab.ir/fa/rss/allnews",
    "ایرنا": "https://www.irna.ir/rss",
    "تسنیم": "https://www.tasnimnews.ir/fa/rss/feed/0/0/8/1/TopStories",
    # منابعی که فید مستقیم پایدارشان در دسترس نیست، از جست‌وجوی خبری دریافت می‌شوند
    "فارس (جست‌وجوی خبری)": "https://news.google.com/rss/search?q=site%3Afarsnews.ir&hl=fa&gl=IR&ceid=IR%3Afa",
    "دانشجو (جست‌وجوی خبری)": "https://news.google.com/rss/search?q=site%3Asnn.ir&hl=fa&gl=IR&ceid=IR%3Afa",
    "کارآنلاین (جست‌وجوی خبری)": "https://news.google.com/rss/search?q=site%3Akar-online.com&hl=fa&gl=IR&ceid=IR%3Afa",
    "اقتصادنیوز (جست‌وجوی خبری)": "https://news.google.com/rss/search?q=site%3Aeghtesadnews.com&hl=fa&gl=IR&ceid=IR%3Afa",
    "دنیای اقتصاد (جست‌وجوی خبری)": "https://news.google.com/rss/search?q=site%3Adonya-e-eqtesad.com&hl=fa&gl=IR&ceid=IR%3Afa",
    "تجارت‌نیوز (جست‌وجوی خبری)": "https://news.google.com/rss/search?q=site%3Atejaratnews.com&hl=fa&gl=IR&ceid=IR%3Afa",
    "اقتصادآنلاین (جست‌وجوی خبری)": "https://news.google.com/rss/search?q=site%3Aeghtesadonline.com&hl=fa&gl=IR&ceid=IR%3Afa",
    "زومیت (جست‌وجوی خبری)": "https://news.google.com/rss/search?q=site%3Azomit.ir&hl=fa&gl=IR&ceid=IR%3Afa",
    "دیجیاتو (جست‌وجوی خبری)": "https://news.google.com/rss/search?q=site%3Adigiato.com&hl=fa&gl=IR&ceid=IR%3Afa",
    # سوژه‌های عمومیِ جذاب: علم، کشفیات، اتفاقات غیرمعمول، سبک زندگی و ورزش
    "علم و کشفیات جالب": google_news_rss('(علم OR کشف OR پژوهش OR فضا OR ناسا OR فناوری) (عجیب OR جدید OR رکورد OR شگفت انگیز OR کشف)', "IR", "fa"),
    "اتفاقات عجیب و جالب": google_news_rss('("اتفاق عجیب" OR "ماجرای عجیب" OR "رکورد جهانی" OR "نجات معجزه آسا" OR "کشف جالب")', "IR", "fa"),
    "فناوری و هوش مصنوعی": google_news_rss('("هوش مصنوعی" OR فناوری OR ربات OR موبایل OR اینترنت) (معرفی OR رونمایی OR قابلیت OR کشف OR تغییر)', "IR", "fa"),
    "جامعه و زندگی روزمره": google_news_rss('(جامعه OR زندگی OR آموزش OR سلامت OR محیط زیست) (تصمیم OR تغییر OR هشدار OR طرح OR اتفاق)', "IR", "fa"),
    "ورزش و رکوردها": google_news_rss('(ورزش OR فوتبال OR المپیک OR قهرمانی OR رکورد ورزشی) (قهرمان OR رکورد OR نتیجه OR انتقال)', "IR", "fa"),
    "علم و فناوری جهان": google_news_rss('science technology discovery space unusual record breakthrough', "US", "en"),
    # رسانه‌های خارجی؛ فقط جست‌وجوی هدفمند درباره ایران، خاورمیانه و غرب آسیا
    "BBC فارسی - ایران و منطقه": "https://news.google.com/rss/search?q=site%3Abbc.com%2Fpersian+(Iran+OR+Middle+East+OR+Israel+OR+Gaza+OR+Lebanon+OR+Syria+OR+Iraq+OR+Yemen)&hl=fa&gl=IR&ceid=IR%3Afa",
    "دویچه‌وله فارسی - ایران و منطقه": "https://news.google.com/rss/search?q=site%3Adw.com%2Ffa-ir+(Iran+OR+Middle+East+OR+Israel+OR+Gaza+OR+Lebanon+OR+Syria+OR+Iraq+OR+Yemen)&hl=fa&gl=IR&ceid=IR%3Afa",
    "رویترز - ایران و خاورمیانه": google_news_rss('site:reuters.com (Iran OR "Middle East" OR Israel OR Gaza OR Lebanon OR Syria OR Iraq OR Yemen OR "Strait of Hormuz" OR Gulf)', "US"),
    "آسوشیتدپرس - ایران و خاورمیانه": google_news_rss('site:apnews.com (Iran OR "Middle East" OR Israel OR Gaza OR Lebanon OR Syria OR Iraq OR Yemen OR "Strait of Hormuz" OR Gulf)', "US"),
    "الجزیره - ایران و خاورمیانه": google_news_rss('site:aljazeera.com (Iran OR "Middle East" OR Israel OR Gaza OR Lebanon OR Syria OR Iraq OR Yemen OR "Strait of Hormuz" OR Gulf)', "QA"),
    "فرانس ۲۴ - ایران و خاورمیانه": google_news_rss('site:france24.com (Iran OR "Middle East" OR Israel OR Gaza OR Lebanon OR Syria OR Iraq OR Yemen OR "Strait of Hormuz")', "FR"),
    "بی‌بی‌سی انگلیسی - ایران و منطقه": google_news_rss('site:bbc.com/news (Iran OR "Middle East" OR Israel OR Gaza OR Lebanon OR Syria OR Iraq OR Yemen OR "Strait of Hormuz")', "GB"),
    "گاردین - ایران و خاورمیانه": google_news_rss('site:theguardian.com (Iran OR "Middle East" OR Israel OR Gaza OR Lebanon OR Syria OR Iraq OR Yemen OR "Strait of Hormuz")', "GB"),
    "فایننشال تایمز - ایران و منطقه": google_news_rss('site:ft.com (Iran OR "Middle East" OR Israel OR Gaza OR Lebanon OR Syria OR Iraq OR Yemen OR Gulf)', "GB"),
    "دویچه‌وله انگلیسی - ایران و منطقه": google_news_rss('site:dw.com (Iran OR "Middle East" OR Israel OR Gaza OR Lebanon OR Syria OR Iraq OR Yemen OR Gulf)', "DE"),
    "اسکای‌نیوز - ایران و خاورمیانه": google_news_rss('site:news.sky.com (Iran OR "Middle East" OR Israel OR Gaza OR Lebanon OR Syria OR Iraq OR Yemen OR "Strait of Hormuz")', "GB"),
    "فرانس‌پرس - ایران و منطقه": google_news_rss('site:afp.com (Iran OR "Middle East" OR Israel OR Gaza OR Lebanon OR Syria OR Iraq OR Yemen)', "FR"),
    "میدل‌ایست‌آی - غرب آسیا": google_news_rss('site:middleeasteye.net (Iran OR Israel OR Gaza OR Lebanon OR Syria OR Iraq OR Yemen OR Gulf OR Turkey)', "GB"),
    "المانیتور - غرب آسیا": google_news_rss('site:al-monitor.com (Iran OR Israel OR Gaza OR Lebanon OR Syria OR Iraq OR Yemen OR Gulf OR Turkey)', "US"),
    "عرب‌نیوز - کشورهای منطقه": google_news_rss('site:arabnews.com (Iran OR Saudi OR UAE OR Qatar OR Bahrain OR Kuwait OR Oman OR Yemen OR Iraq OR Syria OR Lebanon)', "SA"),
    # فیدهای مستقل و دقیق برای خبرهای با اولویت بسیار بالا
    "تعطیلی و تصمیم‌های فوری ایران": google_news_rss('("تعطیلی ادارات" OR "تعطیلی فردا" OR "ادارات تعطیل" OR "دورکاری ادارات" OR "تعطیلی سراسری") ایران', "IR", "fa"),
    "جنگ و تحولات فوری ایران": google_news_rss('(جنگ OR حمله OR موشک OR پهپاد OR پدافند OR درگیری OR آتش بس) ایران', "IR", "fa"),
    "نفتکش و حوادث تنگه هرمز": google_news_rss('("تنگه هرمز" OR نفتکش OR "خلیج فارس") (انفجار OR آتش سوزی OR حمله OR اصابت OR آسیب OR حادثه)', "IR", "fa"),
    "Hormuz tanker breaking incidents": google_news_rss('("Strait of Hormuz" OR tanker OR "Persian Gulf") (attack OR hit OR struck OR explosion OR fire OR incident OR shipping)', "US", "en"),

}

TELEGRAM_CHANNELS = {
    # کانال‌های محلی قدیمی در نسخه سراسری استفاده نمی‌شوند.
}

BING_QUERIES = [
    # خبرهای سراسری ایران و اطلاعیه‌های داخلی
    "آخرین اخبار مهم ایران",
    "اخبار اقتصاد ایران",
    "اخبار جامعه و حوادث ایران",
    "تحولات سیاسی و بین المللی ایران",
    "تحولات سیاسی و بین المللی خاورمیانه",
    # پایش مستقل اطلاعیه‌های تعطیلی و تغییر فعالیت دستگاه‌ها
    "تعطیلی فردا ادارات ایران اطلاعیه رسمی",
    "تعطیلی ادارات فردا استانداری دولت",
    "تعطیلی مدارس دانشگاه‌ها بانک‌ها فردا ایران",
    "تعطیلی ادارات استان‌ها فردا امروز",
    "فردا کدام استان‌ها ادارات تعطیل یا دورکار هستند اطلاعیه رسمی",
    "تعطیلی فردا ادارات بانک‌ها مدارس دانشگاه‌ها امروز تصمیم دولت استانداری",
    # پوشش خارجی هدفمند: ایران، خاورمیانه و غرب آسیا
    "Iran latest developments international media Reuters AP BBC",
    "Middle East latest news Israel Gaza Lebanon Syria Iraq Yemen",
    "West Asia Iran Gulf states Turkey Iraq Syria latest developments",
    "Strait of Hormuz Persian Gulf shipping oil tanker maritime security",
    "Iran nuclear diplomacy sanctions negotiations international media",
    "Israel Palestine Gaza ceasefire regional developments",
    "Lebanon Hezbollah Israel border developments latest",
    "Syria Iraq political security developments latest",
    "Yemen Red Sea Houthi shipping developments latest",
    "Saudi Arabia UAE Qatar Gulf diplomacy energy latest",
    "Afghanistan Pakistan Iran regional security diplomacy latest",
    # پایش رویدادهای فوری و غیرعادی؛ جدا از خبرهای روزمره
    "خبر فوری پهپاد هدف قرار گرفت خلیج فارس دریای عمان",
    "حمله به کشتی نفتکش شناور تجاری خلیج فارس تنگه هرمز",
    "انفجار آتش سوزی یا آسیب دیدن کشتی در خلیج فارس",
    "حادثه امنیتی مهم خاورمیانه حمله انفجار پهپاد موشک",
    "breaking drone shot down Persian Gulf Gulf of Oman",
    "ship tanker hit attacked explosion fire Strait of Hormuz",
    "major breaking incident Middle East Gulf Iran",
    "درگذشت فوت ناگهانی بازیگر خواننده ورزشکار مشهور",
    "بازیگر سرشناس درگذشت فوت هنرمند چهره مشهور جهان",
    "celebrity actor singer athlete dies death breaking news",
    "major breaking news shocking incident world today",
    # پایش مستقل جنگ، تحولات امنیتی و دیپلماتیک ایران
    "آخرین تحولات جنگ ایران حمله آتش بس پاسخ رسمی",
    "تحولات نظامی و دیپلماتیک ایران اسرائیل آمریکا",
    "Iran war latest developments official statement",
    # پایش مستقل تنگه هرمز و حمل‌ونقل دریایی
    "تنگه هرمز نفتکش انفجار آتش سوزی حمله",
    "حادثه نفتکش خلیج فارس تنگه هرمز",
    "Strait of Hormuz tanker incident explosion fire",
    "Hormuz shipping disruption maritime security",
    # سوژه‌های جذاب و عمومی برای تنوع محتوای کانال
    "اتفاقات عجیب و جالب امروز جهان کشف رکورد",
    "کشف علمی جدید فضا ناسا سیاره جدید",
    "هوش مصنوعی فناوری جدید رونمایی قابلیت",
    "رکوردهای عجیب جهان اتفاقات غیرمنتظره",
    "خبرهای جالب اجتماعی محیط زیست حیوانات",
    "آخرین اخبار ورزشی نتایج قهرمانی رکورد",
    "science discovery strange unusual world record",
    "latest technology artificial intelligence breakthrough",

]

LOCAL_WORDS = [
    "شفت", "شهرستان شفت",
    "احمدسرگوراب", "احمد سرگوراب",
    "امامزاده ابراهیم", "سیاهمزگی",
    "چوبر", "نصیرمحله", "نصیر محله",
    "جیرده", "ملاسرا", "ویسرود",
    "لاسک", "بداب", "خرمکش",
    "علیسرا", "شالده", "خمیران",
    "گوراب پس", "چماچا", "چناررودخان",
]

PROMOTION_MARKERS = [
    "کانال شفت خبر در تلگرام",
    "کانال شفت خبر در ایتا",
    "کانال شفت خبر در روبیکا",
    "کانال شفت خبر در بله",
    "ما را به دوستان خود معرفی کنید",
    "مارا به دوستان خود معرفی کنید",
    "ما را به دوستانتان معرفی کنید",
    "جهت عضویت در کانال",
    "برای عضویت در کانال",
    "آدرس ما در ایتا",
    "آدرس ما در بله",
    "ما را در فضای مجازی دنبال کنید",
    "با ما همراه باشید در",
    "کانال ما در پیام رسان",
    "کانال رسمی ما",
    "لینک کانال",
]

PROMOTION_URL_RE = re.compile(
    r"(https?://)?(t\.me/|telegram\.me/|ble\.ir/|"
    r"eitaa\.com/|rubika\.ir/)",
    re.IGNORECASE,
)

AD_WORDS = [
    "تخفیف ویژه", "فروش ویژه", "حراج",
    "قیمت استثنایی", "خرید مستقیم",
    "فروش فوری", "فروش اقساطی",
    "ارسال رایگان", "سفارش دهید",
    "جهت سفارش", "جهت خرید", "ثبت سفارش",
    "تماس جهت خرید", "معرفی محصول",
    "محصولات ما", "خدمات ما",
    "نمایندگی فروش", "فروشگاه",
    "تبلیغات", "آگهی تبلیغاتی",
    "تور گردشگری", "تور زیارتی",
    "کاروان زیارتی", "کاروان کربلا",
    "ظرفیت محدود", "رزرو کنید",
    "مشاوره رایگان",
]

NON_NEWS_WORDS = [
    "تبریک و تهنیت",
    "تبریک عرض می نماییم",
    "تبریک عرض می‌کنیم",
    "سالروز تولد",
    "تولدتان مبارک",
    "پیام تبریک",
    "پیام تسلیت",
    "درگذشت پدر گرامی",
    "درگذشت مادر گرامی",
    "مصیبت وارده",
    "تسلیت عرض می نماییم",
    "تسلیت عرض می‌کنیم",
    "یادبود شخصی",
]

IMPORTANT_NOTICE_WORDS = [
    "تعطیلی مدارس", "مدارس تعطیل",
    "تعطیلی ادارات", "ادارات تعطیل", "تعطیلی فردا",
    "فردا تعطیل", "تعطیل اعلام شد", "دورکاری ادارات", "ادارات دورکار",
    "تعطیلی دستگاه‌های اجرایی", "تعطیلی دستگاه های اجرایی",
    "تعطیلی بانک‌ها", "تعطیلی بانک ها",
    "تعطیلی دانشگاه‌ها", "تعطیلی دانشگاه ها",
    "تعطیلی سراسری", "تعطیلی استان",
    "غیرحضوری شدن مدارس", "غیرحضوری مدارس",
    "قطعی آب", "قطعی برق", "افت فشار آب",
    "قطعی گاز", "هشدار هواشناسی",
    "هشدار سیل", "هشدار بارندگی",
    "هشدار زلزله", "اطلاعیه فرمانداری",
    "اطلاعیه بخشداری",
    "اطلاعیه آموزش و پرورش",
    "اطلاعیه آب و فاضلاب",
    "اطلاعیه برق", "اطلاعیه اورژانس",
    "اطلاعیه پلیس", "اطلاعیه مدیریت بحران",
    "تنگه هرمز", "نفتکش", "کشتی باری",
    "انفجار نفتکش", "آتش سوزی نفتکش",
    "حمله به کشتی", "حادثه دریایی",
]

MUSIC_WORDS = [
    "آهنگساز", "خواننده", "ترانه سرا",
    "ترانه‌سرا", "متن آهنگ", "موزیک",
    "آلبوم موسیقی", "قطعه موسیقی",
    "آهنگ جدید", "اثری از خواننده",
]

CEREMONIAL_WORDS = [
    "گرامیداشت هفته بسیج",
    "هفته بسیج گرامی باد",
    "فرارسیدن هفته بسیج",
    "بسم الله الرحمن الرحیم",
    "پیام فرمانده",
    "پیام تبریک فرمانده",
]

REAL_EVENT_WORDS = [
    "برگزار شد", "آغاز شد", "افتتاح شد",
    "افتتاحیه", "شرکت کردند", "شرکت کرد",
    "حضور یافت", "مسابقات", "مسابقه",
    "بازدید", "تصادف", "حادثه",
    "امدادرسانی", "نجات", "دستگیری",
    "آتش سوزی", "آتش‌سوزی",
    "توسعه", "پیگیری", "تجهیز",
    "راه اندازی", "راه‌اندازی",
    "قهرمان", "کسب مقام", "مدال",
    "افتتاح", "بهره برداری", "بهره‌برداری",
    "کلنگ زنی", "کلنگ‌زنی", "توزیع شد",
    "پروژه عمرانی", "برنامه اجرا",
    "برنامه‌های اجرا", "برنامه های اجرا",
    "یادواره شهدا", "یادواره شهدای",
]

source_counts = {}
source_errors = {}


# =====================================================
# پاک‌سازی متن
# =====================================================

def clean_text(text):
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_text(text):
    text = clean_text(text)

    text = (
        text.replace("ي", "ی")
        .replace("ك", "ک")
        .replace("ۀ", "ه")
        .replace("ة", "ه")
        .replace("\u200c", " ")
    )

    persian_digits = "۰۱۲۳۴۵۶۷۸۹"
    arabic_digits = "٠١٢٣٤٥٦٧٨٩"

    for i in range(10):
        text = text.replace(persian_digits[i], str(i))
        text = text.replace(arabic_digits[i], str(i))

    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split()).lower()


def register_source(name, count):
    source_counts[name] = count


def register_error(name, error):
    source_errors[name] = str(error)


# =====================================================
# حذف تبلیغات انتهای متن
# =====================================================

def strip_channel_promotion(text):

    if not text:
        return "", False

    raw = html.unescape(str(text))
    raw = raw.replace("\r", "\n")

    raw = re.sub(
        r"<br\s*/?>",
        "\n",
        raw,
        flags=re.IGNORECASE
    )

    raw = re.sub(
        r"</p\s*>",
        "\n",
        raw,
        flags=re.IGNORECASE
    )

    raw = re.sub(r"<[^>]+>", " ", raw)

    lowered = raw.lower()
    positions = []

    for marker in PROMOTION_MARKERS:
        pos = lowered.find(marker.lower())
        if pos >= 0:
            positions.append(pos)

    if positions:
        raw = raw[:min(positions)]
        return clean_text(raw), True

    kept = []
    removed = False

    for line in raw.splitlines():

        low = line.lower()

        promotional = (
            "@shaft_khabar" in low
            or "ما را دنبال کنید" in line
            or "ما رو دنبال کنید" in line
            or "به کانال بپیوندید" in line
            or "عضو کانال شوید" in line
            or bool(PROMOTION_URL_RE.search(line))
        )

        if promotional:
            removed = True
        else:
            kept.append(line)

    return clean_text("\n".join(kept)), removed


def prepare_news_text(title, description):

    title, title_promo = strip_channel_promotion(title)
    description, desc_promo = strip_channel_promotion(description)

    return title, description, title_promo or desc_promo


# =====================================================
# اعتبارسنجی تصویر خبر
# =====================================================
def is_usable_image_url(url):
    """Reject tracking pixels, logos, avatars and non-editorial image assets."""
    if not url or not url.startswith(("http://", "https://")):
        return False
    parsed = urlparse(url)
    path = (parsed.path or "").lower()
    query = (parsed.query or "").lower()
    blocked = (
        "pixel", "tracking", "tracker", "analytics", "beacon",
        "spacer", "transparent", "favicon", "logo", "avatar",
        "sprite", "placeholder", "default-image", "1x1"
    )
    if any(token in path for token in blocked):
        return False
    if any(token in query for token in ("pixel=", "tracking=", "output=1", "story=nx-")):
        return False
    if path.endswith((".svg", ".gif")) and any(
        token in path for token in ("logo", "icon", "pixel", "spacer")
    ):
        return False
    return True


# =====================================================
# استخراج تصویر از RSS
# =====================================================

def get_image_url(item):

    # تصویرهای enclosure، media:content و media:thumbnail
    for element in item.iter():

        tag = element.tag.split("}")[-1].lower()

        if tag in ("content", "thumbnail", "enclosure"):

            image_url = element.attrib.get("url", "")

            media_type = element.attrib.get("type", "").lower()

            if image_url and is_usable_image_url(image_url) and (
                tag != "enclosure"
                or media_type.startswith("image/")
                or not media_type
            ):
                return image_url

    # جست‌وجوی تصویر در توضیحات HTML خبر
    for element in item.iter():

        tag = element.tag.split("}")[-1].lower()

        if tag in ("description", "encoded", "content"):

            raw = "".join(element.itertext())

            soup = BeautifulSoup(raw, "html.parser")

            img = soup.find("img")

            if img:

                image_url = (
                    img.get("src")
                    or img.get("data-src")
                    or img.get("data-original")
                )

                if image_url and is_usable_image_url(image_url):
                    return image_url

    return ""


# =====================================================
# استخراج اطلاعات RSS
# =====================================================

def get_child_text(element, name):

    for child in element:

        tag = child.tag.split("}")[-1].lower()

        if tag == name.lower():

            if name.lower() == "link":
                return child.attrib.get("href", child.text or "")

            return " ".join(
                part for part in child.itertext() if part
            ).strip()

    return ""


def get_news_items(root):

    return [
        element for element in root.iter()
        if element.tag.split("}")[-1].lower()
        in ("item", "entry")
    ]


def extract_real_link(link):

    if not link:
        return ""

    try:
        params = parse_qs(urlparse(link).query)

        if "url" in params:
            return params["url"][0]

    except Exception:
        pass

    return link.strip()


def parse_news_date(date_text):

    if not date_text:
        return None

    try:
        date = parsedate_to_datetime(date_text)

        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)

        return date.astimezone(timezone.utc)

    except Exception:
        pass

    try:
        date = datetime.fromisoformat(
            date_text.replace("Z", "+00:00")
        )

        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)

        return date.astimezone(timezone.utc)

    except Exception:
        return None


def get_news_data(item):

    title = clean_text(get_child_text(item, "title"))

    description = clean_text(
        get_child_text(item, "description")
        or get_child_text(item, "summary")
        or get_child_text(item, "encoded")
        or get_child_text(item, "content")
    )

    link = extract_real_link(
        get_child_text(item, "link")
    )

    date_text = (
        get_child_text(item, "pubDate")
        or get_child_text(item, "published")
        or get_child_text(item, "updated")
        or get_child_text(item, "date")
    )

    return {
        "title": title,
        "description": description,
        "link": link,
        "date_text": date_text,
        "date": parse_news_date(date_text),
        "image_url": get_image_url(item),
        "source": "",
    }


# =====================================================
# دریافت RSS
# =====================================================




def clean_article_body(text):
    """Remove webpage furniture and duplicated metadata while preserving article paragraphs."""
    text = html.unescape(str(text or ""))
    text = re.sub(r"https?://\S+", " ", text)
    lines = []
    patterns = (
        r"^\s*(کد|شناسه)\s*(خبر|مطلب|گزارش)\s*[:：#-]?.*$",
        r"^\s*(تعداد\s*)?بازدید(ها)?\s*[:：#-]?.*$",
        r"^\s*(منبع|خبرنگار|گزارشگر|دسته.?بندی|گروه خبری)\s*[:：#-].*$",
        r"^\s*(کپی\s*لینک|اشتراک.?گذاری|گزارش\s*خطا|چاپ|ارسال به دیگران)\s*$",
        r"^\s*(اخبار\s*مرتبط|مطالب\s*مرتبط|بیشتر\s*بخوانید|پیشنهاد سردبیر)\s*$",
        r"^\s*(تبلیغات|آگهی|خبرهای مرتبط)\s*$",
        r"^\s*(صفحه اصلی|خانه|اخبار|سیاسی|اقتصادی|ورزشی|استانها|چندرسانه ای)\s*$",
        r"^\s*\d{1,2}\s+(فروردین|اردیبهشت|خرداد|تیر|مرداد|شهریور|مهر|آبان|آذر|دی|بهمن|اسفند)\s+\d{4}.*$",
    )
    for raw in re.split(r"[\r\n]+", text):
        line = re.sub(r"\s+", " ", raw).strip(" \t|•")
        if not line or len(line) < 3:
            continue
        if any(re.match(p, line, flags=re.IGNORECASE) for p in patterns):
            continue
        if re.fullmatch(r"[\d\s|:/._-]{1,30}", line):
            continue
        if line.lower() in {"home", "menu", "search", "login", "register", "share", "subscribe"}:
            continue
        if line in lines[-3:]:
            continue
        lines.append(line)
    return "\n\n".join(lines).strip()


def find_alternate_article(news, failed_host):
    """Find a same-story report from another publisher when the original blocks extraction."""
    title = (news.get("title") or "").strip()
    if len(title) < 18:
        return None

    # ابتدا جست‌وجوی دقیق؛ اگر نتیجه‌ای نبود، جست‌وجوی عنوان بدون نقل‌قول انجام می‌شود.
    queries = [
        ('"' + title[:180] + '"', 0.52),
        (title[:140], 0.45),
    ]
    original_date = news.get("date")

    for query_text, minimum_similarity in queries:
        rss_url = (
            "https://news.google.com/rss/search?q=" + quote_plus(query_text)
            + "&hl=en-US&gl=US&ceid=US:en"
        )
        try:
            response = HTTP_SESSION.get(
                rss_url, headers=HEADERS, timeout=(8, 15)
            )
            response.raise_for_status()
            root = ET.fromstring(response.content)
            candidates = []

            for item in get_news_items(root)[:12]:
                candidate = get_news_data(item)
                candidate_url = candidate.get("link", "")
                candidate_host = (urlparse(candidate_url).netloc or "").lower()
                if not candidate_url.startswith(("http://", "https://")):
                    continue
                if not candidate_host or failed_host.lower() in candidate_host:
                    continue
                if "news.google.com" in candidate_host:
                    continue
                candidate_title = candidate.get("title", "")
                similarity = SequenceMatcher(
                    None,
                    normalize_text(title),
                    normalize_text(candidate_title)
                ).ratio()
                if similarity < minimum_similarity:
                    continue
                candidate_date = candidate.get("date")
                if original_date and candidate_date:
                    if abs((candidate_date - original_date).total_seconds()) > 72 * 3600:
                        continue
                if len(candidate.get("description", "")) < 80:
                    continue
                candidates.append((similarity, len(candidate.get("description", "")), candidate))

            if candidates:
                candidates.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)
                score, _, best = candidates[0]
                print(
                    f"منبع جایگزین هم‌موضوع پیدا شد؛ تطابق تیتر={score:.2f} "
                    f"از {urlparse(best['link']).netloc}."
                )
                return best
        except Exception as error:
            print("جست‌وجوی منبع جایگزین ناموفق بود:", type(error).__name__)

    print("برای این خبر منبع جایگزینِ هم‌موضوع پیدا نشد.")
    return None

def extract_full_article(news):
    """Extract article text from publisher metadata, structured data and article containers."""
    url = (news.get("link") or "").strip()
    if not url.startswith(("http://", "https://")):
        return news

    browser_headers = {
        **HEADERS,
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
                  "image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9,fa;q=0.7",
        "Cache-Control": "no-cache",
    }

    try:
        response = HTTP_SESSION.get(
            url, headers=browser_headers, timeout=(10, 25),
            allow_redirects=True
        )
        response.raise_for_status()
        if len(response.content) > 5_000_000:
            print("صفحه خبر بزرگ‌تر از حد مجاز بود؛ از متن RSS استفاده شد.")
            return news

        soup = BeautifulSoup(response.content, "html.parser")
        page_url = response.url or url

        # استخراج‌گر تخصصی مقاله به‌عنوان مسیر مکمل برای سایت‌هایی که ساختار HTML متفاوت دارند.
        # در صورت در دسترس نبودن کتابخانه، استخراج‌گرهای داخلی پایین‌تر همچنان کار می‌کنند.
        try:
            import trafilatura
            extracted = trafilatura.extract(
                response.text,
                url=page_url,
                include_comments=False,
                include_tables=False,
                favor_precision=True,
                deduplicate=True,
            )
            if extracted:
                add_text = clean_article_body(extracted)
                if len(add_text) >= 220:
                    candidates_from_trafilatura = add_text
                else:
                    candidates_from_trafilatura = ""
            else:
                candidates_from_trafilatura = ""
        except Exception as extraction_error:
            candidates_from_trafilatura = ""
            print("استخراج‌گر مکمل مقاله در دسترس نبود:", type(extraction_error).__name__)

        # در صورت نبود تصویر RSS، چند متادیتای استاندارد را بررسی کن.
        if not is_usable_image_url(news.get("image_url", "")):
            news["image_url"] = ""
            for selector in (
                'meta[property="og:image"]',
                'meta[name="twitter:image"]',
                'meta[name="twitter:image:src"]',
                'meta[property="og:image:secure_url"]',
            ):
                meta = soup.select_one(selector)
                raw_image = (meta.get("content") or "").strip() if meta else ""
                candidate_image = urljoin(page_url, raw_image)
                if is_usable_image_url(candidate_image):
                    news["image_url"] = candidate_image
                    break

        candidates = []
        if candidates_from_trafilatura:
            candidates.append(candidates_from_trafilatura)

        def add_candidate(value, minimum=220):
            value = html.unescape(str(value or ""))
            value = re.sub(r"<[^>]+>", " ", value)
            value = re.sub(r"\s+", " ", value).strip()
            if len(value) >= minimum:
                cleaned_value = clean_article_body(value)
                if len(cleaned_value) >= minimum:
                    candidates.append(cleaned_value)

        def collect_bodies(value):
            if isinstance(value, dict):
                body = value.get("articleBody")
                if isinstance(body, str):
                    add_candidate(body)
                for child in value.values():
                    collect_bodies(child)
            elif isinstance(value, list):
                for child in value:
                    collect_bodies(child)

        # JSON-LD و داده‌های ساختاریافته ناشر
        for script in soup.select('script[type="application/ld+json"]'):
            try:
                collect_bodies(json.loads(script.string or script.get_text()))
            except (ValueError, TypeError):
                pass

        # متن ذخیره‌شده در state و hydration جاوااسکریپت
        for script in soup.find_all("script"):
            raw_script = script.string or script.get_text(" ", strip=True)
            if not raw_script or len(raw_script) > 2_000_000:
                continue
            if not any(key in raw_script for key in (
                "articleBody", "article_body", "bodyText", "storyText",
                "contentBlocks", "paragraphs"
            )):
                continue
            for pattern in (
                r'"articleBody"\s*:\s*"((?:\\.|[^"\\]){220,})"',
                r'"bodyText"\s*:\s*"((?:\\.|[^"\\]){220,})"',
                r'"storyText"\s*:\s*"((?:\\.|[^"\\]){220,})"',
            ):
                for match in re.finditer(pattern, raw_script):
                    try:
                        add_candidate(json.loads('"' + match.group(1) + '"'))
                    except (ValueError, TypeError):
                        pass

        # متادیتای ناشر؛ گاهی متن توضیح مقاله اینجا کامل‌تر از RSS است.
        for selector in (
            'meta[property="og:description"]',
            'meta[name="description"]',
            'meta[name="twitter:description"]',
        ):
            meta = soup.select_one(selector)
            if meta:
                add_candidate(meta.get("content", ""), minimum=280)

        # بدنه‌های رایج در سامانه‌های مدیریت محتوای رسانه‌ها
        selectors = (
            "article", "[itemprop='articleBody']",
            "[data-testid*='article-body']", "[data-testid*='article-content']",
            "[data-testid*='story-body']", "[data-component='text-block']",
            ".article-body", ".article__body", ".article-content",
            ".article__content", ".story-body", ".story-content",
            ".RichTextArticleBody", ".caas-body",
            ".article-body-commercial-selector", ".article-body-viewer-selector",
            ".sc-article-body", ".entry-content", ".post-content",
            ".content__article-body", ".article-content__body",
            "[class*='article-body']", "[class*='article-content']",
            "[class*='story-body']", "[data-role='article-body']",
            "main", "[role='main']",
        )
        seen_nodes = set()
        for selector in selectors:
            try:
                nodes = soup.select(selector)[:8]
            except Exception:
                continue
            for original_node in nodes:
                node_key = (selector, id(original_node))
                if node_key in seen_nodes:
                    continue
                seen_nodes.add(node_key)
                node = BeautifulSoup(str(original_node), "html.parser")
                for unwanted in node.select(
                    "script, style, nav, aside, footer, form, "
                    "[aria-hidden='true'], [class*='related'], [class*='comment'], "
                    "[class*='social'], [class*='share'], [class*='advert'], "
                    "[class*='promo'], [class*='newsletter'], [class*='recommend'], "
                    "[id*='related'], [id*='comment'], [id*='advert']"
                ):
                    unwanted.decompose()

                paragraphs = []
                for p in node.select("p, h2, h3, [data-testid*='paragraph']"):
                    value = re.sub(r"\s+", " ", p.get_text(" ", strip=True)).strip()
                    if (
                        len(value) >= 45
                        and value.lower() not in {"read more", "related stories", "advertisement"}
                        and value not in paragraphs[-3:]
                    ):
                        paragraphs.append(value)

                body = "\n\n".join(paragraphs)
                if len(body) >= 220 and len(paragraphs) >= 2:
                    add_candidate(body)

        # AMP صفحه ساده‌تری برای برخی ناشران ارائه می‌دهد.
        amp_link = soup.find("link", rel=lambda value: value and "amphtml" in value)
        if amp_link and amp_link.get("href"):
            amp_url = urljoin(page_url, amp_link["href"])
            try:
                amp_response = HTTP_SESSION.get(
                    amp_url, headers=browser_headers, timeout=(8, 18),
                    allow_redirects=True
                )
                amp_response.raise_for_status()
                if len(amp_response.content) <= 5_000_000:
                    amp_soup = BeautifulSoup(amp_response.content, "html.parser")
                    for unwanted in amp_soup.select(
                        "script, style, nav, aside, footer, form, "
                        "[class*='related'], [class*='advert'], [class*='social']"
                    ):
                        unwanted.decompose()
                    paragraphs = [
                        re.sub(r"\s+", " ", p.get_text(" ", strip=True)).strip()
                        for p in amp_soup.select("article p, main p, p")
                    ]
                    paragraphs = list(dict.fromkeys(
                        p for p in paragraphs if len(p) >= 45
                    ))
                    if len(paragraphs) >= 2:
                        add_candidate("\n\n".join(paragraphs))

            except requests.RequestException:
                pass

        # انتخاب متن بر اساس ارتباط با تیتر؛ طول بیشتر به‌تنهایی نشانه متن اصلی نیست.
        title_words = {
            word.lower() for word in re.findall(r"[\w\u0600-\u06FF]+", news.get("title", ""))
            if len(word) > 2
        }
        title_stopwords = {
            "the", "and", "for", "with", "from", "after", "before", "over",
            "into", "about", "says", "said", "will", "has", "have", "are",
            "was", "were", "that", "this", "their", "they", "his", "her",
            "در", "برای", "از", "با", "به", "که", "این", "آن", "یک", "شد",
            "شود", "کرد", "کرده", "است", "را", "بر", "تا", "اما"
        }
        title_words -= title_stopwords

        valid_candidates = []
        for candidate in candidates:
            value = clean_article_body(candidate)
            paragraphs = [
                p.strip() for p in re.split(r"\n\s*\n", value)
                if len(p.strip()) >= 45
            ]
            if len(value) < 220 or len(paragraphs) < 2 or not title_words:
                continue

            # برای جلوگیری از چسبیدن خبرهای پیشنهادی، ارتباط باید از همان پاراگراف اول روشن باشد.
            def paragraph_overlap(paragraph):
                words = set(re.findall(r"[\w\u0600-\u06FF]+", paragraph.lower()))
                return len(title_words & words) / max(1, len(title_words))

            first_overlap = paragraph_overlap(paragraphs[0])
            early_scores = [paragraph_overlap(p) for p in paragraphs[:4]]
            related_early = sum(score >= 0.12 for score in early_scores)
            if first_overlap < 0.20 or related_early < 2:
                continue

            # متن را در نخستین بخشِ پیوسته نگه می‌داریم؛ با دو پاراگراف نامرتبط متوالی متوقف می‌شویم.
            kept = []
            unrelated_streak = 0
            for paragraph in paragraphs:
                score = paragraph_overlap(paragraph)
                if score < 0.08:
                    unrelated_streak += 1
                    if unrelated_streak >= 2:
                        break
                    continue
                unrelated_streak = 0
                if paragraph not in kept:
                    kept.append(paragraph)
                if len(kept) >= 10:
                    break

            if len(kept) < 2:
                continue
            focused_text = "\n\n".join(kept)
            coverage = sum(early_scores) / max(1, len(early_scores))
            quality = first_overlap * 0.65 + coverage * 0.35
            valid_candidates.append((quality, len(focused_text), focused_text))

        if valid_candidates:
            # فقط متن‌هایی با تطابق قویِ ابتدای مقاله پذیرفته می‌شوند.
            valid_candidates.sort(key=lambda item: (item[0], min(item[1], 5000)), reverse=True)
            best_quality, _, full_text = valid_candidates[0]
            current = (news.get("description") or "").strip()
            if best_quality >= 0.20 and len(full_text) > max(220, len(current) * 1.15):
                news["description"] = full_text
                news["full_text_extracted"] = True
                news["article_url"] = page_url
                print(f"متن متمرکز خبر استخراج شد: {len(full_text)} نویسه؛ تطابق تیتر={best_quality:.2f}.")
            else:
                print("تطابق متن صفحه با تیتر کافی نبود؛ متن RSS حفظ شد.")
        else:
            print("متن مقاله با تطابق کافی در ساختارهای شناخته‌شده پیدا نشد؛ متن RSS حفظ شد.")

    except requests.HTTPError as error:
        status = error.response.status_code if error.response is not None else "نامشخص"
        host = urlparse(url).netloc or "ناشناخته"
        print(f"دریافت صفحه خبر ممکن نشد: HTTP {status} از {host}؛ متن RSS حفظ شد.")
        if status in (403, 404, 429) and not news.get("_alternate_attempted"):
            alternate = find_alternate_article(news, host)
            if alternate:
                original_title = news.get("title", "")
                news["link"] = alternate["link"]
                news["source"] = alternate.get("source") or host
                news["_alternate_attempted"] = True
                # تیتر اصلی حفظ می‌شود؛ متن فقط از گزارش جایگزینِ هم‌موضوع استخراج می‌شود.
                extract_full_article(news)
                if not news.get("full_text_extracted"):
                    news["title"] = original_title
    except requests.RequestException as error:
        host = urlparse(url).netloc or "ناشناخته"
        print(f"خطای شبکه هنگام دریافت خبر از {host}: {type(error).__name__}؛ متن RSS حفظ شد.")
    except Exception as error:
        print("استخراج متن کامل ممکن نشد:", type(error).__name__)

    return news

# کنترل نرخ درخواست ترجمه و حافظه موقت برای جلوگیری از درخواست‌های تکراری
TRANSLATION_CACHE = {}
LAST_TRANSLATION_REQUEST = 0.0
TRANSLATION_MIN_INTERVAL = 1.5


def _translation_get(url, **kwargs):
    """ارسال ترتیبی درخواست‌های ترجمه با فاصله ثابت برای کاهش خطای 429."""
    global LAST_TRANSLATION_REQUEST
    elapsed = time.monotonic() - LAST_TRANSLATION_REQUEST
    if elapsed < TRANSLATION_MIN_INTERVAL:
        time.sleep(TRANSLATION_MIN_INTERVAL - elapsed)
    response = requests.get(url, **kwargs)
    LAST_TRANSLATION_REQUEST = time.monotonic()
    return response


def _translate_with_lingva(text):
    """سرویس عمومی جایگزین دوم؛ در صورت اختلال، سرویس بعدی امتحان می‌شود."""
    remaining = (text or "").strip()
    chunks = []
    while remaining:
        piece = remaining[:700]
        if len(remaining) > 700:
            cut = max(piece.rfind(". "), piece.rfind("! "), piece.rfind("? "),
                      piece.rfind(" "), piece.rfind("\n"))
            if cut > 250:
                piece = remaining[:cut + 1]
        try:
            url = "https://lingva.ml/api/v1/en/fa/" + quote_plus(piece)
            response = _translation_get(url, headers=HEADERS, timeout=8)
            response.raise_for_status()
            payload = response.json()
            translated = html.unescape(str(payload.get("translation", ""))).strip()
            if not translated or not re.search(r"[\u0600-\u06FF]", translated):
                print("Lingva خروجی فارسی معتبر نداد.")
                return ""
            chunks.append(translated)
            remaining = remaining[len(piece):].lstrip()
            if remaining:
                time.sleep(0.8)
        except (requests.RequestException, ValueError, TypeError) as error:
            print("ترجمه با Lingva ناموفق بود:", type(error).__name__)
            return ""
    return "\n".join(chunks)


def _translate_with_mymemory(text):
    """سرویس جایگزین رایگان؛ درخواست‌ها به قطعه‌های کوتاه تقسیم می‌شوند."""
    endpoint = "https://api.mymemory.translated.net/get"
    chunks = []
    remaining = (text or "").strip()

    while remaining:
        piece = remaining[:450]
        if len(remaining) > 450:
            cut = max(piece.rfind(". "), piece.rfind("! "), piece.rfind("? "),
                      piece.rfind(" "), piece.rfind("\n"))
            if cut > 180:
                piece = remaining[:cut + 1]

        try:
            response = _translation_get(
                endpoint,
                params={"q": piece, "langpair": "en|fa"},
                headers=HEADERS,
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
            if payload.get("responseStatus") != 200:
                print("سرویس جایگزین ترجمه پاسخ موفق نداد.")
                return text

            translated = html.unescape(
                (payload.get("responseData") or {}).get("translatedText", "")
            ).strip()
            # خروجی باید واقعاً فارسی باشد؛ خروجی انگلیسی/خالی پذیرفته نیست.
            if not translated or not re.search(r"[\u0600-\u06FF]", translated):
                print("سرویس جایگزین ترجمه، خروجی فارسی معتبر نداد.")
                return text

            chunks.append(translated)
            remaining = remaining[len(piece):].lstrip()
            if remaining:
                time.sleep(1.2)

        except (requests.RequestException, ValueError, TypeError) as error:
            print("ترجمه با سرویس جایگزین ناموفق بود:", error)
            return text

    return "\n".join(chunks) if chunks else text


def translate_to_persian(text):
    """ترجمه با Google؛ در صورت محدودیت، استفاده از سرویس جایگزین."""
    text = (text or "").strip()
    if not text:
        return text

    cache_key = normalize_text(text)
    if cache_key in TRANSLATION_CACHE:
        print("ترجمه از حافظه موقت خوانده شد.")
        return TRANSLATION_CACHE[cache_key]

    endpoint = "https://translate.googleapis.com/translate_a/single"
    params = {
        "client": "gtx",
        "sl": "auto",
        "tl": "fa",
        "dt": "t",
        "q": text[:4500],
    }

    for attempt in range(1):
        try:
            response = _translation_get(
                endpoint,
                params=params,
                headers=HEADERS,
                timeout=8,
            )

            if response.status_code == 429 or response.status_code >= 500:
                if attempt < 2:
                    retry_after = response.headers.get("Retry-After", "")
                    try:
                        delay = 1
                    except (TypeError, ValueError):
                        delay = 1
                    print(
                        f"محدودیت موقت ترجمه ({response.status_code})؛ "
                        f"تلاش مجدد پس از {delay} ثانیه."
                    )
                    time.sleep(delay)
                    continue

            response.raise_for_status()
            data = response.json()
            translated = "".join(
                part[0] for part in data[0] if part and part[0]
            ).strip()
            if translated and re.search(r"[\u0600-\u06FF]", translated):
                TRANSLATION_CACHE[cache_key] = translated
                return translated
            break

        except requests.RequestException as error:
            if attempt < 2:
                delay = 1
                print(f"اختلال ترجمه؛ تلاش مجدد پس از {delay} ثانیه.")
                time.sleep(delay)
                continue
            print("ترجمه گوگل پس از ۳ تلاش ناموفق بود:", error)
        except (ValueError, TypeError, IndexError, KeyError) as error:
            print("پاسخ ترجمه گوگل قابل پردازش نبود:", error)
            break

    print("تلاش با سرویس جایگزین Lingva آغاز شد.")
    translated = _translate_with_lingva(text)
    if translated and re.search(r"[\u0600-\u06FF]", translated):
        TRANSLATION_CACHE[cache_key] = translated
        return translated

    return ""


def is_international_source(name):
    source = normalize_text(name or "")
    markers = (
        "associated press", "apnews", "new york times", "nytimes",
        "washington post", "npr", "nbc news", "abc news", "cbs news", "cnn",
        "bbc news", "bbc فارسی", "the guardian", "sky news", "the independent",
        "financial times", "deutsche welle", "دویچه وله فارسی", "der spiegel",
        "france 24", "euronews", "politico europe", "the local",
        "خبر فوری آمریکا", "خبر فوری بریتانیا", "خبر فوری اروپا",
        "رویترز", "reuters", "الجزیره", "al jazeera", "آسوشیتدپرس",
        "world", "international", "europe", "united states", "uk news",
        "middle east", "west asia", "reuters", "associated press",
        "al jazeera", "france 24", "france24", "afp", "middle east eye", "al-monitor",
        "arab news", "bbc", "بی بی سی انگلیسی", "فرانس ۲۴", "فرانس 24",
        "فرانس پرس", "فرانسپرس", "دویچه وله انگلیسی",
        "bbc فارسی", "دویچه وله فارسی",
        "آمریکا", "بریتانیا", "اروپا", "جهان", "خاورمیانه", "غرب آسیا"
    )
    return any(normalize_text(marker) in source for marker in markers)


def is_relevant_external_region(news):
    """Keep foreign-media stories only when they materially concern Iran or West Asia."""
    text = normalize_text(
        (news.get("title", "") or "") + " " + (news.get("description", "") or "")
    )
    regional_markers = (
        # ایران و خلیج فارس
        "iran", "iranian", "tehran", "isfahan", "persian gulf", "gulf states",
        "strait of hormuz", "gulf of oman", "iran nuclear", "iran sanctions",
        "ایران", "ایرانی", "تهران", "اصفهان", "خلیج فارس", "تنگه هرمز",
        "دریای عمان", "تحریم ایران", "مذاکرات هسته ای",
        # شام و شرق مدیترانه
        "middle east", "west asia", "levant", "israel", "palestine",
        "palestinian", "gaza", "west bank", "lebanon", "beirut", "hezbollah",
        "syria", "damascus", "iraq", "baghdad", "kurdistan", "jordan",
        "یمن", "حوثی", "دریای سرخ", "خلیج عدن",
        "خاورمیانه", "غرب آسیا", "اسرائیل", "فلسطین", "غزه",
        "کرانه باختری", "لبنان", "بیروت", "حزب الله", "سوریه",
        "دمشق", "عراق", "بغداد", "اقلیم کردستان", "اردن",
        # شبه‌جزیره عربستان و کشورهای خلیج فارس
        "saudi arabia", "riyadh", "united arab emirates", "uae", "abu dhabi",
        "qatar", "doha", "bahrain", "kuwait", "oman", "muscat", "yemen",
        "عربستان", "ریاض", "امارات", "ابوظبی", "قطر", "دوحه",
        "بحرین", "کویت", "عمان", "مسقط",
        # ترکیه، افغانستان و پاکستان در پیوند با تحولات منطقه
        "turkey", "turkiye", "ankara", "afghanistan", "pakistan",
        "ترکیه", "آنکارا", "افغانستان", "پاکستان",
    )
    return any(normalize_text(marker) in text for marker in regional_markers)


def classify_news_region(news):
    # برای فیدهای Google News، نام فید مشخص می‌کند این خبر از کدام گروه منابع آمده است.
    # سپس نام ناشر واقعی بررسی می‌شود تا برچسب ناشر ناشناخته باعث خطای دسته‌بندی نشود.
    sources = [news.get("feed_source", ""), news.get("source", "")]
    iranian_markers = (
        "ایسنا", "ایرنا", "خبرگزاری مهر", "مهر نیوز", "فارس",
        "تسنیم", "دانشجو", "صداوسیما", "باشگاه خبرنگاران",
        "تابناک", "خبرآنلاین", "عصر ایران", "انتخاب", "کارآنلاین",
        "isna", "irna", "tasnim", "mehr news", "fars news"
    )
    for value in sources:
        source = normalize_text(value)
        if any(normalize_text(marker) in source for marker in iranian_markers):
            return "ایران"
        if is_international_source(source):
            return "جهان"

    text = normalize_text((news.get("title", "") or "") + " " + (news.get("description", "") or ""))
    iran_markers = (
        "ایران", "ایرانی", "تهران", "اصفهان", "شیراز", "تبریز",
        "مشهد", "کرج", "قم", "اهواز", "کرمانشاه", "رشت", "گیلان"
    )
    world_markers = (
        "آمریکا", "ایالات متحده", "بریتانیا", "انگلیس", "فرانسه",
        "آلمان", "اوکراین", "روسیه", "چین", "ژاپن", "هند",
        "اسرائیل", "فلسطین", "غزه", "سازمان ملل", "اتحادیه اروپا",
        "لبنان", "سوریه", "عراق", "یمن", "عربستان", "امارات",
        "قطر", "بحرین", "کویت", "عمان", "اردن", "ترکیه",
        "افغانستان", "پاکستان", "خاورمیانه", "غرب آسیا", "تنگه هرمز",
        "united states", "britain", "france", "germany", "ukraine",
        "russia", "china", "japan", "india", "european union",
        "lebanon", "syria", "iraq", "yemen", "saudi arabia",
        "united arab emirates", "qatar", "bahrain", "kuwait", "oman",
        "jordan", "turkey", "afghanistan", "pakistan", "middle east",
        "west asia", "strait of hormuz"
    )
    has_iran = any(normalize_text(marker) in text for marker in iran_markers)
    has_world = any(normalize_text(marker) in text for marker in world_markers)
    if has_world and not has_iran:
        return "جهان"
    if has_iran:
        return "ایران"
    return "نامشخص"


LAST_GOOGLE_NEWS_REQUEST = 0.0


def fetch_rss(name, url):

    try:
        is_google_news = (urlparse(url).netloc or "").lower() == "news.google.com"

        # درخواست‌های Google News پشت سر هم ارسال نشوند تا احتمال محدودیت 429 کمتر شود.
        if is_google_news:
            global LAST_GOOGLE_NEWS_REQUEST
            elapsed = time.monotonic() - LAST_GOOGLE_NEWS_REQUEST
            if elapsed < 1.0:
                time.sleep(1.0 - elapsed)
            LAST_GOOGLE_NEWS_REQUEST = time.monotonic()

        response = requests.get(
            url,
            headers=HEADERS,
            timeout=10
        )

        if response.status_code == 429 and is_google_news:
            # فید محدودشده فقط در همین نوبت رد می‌شود؛ بدون انتظار و درخواست تکراری.
            print(f"محدودیت موقت Google News برای [{name}]؛ این فید در این نوبت رد شد.")
            register_source(name, 0)
            return []

        response.raise_for_status()

        root = ET.fromstring(response.content)
        items = get_news_items(root)[:MAX_ITEMS_PER_RSS]

        news_list = []

        for item in items:

            news = get_news_data(item)
            news["source"] = get_child_text(item, "source") or name
            news["feed_source"] = name
            # ترجمه در مرحله انتشار و پس از استخراج متن مقاله انجام می‌شود؛
            # ترجمه زودهنگام RSS باعث دوباره‌کاری و ناقص ماندن متن‌های بلند بود.
            news_list.append(news)

        register_source(name, len(news_list))

        print(f"RSS دریافت شد: {len(news_list)} مورد")

        return news_list

    except Exception as error:

        register_source(name, 0)
        register_error(name, error)

        print(f"خطا در منبع RSS [{name}]: {type(error).__name__}: {str(error)[:180]}")

        return []


# =====================================================
# استخراج تصویر از تلگرام
# =====================================================

def get_telegram_image(block):

    photo = block.select_one(
        ".tgme_widget_message_photo_wrap"
    )

    if photo:

        style = photo.get("style", "")

        match = re.search(
            r"background-image\s*:\s*url\(['\"]?(.*?)['\"]?\)",
            style,
            re.IGNORECASE
        )

        if match:
            return html.unescape(match.group(1))

    # تصویرهای احتمالی دیگر در پست
    img = block.select_one(
        ".tgme_widget_message_photo img"
    )

    if img:
        return (
            img.get("src")
            or img.get("data-src")
            or ""
        )

    return ""


# =====================================================
# دریافت پست‌های تلگرام
# =====================================================

def fetch_telegram_channel(name, username):

    url = f"https://t.me/s/{username}"
    news_list = []

    try:

        response = requests.get(
            url,
            headers=HEADERS,
            timeout=20
        )

        response.raise_for_status()

        soup = BeautifulSoup(
            response.text,
            "html.parser"
        )

        blocks = soup.select(
            "div.tgme_widget_message"
        )

        for block in blocks:

            text_element = block.select_one(
                ".tgme_widget_message_text"
            )

            if not text_element:
                continue

            raw_description = text_element.get_text(
                "\n",
                strip=True
            )

            description, promo_found = strip_channel_promotion(
                raw_description
            )

            if not description:
                continue

            if promo_found and len(normalize_text(description)) < 45:
                continue

            time_element = block.select_one("time")

            date_text = (
                time_element.get("datetime", "")
                if time_element else ""
            )

            date = parse_news_date(date_text)

            link_element = block.select_one(
                "a.tgme_widget_message_date"
            )

            link = ""

            if link_element:
                href = link_element.get("href", "")

                if href:
                    link = urljoin("https://t.me", href)

            if not link:
                link = f"https://t.me/{username}"

            title = re.split(
                r"[\n.!؟]",
                description,
                maxsplit=1
            )[0]

            title = clean_text(title)

            if len(title) > 150:
                title = title[:147] + "..."

            news_list.append({
                "title": title,
                "description": description,
                "link": link,
                "date_text": date_text,
                "date": date,
                "image_url": get_telegram_image(block),
                "source": "تلگرام - " + name,
            })

        register_source(
            "تلگرام - " + name,
            len(news_list)
        )

        print(f"پست تلگرام دریافت شد: {len(news_list)} مورد")

        return news_list

    except Exception as error:

        register_source("تلگرام - " + name, 0)
        register_error("تلگرام - " + name, error)

        print("خطا در دریافت یک کانال تلگرام")

        return []


# =====================================================
# جست‌وجوی Bing News
# =====================================================

def search_bing(query):

    try:

        response = requests.get(
            "https://www.bing.com/news/search",
            params={
                "q": query,
                "format": "rss",
                "setlang": "fa",
            },
            headers=HEADERS,
            timeout=20
        )

        response.raise_for_status()

        root = ET.fromstring(response.content)
        items = get_news_items(root)[:MAX_ITEMS_PER_BING]

        news_list = []

        for item in items:

            news = get_news_data(item)
            news["source"] = get_child_text(item, "source") or "جست‌وجوی خبری"

            news_list.append(news)

        return news_list

    except Exception as error:

        register_error("Bing", error)

        print("خطا در جست‌وجوی Bing")

        return []


# =====================================================
# فیلترهای محلی و خبری
# =====================================================

def is_local_news(title, description):

    text = title + " " + description

    text = re.sub(
        r"(?<!\S)#[\w\u0600-\u06FF]+",
        " ",
        text
    )

    normalized = normalize_text(text)

    return any(
        normalize_text(word) in normalized
        for word in LOCAL_WORDS
    )


def is_important_notice(text):

    normalized = normalize_text(text)

    return any(
        normalize_text(word) in normalized
        for word in IMPORTANT_NOTICE_WORDS
    )


def has_real_event(text):

    normalized = normalize_text(text)

    return any(
        normalize_text(word) in normalized
        for word in REAL_EVENT_WORDS
    )


def is_memorial_announcement(title, description):

    text = normalize_text(title + " " + description)

    if "یادواره شهدا" in text or "یادواره شهدای" in text:
        return False

    death_words = [
        "مرحوم", "مرحومه", "درگذشت",
        "فوت", "مصیبت وارده",
    ]

    private_words = [
        "خانواده", "بازماندگان", "پدر",
        "مادر", "همسر", "فرزند", "برادر",
        "خواهر", "مجلس ترحیم", "آگهی ترحیم",
        "مراسم سوم", "مراسم هفتم",
        "مراسم چهلم", "سالگرد درگذشت",
        "یادبود مرحوم",
    ]

    has_death = any(
        normalize_text(word) in text
        for word in death_words
    )

    has_private = any(
        normalize_text(word) in text
        for word in private_words
    )

    return has_death and has_private


def is_music_content(title, description):

    text = normalize_text(title + " " + description)

    count = sum(
        1 for word in MUSIC_WORDS
        if normalize_text(word) in text
    )

    return count >= 2 or (
        "متن ترانه" in text and count >= 1
    )


def is_empty_ceremonial_message(title, description):

    text = normalize_text(title + " " + description)

    has_ceremonial = any(
        normalize_text(word) in text
        for word in CEREMONIAL_WORDS
    )

    if not has_ceremonial:
        return False

    if has_real_event(text):
        return False

    has_program = "برنامه" in text
    has_number = bool(re.search(r"\d+", text))

    return not (has_program and has_number)


def is_advertisement(title, description):

    text = normalize_text(title + " " + description)

    if is_important_notice(text):
        return False, ""

    if is_memorial_announcement(title, description):
        return True, "آگهی ترحیم خانوادگی"

    for word in NON_NEWS_WORDS:

        if normalize_text(word) in text:
            return True, "پیام تبریک یا تسلیت غیرخبری"

    if is_music_content(title, description):
        return True, "محتوای موسیقی غیرخبری"

    if is_empty_ceremonial_message(title, description):
        return True, "پیام مناسبتی بدون خبر مشخص"

    for word in AD_WORDS:

        if normalize_text(word) in text:
            return True, "عبارت تبلیغاتی"

    commercial_words = [
        "فروش", "خرید", "سفارش",
        "ثبت نام", "رزرو", "قیمت",
        "محصول", "خدمات",
    ]

    has_phone = bool(re.search(r"09\d{9}", text))

    has_commercial = any(
        normalize_text(word) in text
        for word in commercial_words
    )

    if has_phone and has_commercial:
        return True, "شماره تماس همراه با عبارت تجاری"

    return False, ""


# =====================================================
# تشخیص تکراری بودن خبر
# =====================================================

def is_duplicate(news, accepted_news):
    title = normalize_text(news.get("title", ""))
    link = (news.get("link") or "").strip()

    stop_words = {
        "اخبار", "خبر", "امروز", "دیروز", "فردا", "اعلام", "کرد",
        "کرده", "شد", "شود", "است", "برای", "از", "به", "در",
        "با", "و", "این", "آن", "یک", "های", "آخرین", "جدیدترین",
        "گزارش", "تصاویر", "جزئیات", "ببینید", "the", "a", "an",
        "and", "of", "in", "on", "as", "says", "said", "latest",
        "news", "with", "after", "over", "for", "to", "from"
    }
    words = {word for word in title.split() if len(word) >= 3 and word not in stop_words}

    # نام مکان‌ها و طرف‌های یک رویداد؛ برای تیترهای بازنویسی‌شده از رسانه‌های مختلف
    event_entities = {
        "غزه", "gaza", "حماس", "hamas", "اسرائیل", "israel",
        "اوکراین", "ukraine", "روسیه", "russia", "ایران", "iran",
        "نتانیاهو", "netanyahu", "ترامپ", "trump", "زلزله", "earthquake",
        "سیل", "flood", "مدارس", "schools", "آنفلوآنزا", "influenza"
    }
    event_actions = {
        "کشته", "کشت", "قتل", "حمله", "حملات", "strike", "strikes",
        "killed", "kill", "dies", "dead", "تعطیل", "غیرحضوری",
        "closed", "closure", "زلزله", "earthquake", "اعلام", "announces"
    }

    for old_news in accepted_news:
        old_link = (old_news.get("link") or "").strip()
        if link and old_link and link == old_link:
            return True

        old_title = normalize_text(old_news.get("title", ""))
        if min(len(title), len(old_title)) < 18:
            continue

        old_words = {word for word in old_title.split() if len(word) >= 3 and word not in stop_words}
        shared = words & old_words
        similarity = SequenceMatcher(None, title, old_title).ratio()
        overlap = len(shared) / min(len(words), len(old_words)) if words and old_words else 0

        shared_entities = shared & event_entities
        has_related_action = bool((words & event_actions) or (old_words & event_actions))

        # شباهت متنی معمول یا اشتراک چند واژه کلیدی
        if similarity >= 0.70 or (overlap >= 0.55 and len(shared) >= 3):
            return True

        # تیترهای متفاوت درباره یک رویداد مشخص (مثلاً چند رسانه درباره یک اتفاق در غزه)
        if len(shared_entities) >= 2 and has_related_action and len(shared) >= 2:
            return True

    return False



# =====================================================
# امتیازدهی به اهمیت و ظرفیت جلب توجه خبر
# =====================================================

VIRAL_KEYWORDS = (
    "فوری", "بحران", "زلزله", "سیل", "هشدار", "تصمیم مهم",
    "انتخابات", "رئیس جمهور", "نخست وزیر", "توافق", "تحریم",
    "تورم", "قیمت", "بنزین", "دلار", "اقتصاد", "هوش مصنوعی",
    "فناوری", "کشف", "درمان", "واکسن", "قهرمان", "فینال",
    "جام جهانی", "رکورد", "ناسا", "فضا", "گوگل", "اپل",
    "تغییر بزرگ", "تصویب", "لغو", "اعلام شد", "عجیب", "باورنکردنی",
    "شگفت انگیز", "رکورد جهانی", "کشف تازه", "برای نخستین بار",
    "نجات", "حیوانات", "محیط زیست", "ربات", "فضاپیما", "سیاره",
    "آزمایش موفق", "اختراع", "رونمایی", "قابلیت جدید"
)
TOPIC_KEYWORDS = (
    "سیاست", "اقتصاد", "فناوری", "علم", "سلامت", "ورزش",
    "جامعه", "آموزش", "انرژی", "محیط زیست", "فرهنگ"
)


def related_source_count(news, pool):
    title = normalize_text(news.get("title", ""))
    sources = {news.get("source", "")}
    for other in pool:
        if other is news:
            continue
        other_title = normalize_text(other.get("title", ""))
        if len(title) < 18 or len(other_title) < 18:
            continue
        if SequenceMatcher(None, title, other_title).ratio() >= 0.68 and other.get("source"):
            sources.add(other.get("source"))
    return len(sources)


def score_news_attention(news, corroborating_sources=1):
    title = news.get("title", "") or ""
    description = news.get("description", "") or ""
    text = normalize_text(title + " " + description)
    score = 0
    reasons = []

    date = news.get("date")
    if date:
        age_hours = max(0, (datetime.now(timezone.utc) - date).total_seconds() / 3600)
        if age_hours <= 2:
            score += 25
            reasons.append("بسیار تازه")
        elif age_hours <= 6:
            score += 21
            reasons.append("تازه")
        elif age_hours <= 12:
            score += 16
            reasons.append("منتشرشده در ۱۲ ساعت اخیر")
        elif age_hours <= 24:
            score += 11
        else:
            score += 5

    points = min(20, max(0, corroborating_sources - 1) * 7)
    score += points
    if corroborating_sources >= 2:
        reasons.append(f"پوشش چند منبع ({corroborating_sources})")

    matched = [word for word in VIRAL_KEYWORDS if normalize_text(word) in text]
    english_viral = (
        "breaking", "crisis", "earthquake", "flood", "warning",
        "election", "president", "prime minister", "agreement",
        "sanctions", "inflation", "oil prices", "economy",
        "artificial intelligence", "technology", "discovery",
        "vaccine", "championship", "final", "world cup", "record",
        "nasa", "space", "major decision", "approved", "canceled",
        "israel", "palestinian", "gaza", "ukraine", "russia",
        "ceasefire", "hostage", "airstrike", "invasion", "war",
        "killed", "dead", "death toll", "fatal", "massive protest",
        "strike", "wildfire", "hurricane", "tornado", "ai policy",
        "layoffs", "resigns", "resignation", "court ruling",
        "recall", "ban", "banned", "record high", "record low"
    )
    english_matched = [word for word in english_viral if word in text]
    viral_hits = len(set(matched)) + len(set(english_matched))
    score += min(25, viral_hits * 5)
    if matched or english_matched:
        reasons.append("موضوع پرکشش/خبر مهم")

    topics = [word for word in TOPIC_KEYWORDS if normalize_text(word) in text]
    english_topics = (
        "politics", "economy", "technology", "science", "health",
        "sports", "society", "education", "energy", "climate",
        "environment", "culture", "government", "parliament",
        "minister", "sanctions", "conflict", "war", "business",
        "company", "companies", "artificial intelligence", " ai ",
        "research", "court", "crime", "public health", "climate change",
        "europe", "middle east", "human rights", "immigration"
    )
    english_topic_hits = [word for word in english_topics if word in text]
    topic_hits = len(set(topics)) + len(set(english_topic_hits))
    score += min(15, topic_hits * 5)
    if topic_hits:
        reasons.append("حوزه مورد توجه عمومی")

    # اولویت ویژه برای خبرهای دارای پیامد عمومی یا اهمیت ملی/بین‌المللی.
    priority_markers = (
        "تعطیلی ادارات", "ادارات تعطیل", "تعطیلی فردا", "فردا تعطیل",
        "تعطیلی سراسری", "تعطیلی بانک", "تعطیلی دانشگاه", "دورکاری ادارات",
        "تعطیلی دستگاه های اجرایی", "غیرحضوری شدن",
        "تنگه هرمز", "نفتکش", "انفجار نفتکش", "آتش سوزی نفتکش",
        "حمله به کشتی", "حادثه دریایی", "اختلال کشتیرانی", "اصابت به نفتکش",
        "آسیب دیدن نفتکش", "آتش گرفتن نفتکش", "توقیف کشتی",
        "جنگ ایران", "حمله به ایران", "حمله ایران", "حمله موشکی", "حمله پهپادی",
        "درگیری ایران", "درگیری نظامی", "آتش بس ایران", "تحولات جنگ", "پاسخ نظامی",
        "strait of hormuz", "tanker", "oil tanker", "shipping disruption",
        "tanker hit", "tanker struck", "ship seized", "vessel attacked",
        "iran war", "attack on iran", "iran conflict", "ceasefire"
    )
    priority_hits = [word for word in priority_markers if normalize_text(word) in text]
    if priority_hits:
        score += min(25, 15 + (len(priority_hits) - 1) * 5)
        reasons.append("اولویت خبری ویژه: " + "، ".join(priority_hits[:3]))

    if news.get("image_url", "").startswith(("http://", "https://")):
        score += 5
        reasons.append("تصویر دارد")

    if len(description) >= 350:
        score += 10
    elif len(description) >= 150:
        score += 6
    elif len(description) >= 60:
        score += 3

    return min(100, score), reasons


def publisher_domain(news):
    """Return the publisher's registrable domain, not an image credit or author name."""
    host = (urlparse((news.get("link") or "").strip()).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host and host != "news.google.com":
        parts = host.split(".")
        if len(parts) >= 3 and ".".join(parts[-2:]) in {"co.uk", "com.au", "co.jp", "com.br", "co.in"}:
            return ".".join(parts[-3:])
        return ".".join(parts[-2:]) if len(parts) >= 2 else host
    value = (news.get("feed_source") or news.get("source") or "ناشناخته").strip()
    value = re.sub(r"\s*[-|–—]\s*(فید مستقیم|جست.?وجوی خبری|آمریکا|بریتانیا|اروپا|آلمان|فرانسه)$", "", value, flags=re.I)
    return normalize_text(value) or "ناشناخته"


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


def rank_and_select_news(news_list):
    ranked = []
    for news in news_list:
        count = related_source_count(news, news_list)
        score, reasons = score_news_attention(news, count)
        item = dict(news)
        title_text = (item.get("title", "") + " " + item.get("description", "")).lower()
        routine_local_markers = (
            "معاون اقتصادی استاندار", "دستور پیگیری مطالبات",
            "برگزاری مسابقات در", "جلسه شورای اداری",
            "بازدید فرماندار از", "بازدید استاندار از",
            "تاکید فرماندار بر", "تأکید فرماندار بر",
            "تاکید استاندار بر", "تأکید استاندار بر",
            "نشست خبری مدیرکل", "مشارکت محله‌ای",
            "توانمندسازی دختران", "توسعه ورزش شهروندی",
            "راه‌اندازی شهردخت", "راه اندازی شهردخت",
            "ایستگاه‌های ورزشی", "ایستگاه های ورزشی",
            "پیگیری مطالبات شهرستان", "پیگیری مطالبات شهر",
            "مشکلات معیشتی و مطالبات", "در مجلس پیگیری می‌شود",
            "در مجلس پیگیری می شود", "نشست با مسئولان",
            "دیدار با مسئولان", "تأکید بر پیگیری",
            "تاکید بر پیگیری", "بررسی مشکلات شهرستان",
            "بررسی مسائل و مشکلات"
        )
        low_value_markers = (
            "نشستی با موضوع", "در نشستی با موضوع", "تأکید کردند",
            "تاکید کردند", "تأکید کرد", "تاکید کرد",
            "روحیه اجتماعی و نشاط", "روی موج", "فصل زمستان را با",
            "پیام فرمانده", "پیام مدیرکل", "آغاز ثبت نام دوره",
            "آغاز ثبت‌نام دوره", "کارآموزی", "گرامیداشت",
            "مراسم تجلیل", "آیین تجلیل", "نشست هم اندیشی",
            "نشست هم‌اندیشی", "برنامه های شبکه", "برنامه‌های شبکه",
            "مانور زلزله", "مانور ایمنی", "معرفی کتاب",
            "کتاب «", "کتاب \"", "تدوین کتاب",
            "پادکست", "گفتگو با کارشناس", "گفت‌وگو با کارشناس",
            "مصاحبه اختصاصی", "تحلیل هفتگی", "مرور هفتگی",
            "podcast", "weekly review", "weekly analysis",
            "book review", "new book", "author interview",
            "expert interview", "in conversation with",
            # سخنرانی‌ها و مواضع کلیِ بدون تصمیم یا اقدام مشخص، امتیاز کمتری می‌گیرند.
            "روز دانشجو فراتر از مناسبتی",
            "دانشجویان و دفاع مقدس سوم",
            "فناوری هسته‌ای به پیشران پیشرفت کشور تبدیل شده است",
            "فناوری هسته ای به پیشران پیشرفت کشور تبدیل شده است",
            "در مراسم روز دانشجو", "مراسم روز دانشجو",
            "در آیین گرامیداشت روز دانشجو",
            "دانشجویان و دفاع مقدس سوم",
            "دانشجو باید صدای استقلال‌خواهی",
            "دبیر دفتر تحکیم وحدت", "باید منطق مقابله با آمریکا را جا بیاندازند",
            "دانشگاه باید به محل تولید راهکار",
            "دانشگاه نباید صرفاً مکانی برای کسب مدرک",
            "علم و فناوری؛ پشتوانه استقلال و قدرت ملی",
            "علم و فناوری باید به سرمایه‌ای راهبردی",
            "ضرورت تقویت استقلال علمی و فناورانه",
            "تبدیل علم و فناوری به سرمایه‌ای راهبردی",
            "در نشست شورای سیاست‌گذاری همایش",
            # همایشِ صرفاً تشریفاتی؛ دستاورد یا تصمیم مشخص اولویت دارد.
            "میزبان همایش", "همایش دو روزه",
            # عبارت‌های مشخصِ سخنرانی و موضع‌گیری کلی، بدون تصمیم یا رویداد مستقل
            "جنبش‌های دانشجویی در حل مسائل جامعه نقش‌آفرین باشند",
            "جنبش های دانشجویی در حل مسائل جامعه نقش آفرین باشند",
            "آینده صنعت فضایی با دانش، خلاقیت و همت دانشجویان ساخته می‌شود",
            "آینده صنعت فضایی با دانش خلاقیت و همت دانشجویان ساخته می شود",
            "هویت ملی و مسئولیت‌پذیری دانشجویان در کنار آموزش تقویت شود",
            "هویت ملی و مسئولیت پذیری دانشجویان در کنار آموزش تقویت شود",
            "در کنار پویایی علمی و ارتقای دانش",
            "دانشگاه از مهم‌ترین نهادهای تربیت‌کننده نیروی انسانی",
            "دانشگاه از مهمترین نهادهای تربیت کننده نیروی انسانی",
            "سه دهه مطالبه گری بخش خصوصی برای توسعه صادرات غیرنفتی",
            "محمودی بزرگداشت دهه بصیرت و مقاومت توطئه های دشمن را خنثی می کند",
            "کاظمی آموزش و پرورش در هیچ دولتی تا این اندازه در اولویت نبوده است",
            "خزانه دار کل کشور چاره ای جز یکپارچه سازی سامانه های متعدد دستگاه های اجرایی نداریم",
            "مدارس سیستان و بلوچستان به پایگاه ترویج فرهنگ مصرف بهینه انرژی تبدیل می شوند"
        )
        hard_exclude_markers = (
            "پادکست", "معرفی کتاب", "نقد کتاب", "مرور کتاب",
            "گفتگو با کارشناس", "گفت‌وگو با کارشناس",
            "مصاحبه اختصاصی", "تحلیل هفتگی", "مرور هفتگی",
            "podcast", "book review", "new book",
            "author interview", "expert interview",
            "weekly review", "weekly analysis",
            "in conversation with",
            "سه دهه مطالبه گری بخش خصوصی برای توسعه صادرات غیرنفتی",
            "محمودی بزرگداشت دهه بصیرت و مقاومت توطئه های دشمن را خنثی می کند",
            "کاظمی آموزش و پرورش در هیچ دولتی تا این اندازه در اولویت نبوده است",
            "خزانه دار کل کشور چاره ای جز یکپارچه سازی سامانه های متعدد دستگاه های اجرایی نداریم",
            "مدارس سیستان و بلوچستان به پایگاه ترویج فرهنگ مصرف بهینه انرژی تبدیل می شوند",
            # متن‌های روابط عمومی و گزارش‌های توصیفیِ فاقد رویداد خبری مشخص
            "جریان زندگی در حریم", "فراتر از فضای آموزشی",
            "کارگاهی بزرگ برای ساختن هویت",
            "پایش ماهانه کیفیت", "تداوم پایش‌های منظم",
            "با هدف شناسایی تغییرات کیفی",
            "زمینه‌ساز اشتغال پایدار", "زمینه ساز اشتغال پایدار",
            "پاسخ‌گویی به نیازهای بازار کار",
            # خبرهای دانشجویی به‌صورت موضوعی حذف نمی‌شوند؛ فقط قالب‌های تبلیغاتیِ مشخص فیلتر می‌شوند.
            # نشست‌های عمومیِ روابط عمومی بدون خروجی مشخص
            "نشست تخصصی توانمندسازی اقتصادی زنان",
            "بازآفرینی زنجیره ارزش تعاونی‌ها",
            "توسعه اشتغال پایدار و توانمندسازی اقتصادی زنان",
            # بسته‌های روزانه/مروری که یک خبر مشخص و مستقل نیستند.
            "تازه‌ترین رویدادهای خراسان جنوبی",
            "تازه‌ترین رویدادهای استان",
            "مروری بر مهم‌ترین اخبار امروز",
            "مهم‌ترین رویدادهای امروز استان",
            "اخبار امروز استان در یک نگاه",
            "این خلاصه ای از داستان هایی است که",
            "خلاصه ای از داستان هایی است که",
            "اخبار آلمان:",
            "داستان هایی است که در آلمان",
            "مروری بر رویدادهای روز",
            "خبرهای مهم امروز در یک نگاه",
            "اخبار امروز:",
            "مهمترین اخبار امروز",
            "مهم‌ترین اخبار امروز",
            "مروری بر اخبار",
            "مرور اخبار امروز",
            "خلاصه اخبار روز",
            "خلاصه خبرهای روز",
            "بسته خبری",
            "بسته خبری روزانه",
            "خبرهای روز در یک نگاه",
            "آنچه امروز گذشت",
            "آنچه باید بدانید",
            "top stories",
            "morning briefing",
            "daily briefing",
            "news roundup",
            "weekly roundup",
            "here are the top stories",
            "here's what you need to know",
            "what you need to know",
            "in case you missed it",
            "morning news brief", "news brief", "daily news brief",
            "liveblog", "live blog", "live updates", "as it happened",
            "minute by minute", "rolling coverage", "live coverage",
            "mideast live", "middle east live", "breaking live"
        )
        # برای پوشش تفاوت نیم‌فاصله، حروف عربی/فارسی و نشانه‌گذاری،
        # تطبیق فیلترها روی متن نرمال‌شده انجام می‌شود.
        normalized_title_text = normalize_text(title_text)
        if any(normalize_text(marker) in normalized_title_text for marker in routine_local_markers):
            score = max(0, score - 22)
            reasons.append("اولویت پایین‌تر برای خبر اداری یا محلی")
        if any(normalize_text(marker) in normalized_title_text for marker in low_value_markers):
            score = max(0, score - 32)
            reasons.append("کاهش اولویت سخنرانی یا محتوای تشریفاتیِ فاقد خروجی مشخص")
        if any(normalize_text(marker) in normalized_title_text for marker in hard_exclude_markers):
            item["selection_excluded"] = "محتوای برنامه‌ای، مصاحبه‌ای، معرفی کتاب یا بسته خبریِ بدون خبر مستقل"
        elif is_international_source(
            (item.get("feed_source", "") or "") + " " + (item.get("source", "") or "")
        ) and not is_relevant_external_region(item):
            item["selection_excluded"] = "خبر رسانه خارجی خارج از محدوده ایران، خاورمیانه و غرب آسیا"
        else:
            item["selection_excluded"] = ""
        item["trend_score"] = score
        item["trend_reasons"] = reasons or ["تازگی و کیفیت کلی خبر"]
        item["trend_region"] = classify_news_region(item)
        ranked.append(item)

    # انتخاب تحریریه‌ای: اهمیت رویداد اولویت اصلی است؛ جذابیت محتوایی
    # و تازگی نیز در میان خبرهای هم‌اهمیت رتبه را بهتر می‌کنند.
    def editorial_priority(item):
        content = normalize_text(
            (item.get("title", "") or "") + " " + (item.get("description", "") or "")
        )
        urgent_markers = (
            "فوری", "breaking", "تعطیلی سراسری", "تعطیلی ادارات", "تعطیلی مدارس",
            "فردا تعطیل", "دورکاری ادارات", "تعطیلی دستگاه های اجرایی",
            "تنگه هرمز", "نفتکش", "کشتی", "شناور", "ناو", "پهپاد",
            "هدف قرار گرفت", "مورد حمله قرار گرفت", "سرنگونی", "سقوط پهپاد",
            "انفجار نفتکش", "حادثه دریایی", "حمله به کشتی", "اصابت به نفتکش",
            "آسیب دیدن نفتکش", "آتش گرفتن نفتکش", "توقیف کشتی",
            "حمله به ایران", "حمله ایران", "جنگ ایران", "درگیری ایران",
            "درگیری نظامی", "حمله موشکی", "حمله پهپادی", "پاسخ نظامی",
            "آتش بس", "زلزله", "سیل", "انفجار", "آتش سوزی",
            "ترور", "بازداشت", "استعفا", "برکناری", "حکم دادگاه",
            "درگذشت", "فوت کرد", "جان باخت", "درگذشت بازیگر",
            "بازیگر درگذشت", "خواننده درگذشت", "چهره سرشناس",
            "dies", "dead", "death", "killed", "shot down", "struck",
            "attacked", "explosion", "tanker", "drone",
            "تحریم جدید", "توافق مهم", "انتخابات", "بحران"
        )
        major_markers = (
            "تصویب", "ابلاغ", "لغو", "آغاز عملیات", "عملیات نظامی",
            "توافق", "مذاکرات", "اعلام کرد", "هشدار", "افزایش قیمت",
            "کاهش قیمت", "نرخ ارز", "تورم", "بودجه", "تصمیم دولت",
            "پارلمان", "رئیس جمهور", "نخست وزیر", "وزیر", "دادگاه",
            "پرتاب", "کشف علمی", "دستاورد علمی", "هوش مصنوعی",
            "فناوری", "فضا", "قهرمان", "قهرمانی", "رکورد جهانی",
            "آلودگی", "تغییرات اقلیمی", "سلامت عمومی",
            "کشف تازه", "کشف عجیب", "رکورد جهانی", "برای نخستین بار",
            "اختراع جدید", "هوش مصنوعی", "نجات حیوان", "گونه جدید",
            "ماموریت فضایی", "سیاره جدید", "فناوری جدید"
        )
        if any(normalize_text(marker) in content for marker in urgent_markers):
            return 3
        if any(normalize_text(marker) in content for marker in major_markers):
            return 2
        if item.get("trend_region") in ("ایران", "جهان"):
            return 1
        return 0

    ranked.sort(
        key=lambda item: (
            editorial_priority(item),
            item.get("trend_score", 0),
            related_source_count(item, news_list),
            item.get("date") or datetime.min.replace(tzinfo=timezone.utc)
        ),
        reverse=True
    )

    # حدنصاب ایران ثابت می‌ماند؛ برای خبرهای جهان، به‌دلیل کوتاه‌بودن معمول توضیحات RSS،
    # حدنصاب کمی پایین‌تر است اما با کلیدواژه‌های مشخص خبری کنترل می‌شود.
    # کمی پایین‌تر آوردن حدنصاب ایران کمک می‌کند خبرهای مهم داخلی
    # صرفاً به‌خاطر توضیح کوتاه‌تر RSS از رقابت حذف نشوند.
    minimum_score_iran = 44
    # حدنصاب خبرهای خارجی نیز کمی افزایش یافت تا خبرهای کم‌اهمیت وارد فهرست نشوند.
    minimum_score_world = 40

    def required_score(item):
        if item.get("trend_region") == "جهان":
            return minimum_score_world
        return minimum_score_iran

    # متن‌های بسیار کوتاه معمولاً فقط لید RSS هستند و برای پیش‌نمایش خبر کامل کافی نیستند.
    # استثنا: هشدارها و رویدادهای فوری حتی با توضیح کوتاه حفظ می‌شوند.
    urgent_markers = (
        "فوری", "breaking", "زلزله", "سیل", "هشدار", "تعطیلی", "قطعی برق",
        "قطعی آب", "آتش‌سوزی", "آتش سوزی", "انفجار", "تصادف",
        "فردا تعطیل", "دورکاری ادارات", "تعطیلی دستگاه های اجرایی",
        "درگیری نظامی", "حمله موشکی", "حمله پهپادی", "پاسخ نظامی",
        "اصابت به نفتکش", "آسیب دیدن نفتکش", "آتش گرفتن نفتکش", "توقیف کشتی",
        "حمله", "مصدوم", "کشته", "فوت", "درگذشت", "جان باخت",
        "بازیگر درگذشت", "خواننده درگذشت", "چهره سرشناس",
        "دلار", "ارز", "تعطیلی ادارات", "ادارات تعطیل", "تعطیلی فردا",
        "تنگه هرمز", "نفتکش", "کشتی", "شناور", "پهپاد", "ناو",
        "هدف قرار گرفت", "سرنگونی", "انفجار نفتکش",
        "حمله به کشتی", "حادثه دریایی",
        "جنگ ایران", "حمله به ایران", "درگیری ایران",
        "strait of hormuz", "tanker", "drone", "shot down",
        "struck", "attacked", "explosion", "dies", "death", "killed", "iran war"
    )

    eligible = []
    excluded_short_text = 0
    excluded_non_news = 0
    for item in ranked:
        if item.get("selection_excluded"):
            excluded_non_news += 1
            continue
        description = (item.get("description") or "").strip()
        if is_generic_statement_without_action(item.get("title", ""), description):
            excluded_non_news += 1
            continue
        title_and_body = normalize_text(
            (item.get("title") or "") + " " + description
        )
        # از این نسخه فقط خبرهای سیاسی و تحولات حکمرانی/دیپلماسی/امنیتی
        # اجازه ورود به صف تأیید را دارند؛ خبرهای عمومی، اقتصادی، ورزشی و فناوری حذف می‌شوند.
        political_markers = (
            "سیاست", "سیاسی", "دولت", "هیئت دولت", "کابینه", "رئیس جمهور",
            "رییس جمهور", "رئیس‌جمهور", "وزیر امور خارجه", "وزیر خارجه",
            "وزارت خارجه", "وزارت کشور", "مجلس", "نماینده مجلس", "نمایندگان مجلس",
            "مجلس شورای اسلامی", "شورای نگهبان", "مجمع تشخیص", "قوه قضائیه",
            "انتخابات", "رای گیری", "رأی گیری", "نامزد انتخابات", "ائتلاف سیاسی",
            "حزب", "احزاب", "مذاکرات", "مذاکره", "دیپلماسی", "سفر رسمی",
            "روابط خارجی", "روابط دوجانبه", "سیاست خارجی", "سازمان ملل",
            "شورای امنیت", "تحریم", "تحریم ها", "توافق هسته ای", "برجام",
            "پرونده هسته ای", "آژانس بین المللی انرژی اتمی", "قطعنامه",
            "اعتراضات سیاسی", "اعتراض سیاسی", "بحران سیاسی", "استعفا",
            "برکناری وزیر", "انتصاب وزیر", "سیاست گذاری", "مصوبه دولت",
            "تصویب نامه", "قانون", "لایحه", "طرح مجلس", "استیضاح",
            "جنگ", "درگیری نظامی", "حمله نظامی", "حمله موشکی", "حمله پهپادی",
            "عملیات نظامی", "آتش بس", "توقف درگیری", "تجاوز نظامی",
            "تنگه هرمز", "نفتکش", "خلیج فارس", "دریای عمان", "امنیت منطقه",
            "تحولات منطقه", "تحولات خاورمیانه", "تحولات غرب آسیا",
            "ایران و آمریکا", "ایران و اسرائیل", "ایران و اروپا",
            "سپاه", "ارتش", "وزارت دفاع", "فرمانده کل", "رزمایش نظامی",
            "سفیر", "سفارت", "اخراج دیپلمات", "فراخواندن سفیر",
            "government", "president", "prime minister", "parliament",
            "congress", "senate", "election", "political", "politics",
            "minister", "cabinet", "government policy", "foreign policy",
            "diplomacy", "diplomatic", "negotiation", "sanctions",
            "un security council", "united nations", "nuclear deal",
            "iaea", "resolution", "bill", "legislation", "impeachment",
            "resigns", "resignation", "coalition", "opposition party",
            "political crisis", "protest movement", "military operation",
            "military strike", "war", "ceasefire", "missile attack",
            "drone attack", "strait of hormuz", "persian gulf",
            "middle east tensions", "regional security", "iran israel",
            "iran us", "iran united states", "iran nuclear"
        )
        if not any(normalize_text(marker) in title_and_body for marker in political_markers):
            excluded_non_news += 1
            continue
        # بسته‌های چندخبره و مرور روزانه، خبر مستقل محسوب نمی‌شوند.
        roundup_markers = (
            "اخبار امروز:", "مروری بر اخبار", "خلاصه اخبار روز",
            "بسته خبری", "خبرهای روز در یک نگاه", "آنچه امروز گذشت",
            "top stories", "morning briefing", "daily briefing",
            "news roundup", "weekly roundup", "here are the top stories",
            "here's what you need to know", "what you need to know",
            "in case you missed it"
        )
        if any(normalize_text(marker) in title_and_body for marker in roundup_markers):
            excluded_non_news += 1
            continue
        urgent = any(normalize_text(marker) in title_and_body for marker in urgent_markers)
        # لید کوتاهِ کامل نیز می‌تواند خبر مهمی باشد؛ حداقل طول کاهش یافته
        # و خبرهای دارای نشانه رویداد مشخص با معیار محتوایی بررسی می‌شوند.
        minimum_description = 75 if item.get("trend_region") != "جهان" else 65
        has_news_signal = any(normalize_text(marker) in title_and_body for marker in (
            "تصویب", "لغو", "اعلام شد", "آغاز شد", "درگذشت", "بازداشت",
            "زلزله", "سیل", "هشدار", "تعطیلی", "قطعی", "افزایش", "کاهش",
            "کشف", "پرتاب", "انتخاب شد", "برنده شد", "امضا شد", "حمله",
            "تعطیلی ادارات", "ادارات تعطیل", "تعطیلی فردا", "فردا تعطیل",
            "دورکاری ادارات", "تعطیلی دستگاه های اجرایی",
            "تنگه هرمز", "نفتکش", "کشتی", "شناور", "پهپاد", "ناو",
            "اصابت به نفتکش", "آسیب دیدن نفتکش", "آتش گرفتن نفتکش",
            "درگیری نظامی", "حمله موشکی", "حمله پهپادی", "پاسخ نظامی",
            "هدف قرار گرفت", "سرنگونی", "انفجار نفتکش", "حمله به کشتی",
            "حادثه دریایی", "درگذشت", "فوت کرد", "جان باخت",
            "بازیگر درگذشت", "خواننده درگذشت", "چهره سرشناس",
            "strait of hormuz", "tanker", "drone", "shot down",
            "struck", "attacked", "explosion", "dies", "death", "killed", "iran war"
        ))
        if len(description) < minimum_description and not urgent and not (has_news_signal and len(description) >= 45):
            excluded_short_text += 1
            continue
        # حدنصاب امتیاز الگوریتمی حذف شد؛ انتخاب نهایی بر اساس اهمیت رویداد،
        # تازگی و تأیید چندمنبعی انجام می‌شود، نه عدد توجه احتمالی.
        eligible.append(item)

    print(
        f"پالایش کیفیت: {excluded_non_news} محتوای غیرخبری/تشریفاتی و "
        f"{excluded_short_text} متن کوتاه حذف شد."
    )

    # عیب‌یابی: مشخص شود خبرهای خارجی در کدام مرحله از انتخاب حذف می‌شوند.
    for region in ("ایران", "جهان", "نامشخص"):
        region_items = [item for item in ranked if item.get("trend_region") == region]
        threshold = minimum_score_world if region == "جهان" else minimum_score_iran
        region_eligible = [item for item in region_items if item.get("trend_score", 0) >= threshold]
        best_scores = [item.get("trend_score", 0) for item in region_items[:5]]
        print(
            f"بررسی انتخاب [{region}]: کل={len(region_items)}، "
            f"امتیازدارِ واجدشرایط={len(region_eligible)}، "
            f"بالاترین امتیازها={best_scores}"
        )

        # نمونه‌های برتر هر منطقه برای تشخیص علت امتیاز پایین
        if region == "جهان":
            for sample_no, sample in enumerate(region_items[:5], start=1):
                sample_date = sample.get("date")
                age_hours = (
                    round(max(0, (datetime.now(timezone.utc) - sample_date).total_seconds() / 3600), 1)
                    if sample_date else "نامشخص"
                )
                print(
                    f"نمونه جهان {sample_no}: امتیاز={sample.get('trend_score', 0)}، "
                    f"سن خبر (ساعت)={age_hours}، "
                    f"متن توضیح={len(sample.get('description', '') or '')} نویسه، "
                    f"تصویر={'دارد' if sample.get('image_url') else 'ندارد'}"
                )
                print(f"  تیتر: {(sample.get('title', '') or '')[:220]}")
                print(f"  فید: {sample.get('feed_source', 'نامشخص')} | ناشر: {sample.get('source', 'نامشخص')}")
                print(f"  دلایل امتیاز: {'، '.join(sample.get('trend_reasons', []))}")

    selected = []
    publisher_counts = {}

    def publisher_key(item):
        return publisher_domain(item)

    def add_region(region, limit):
        added = 0
        for item in eligible:
            if item.get("trend_region") != region or is_duplicate(item, selected):
                continue
            key = publisher_key(item)
            # در خبرهای خارجی برای تنوع واقعی، از هر ناشر فقط یک خبر انتخاب می‌شود.
            # برای خبرهای ایران سقف دو خبر حفظ می‌شود.
            publisher_limit = 1 if region == "جهان" else 2
            if publisher_counts.get(key, 0) >= publisher_limit:
                continue
            selected.append(item)
            publisher_counts[key] = publisher_counts.get(key, 0) + 1
            added += 1
            if added >= limit:
                break

    # ابتدا برای هر دو منطقه سهمیه مستقل در نظر گرفته می‌شود؛
    # خبرهای جهان زودتر انتخاب می‌شوند تا در پرشدن سهمیه کل زیر سایه خبرهای داخلی نمانند.
    add_region("جهان", 5)
    add_region("ایران", 5)

    # اگر سهمیه منطقه‌ای تکمیل نشد، فقط از ناشران متنوع و خبرهای واجد حدنصاب پر می‌شود.
    for item in eligible:
        if len(selected) >= MAX_FINAL_NEWS:
            break
        if is_duplicate(item, selected):
            continue
        key = publisher_key(item)
        publisher_limit = 1 if item.get("trend_region") == "جهان" else 2
        if publisher_counts.get(key, 0) >= publisher_limit:
            continue
        selected.append(item)
        publisher_counts[key] = publisher_counts.get(key, 0) + 1

    selected_iran = sum(1 for item in selected if item.get("trend_region") == "ایران")
    selected_world = sum(1 for item in selected if item.get("trend_region") == "جهان")
    print(f"توازن انتخاب: ایران={selected_iran}، جهان={selected_world}")
    print("تنوع ناشران منتخب بر اساس دامنه:", len(publisher_counts), "ناشر واقعی")
    print("سقف انتخاب: ناشر خارجی 1 خبر؛ ناشر ایرانی 2 خبر؛ سهمیه جهان پیش از ایران بررسی می‌شود.")
    for publisher, count in sorted(publisher_counts.items()):
        print(f"  ناشر {publisher}: {count} خبر")
    return selected[:MAX_FINAL_NEWS]


# ساخت گزارش تصویری GitHub Actions
# =====================================================

def write_github_summary(news_list):

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")

    if not summary_path:
        print("محیط GitHub Summary در دسترس نیست.")
        return

    lines = [
        f"# گزارش اخبار سیاسی ایران و جهان - نسخه {VERSION}",
        "",
        "> امتیاز توجه احتمالی از ۱۰۰ یک برآورد الگوریتمی است؛ آمار واقعی بازدید یا وایرال‌شدن نیست.",
        "",
        "پوشش: فقط اخبار سیاسی، دیپلماسی، حکمرانی و امنیت منطقه",
        "",
        f"منابع RSS ناموفق: {sum(1 for n in RSS_SOURCES if source_counts.get(n, 0) == 0)} از {len(RSS_SOURCES)}",
        "",
        "جزئیات منابع RSS:",
        *[f"- {name}: {source_counts.get(name, 0)} خبر" + (f" | خطا: {source_errors[name][:160]}" if name in source_errors else "") for name in RSS_SOURCES],
        "",
        f"تعداد منتخب ایران: {sum(1 for n in news_list if n.get('trend_region') == 'ایران')}",
        f"تعداد منتخب جهان: {sum(1 for n in news_list if n.get('trend_region') == 'جهان')}",
        "",
        "هدف انتخاب: حداکثر ۵ خبر جهان + حداکثر ۵ خبر ایران + خبرهای برتر باقی‌مانده؛ سقف کل ۱۵ خبر، ناشر خارجی ۱ خبر و ناشر ایرانی ۲ خبر. متن‌های کوتاه و پیام‌های مناسبتیِ غیرخبری حذف می‌شوند، مگر هشدارهای فوری.",
        "",
        "**تنوع ناشران واقعی:**",
        *[f"- {publisher}: {count} خبر" for publisher, count in sorted({key: sum(1 for n in news_list if publisher_domain(n) == key) for key in set(publisher_domain(n) for n in news_list)}.items())],
        "",
        "انتشار خودکار غیرفعال است.",
        "",
        "---",
        "",
    ]

    if not news_list:
        lines.append("خبری برای نمایش پیدا نشد.")

    for index, news in enumerate(news_list, start=1):

        title = news["title"].replace("\n", " ").strip()
        description = news["description"].strip()
        date_text = news["date_text"] or "نامشخص"
        image_url = news.get("image_url", "").strip()

        lines.append(f"## {index}. {title}")
        lines.append("")
        lines.append(description[:1000])
        lines.append("")
        lines.append(f"**تاریخ:** {date_text}")
        lines.append(f"**امتیاز توجه احتمالی:** {news.get('trend_score', 0)}/100")
        lines.append(f"**دلیل انتخاب:** {'، '.join(news.get('trend_reasons', []))}")
        lines.append("")

        if image_url.startswith(("https://", "http://")):
            lines.append(
                f"![تصویر خبر {index}]({image_url})"
            )
            lines.append("")
        else:
            lines.append("*برای این خبر تصویری دریافت نشد.*")
            lines.append("")

        lines.append("---")
        lines.append("")

    try:

        with open(
            summary_path,
            "a",
            encoding="utf-8"
        ) as file:

            file.write("\n".join(lines))

        print("گزارش تصویری در GitHub Actions ثبت شد.")

    except Exception:

        print("ثبت گزارش تصویری در GitHub Actions ناموفق بود.")


# =====================================================
# اجرای جست‌وجوی اصلی
# =====================================================

def search_news():

    all_news = []

    now = datetime.now(timezone.utc)
    date_limit = now - timedelta(days=DAYS_BACK)

    # دریافت RSS
    for name, url in RSS_SOURCES.items():

        all_news.extend(fetch_rss(name, url))
        time.sleep(1)

    # دریافت تلگرام
    for name, username in TELEGRAM_CHANNELS.items():

        all_news.extend(
            fetch_telegram_channel(name, username)
        )

        time.sleep(1)

    # دریافت Bing
    bing_count = 0

    for query in BING_QUERIES:

        results = search_bing(query)

        bing_count += len(results)
        all_news.extend(results)

        time.sleep(1)

    register_source("Bing", bing_count)

    # شمارنده‌ها
    candidate_count = 0
    ad_count = 0
    old_count = 0
    missing_date_count = 0
    future_count = 0
    empty_count = 0
    promo_count = 0
    image_count = 0

    local_news = []
    removed_ads = []

    # فیلتر خبرها
    for news in all_news:

        title, description, promo_found = prepare_news_text(
            news["title"],
            news["description"]
        )

        if promo_found:
            promo_count += 1

        if not title and not description:
            empty_count += 1
            continue

        candidate_count += 1

        is_ad, reason = is_advertisement(
            title,
            description
        )

        if is_ad:

            ad_count += 1

            if len(removed_ads) < 20:
                removed_ads.append({
                    "title": title,
                    "reason": reason,
                })

            continue

        date = news["date"]

        if date is None:
            missing_date_count += 1
            continue

        if date < date_limit:
            old_count += 1
            continue

        if date > now:
            future_count += 1
            continue

        cleaned_news = dict(news)

        cleaned_news["title"] = title or description[:120]
        cleaned_news["description"] = description

        if cleaned_news.get("image_url"):
            image_count += 1

        local_news.append(cleaned_news)

    # مرتب‌سازی جدیدترین خبرها
    local_news.sort(
        key=lambda item: item["date"],
        reverse=True
    )

    # حذف تکراری‌ها
    final_news = []

    for news in local_news:

        if not is_duplicate(news, final_news):
            final_news.append(news)

    duplicate_count = len(local_news) - len(final_news)
    selected_news = rank_and_select_news(final_news)

    # گزارش متنی
    print("\n")
    print("=" * 50)
    print(f"گزارش اخبار سیاسی ایران و جهان - نسخه {VERSION}")
    print("=" * 50)

    print("پوشش: فقط اخبار سیاسی ایران و جهان")
    print("بازه بررسی:", DAYS_BACK, "روز اخیر")

    print("کل موارد دریافتی:", len(all_news))
    print("موارد دارای تبلیغات کانال:", promo_count)
    print("موارد خبری شناسایی‌شده:", candidate_count)
    print("تبلیغات حذف‌شده:", ad_count)
    print("خبرهای قدیمی:", old_count)
    print("خبرهای بدون تاریخ:", missing_date_count)
    print("خبرهای دارای تاریخ آینده:", future_count)
    print("موارد خالی:", empty_count)
    print("خبرهای ایران و جهان در بازه زمانی:", len(local_news))
    print("خبرهای تکراری حذف‌شده:", duplicate_count)
    print("خبرهای دارای تصویر:", image_count)
    print("خبرهای یکتا پس از حذف تکراری:", len(final_news))
    print("خبرهای منتخب با امتیاز حداقل منطقه‌ای:", len(selected_news))
    print("تعداد منتخب ایران:", sum(1 for n in selected_news if n.get("trend_region") == "ایران"))
    print("تعداد منتخب جهان:", sum(1 for n in selected_news if n.get("trend_region") == "جهان"))
    print("منابع RSS ناموفق:", sum(1 for n in RSS_SOURCES if source_counts.get(n, 0) == 0))
    print("جزئیات خطاهای منابع:")
    for source_name, error_text in source_errors.items():
        print(f"  - {source_name}: {error_text[:220]}")
    print("وضعیت منابع RSS:")
    for source_name in RSS_SOURCES:
        print(f"  - {source_name}: {source_counts.get(source_name, 0)} خبر")

    # نمونه تبلیغات حذف‌شده، بدون نمایش نام منبع
    print("\nنمونه تبلیغات حذف‌شده:")

    for index, item in enumerate(removed_ads, start=1):

        print("\nشماره:", index)
        print("عنوان:", item["title"])
        print("علت حذف:", item["reason"])

    # نمایش خبرهای نهایی، بدون نام منبع و لینک
    print("\n")
    print("=" * 50)
    print("خبرهای نهایی")
    print("=" * 50)

    for index, news in enumerate(selected_news, start=1):

        print("\n------------------------------")
        print("شماره:", index)
        print("عنوان:", news["title"])
        print("متن:", news["description"][:700])
        print("تاریخ:", news["date_text"])
        print("امتیاز توجه احتمالی:", str(news.get("trend_score", 0)) + "/100")
        print("دلیل انتخاب:", "، ".join(news.get("trend_reasons", [])))

        if news.get("image_url"):
            print("تصویر:", news["image_url"])
        else:
            print("تصویر: موجود نیست")

    # ایجاد گزارش تصویری در GitHub Actions
    write_github_summary(selected_news)

    print("\nپایان گزارش")
    print(f"نسخه {VERSION} اجرا شد.")
    print("این فایل فقط خبرها را گردآوری و گزارش می‌کند؛ انتشار در فایل ناشر انجام می‌شود.")

    return selected_news


# =====================================================
# اجرای برنامه
# =====================================================

if __name__ == "__main__":
    search_news()

import re
import os
import json
import hashlib
import html
import requests
from difflib import SequenceMatcher

from bale_news_search import search_news, extract_full_article, translate_to_persian, is_international_source

TOKEN = os.environ.get("BALE_TOKEN")
CHANNEL = "@nbzkhabar"
STATE_FILE = "sent_news.json"
TOPIC_STATE_FILE = "sent_topics.json"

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
    return overlap >= 0.60 or similarity >= 0.76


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

    endings = list(re.finditer(
        r"""[.!?؟۔](?:["»”')\]]*)?(?=\s|$)""",
        description
    ))

    if not endings:
        return description

    valid = [m.end() for m in endings if m.end() <= limit]

    if valid:
        return description[:valid[-1]].strip()

    return description[:endings[0].end()].strip()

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


def make_caption(news):
    description = (news.get("description", "") or "").strip()
    title = make_complete_title(news.get("title", ""), description)
    title = title.replace("یادواره شهدای خانگی", "یادواره خانگی شهدا")

    caption = f"📢 {title}"
    if description:
        caption += "\n\n" + description
    caption += (
        "\n\n🔔 برای دنبال‌کردن نبض خبر:"
        "\nhttps://ble.ir/nbzkhabar"
    )
    return caption


def split_message(text, limit=3800):
    """Split long posts at paragraph or sentence boundaries."""
    text = (text or "").strip()
    chunks = []
    while len(text) > limit:
        cut = text.rfind("\n\n", 0, limit)
        if cut < limit // 2:
            cut = text.rfind("।", 0, limit)
        if cut < limit // 2:
            cut = text.rfind(".", 0, limit)
        if cut < limit // 2:
            cut = limit
        else:
            cut += 1
        chunks.append(text[:cut].strip())
        text = text[cut:].strip()
    if text:
        chunks.append(text)
    return chunks


def send_news(news):
    caption = make_caption(news)
    image_url = news.get("image_url", "")
    title = make_complete_title(news.get("title", ""), news.get("description", ""))

    if image_url.startswith(("https://", "http://")):
        try:
            img = requests.get(image_url, timeout=30)
            img.raise_for_status()
            content_type = img.headers.get("Content-Type", "").split(";")[0].lower()
            if not content_type.startswith("image/"):
                raise ValueError("فایل تصویر معتبر نیست.")
            if not img.content or len(img.content) > 8 * 1024 * 1024:
                raise ValueError("حجم یا محتوای تصویر معتبر نیست.")

            photo_response = requests.post(
                f"{BASE_URL}/sendPhoto",
                data={"chat_id": CHANNEL, "caption": f"📢 {title[:900]}"},
                files={"photo": ("news-image", img.content, content_type)},
                timeout=60
            )
            photo_result = photo_response.json()
            if not photo_result.get("ok"):
                raise RuntimeError(str(photo_result))
        except Exception as error:
            print("تصویر ارسال نشد:", error)

    # متن کامل خبر جداگانه ارسال می‌شود تا محدودیت کپشن عکس باعث حذف اسامی و جزئیات نشود.
    for part in split_message(caption):
        response = requests.post(
            f"{BASE_URL}/sendMessage",
            json={"chat_id": CHANNEL, "text": part},
            timeout=30
        )
        result = response.json()
        if not result.get("ok"):
            raise RuntimeError(f"خطا در ارسال متن به بله: {result}")

    print("خبر و متن کامل ارسال شد:", news.get("title", ""))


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

    # انتشار حداکثر سه خبر تازه در هر اجرا
    published_count = 0
    max_per_run = 3

    for news in news_list:
        if published_count >= max_per_run:
            break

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
        if is_international_source(news.get("source", "")):
            news["title"] = translate_to_persian(news.get("title", ""))
            news["description"] = translate_to_persian(news.get("description", ""))

        send_news(news)

        state.append(news_id)
        sent_ids.add(news_id)
        save_state(state)

        topic_history.append({
            "title": news.get("title", ""),
            "date_text": news.get("date_text", "")
        })
        save_topic_state(topic_history)

        published_count += 1

    if published_count:
        print(f"انتشار {published_count} خبر جدید تمام شد.")
    else:
        print("خبر جدیدی برای انتشار وجود ندارد.")


if __name__ == "__main__":
    main()

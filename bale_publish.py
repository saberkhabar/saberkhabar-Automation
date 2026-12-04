import re
import os
import json
import hashlib
import html
import requests

from bale_news_search import search_news

TOKEN = os.environ.get("BALE_TOKEN")
CHANNEL = "@nbzkhabar"
STATE_FILE = "sent_news.json"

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

def trim_at_sentence(description, limit=450):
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
    description = news.get("description", "")
    title = make_complete_title(news.get("title", ""), description)

    title = title.replace(
        "یادواره شهدای خانگی",
        "یادواره خانگی شهدا"
    )

    source = news.get("source", "")

    # جلوگیری از طولانی شدن بیش از حد پیام و قطع نشدن وسط جمله
    description = trim_at_sentence(description)

    caption = (
        f"📰 <b>{html.escape(title)}</b>\n\n"
        f"{html.escape(description)}"
    )

    if source:
        caption += f"\n\nمنبع: {html.escape(source)}"

    caption += (
        "\n\n📢 <b>نبض خبر را دنبال کنید:</b>\n"
        '<a href="https://ble.ir/nbzkhabar">'
        "https://ble.ir/nbzkhabar</a>"
    )

    return caption


def send_news(news):
    caption = make_caption(news)
    image_url = news.get("image_url", "")

    if image_url.startswith(("https://", "http://")):
        try:
            img = requests.get(image_url, timeout=30)
            img.raise_for_status()

            content_type = img.headers.get(
                "Content-Type", ""
            ).split(";")[0].lower()

            if not content_type.startswith("image/"):
                raise ValueError("فایل تصویر معتبر نیست.")

            if not img.content or len(img.content) > 8 * 1024 * 1024:
                raise ValueError("حجم یا محتوای تصویر معتبر نیست.")

            response = requests.post(
                f"{BASE_URL}/sendPhoto",
                data={
                    "chat_id": CHANNEL,
                    "caption": caption,
                    "parse_mode": "HTML"
                },
                files={
                    "photo": (
                        "news-image",
                        img.content,
                        content_type
                    )
                },
                timeout=60
            )

        except Exception as error:
            print("تصویر ارسال نشد:", error)

            response = requests.post(
                f"{BASE_URL}/sendMessage",
                json={
                    "chat_id": CHANNEL,
                    "text": caption,
                    "parse_mode": "HTML"
                },
                timeout=30
            )

    else:
        response = requests.post(
            f"{BASE_URL}/sendMessage",
            json={
                "chat_id": CHANNEL,
                "text": caption,
                "parse_mode": "HTML"
            },
            timeout=30
        )

    result = response.json()

    if not result.get("ok"):
        raise RuntimeError(
            f"خطا در ارسال به بله: {result}"
        )

    print("خبر ارسال شد:", news.get("title", ""))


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

    # انتشار حداکثر سه خبر تازه در هر اجرا
    published_count = 0
    max_per_run = 3

    for news in news_list:
        if published_count >= max_per_run:
            break

        news_id = get_news_id(news)

        if news_id in sent_ids:
            continue

        send_news(news)

        state.append(news_id)
        sent_ids.add(news_id)
        save_state(state)

        published_count += 1

    if published_count:
        print(f"انتشار {published_count} خبر جدید تمام شد.")
    else:
        print("خبر جدیدی برای انتشار وجود ندارد.")


if __name__ == "__main__":
    main()

import json
import os
import time
import requests

from bale_publish import (
    BASE_URL, send_news, load_state, save_state,
    load_topic_state, save_topic_state, load_json_list
)

TOKEN = os.environ.get("BALE_TOKEN", "").strip()
ADMIN_CHAT_ID = os.environ.get("BALE_ADMIN_CHAT_ID", "").strip()
PENDING_FILE = "pending_news.json"
REVIEWED_FILE = "reviewed_news.json"
OFFSET_FILE = "review_updates.json"

# GitHub Actions زمان‌بندی را هر ۵ دقیقه اجرا می‌کند؛ در هر اجرا،
# به‌جای یک بار بررسی، تقریباً تمام فاصلهٔ پنج‌دقیقه‌ای را پیوسته منتظر فشردن دکمه‌ها می‌مانیم.
POLL_SECONDS = 240
BALE_LONG_POLL_SECONDS = 10


def read_offset():
    try:
        with open(OFFSET_FILE, "r", encoding="utf-8") as f:
            return int(json.load(f).get("offset", 0))
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return 0


def save_offset(offset):
    with open(OFFSET_FILE, "w", encoding="utf-8") as f:
        json.dump({"offset": offset}, f)


def api(method, payload=None, params=None):
    url = f"{BASE_URL}/{method}"
    if payload is not None:
        response = requests.post(url, json=payload, timeout=20)
    else:
        response = requests.get(url, params=params, timeout=BALE_LONG_POLL_SECONDS + 10)
    response.raise_for_status()
    data = response.json()
    if not data.get("ok"):
        raise RuntimeError(f"Bale API {method}: {data}")
    return data


def answer_callback(callback_id, message):
    try:
        api("answerCallbackQuery", {"callback_query_id": callback_id, "text": message})
    except Exception as exc:
        print("پاسخ به دکمه ارسال نشد:", exc)


def send_text(chat_id, text):
    api("sendMessage", {"chat_id": chat_id, "text": text})


def save_review_files(pending, reviewed):
    with open(PENDING_FILE, "w", encoding="utf-8") as f:
        json.dump(pending, f, ensure_ascii=False, indent=2)
    with open(REVIEWED_FILE, "w", encoding="utf-8") as f:
        json.dump(reviewed[-3000:], f, ensure_ascii=False, indent=2)


def process_updates(updates, offset, pending, reviewed, sent, topics):
    for update in updates:
        update_id = int(update.get("update_id", 0))
        message = update.get("message") or {}
        text = (message.get("text") or "").strip()
        chat = message.get("chat") or {}
        chat_id = str(chat.get("id", ""))

        # /start فقط شناسه گفت‌وگو را نشان می‌دهد؛ دسترسی مدیریتی ایجاد نمی‌کند.
        if text.startswith("/start") and chat_id:
            send_text(
                chat_id,
                "ربات بررسی خبر فعال است. شناسه گفت‌وگوی شما:\n"
                + chat_id
                + "\nاین شناسه را به‌عنوان Secret با نام BALE_ADMIN_CHAT_ID در تنظیمات مخزن ثبت کنید."
            )
            offset = max(offset, update_id + 1)
            continue

        callback = update.get("callback_query") or {}
        if not callback:
            offset = max(offset, update_id + 1)
            continue

        callback_id = callback.get("id")
        data = (callback.get("data") or "").strip()
        callback_message = callback.get("message") or {}
        callback_chat = str((callback_message.get("chat") or {}).get("id", ""))
        sender = callback.get("from") or {}
        sender_id = str(sender.get("id", ""))

        if not ADMIN_CHAT_ID or callback_chat != ADMIN_CHAT_ID or sender_id != ADMIN_CHAT_ID:
            answer_callback(callback_id, "این دکمه فقط برای مدیر مجاز است.")
            offset = max(offset, update_id + 1)
            continue

        if len(data) < 3 or data[:2] not in ("a:", "r:"):
            answer_callback(callback_id, "درخواست نامعتبر است.")
            offset = max(offset, update_id + 1)
            continue

        short_id = data[2:]
        item = next((x for x in pending if x.get("short_id") == short_id), None)
        if not item:
            answer_callback(callback_id, "این خبر قبلاً بررسی شده یا در صف نیست.")
            offset = max(offset, update_id + 1)
            continue

        news_id = item.get("news_id")
        news = item.get("news") or {}

        if data.startswith("a:"):
            if news_id not in sent:
                # انتشار در کانال بلافاصله پس از دریافت callback انجام می‌شود.
                # اگر ارسال شکست بخورد، update offset نمی‌گیرد و برای تلاش بعدی باقی می‌ماند.
                send_news(news)
                sent.append(news_id)
                save_state(sent)
                topics.append({
                    "title": news.get("title", ""),
                    "date_text": news.get("date_text", "")
                })
                save_topic_state(topics)

            if news_id not in reviewed:
                reviewed.append(news_id)
            answer_callback(callback_id, "خبر در کانال منتشر شد.")
            print("خبر با تأیید مدیر منتشر شد:", news.get("title", ""))
        else:
            if news_id not in reviewed:
                reviewed.append(news_id)
            answer_callback(callback_id, "خبر رد شد و منتشر نمی‌شود.")
            print("خبر توسط مدیر رد شد:", news.get("title", ""))

        pending = [x for x in pending if x.get("news_id") != news_id]
        offset = max(offset, update_id + 1)

    return offset, pending, reviewed


def main():
    if not TOKEN:
        raise RuntimeError("BALE_TOKEN تنظیم نشده است.")

    offset = read_offset()
    pending = load_json_list(PENDING_FILE)
    reviewed = load_json_list(REVIEWED_FILE)
    sent = load_state() or []
    topics = load_topic_state()

    deadline = time.monotonic() + POLL_SECONDS
    total_updates = 0
    print(f"بررسی پیوسته دکمه‌های بله به مدت {POLL_SECONDS} ثانیه آغاز شد.")

    while time.monotonic() < deadline:
        try:
            result = api(
                "getUpdates",
                params={
                    "offset": offset,
                    "timeout": BALE_LONG_POLL_SECONDS,
                    "limit": 100
                }
            )
            updates = result.get("result", [])
            if not updates:
                continue

            offset, pending, reviewed = process_updates(
                updates, offset, pending, reviewed, sent, topics
            )
            total_updates += len(updates)

            # ابتدا تصمیم و صف را ذخیره می‌کنیم و در پایان offset را جلو می‌بریم؛
            # این ترتیب احتمال از دست رفتن کلیک در صورت توقف ناگهانی را کم می‌کند.
            save_review_files(pending, reviewed)
            save_offset(offset)

        except Exception as exc:
            print("خطا در بررسی/انتشار فوری؛ تلاش دوباره:", exc)
            time.sleep(5)

    print(
        f"بررسی پیوسته تمام شد؛ {total_updates} به‌روزرسانی پردازش شد. "
        "هر تأیید موفق، همان لحظه به کانال ارسال شد."
    )


if __name__ == "__main__":
    main()

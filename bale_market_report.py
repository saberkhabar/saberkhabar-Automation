import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests

TOKEN = os.environ.get("BALE_TOKEN", "").strip()
CHANNEL = "@nbzkhabar"
API_URL = "https://nerkhara.com/api/v1/latest.json"
BALE_URL = f"https://tapi.bale.ai/bot{TOKEN}"
TEHRAN = ZoneInfo("Asia/Tehran")
MAX_AGE_MINUTES = 50

ASSETS = [
    ("usd", "💵 دلار آزاد", "toman"),
    ("eur", "💶 یورو", "toman"),
    ("gbp", "💷 پوند", "toman"),
    ("gold-18k", "🟡 طلای ۱۸ عیار (هر گرم)", "toman"),
    ("coin-emami", "🪙 سکه امامی", "toman"),
    ("coin-half", "🪙 نیم‌سکه", "toman"),
    ("coin-quarter", "🪙 ربع‌سکه", "toman"),
    ("usdt", "₮ تتر", "toman"),
    ("btc", "₿ بیت‌کوین", "crypto"),
    ("eth", "◆ اتریوم", "crypto"),
    ("sol", "◎ سولانا", "crypto"),
]


def parse_time(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (TypeError, ValueError):
        return None


def toman(value):
    return f"{round(float(value)):,.0f} تومان"


def usd(value):
    return f"{float(value):,.2f} دلار"


def change_text(item):
    value = item.get("change_pct")
    if value is None:
        return ""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return ""
    sign = "+" if value > 0 else ""
    return f" | تغییر ۲۴ساعته: {sign}{value:.2f}٪"


def load_items():
    response = requests.get(API_URL, timeout=25, headers={"User-Agent": "NabzKhabar-MarketBot/1.0"})
    response.raise_for_status()
    payload = response.json()
    raw_items = payload.get("items") or payload.get("data") or []
    if isinstance(raw_items, dict):
        raw_items = raw_items.get("items", [])
    items = {}
    for item in raw_items:
        if isinstance(item, dict) and item.get("id"):
            items[item["id"]] = item
    return payload, items


def is_fresh(item):
    if not item or item.get("stale") is True or item.get("price") is None:
        return False
    updated = parse_time(item.get("updated_utc"))
    if updated is None:
        return False
    age = (datetime.now(timezone.utc) - updated.astimezone(timezone.utc)).total_seconds()
    return -300 <= age <= MAX_AGE_MINUTES * 60


def render_row(item, label, kind, usdt_rate):
    updated = parse_time(item.get("updated_utc"))
    if updated is None:
        return None
    time_label = updated.astimezone(TEHRAN).strftime("%H:%M")
    price = float(item["price"])

    if kind == "toman":
        value = toman(price)
    else:
        value = usd(price)
        local_price = item.get("price_irt")
        if local_price is not None:
            value += f" | {toman(local_price)}"
        elif usdt_rate:
            value += f" | حدوداً {toman(price * usdt_rate)}"
    return f"{label}: <b>{value}</b>{change_text(item)}\n<code>زمان داده: {time_label}</code>"


def build_message(payload, items):
    usdt_item = items.get("usdt")
    usdt_rate = float(usdt_item["price"]) if usdt_item and is_fresh(usdt_item) else None

    required = ("usd", "gold-18k", "usdt", "btc")
    missing = [key for key in required if not is_fresh(items.get(key))]
    if missing:
        raise RuntimeError("قیمت‌های اصلی تازه و معتبر نیستند: " + ", ".join(missing))

    now = datetime.now(TEHRAN).strftime("%Y/%m/%d - %H:%M")
    lines = [
        "📊 <b>نبض بازار</b>",
        f"🕒 زمان انتشار: {now} (تهران)",
        "━━━━━━━━━━━━━━",
    ]

    for asset_id, label, kind in ASSETS:
        item = items.get(asset_id)
        if not is_fresh(item):
            continue
        row = render_row(item, label, kind, usdt_rate)
        if row:
            lines.append(row)

    lines.extend([
        "━━━━━━━━━━━━━━",
        "ℹ️ قیمت‌ها مربوط به بازار آزاد هستند و ممکن است با قیمت معامله تفاوت داشته باشند.",
        'منبع داده: <a href="https://nerkhara.com/">NerkhAra</a>',
        "📡 <b>نبض خبر</b> | ble.ir/nbzkhabar",
    ])
    return "\n\n".join(lines)


def main():
    if not TOKEN:
        raise RuntimeError("Secret با نام BALE_TOKEN تنظیم نشده است.")

    payload, items = load_items()
    message = build_message(payload, items)

    response = requests.post(
        f"{BALE_URL}/sendMessage",
        json={"chat_id": CHANNEL, "text": message, "parse_mode": "HTML", "disable_web_page_preview": True},
        timeout=30,
    )
    response.raise_for_status()
    result = response.json()
    if not result.get("ok"):
        raise RuntimeError(f"ارسال گزارش بازار به بله ناموفق بود: {result}")

    print("گزارش نبض بازار با موفقیت به کانال ارسال شد.")


if __name__ == "__main__":
    main()

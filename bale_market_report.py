import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests

TOKEN = os.environ.get("BALE_TOKEN", "").strip()
CHANNEL = "@nbzkhabar"
API_URL = "https://nerkhara.com/api/v1/latest.json"
BALE_URL = f"https://tapi.bale.ai/bot{TOKEN}"
MAX_AGE_MINUTES = 50
TEHRAN = ZoneInfo("Asia/Tehran")

ASSETS = [
    ("usd", "💵 دلار آزاد", "toman"),
    ("eur", "💶 یورو", "toman"),
    ("gbp", "💷 پوند", "toman"),
    ("gold-18k", "🟡 طلای ۱۸ عیار (هر گرم)", "toman"),
    ("xau", "🌍 انس جهانی طلا (هر اونس تروا)", "usd"),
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
    price = float(item["price"])

    if kind == "toman":
        value = toman(price)
    elif kind == "usd":
        value = usd(price)
    else:
        value = usd(price)
        local_price = item.get("price_irt")
        if local_price is not None:
            value += f" | {toman(local_price)}"
        elif usdt_rate:
            value += f" | حدوداً {toman(price * usdt_rate)}"
    return f"{label}: * {value} * "


def build_message(payload, items):
    usdt_item = items.get("usdt")
    usdt_rate = float(usdt_item["price"]) if usdt_item and is_fresh(usdt_item) else None

    required = ("usd", "gold-18k", "xau", "usdt", "btc")
    missing = [key for key in required if not is_fresh(items.get(key))]
    if missing:
        raise RuntimeError("قیمت‌های اصلی تازه و معتبر نیستند: " + ", ".join(missing))

    lines = [
        "📊 * نبض بازار * ",
        "━━━━━━━━━━━━━━",
    ]

    for asset_id, label, kind in ASSETS:
        item = items.get(asset_id)
        if not is_fresh(item):
            continue
        row = render_row(item, label, kind, usdt_rate)
        if row:
            lines.append(row)

    generated = parse_time(payload.get("generated_utc"))
    if generated is None:
        update_times = [parse_time(item.get("updated_utc")) for item in items.values()]
        update_times = [value for value in update_times if value is not None]
        generated = max(update_times) if update_times else None
    if generated is not None:
        local_time = generated.astimezone(TEHRAN)
        lines.append(f"🕒 زمان به‌روزرسانی داده‌ها: {local_time:%H:%M}")

    lines.extend([
        "━━━━━━━━━━━━━━",
        "🔎 منبع نرخ‌ها: NerkhAra | https://nerkhara.com",
        "📡 * نبض خبر *  | ble.ir/nbzkhabar",
    ])
    return "\n\n".join(lines)


def main():
    if not 8 <= datetime.now(TEHRAN).hour <= 23:
        print("خارج از ساعت انتشار گزارش بازار ایران؛ پیامی ارسال نشد.")
        return

    if not TOKEN:
        raise RuntimeError("Secret با نام BALE_TOKEN تنظیم نشده است.")

    payload, items = load_items()
    message = build_message(payload, items)

    response = requests.post(
        f"{BALE_URL}/sendMessage",
        json={"chat_id": CHANNEL, "text": message, "disable_web_page_preview": True},
        timeout=30,
    )
    response.raise_for_status()
    result = response.json()
    if not result.get("ok"):
        raise RuntimeError(f"ارسال گزارش بازار به بله ناموفق بود: {result}")

    print("گزارش نبض بازار با موفقیت به کانال ارسال شد.")


if __name__ == "__main__":
    main()

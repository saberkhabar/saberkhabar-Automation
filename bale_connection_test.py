import os
import sys
import requests

TOKEN = os.environ.get("BALE_TOKEN")
if not TOKEN:
    print("ERROR: BALE_TOKEN is missing.")
    sys.exit(1)

BASE = f"https://tapi.bale.ai/bot{TOKEN}"
session = requests.Session()

def call(method, params=None):
    response = session.get(f"{BASE}/{method}", params=params or {}, timeout=35)
    response.raise_for_status()
    data = response.json()
    if not data.get("ok"):
        raise RuntimeError(f"{method} failed: {data.get('description', 'unknown API error')}")
    return data.get("result")

try:
    me = call("getMe")
    print("BOT_AUTH_OK")
    print("BOT_USERNAME:", me.get("username", "unknown"))

    webhook = call("getWebhookInfo")
    webhook_url = (webhook or {}).get("url", "")
    if webhook_url:
        print("WEBHOOK_CONFIGURED: yes")
        print("UPDATE_POLLING: skipped (webhook is active)")
        print("NEXT_STEP: inspect the existing webhook receiver before changing it")
        sys.exit(0)

    print("WEBHOOK_CONFIGURED: no")
    updates = call("getUpdates", {"timeout": 0, "limit": 20})
    chats = []
    for update in updates or []:
        message = update.get("message") or update.get("edited_message")
        if message and message.get("chat", {}).get("type") == "private":
            chat_id = message["chat"].get("id")
            if chat_id is not None and chat_id not in chats:
                chats.append(chat_id)

    if chats:
        print("PRIVATE_CHAT_IDS_FOUND:", len(chats))
        for chat_id in chats:
            print("PRIVATE_CHAT_ID:", chat_id)
        print("UPDATE_CHECK: received private chat message(s)")
    else:
        print("PRIVATE_CHAT_IDS_FOUND: 0")
        print("UPDATE_CHECK: no private message update was available")
        print("NEXT_STEP: send one more short message to the bot and rerun this test")

except Exception as exc:
    print("CONNECTION_TEST_FAILED:", str(exc))
    sys.exit(1)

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
    response = session.get(
        f"{BASE}/{method}",
        params=params or {},
        timeout=35
    )
    response.raise_for_status()
    data = response.json()
    if not data.get("ok"):
        raise RuntimeError(
            f"{method} failed: {data.get('description', 'unknown API error')}"
        )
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
    print("WAITING_FOR_UPDATES_SECONDS: 20")
    updates = call("getUpdates", {"timeout": 20, "limit": 100})

    private_messages = 0
    callbacks = 0
    other_updates = 0
    update_types = {}
    chat_types = {}
    sender_kinds = {}

    for update in updates or []:
        keys = [key for key in update.keys() if key != "update_id"]
        update_type = ",".join(sorted(keys)) if keys else "unknown"
        update_types[update_type] = update_types.get(update_type, 0) + 1

        message = update.get("message") or update.get("edited_message")
        callback = update.get("callback_query")

        if message:
            chat_type = (message.get("chat") or {}).get("type", "unknown")
            chat_types[chat_type] = chat_types.get(chat_type, 0) + 1
            sender = message.get("from") or {}
            sender_kind = "bot" if sender.get("is_bot") else "human_or_unknown"
            sender_kinds[sender_kind] = sender_kinds.get(sender_kind, 0) + 1

        if message and (message.get("chat") or {}).get("type") == "private":
            private_messages += 1
        elif callback:
            callbacks += 1
        else:
            other_updates += 1

    print("TOTAL_UPDATES_RECEIVED:", len(updates or []))
    print("PRIVATE_MESSAGES_RECEIVED:", private_messages)
    print("CALLBACK_QUERIES_RECEIVED:", callbacks)
    print("OTHER_UPDATES_RECEIVED:", other_updates)
    print("UPDATE_TYPES_START")
    for update_type, count in sorted(update_types.items()):
        print(f"{update_type}: {count}")
    print("UPDATE_TYPES_END")
    print("CHAT_TYPES_START")
    for chat_type, count in sorted(chat_types.items()):
        print(f"{chat_type}: {count}")
    print("CHAT_TYPES_END")
    print("SENDER_KINDS_START")
    for sender_kind, count in sorted(sender_kinds.items()):
        print(f"{sender_kind}: {count}")
    print("SENDER_KINDS_END")

    if not updates:
        print("UPDATE_CHECK: Bale API returned an empty update list.")
    else:
        print("UPDATE_CHECK: update types counted; no IDs, message text, or private details printed.")

except Exception as exc:
    print("CONNECTION_TEST_FAILED:", str(exc))
    sys.exit(1)

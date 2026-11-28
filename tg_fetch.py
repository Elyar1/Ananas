import os, sys, json, time, asyncio, requests
from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.errors import FloodWaitError

TOKEN = os.environ["TG_BOT_TOKEN"]
OWNER = os.environ["TG_OWNER_ID"]
API_ID = int(os.environ["TG_API_ID"])
API_HASH = os.environ["TG_API_HASH"]
MSG_ID = int(sys.argv[1])
COVER_ID = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].strip() else None
CACHE = ".tg_session"  # فقط روی ران‌نر؛ کامیت نمی‌شه و بعد از ران از بین می‌ره


def notify(text):
    try:
        requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                      data={"chat_id": OWNER, "text": text[:4000]}, timeout=20)
    except Exception:
        print("notify failed")


def load_session():
    # اولویت: سشنی که همین ران ساخته شده، بعد Secret به اسم TG_SESSION، بعد خالی
    if os.path.exists(CACHE):
        with open(CACHE, encoding="utf-8") as fh:
            s = fh.read().strip()
        if s:
            return s
    return os.environ.get("TG_SESSION", "").strip()


async def main():
    client = TelegramClient(StringSession(load_session()), API_ID, API_HASH)
    stage = "login"
    try:
        await client.connect()
        if not await client.is_user_authorized():
            # سشن خالی یا باطل: تنها حالتی که لاگین تازه با توکن بات فرستاده می‌شه
            await client.start(bot_token=TOKEN)
        # سشن (اگه تازه ساخته شده) برای پروسه‌های بعدیِ همین ران ذخیره می‌شه
        with open(CACHE, "w", encoding="utf-8") as fh:
            fh.write(client.session.save())

        stage = "fetch message"
        msg = await client.get_messages(None, ids=MSG_ID)
        if not msg or not msg.media:
            print("stage failed: no message")
            notify(f"❌ پیام {MSG_ID} یا ویدیوش پیدا نشد.")
            sys.exit(1)

        stage = "download"
        t0 = time.time()
        path = await client.download_media(msg, file=f"dl_{MSG_ID}")
        meta = {"path": path, "caption": msg.message or "",
                "size": os.path.getsize(path), "secs": round(time.time() - t0)}

        if COVER_ID is not None:
            stage = "cover"
            try:
                cmsg = await client.get_messages(None, ids=COVER_ID)
                if cmsg and cmsg.media:
                    meta["cover"] = await client.download_media(cmsg, file=f"cv_{COVER_ID}")
            except Exception:
                print("stage failed: cover")  # ویدیو بدون کاور ادامه پیدا می‌کنه

        with open(f"meta_{MSG_ID}.json", "w", encoding="utf-8") as fh:
            json.dump(meta, fh, ensure_ascii=False)
        print("stage: download ok")
    except SystemExit:
        raise
    except FloodWaitError as e:
        print("stage failed:", stage, "(flood wait)")
        mins = max(1, round(e.seconds / 60))
        notify(f"⏳ تلگرام موقتاً لاگین بات رو محدود کرده (مرحله‌ی «{stage}»، پیام {MSG_ID}). "
               f"حدود {mins} دقیقه صبر کن و دوباره بفرست. تا اون موقع /go نزن.")
        sys.exit(1)
    except Exception as e:
        print("stage failed:", stage)
        notify(f"❌ خطا در مرحله‌ی «{stage}» (پیام {MSG_ID}): {type(e).__name__}: {str(e)[:300]}")
        sys.exit(1)
    finally:
        await client.disconnect()


asyncio.run(main())

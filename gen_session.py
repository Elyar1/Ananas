import os, time, asyncio, requests
from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.errors import FloodWaitError

TOKEN = os.environ["TG_BOT_TOKEN"]
OWNER = os.environ["TG_OWNER_ID"]
API_ID = int(os.environ["TG_API_ID"])
API_HASH = os.environ["TG_API_HASH"]
API = f"https://api.telegram.org/bot{TOKEN}"


def send(text, tries=6):
    # خطای موقتی شبکه (ConnectionError) باعث گم شدن سشن نشه: چند بار دوباره تلاش
    for i in range(tries):
        try:
            r = requests.post(API + "/sendMessage", data={"chat_id": OWNER, "text": text}, timeout=20)
            if r.ok:
                return True
        except requests.exceptions.RequestException:
            pass
        time.sleep(3 * (i + 1))
    return False


async def main():
    client = TelegramClient(StringSession(), API_ID, API_HASH)
    try:
        await client.start(bot_token=TOKEN)
        s = client.session.save()
        # رشته‌ی سشن فقط به چت خصوصی مالک می‌ره؛ هرگز توی لاگ چاپ نمی‌شه
        if send(s):
            send("🔑 پیام قبلی همون سشنه. نگهش دار، کپی کن، توی GitHub Secret به اسم TG_SESSION بذار و بعدش هر دو پیام رو پاک کن.")
            print("session sent to owner chat")
        else:
            print("send failed")
            send("❌ سشن ساخته شد ولی ارسالش به تلگرام نشد. workflow رو دوباره اجرا کن.")
    except FloodWaitError as e:
        print("flood wait")
        send(f"⏳ تلگرام لاگین بات رو محدود کرده؛ حدود {max(1, round(e.seconds / 60))} دقیقه صبر کن و دوباره اجرا کن.")
    except Exception as e:
        print("failed:", type(e).__name__)
        send(f"❌ ساخت سشن ناموفق: {type(e).__name__}")
    finally:
        await client.disconnect()


asyncio.run(main())

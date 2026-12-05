# آزمایش اجرای اپ آپارات توی شبیه‌ساز اندروید (مرحله‌ی ۱ و ۲). خروجی‌ها فقط به تلگرامِ مالک می‌رن.
# ریپو پابلیکه: توی لاگ فقط اسم مرحله چاپ می‌شه، نه محتوای صفحه یا خروجی adb.
import os, sys, glob, time, shutil, zipfile, subprocess, requests

TOKEN = os.environ["TG_BOT_TOKEN"]
OWNER = os.environ["TG_OWNER_ID"]
MSG = os.environ.get("MSG_ID", "0")
PKG = "com.aparat"
API = f"https://api.telegram.org/bot{TOKEN}"


def say(text):
    try:
        requests.post(f"{API}/sendMessage", data={"chat_id": OWNER, "text": text[:4000]}, timeout=30)
    except Exception:
        print("notify failed")


def send_file(path, kind, caption=""):
    try:
        with open(path, "rb") as fh:
            requests.post(f"{API}/send{kind}", data={"chat_id": OWNER, "caption": caption[:900]},
                          files={kind.lower(): fh}, timeout=120)
    except Exception:
        print("send file failed")


def adb(*args, timeout=120):
    r = subprocess.run(["adb", *args], capture_output=True, text=True, timeout=timeout)
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()


def shot(name, caption):
    with open(name, "wb") as fh:
        subprocess.run(["adb", "exec-out", "screencap", "-p"], stdout=fh, timeout=60)
    send_file(name, "Photo", caption)


def find_apk():
    cands = [p for p in glob.glob(f"dl_{MSG}*") if not p.endswith(".json")]
    if not cands:
        return None
    return cands[0]


def main():
    print("stage: start")
    _, abis = adb("shell", "getprop", "ro.product.cpu.abilist")
    _, rel = adb("shell", "getprop", "ro.build.version.release")
    src = find_apk()
    if not src:
        say("❌ فایل APK دانلود نشد (dl_* پیدا نشد).")
        sys.exit(1)
    size_mb = round(os.path.getsize(src) / 1048576, 1)
    say(f"🧪 شبیه‌ساز بالا اومد ({os.environ.get('IMG', '?')}).\nاندروید {rel}، ABI شبیه‌ساز: {abis}\nفایل: {os.path.basename(src)} ({size_mb} MB)")

    # تک‌APK یا بسته‌ی چندتکه (apks/xapk/apkm: زیپ شامل چند apk)
    apks = [src]
    try:
        with zipfile.ZipFile(src) as z:
            names = z.namelist()
            if "AndroidManifest.xml" in names:
                # tg_fetch ممکنه پسوند .bin بده؛ adb فقط فایل با پسوند .apk رو نصب می‌کنه
                shutil.copy(src, "app.apk")
                apks = ["app.apk"]
            else:
                os.makedirs("splits", exist_ok=True)
                apks = []
                for n in names:
                    if n.lower().endswith(".apk"):
                        z.extract(n, "splits")
                        apks.append(os.path.join("splits", n))
                if not apks:
                    say("❌ داخل فایل هیچ apk پیدا نشد.")
                    sys.exit(1)
    except zipfile.BadZipFile:
        say("❌ فایل زیپ/APK معتبر نیست.")
        sys.exit(1)

    print("stage: install")
    if len(apks) == 1:
        code, out = adb("install", "-r", "-g", apks[0], timeout=300)
    else:
        code, out = adb("install-multiple", "-r", "-g", *apks, timeout=300)
    if code != 0 or "Success" not in out:
        say("❌ نصب ناموفق بود:\n" + out[-600:])
        sys.exit(1)
    say(f"✅ نصب شد ({len(apks)} فایل).")

    print("stage: launch")
    adb("shell", "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", "1")
    time.sleep(20)
    _, pid = adb("shell", "pidof", PKG)
    shot("s1.png", "۲۰ ثانیه بعد از باز کردن اپ" + ("" if pid else " (پروسه‌ی اپ زنده نیست!)"))
    time.sleep(40)
    _, pid2 = adb("shell", "pidof", PKG)
    shot("s2.png", "۶۰ ثانیه بعد" + ("" if pid2 else " (پروسه‌ی اپ زنده نیست!)"))

    print("stage: dump")
    adb("shell", "uiautomator", "dump", "/sdcard/ui.xml")
    adb("pull", "/sdcard/ui.xml", "ui.xml")
    if os.path.exists("ui.xml"):
        send_file("ui.xml", "Document", "ساختار صفحه (uiautomator)؛ برای نوشتن مرحله‌ی لاگین لازمه")

    _, log = adb("logcat", "-d", "-t", "3000")
    bad = [l for l in log.splitlines()
           if any(k in l for k in ("FATAL EXCEPTION", "UnsatisfiedLinkError", "SIGSEGV", "has died"))]
    say(("⚠️ خطاهای logcat:\n" + "\n".join(bad[-8:])) if bad else "logcat: خطای کرش واضحی نبود.")
    say(f"پایان آزمایش. اپ بعد از ۶۰ ثانیه {'زنده بود' if pid2 else 'مرده بود'}.")
    print("stage: done")


try:
    main()
except SystemExit:
    raise
except Exception as e:
    print("stage failed:", type(e).__name__)
    say(f"❌ خطا توی emu_test.py: {type(e).__name__}: {str(e)[:300]}")
    sys.exit(1)

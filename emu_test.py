# آزمایش اجرای اپ آپارات توی شبیه‌ساز اندروید (مرحله‌ی ۱ و ۲). خروجی‌ها فقط به تلگرامِ مالک می‌رن.
# ریپو پابلیکه: توی لاگ فقط اسم مرحله چاپ می‌شه، نه محتوای صفحه یا خروجی adb.
import os, re, sys, glob, time, base64, hashlib, shutil, zipfile, subprocess, requests
import xml.etree.ElementTree as ET
import functools

print = functools.partial(print, flush=True)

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


STATUS = {"id": None}


def progress(text):
    # یک پیام وضعیت که جاش ویرایش می‌شه (پیام تازه نمی‌سازه)
    try:
        if STATUS["id"] is None:
            r = requests.post(f"{API}/sendMessage", data={"chat_id": OWNER, "text": text[:4000]}, timeout=30)
            STATUS["id"] = r.json()["result"]["message_id"]
        else:
            requests.post(f"{API}/editMessageText",
                          data={"chat_id": OWNER, "message_id": STATUS["id"], "text": text[:4000]}, timeout=30)
    except Exception:
        print("progress failed")


# حالت ساکت: فقط یک پیام خلاصه + یک اسکرین‌شات پایانی. با DEBUG=1 همه‌ی مرحله‌ها هم می‌رسن.
DEBUG = os.environ.get("DEBUG") == "1"
NOTES = []


def note(t):
    NOTES.append(t)


def say_dbg(t):
    if DEBUG:
        say(t)


def send_file(path, kind, caption=""):
    try:
        with open(path, "rb") as fh:
            requests.post(f"{API}/send{kind}", data={"chat_id": OWNER, "caption": caption[:900]},
                          files={kind.lower(): fh}, timeout=120)
    except Exception:
        print("send file failed")


def adb(*args, timeout=120):
    # تایم‌اوت adb نباید کل اجرا رو بکشه (شبیه‌ساز زیر بار گاهی دیر جواب می‌ده)
    try:
        r = subprocess.run(["adb", *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        print("adb timeout:", args[:2])
        return 124, "adb timeout"
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()


def shot(name, caption):
    try:
        with open(name, "wb") as fh:
            subprocess.run(["adb", "exec-out", "screencap", "-p"], stdout=fh, timeout=60)
    except subprocess.TimeoutExpired:
        print("screencap timeout")
        return
    send_file(name, "Photo", caption)


def find_apk():
    cands = [p for p in glob.glob(f"dl_{MSG}*") if not p.endswith(".json")]
    if not cands:
        return None
    return cands[0]


# گام‌های کنترل از راه دور (جداشده با ;): wait:N | shot:اسم | dump:اسم | back | tap-d:متن یا توضیح دسترس‌پذیری
# | tap-xy:x,y | text:متن لاتین | key:ENTER. پیش‌فرض: بازدید همه‌ی تب‌های اپ (شناسایی).
# لاگین یک بار برای کل دسته
LOGIN_STEPS = ("wait:3;tap-xy:254,202;wait:4;"
               "tap-d:ورود یا ثبت نام در آپارات;wait:6;"
               "type-edit:0:LOGIN_USER;wait:1;"
               "tap-d:ثبت و ادامه;wait:5;"
               "tap-opt:ورود با رمز عبور;wait:3;"
               "type-edit:0:APARAT_PASS;wait:1;"
               "tap-d:ورود به آپارات;wait:10")
# مسیر یک شورتس؛ ویدیو قبلاً تنها توی گالری شبیه‌ساز گذاشته شده
VIDEO_STEPS = ("tap-opt:خانه;wait:3;tap-xy:254,202;wait:5;"
               "tap-opt:ویدیو کوتاه;tap-xy:554,2240;wait:4;"
               "tap-xy:926,1980;wait:6;"
               "tap-first-video;wait:6;"
               "tap-d:افزودن جزییات;wait:5;"
               "kbd-setup;wait:2;"
               "type-edit:0:SHORTS_CAPTION;wait:2;"
               "dry?shotf:before;"
               "tap-pub:انتشار ویدیو;wait:4")


def ui_nodes():
    adb("shell", "uiautomator", "dump", "/sdcard/u.xml")
    adb("pull", "/sdcard/u.xml", "u.xml")
    return list(ET.parse("u.xml").getroot().iter("node"))


def esc(text):
    # adb shell رشته رو به شل دستگاه می‌ده: هر نویسه‌ی غیرحرف/عدد با بک‌اسلش محافظت می‌شه
    out = []
    for ch in text:
        if ch.isascii() and ch.isalnum():
            out.append(ch)
        elif ch == " ":
            out.append("%s")
        else:
            out.append("\\" + ch)
    return "".join(out)


# هیچ‌وقت روی دکمه‌های درخواست کد نزن (پیامک، ایمیل، تماس): کد واقعی برای صاحب حساب فرستاده می‌شه
FORBIDDEN = ("دریافت کد", "پیامک", "تماس تلفنی")


def norm(t):
    # ک/ك و ی/ي عربی و فارسی، نیم‌فاصله و فاصله‌ی اضافه رو یکسان می‌کنه
    t = (t or "").replace("ك", "ک").replace("ي", "ی").replace("ئ", "ی").replace("ؤ", "و")
    t = t.replace("أ", "ا").replace("إ", "ا").replace("ة", "ه").replace("\u200c", " ")
    return " ".join(t.split())


def bad(n):
    for x in n.iter():
        t = (x.attrib.get("text") or "") + " " + (x.attrib.get("content-desc") or "")
        if any(f in t for f in FORBIDDEN):
            return True
    return False


def find_node(arg):
    # arg می‌تونه چند گزینه با | باشه؛ اول تطبیق کامل، بعد شامل‌بودن.
    # گره‌های ممنوع کنار گذاشته می‌شن؛ بین بقیه، گره‌ی قابل‌لمس (خودش یا والدش) اولویت داره،
    # وگرنه آخرین تطبیق (دکمه‌ها زیر عنوان‌ها هستن)
    ui_nodes()  # dump تازه و ذخیره در u.xml
    tree = ET.parse("u.xml").getroot()
    parent = {}
    for p_ in tree.iter():
        for c_ in p_:
            parent[c_] = p_

    def clickable(n):
        cur = n
        while cur is not None:
            if cur.attrib.get("clickable") == "true":
                return cur
            cur = parent.get(cur)
        return None

    def hit(n, alt, exact):
        t, d = norm(n.attrib.get("text")), norm(n.attrib.get("content-desc"))
        alt = norm(alt)
        return alt in (t, d) if exact else (alt in t or alt in d)

    for alt in [x.strip() for x in arg.split("|") if x.strip()]:
        for exact in (True, False):
            ms = [n for n in tree.iter("node") if hit(n, alt, exact) and not bad(n)]
            if not ms:
                continue
            for n in ms:
                c = clickable(n)
                if c is not None and not bad(c):
                    return c
            return ms[-1]
    return None


def center(bounds):
    import re
    a = [int(x) for x in re.findall(r"\d+", bounds)]
    return (a[0] + a[2]) // 2, (a[1] + a[3]) // 2


# کپشن ثابت شورتس (توضیحات اپ، حداکثر ۶۰۰ حرف). آیدی یا لینک شخصی توش نیست، پس توی ریپو بمونه مشکلی نداره
SHORTS_CAPTION = os.environ.get("SHORTS_CAPTION") or "جهت دیدن ویدیو های بیشتر کانال مارو دنبال کنید"
ADBKB_URL = os.environ.get("ADBKB_URL", "https://github.com/senzhk/ADBKeyBoard/raw/master/ADBKeyboard.apk")


IME = "com.android.adbkeyboard/.AdbIME"


KBD_DONE = {"v": False}


def kbd_setup():
    # کیبورد ADB فقط بعد از لاگین نصب می‌شه؛ یک بار برای کل اجرا
    if KBD_DONE["v"]:
        return
    KBD_DONE["v"] = True
    try:
        r = requests.get(ADBKB_URL, timeout=90)
        r.raise_for_status()
        open("adbkb.apk", "wb").write(r.content)
    except Exception as e:
        note(f"⚠️ دانلود کیبورد ADB ناموفق ({type(e).__name__})")
        return
    say_dbg("sha256 کیبورد ADB: " + hashlib.sha256(r.content).hexdigest())
    code, out = adb("install", "-r", "adbkb.apk", timeout=120)
    time.sleep(4)  # بعد از نصب، سیستم باید کیبورد رو بشناسه
    _, o1 = adb("shell", "ime", "enable", IME)
    _, o2 = adb("shell", "ime", "set", IME)
    _, lst = adb("shell", "ime", "list", "-s")
    if IME not in lst:
        # راه قدیمی: مستقیم از تنظیمات امن
        _, cur = adb("shell", "settings", "get", "secure", "enabled_input_methods")
        cur = cur.strip()
        new = (cur + ":" if cur and cur != "null" else "") + IME
        adb("shell", "settings", "put", "secure", "enabled_input_methods", new)
        adb("shell", "settings", "put", "secure", "default_input_method", IME)
        _, lst = adb("shell", "ime", "list", "-s")
    if IME in lst:
        note("⌨️ کیبورد ADB فعال شد")
    else:
        note(f"⚠️ کیبورد ADB فعال نشد (نصب {'ok' if code == 0 else 'ناموفق'}): {(o1 + ' | ' + o2)[:150]}")


def field_text():
    return " ".join(norm(n.attrib.get("text")) for n in ui_nodes() if n.attrib.get("class", "").endswith("EditText"))


def type_unicode(val):
    # ۱) کیبورد ADB (broadcast base64)؛ ۲) کلیپ‌بورد + KEYCODE_PASTE. هر بار با dump چک می‌شه متن واقعاً نشسته.
    b64 = base64.b64encode(val.encode("utf-8")).decode()
    adb("shell", "am", "broadcast", "-a", "ADB_INPUT_B64", "--es", "msg", b64)
    time.sleep(2)
    if norm(val) in field_text():
        return "کیبورد ADB"
    code, out = adb("shell", "cmd", "clipboard", "set-text", val)
    adb("shell", "input", "keyevent", "KEYCODE_PASTE")
    time.sleep(2)
    if norm(val) in field_text():
        return "کلیپ‌بورد"
    note(f"⚠️ تایپ فارسی جواب نداد؛ کلیپ‌بورد هم نه ({out[:60]})")
    return None


def run_steps(steps):
    for raw in [x.strip() for x in steps.split(";") if x.strip()]:
        if raw.startswith("pub?"):
            # فقط وقتی انتشار واقعی (PUBLISH=1) فعاله اجرا می‌شه
            if os.environ.get("PUBLISH") != "1":
                continue
            raw = raw[4:]
        elif raw.startswith("dry?"):
            # فقط توی آزمایش بدون انتشار
            if os.environ.get("PUBLISH") == "1":
                continue
            raw = raw[4:]
        cmd, _, arg = raw.partition(":")
        print("step:", cmd)
        if cmd == "wait":
            time.sleep(float(arg or 2))
        elif cmd == "shot":
            if DEBUG:
                shot(f"x_{arg}.png", arg)
        elif cmd == "shotf":
            shot(f"x_{arg}.png", arg)
        elif cmd == "dump":
            if DEBUG:
                ui_nodes()
                send_file("u.xml", "Document", f"dump: {arg}")
        elif cmd == "back":
            adb("shell", "input", "keyevent", "KEYCODE_BACK")
        elif cmd == "key":
            adb("shell", "input", "keyevent", "KEYCODE_" + arg.upper())
        elif cmd == "tap-xy":
            x, y = arg.split(",")
            adb("shell", "input", "tap", x.strip(), y.strip())
        elif cmd in ("tap-d", "tap-opt"):
            n = find_node(arg)
            if n is not None:
                x, y = center(n.attrib["bounds"])
                adb("shell", "input", "tap", str(x), str(y))
            elif cmd == "tap-d":
                note(f"⚠️ «{arg}» توی صفحه پیدا نشد")
        elif cmd == "type-edit":
            # type-edit:شماره‌ی_فیلد:اسم_متغیر_محیطی  (مقدار هیچ‌جا چاپ نمی‌شه)
            idx, _, var = arg.partition(":")
            val = os.environ.get(var, "")
            edits = [n for n in ui_nodes() if n.attrib.get("class", "").endswith("EditText")]
            if not val or len(edits) <= int(idx):
                note(f"⚠️ فیلد متنی {idx} یا مقدار {var} پیدا نشد (فیلدها: {len(edits)})")
                continue
            x, y = center(edits[int(idx)].attrib["bounds"])
            adb("shell", "input", "tap", str(x), str(y))
            time.sleep(1)
            if val.isascii():
                adb("shell", "input", "text", esc(val))
            else:
                # input text فقط ASCII می‌فهمه؛ برای فارسی type_unicode
                how = type_unicode(val)
                if how:
                    note(f"✍️ توضیحات فارسی تایپ شد ({how})")
        elif cmd == "kbd-setup":
            kbd_setup()
        elif cmd == "tap-pub":
            if os.environ.get("PUBLISH") == "1":
                n = find_node(arg)
                if n is not None:
                    x, y = center(n.attrib["bounds"])
                    adb("shell", "input", "tap", str(x), str(y))
                else:
                    note(f"⚠️ «{arg}» توی صفحه پیدا نشد")
            else:
                note("آزمایش بدون انتشار: دکمه‌ی انتشار زده نشد. برای انتشار واقعی، ویدیو رو با کپشن emupub بفرست.")
        elif cmd == "tap-first-video":
            # گالری اپ: سلول‌های قابل‌لمس تقریباً مربعی زیر هدر؛ اولی = بالاترین و راست‌ترین (راست‌به‌چپ)
            cells = []
            for n in ui_nodes():
                if n.attrib.get("clickable") != "true":
                    continue
                a = [int(x) for x in re.findall(r"\d+", n.attrib.get("bounds", "0"))]
                if len(a) == 4 and 200 <= a[2] - a[0] <= 450 and abs((a[2] - a[0]) - (a[3] - a[1])) <= 20 and a[1] >= 296:
                    cells.append((a[1], -a[0], a))
            if cells:
                cells.sort()
                a = cells[0][2]
                adb("shell", "input", "tap", str((a[0] + a[2]) // 2), str((a[1] + a[3]) // 2))
            else:
                note("⚠️ ویدیویی توی گالری اپ پیدا نشد")
        elif cmd == "text":
            adb("shell", "input", "text", arg.replace(" ", "%s"))
        else:
            note(f"⚠️ گام ناشناخته: {raw}")


def tx_total():
    # مجموع بایت‌های ارسالی همه‌ی رابط‌های شبکه‌ی شبیه‌ساز (غیر از lo)
    _, t = adb("shell", "cat", "/proc/net/dev")
    total = 0
    for line in t.splitlines()[2:]:
        name, _, rest = line.partition(":")
        f = rest.split()
        if name.strip() == "lo" or len(f) < 9:
            continue
        try:
            total += int(f[8])
        except ValueError:
            pass
    return total


DBG = "dbg"
MAX_RETRY = 3


def dbg_sample(tag):
    # یک نمونه‌ی عیب‌یابی: اسکرین‌شات، ساختار صفحه و پردازنده‌های پرمصرف (همه توی یک zip می‌رن، نه پیام جدا)
    os.makedirs(DBG, exist_ok=True)
    try:
        with open(f"{DBG}/{tag}.png", "wb") as fh:
            subprocess.run(["adb", "exec-out", "screencap", "-p"], stdout=fh, timeout=40)
    except Exception:
        pass
    adb("shell", "uiautomator", "dump", "/sdcard/d.xml", timeout=40)
    adb("pull", "/sdcard/d.xml", f"{DBG}/{tag}.xml", timeout=40)
    _, top = adb("shell", "top", "-b", "-n", "1", "-m", "10", timeout=40)
    open(f"{DBG}/{tag}_top.txt", "w", encoding="utf-8").write(top)


def dbg_network():
    _, c = adb("shell", "dumpsys", "connectivity", timeout=40)
    keep = [l.strip() for l in c.splitlines() if any(k in l for k in ("NetworkAgentInfo", "VALIDATED", "transports", "METERED"))]
    os.makedirs(DBG, exist_ok=True)
    open(f"{DBG}/network.txt", "w", encoding="utf-8").write("\n".join(keep[:60]))


FA2EN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٫", "0123456789.")


def upload_state():
    # از ساختار صفحه‌ی کانال: روی سلول ویدیو یا درصد پیشرفت هست (%۳۱.۰)، یا «خطای بارگذاری»، یا هیچ‌کدوم
    pct = None
    for n in ui_nodes():
        t = norm(n.attrib.get("text"))
        if "خطای بارگذاری" in t:
            return "error", None
        m = re.fullmatch(r"[%٪]\s*([0-9۰-۹.٫]+)|([0-9۰-۹.٫]+)\s*[%٪]", t)
        if m:
            try:
                pct = float((m.group(1) or m.group(2)).translate(FA2EN))
            except ValueError:
                pass
    return ("progress", pct) if pct is not None else ("none", None)


def dbg_logcat():
    _, pid = adb("shell", "pidof", PKG, timeout=20)
    cmd = ["logcat", "-d", "-t", "800", "*:W"]
    if pid.strip().split():
        cmd = ["logcat", "-d", "--pid", pid.strip().split()[0], "-t", "800", "*:W"]
    _, out = adb("shell", *cmd, timeout=40)
    os.makedirs(DBG, exist_ok=True)
    open(f"{DBG}/logcat_app.txt", "w", encoding="utf-8").write(out[-60000:])


def error_menu_point():
    # دکمه‌ی ⋮ همون سلولی که «خطای بارگذاری» داره (هیچ‌وقت سلول ویدیوهای منتشرشده رو انتخاب نمی‌کنه)
    nodes = ui_nodes()

    def box(n):
        return [int(x) for x in re.findall(r"\d+", n.attrib.get("bounds", "0"))]

    errs = [n for n in nodes if "خطای بارگذاری" in norm(n.attrib.get("text"))]
    if not errs:
        return None
    e = box(errs[0])
    cx, cy = (e[0] + e[2]) // 2, (e[1] + e[3]) // 2
    cells = [box(n) for n in nodes
             if n.attrib.get("clickable") == "true" and len(box(n)) == 4
             and 250 <= box(n)[2] - box(n)[0] <= 450 and box(n)[3] - box(n)[1] >= 400
             and box(n)[0] <= cx <= box(n)[2] and box(n)[1] <= cy <= box(n)[3]]
    if not cells:
        return None
    c = cells[0]
    for n in nodes:
        b = box(n)
        if n.attrib.get("clickable") == "true" and n.attrib.get("class", "").endswith("ImageView") and len(b) == 4:
            mx, my = (b[0] + b[2]) // 2, (b[1] + b[3]) // 2
            if c[0] <= mx <= c[2] + 40 and c[1] - 40 <= my <= c[1] + 140:
                return mx, my
    return None


def retry_upload(first):
    # مثل کاری که خود صاحب کانال می‌کنه: ⋮ کنار سلول خطادار ← «تلاش مجدد»
    pt = error_menu_point()
    if not pt:
        return False
    adb("shell", "input", "tap", str(pt[0]), str(pt[1]))
    time.sleep(2)
    if first:
        dbg_sample("menu")  # برای فهمیدن برچسب‌های منو (حذف، تلاش مجدد)
    n = find_node("تلاش مجدد|تلاش دوباره")
    if n is None:
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
        return False
    x, y = center(n.attrib["bounds"])
    adb("shell", "input", "tap", str(x), str(y))
    time.sleep(3)
    return True


def wait_upload(size, label="", collect=False):
    # پایش با ساختار صفحه (درصد پیشرفت/خطا) و ترافیک شبکه.
    # برمی‌گردونه (موفق؟، بایت فرستاده‌شده، دلیل، نوع) که نوع یکی از ok / error / other است
    timeout = max(900, (size / 1048576) * 40)
    t0 = time.time()
    base = last = tx_total()
    quiet = none_after = 0
    seen = False
    best, best_t = -1.0, t0
    sent = tick = 0
    if collect:
        dbg_network()
        dbg_sample("t000")
    while time.time() - t0 < timeout:
        time.sleep(10)
        tick += 1
        el = int(time.time() - t0)
        cur = tx_total()
        sent, delta, last = cur - base, cur - last, cur
        if collect:
            with open(f"{DBG}/tx.csv", "a", encoding="utf-8") as fh:
                fh.write(f"{el},{sent},{delta}\n")
            if tick % 6 == 0:
                dbg_sample(f"t{el:03d}")
        if tick % 2 == 0:  # هر ~۲۰ ثانیه وضعیت صفحه
            st, pct = upload_state()
            print("upload", el, st, pct, sent)
            if st == "error":
                if collect:
                    dbg_logcat()
                return False, sent, "اپ «خطای بارگذاری» نشون داد", "error"
            if st == "progress":
                seen, none_after = True, 0
                if pct > best:
                    best, best_t = pct, time.time()
                if tick % 6 == 0:
                    progress(f"⏳ {label}: {pct:g}٪ (ارسال‌شده {round(sent / 1048576, 1)} MB)")
                if time.time() - best_t > 300:
                    if collect:
                        dbg_logcat()
                    return False, sent, f"پیشرفت ۵ دقیقه روی {best:g}٪ موند", "other"
            elif seen:
                none_after += 1
                if none_after >= 2:
                    return True, sent, "درصد از صفحه رفت", "ok"
            elif el > 240 and sent < 524288:
                if collect:
                    dbg_logcat()
                return False, sent, "تا ۴ دقیقه نه درصدی دیده شد نه ترافیکی", "other"
        if sent >= 0.7 * size and delta < 60000 and time.time() - t0 >= 40:
            quiet += 1
        else:
            quiet = 0
        if quiet >= 3:
            return True, sent, "ترافیک تموم شد", "ok"
    if collect:
        dbg_logcat()
    return False, sent, "زمان مجاز تموم شد", "other"


def compress_video(path):
    # فشرده‌سازی قبل از گذاشتن توی شبیه‌ساز: حداکثر عرض ۷۲۰، H.264 با سقف بیت‌ریت، صدای AAC، moov اول فایل (faststart).
    # اگه ffmpeg نبود یا فایل کوچیک‌تر نشد، همون فایل اصلی می‌ره. COMPRESS=0 خاموشش می‌کنه.
    if os.environ.get("COMPRESS", "1") == "0" or not shutil.which("ffmpeg"):
        note("ℹ️ فشرده‌سازی انجام نشد (ffmpeg نیست یا خاموشه)") if not shutil.which("ffmpeg") else None
        return path
    out = path + ".c.mp4"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", path,
           "-vf", "scale='min(720,iw)':-2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
           "-maxrate", "1500k", "-bufsize", "3000k", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", out]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        note("⚠️ فشرده‌سازی تایم‌اوت شد؛ فایل اصلی استفاده شد")
        return path
    if r.returncode != 0 or not os.path.exists(out):
        note(f"⚠️ فشرده‌سازی ناموفق ({(r.stderr or '')[-120:].strip()}); فایل اصلی استفاده شد")
        return path
    a, b = os.path.getsize(path), os.path.getsize(out)
    if b >= a:
        os.remove(out)
        note(f"ℹ️ فشرده‌سازی کمکی نکرد ({round(a / 1048576, 1)} MB)؛ فایل اصلی")
        return path
    note(f"🗜 فشرده شد: {round(a / 1048576, 1)} ← {round(b / 1048576, 1)} MB")
    return out


def push_video(path, idx):
    # همیشه فقط یک ویدیو توی گالری: قبلی پاک می‌شه، تازه با زمان همین لحظه گذاشته می‌شه، گالری دوباره اسکن می‌شه
    adb("shell", "rm", "-f", "/sdcard/Movies/short*.mp4")
    adb("shell", "mkdir", "-p", "/sdcard/Movies")
    dst = f"/sdcard/Movies/short{idx}.mp4"
    code, _ = adb("push", path, dst, timeout=600)
    adb("shell", "touch", dst)
    adb("shell", "am", "broadcast", "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE", "-d", "file://" + dst)
    adb("shell", "content", "call", "--uri", "content://media/external/file",
        "--method", "scan_volume", "--arg", "external_primary")
    time.sleep(5)
    return code == 0


def relaunch():
    adb("shell", "am", "force-stop", PKG)
    time.sleep(2)
    adb("shell", "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", "1")
    time.sleep(25)


def main():
    print("stage: start")
    _, abis = adb("shell", "getprop", "ro.product.cpu.abilist")
    _, rel = adb("shell", "getprop", "ro.build.version.release")
    src = find_apk()
    if not src:
        say("❌ فایل APK دانلود نشد (dl_* پیدا نشد).")
        sys.exit(1)
    size_mb = round(os.path.getsize(src) / 1048576, 1)
    say_dbg(f"🧪 شبیه‌ساز بالا اومد ({os.environ.get('IMG', '?')}).\nاندروید {rel}، ABI شبیه‌ساز: {abis}\nفایل: {os.path.basename(src)} ({size_mb} MB)")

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
    say_dbg(f"✅ نصب شد ({len(apks)} فایل).")
    # مخاطبین لازم نیست؛ -g همه‌ی مجوزها رو داده بود
    adb("shell", "pm", "revoke", PKG, "android.permission.READ_CONTACTS")

    ids = [x.strip() for x in (os.environ.get("VIDEO_IDS") or os.environ.get("VIDEO_ID") or "").split(",") if x.strip()]
    files = []
    for vid in ids:
        c = [p for p in glob.glob(f"dl_{vid}*") if not p.endswith(".json")]
        files.append(c[0] if c else None)

    pre_pushed = False
    if files and files[0]:
        files[0] = compress_video(files[0])
        pre_pushed = push_video(files[0], 0)
    print("stage: launch")
    adb("shell", "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", "1")
    time.sleep(30)
    _, pid2 = adb("shell", "pidof", PKG)
    if not pid2:
        note("⚠️ پروسه‌ی اپ بعد از ۳۰ ثانیه زنده نبود")

    os.environ["SHORTS_CAPTION"] = SHORTS_CAPTION
    if os.environ.get("STEPS"):
        run_steps(os.environ["STEPS"])  # حالت عیب‌یابی: فقط همین گام‌ها
    else:
        publish = os.environ.get("PUBLISH") == "1"
        print("stage: login")
        run_steps(LOGIN_STEPS)
        progress(f"🔐 لاگین انجام شد؛ شروع آپلود {len(files) if publish else 1} شورتس…")
        done = 0
        work = list(enumerate(files)) if publish else list(enumerate(files))[:1]  # آزمایش بدون انتشار: فقط اولی
        for n, (i, path) in enumerate(work, 1):
            tag = f"{n}/{len(work)}"
            print("stage: video", tag)
            progress(f"⏳ شورتس {tag} در حال آپلود…" + ("\n" + "\n".join(NOTES) if NOTES else ""))
            if not path:
                note(f"⚠️ {tag}: فایل ویدیو دانلود نشده بود")
                continue
            try:
                if n > 1:
                    path = compress_video(path)
                    relaunch()
                if not (n == 1 and pre_pushed) and not push_video(path, i):
                    note(f"⚠️ {tag}: گذاشتن ویدیو توی شبیه‌ساز ناموفق بود")
                    continue
                size = os.path.getsize(path)
                run_steps(VIDEO_STEPS)
                if publish:
                    retries = 0
                    ok, sent, why, kind = wait_upload(size, label=f"شورتس {tag}", collect=(n <= 2))
                    while not ok and kind == "error" and retries < MAX_RETRY:
                        retries += 1
                        if not retry_upload(retries == 1):
                            why += " (منوی «تلاش مجدد» پیدا نشد)"
                            break
                        progress(f"🔁 شورتس {tag}: تلاش مجدد {retries} از {MAX_RETRY}")
                        ok, sent, why, kind = wait_upload(size, label=f"شورتس {tag} (تلاش {retries})", collect=False)
                    mb = round(sent / 1048576, 1)
                    extra = f"، بعد از {retries} تلاش مجدد" if retries else ""
                    note(f"✅ {tag}: آپلود تموم شد ({why}؛ {mb} MB{extra})" if ok else f"⚠️ {tag}: آپلود ناموفق: {why}{extra} ({mb} MB فرستاده شد)")
                    done += 1 if ok else 0
            except Exception as e:
                note(f"⚠️ {tag}: خطا ({type(e).__name__})")
            finally:
                for leftover in {path, path[:-6] if path.endswith(".c.mp4") else path}:
                    try:
                        os.remove(leftover)  # جای دیسک
                    except OSError:
                        pass
        if publish:
            shot("final.png", f"{done} از {len(work)} شورتس آپلود شد")
            if done < len(work) and os.path.isdir(DBG):
                shutil.make_archive("debug", "zip", DBG)
                send_file("debug.zip", "Document", "فایل عیب‌یابی (اسکرین‌شات، ساختار صفحه، پردازنده، ترافیک)")

    _, log = adb("logcat", "-b", "crash", "-d", "-t", "300", timeout=30)
    lines = log.splitlines()
    bad = []
    for i, l in enumerate(lines):
        if "FATAL EXCEPTION" in l:
            bad = lines[i:i + 14]  # آخرین کرش با ردپا
        elif not bad and any(k in l for k in ("UnsatisfiedLinkError", "SIGSEGV")):
            bad = lines[i:i + 6]
    lines_out = ["پایان."] + NOTES
    if bad:
        lines_out.append("⚠️ کرش اپ:\n" + "\n".join(x[-170:] for x in bad))
    say("\n".join(lines_out))
    print("stage: done")


try:
    main()
except SystemExit:
    raise
except Exception as e:
    print("stage failed:", type(e).__name__)
    say("\n".join([f"❌ خطا توی emu_test.py: {type(e).__name__}: {str(e)[:300]}"] + NOTES))
    sys.exit(1)

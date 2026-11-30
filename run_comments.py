# آناناس: بخش کامنت‌ها (نسخه‌ی اول: فقط خواندن و گزارش)
# هیچ لایک، پین یا پاسخی ثبت نمی‌شه. هر چیزی که از صفحه خونده می‌شه فقط به چت مالک در تلگرام می‌رسه؛
# هیچ متنی توی لاگ عمومی چاپ نمی‌شه (ریپو پابلیک است).
import os, re, sys, json, requests
from playwright.sync_api import sync_playwright

TOKEN = os.environ["TG_BOT_TOKEN"]
CHAT = os.environ["TG_OWNER_ID"]
CHANNEL = (os.environ.get("CHANNEL") or "main").strip().lower() or "main"
MODE = (os.environ.get("MODE") or "scan").strip().lower()
API = f"https://api.telegram.org/bot{TOKEN}"
_path = (os.environ.get("COMMENTS_URL") or "").strip()
# مسیر دلخواه فقط داخل /dashboard مجازه (ورودی workflow عمومیه)
URL = "https://www.aparat.com" + (_path if re.fullmatch(r"/dashboard[\w/\-?=&%.]*", _path) else "/dashboard/comments")
DEVICE_RE = re.compile(os.environ.get("DEVICE_PATTERN") or "Linux")


def aparat_creds(ch):
    try:
        sec = {k.upper(): v for k, v in json.loads(os.environ.get("ALL_SECRETS") or "{}").items()}
    except Exception:
        sec = {}
    if ch == "main":
        return (os.environ.get("APARAT_USER") or sec.get("APARAT_USER", "")), (os.environ.get("APARAT_PASS") or sec.get("APARAT_PASS", ""))
    k = ch.upper()
    return sec.get("APARAT_USER_" + k, ""), sec.get("APARAT_PASS_" + k, "")


USER, PASS = aparat_creds(CHANNEL)
PW = None


def notify(text):
    try:
        requests.post(API + "/sendMessage", data={"chat_id": CHAT, "text": text[:4000]}, timeout=20)
    except Exception:
        print("notify failed")


def notify_photo(png, caption):
    try:
        requests.post(API + "/sendPhoto", data={"chat_id": CHAT, "caption": caption[:1000]},
                      files={"photo": ("e.png", png)}, timeout=60)
    except Exception:
        print("notify failed")


def notify_doc(name, text, caption=""):
    try:
        requests.post(API + "/sendDocument", data={"chat_id": CHAT, "caption": caption[:1000]},
                      files={"document": (name, text.encode("utf-8"))}, timeout=60)
    except Exception:
        print("notify failed")


def login(page):
    page.goto("https://www.aparat.com/login?returnUrl=/reactupload", timeout=45000)
    page.locator("input").first.fill(USER)
    page.get_by_role("button", name="ادامه").click()
    page.locator("input[type=password]").fill(PASS, timeout=15000)
    page.keyboard.press("Enter")
    page.wait_for_url("**/reactupload**", timeout=30000)
    page.wait_for_timeout(2000)


def old_device_buttons(pg):
    res = []
    titles = pg.get_by_text(DEVICE_RE)
    for i in range(titles.count()):
        row = titles.nth(i).locator("xpath=ancestor::*[.//button][1]")
        txt = row.inner_text()
        if len(re.findall(r"WebKit", txt)) != 1:
            continue
        if "آنلاین" in txt or "وب دسکتاپ" not in txt:
            continue
        b = row.get_by_role("button", name=re.compile("خروج"))
        if b.count() == 1:
            res.append(b.first)
    return res


def cleanup_devices(ctx):
    """هر اجرا یک دستگاه Linux جدید می‌سازه؛ مثل آپلودر، قدیمی‌ها رو پاک می‌کنیم تا سقف ۱۰ دستگاه پر نشه."""
    pg = ctx.new_page()
    removed = 0
    try:
        pg.goto("https://www.aparat.com/dashboard/settings/devices", timeout=45000)
        pg.wait_for_timeout(3000)
        for _ in range(12):
            btns = old_device_buttons(pg)
            if not btns:
                break
            before = len(btns)
            btns[0].click()
            q = pg.get_by_text(re.compile(r"آیا\s*می.?خواهید")).first
            q.wait_for(timeout=8000)
            dlg = q.locator("xpath=ancestor::*[.//button[contains(., 'انصراف')]][1]")
            dlg.get_by_role("button", name=re.compile(r"^\s*خروج")).click()
            pg.wait_for_timeout(2500)
            if len(old_device_buttons(pg)) >= before:
                raise RuntimeError("بعد از تأیید، ردیف حذف نشد")
            removed += 1
        if removed:
            notify(f"🧹 {removed} دستگاه قدیمی آپارات حذف شد.")
    except Exception as e:
        print("stage failed: devices")
        notify(f"⚠️ پاک‌سازی دستگاه‌ها ناموفق ({type(e).__name__}).")
    finally:
        pg.close()


# ---------------- خواندن صفحه‌ی دیدگاه‌ها ----------------
REPLY_RE = re.compile(r"^\s*پاسخ\s*$")


def reply_btns(page):
    """اولین اجرا با button:text-is('پاسخ') صفر پیدا کرد در حالی که کامنت‌ها توی اسکرین‌شات بودن؛ پس بر اساس متن (هر تگی) می‌گیریم."""
    return page.get_by_text(REPLY_RE)


def cards(page):
    """هر دکمه‌ی «پاسخ» یک کامنت است؛ کارت = بالاترین جد که فقط یک دکمه‌ی «پاسخ» داره."""
    out = []
    btns = reply_btns(page)
    for i in range(btns.count()):
        out.append(btns.nth(i).locator("xpath=ancestor::*[count(.//*[normalize-space(text())='پاسخ'])=1][last()]"))
    return out


def scroll_all(page, rounds=6):
    last = -1
    for _ in range(rounds):
        n = reply_btns(page).count()
        if n == last:
            break
        last = n
        page.mouse.wheel(0, 6000)
        page.wait_for_timeout(1200)


def describe_buttons(card):
    """هر دکمه‌ی داخل کارت: متن، aria-label، title و نوع آیکن. برای نوشتن سلکتورهای لایک و پین."""
    res = []
    bs = card.locator("button")
    for i in range(bs.count()):
        b = bs.nth(i)
        try:
            d = b.evaluate("""e => ({
                text: (e.innerText || '').trim().slice(0, 30),
                aria: e.getAttribute('aria-label') || '',
                title: e.getAttribute('title') || '',
                cls: (e.className && e.className.toString ? e.className.toString() : '').slice(0, 80),
                svg: !!e.querySelector('svg'),
                pressed: e.getAttribute('aria-pressed') || '',
            })""")
        except Exception:
            d = {"text": "?"}
        res.append(d)
    return res


def outline(card):
    """ساختار کارت (برچسب‌ها و کلاس‌ها، متن کوتاه‌شده، بدون مسیر svg) برای دیدن ساختار واقعی صفحه."""
    return card.evaluate("""root => {
        const walk = (e, depth) => {
            if (depth > 9) return '';
            const pad = '  '.repeat(depth);
            let attrs = '';
            for (const a of ['class', 'aria-label', 'title', 'role', 'data-testid', 'href', 'type']) {
                const v = e.getAttribute && e.getAttribute(a);
                if (v) attrs += ' ' + a + '="' + v.slice(0, 70) + '"';
            }
            let own = '';
            for (const n of e.childNodes) if (n.nodeType === 3 && n.textContent.trim()) own += n.textContent.trim().slice(0, 50) + ' ';
            let s = pad + '<' + e.tagName.toLowerCase() + attrs + '>' + (own ? ' ' + own : '') + '\\n';
            if (e.tagName.toLowerCase() === 'svg') return s;
            for (const c of e.children) s += walk(c, depth + 1);
            return s;
        };
        return walk(root, 0);
    }""")


def chips(page):
    """ردیف فیلترها (انتخاب گروهی، منتشر شده، منتظر تأیید، بدون ...): متن هر دکمه‌ی هم‌ردیف «منتشر شده»."""
    try:
        row = page.get_by_text("منتشر شده").first.locator("xpath=ancestor::*[count(.//button)>=3][1]")
        return [re.sub(r"\s+", " ", t).strip() for t in row.locator("button").all_inner_texts()]
    except Exception:
        return []


def parse_card(card):
    try:
        lines = [l.strip() for l in card.inner_text().split("\n") if l.strip()]
    except Exception:
        return None
    return lines


def discover(ctx):
    """صفحه‌ی کامنت‌ها پیدا نشد: لینک‌های داخل داشبورد (آدرس و متن) رو از صفحه‌ی لیست پخش که قبلاً جواب داده می‌خونه."""
    pg = ctx.new_page()
    try:
        pg.goto("https://www.aparat.com/dashboard/myvideos/playlist", timeout=45000)
        pg.wait_for_timeout(4000)
        notify_photo(pg.screenshot(), "📸 صفحه‌ی لیست پخش داشبورد (برای پیدا کردن لینک بخش دیدگاه‌ها)")
        rows = pg.evaluate("""() => {
            const seen = new Set(), out = [];
            for (const a of document.querySelectorAll('a[href]')) {
                const h = a.getAttribute('href') || '';
                if (!/dashboard|comment/i.test(h) && !/دیدگاه|نظر/.test(a.innerText || '')) continue;
                const t = (a.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 40);
                const k = h + '|' + t;
                if (seen.has(k)) continue;
                seen.add(k); out.push(h + '    ' + t);
            }
            return out;
        }""")
        notify_doc("dashboard_links.txt", "\n".join(rows) or "هیچ لینکی پیدا نشد", f"لینک‌های داشبورد ({len(rows)} تا)")
    except Exception as e:
        notify(f"⚠️ پیدا کردن لینک‌های داشبورد ناموفق ({type(e).__name__}).")
    finally:
        pg.close()


def open_comments(browser, state):
    """آدرس /dashboard/comments روی دسکتاپ صفحه‌ی کانالی به اسم dashboard رو باز کرد (۰ کامنت).
    توی گوشی درست باز می‌شه، پس با همون نشست (کوکی‌ها؛ بدون لاگین دوباره و بدون ساختن دستگاه جدید) با ظاهر موبایل امتحان می‌کنیم."""
    dev = PW.devices.get("Pixel 7") or PW.devices["Pixel 5"]
    dev = {k: v for k, v in dev.items() if k != "default_browser_type"}
    attempts = [
        ("اندروید (Pixel)", dict(**dev)),
        ("صفحه‌ی باریک با UA دسکتاپ", dict(viewport={"width": 412, "height": 2400})),
    ]
    for label, kw in attempts:
        c = browser.new_context(storage_state=state, locale="fa-IR", timezone_id="Asia/Tehran", **kw)
        pg = c.new_page()
        try:
            pg.goto(URL, timeout=45000)
            pg.wait_for_timeout(7000)
            scroll_all(pg)
            n = reply_btns(pg).count()
        except Exception as e:
            n = 0
            notify(f"⚠️ [{label}] باز کردن صفحه ناموفق ({type(e).__name__}).")
        notify(f"ℹ️ [{label}] آدرس بعد از باز شدن: {pg.url} | دکمه‌ی «پاسخ»: {n}")
        if n:
            return pg, label
        try:
            notify_photo(pg.screenshot(), f"📸 [{label}] دکمه‌ی «پاسخ» پیدا نشد")
        except Exception:
            pass
        c.close()
    return None, ""


def scan(browser, ctx):
    pg, how = open_comments(browser, ctx.storage_state())
    if pg is None:
        notify("⚠️ با هیچ‌کدوم از حالت‌ها دکمه‌ی «پاسخ» پیدا نشد. لینک‌های داشبورد رو می‌خونم.")
        discover(ctx)
        return
    total_before = reply_btns(pg).count()
    notify_photo(pg.screenshot(), f"📸 صفحه‌ی دیدگاه‌ها بدون فیلتر (حالت: {how}). تعداد دکمه‌ی «پاسخ»: {total_before}")
    ch = chips(pg)
    # فیلتر «بدون ...» (متنش توی عکس بریده شده؛ فرض: «بدون پاسخ»)
    clicked = ""
    try:
        chip = pg.locator("button", has_text=re.compile(r"^\s*بدون")).first
        clicked = re.sub(r"\s+", " ", chip.inner_text()).strip()
        chip.click()
        pg.wait_for_timeout(3000)
        scroll_all(pg)
    except Exception as e:
        notify(f"⚠️ دکمه‌ی فیلتر «بدون ...» پیدا یا کلیک نشد ({type(e).__name__}).")
    cs = cards(pg)
    notify_photo(pg.screenshot(), f"📸 بعد از فیلتر «{clicked}». تعداد کارت: {len(cs)}")
    head = [f"گزارش اسکن کامنت‌ها (کانال {CHANNEL})",
            f"بدون فیلتر: {total_before} دکمه‌ی «پاسخ»",
            f"دکمه‌های فیلتر: {' | '.join(ch) or 'پیدا نشد'}",
            f"فیلتر کلیک‌شده: {clicked or '-'}",
            f"کارت‌ها بعد از فیلتر: {len(cs)}", ""]
    for i, c in enumerate(cs[:5], 1):
        lines = parse_card(c)
        head.append(f"--- کارت {i}: {len(lines or [])} خط")
        head.append(" ⏎ ".join((lines or [])[:8]))
        head.append("دکمه‌ها: " + json.dumps(describe_buttons(c), ensure_ascii=False))
        head.append("")
    notify("\n".join(head)[:3900])
    if cs:
        notify_doc("card_outline.txt", outline(cs[0]), "ساختار اولین کارت (برای نوشتن سلکتورها)")
    pg.close()


def main():
    if not (USER and PASS):
        k = CHANNEL.upper()
        notify(f"❌ برای کانال «{CHANNEL}» یوزر و رمز آپارات پیدا نشد (APARAT_USER_{k} و APARAT_PASS_{k}؛ برای main: APARAT_USER و APARAT_PASS).")
        sys.exit(1)
    if MODE != "scan":
        notify(f"ℹ️ حالت «{MODE}» هنوز ساخته نشده؛ فقط scan فعاله.")
        sys.exit(0)
    global PW
    with sync_playwright() as p:
        PW = p
        browser = p.chromium.launch()
        ctx = browser.new_context(locale="fa-IR", timezone_id="Asia/Tehran", viewport={"width": 1280, "height": 2200})
        pg = ctx.new_page()
        try:
            login(pg)
        except Exception as e:
            print("stage failed: login")
            try:
                notify_photo(pg.screenshot(), f"❌ لاگین آپارات ناموفق (کانال {CHANNEL}): {type(e).__name__}\nاگه ۱۰ دستگاه پر شده، از صفحه‌ی دستگاه‌ها چند تا Linux رو حذف کن.")
            except Exception:
                notify(f"❌ لاگین آپارات ناموفق: {type(e).__name__}")
            sys.exit(1)
        pg.close()
        try:
            scan(browser, ctx)
        except Exception as e:
            print("stage failed: scan")
            notify(f"❌ اسکن کامنت‌ها ناموفق: {type(e).__name__}: {str(e)[:300]}")
            browser.close()
            sys.exit(1)
        cleanup_devices(ctx)
        browser.close()


main()

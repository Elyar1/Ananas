# آناناس: بخش کامنت‌ها. حالت‌ها: scan (فقط خواندن)، run (لایک، پین، پیشنهاد پاسخ)، send (ارسال پاسخ‌های تأییدشده) هر چیزی که از صفحه خونده می‌شه فقط به چت مالک در تلگرام می‌رسه؛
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
import time as _time
T0 = _time.time()


def took():
    return f"⏱ {int(_time.time() - T0)} ثانیه"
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
            try:
                reply_btns(pg).first.wait_for(timeout=15000)  # به‌محض آماده شدن ادامه می‌دیم، نه ۷ ثانیه ثابت
            except Exception:
                pass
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


# ---------------- حالت run و send: لایک، پین، پیشنهاد پاسخ و ارسال بعد از تأیید ----------------
MODEL = os.environ.get("MODEL") or "gemini-3.1-flash-lite"
MODEL2 = os.environ.get("MODEL2") or ""  # جایگزین: اگه MODEL پیدا نشد (۴۰۴) یا سقف روزانه‌اش پر بود (۴۲۹)
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
MSG_ID = (os.environ.get("MSG_ID") or "").strip()
MAX_ITEMS = 10    # حداکثر کامنت برای پیشنهاد پاسخ در هر اجرا؛ بقیه اجرای بعدی
MAX_REPLY = 200   # سقف کاراکتر پاسخ (آپارات ۳۰۰ تا اجازه می‌ده)
ROW = ".comments-page__row"
HEART = "button:has(svg.icon-favorite)"
MORE = ".more-button button"


def shot(pg):
    return pg.screenshot()


def short(t, n):
    t = re.sub(r"\s+", " ", t or "").strip()
    return t if len(t) <= n else t[: n - 1] + "…"


class ModelUnavailable(Exception):
    pass


def gemini_json(system, user, model):
    import time
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    if model.startswith("gemma"):
        body = {"contents": [{"role": "user", "parts": [{"text": system + "\n\n" + user}]}]}
    else:
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.5}}
    r = None
    for attempt in range(4):
        try:
            r = requests.post(url, headers={"x-goog-api-key": GEMINI_KEY}, json=body, timeout=90)
        except requests.exceptions.RequestException:
            r = None
        if (r is None or r.status_code in (500, 502, 503, 504)) and attempt < 3:
            time.sleep((5, 15, 30)[attempt])
            continue
        break
    if r is None:
        raise RuntimeError("به سرور Gemini وصل نشد")
    if r.status_code in (404, 429):
        raise ModelUnavailable(f"{model}: HTTP {r.status_code}")
    r.raise_for_status()
    parts = r.json()["candidates"][0]["content"]["parts"]
    t = "".join(p.get("text", "") for p in parts).strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    m = re.search(r"\{.*\}", t, re.S)
    if not m:
        raise ValueError("JSON پیدا نشد")
    try:
        return json.loads(m.group(0), strict=False)
    except Exception:
        return json.loads(re.sub(r",\s*([}\]])", r"\1", m.group(0)), strict=False)


READ_JS = r"""(sel) => Array.from(document.querySelectorAll(sel)).map((r, i) => {
  const b = r.querySelector('p.body');
  if (!b) return null;
  const tags = Array.from(r.querySelectorAll('.head .label-text')).map(x => x.innerText.replace(/\s+/g, ' ').trim());
  const h = r.querySelector('button svg.icon-favorite');
  let sig = '';
  if (h) {
    const btn = h.closest('button'), p = h.querySelector('path'), cs = p ? getComputedStyle(p) : null;
    sig = [h.getAttribute('class') || '', p ? (p.getAttribute('d') || '').length : 0,
           cs ? cs.fill : '', cs ? cs.stroke : '', getComputedStyle(btn).color].join('|');
  }
  return {i: i, author: tags[0] || '', when: tags[1] || '', body: b.innerText.replace(/\s+/g, ' ').trim(),
          sig: sig, nested: r.querySelectorAll('.comment').length};
}).filter(Boolean)"""


def read_all(pg):
    """همه‌ی ردیف‌های کامنت با یک فراخوانی: نویسنده، متن، زمان، ظاهر قلب و کلید ثابت (هش نویسنده+متن؛ تکراری‌ها شماره می‌گیرن).
    نسخه‌ی قبلی برای هر ردیف چند فراخوانی جدا می‌زد و لایک‌ها حدود ۶ دقیقه طول می‌کشید."""
    import hashlib
    out, seen = [], {}
    for r in (pg.evaluate(READ_JS, ROW) or [])[:60]:
        base = hashlib.sha1(f"{r['author']}|{r['body']}".encode("utf-8")).hexdigest()[:8]
        n = seen.get(base, 0)
        seen[base] = n + 1
        r["key"] = base if n == 0 else f"{base}-{n}"
        out.append(r)
    return out


def row_by_key(pg, key):
    for inf in read_all(pg):
        if inf["key"] == key:
            return pg.locator(ROW).nth(inf["i"])
    return None


def filtered_page(browser, ctx):
    """صفحه‌ی دیدگاه‌ها با فیلتر «بدون پاسخ». اگه فیلتر زده نشد، ادامه نمی‌دیم (وگرنه ممکنه به کامنت‌های جواب‌داده‌شده هم جواب بدیم)."""
    pg, how = open_comments(browser, ctx.storage_state())
    if pg is None:
        notify("❌ صفحه‌ی دیدگاه‌ها باز نشد (دکمه‌ی «پاسخ» پیدا نشد).")
        return None
    chip = pg.locator("button", has_text=re.compile(r"^\s*بدون\s*پاسخ\s*$"))
    if chip.count() == 0:
        notify_photo(shot(pg), "❌ دکمه‌ی فیلتر «بدون پاسخ» پیدا نشد؛ برای احتیاط هیچ کاری نکردم.")
        pg.close()
        return None
    chip.first.click()
    pg.wait_for_timeout(2000)
    scroll_all(pg)
    return pg


def heart_sig(row):
    try:
        b = row.locator(HEART).first
        return b.evaluate("""e => { const s = e.querySelector('svg'); const p = s && s.querySelector('path');
            const cs = p ? getComputedStyle(p) : null;
            return [s ? s.getAttribute('class') : '', p ? (p.getAttribute('d') || '').length : 0,
                    cs ? cs.fill : '', cs ? cs.stroke : '', getComputedStyle(e).color].join('|'); }""")
    except Exception:
        return None


def like_all(pg, infos):
    """هر قلب با بیشترین تکرار = لایک‌نشده فرض می‌شه؛ قلبی که ظاهرش فرق داره (احتمالاً قبلاً لایک شده) رد می‌شه.
    بعد از هر کلیک چک می‌کنیم ظاهر قلب عوض شده باشه. ظاهر قلب‌ها از خود read_all میاد (بدون خوندن دوباره)."""
    from collections import Counter
    vals = [inf["sig"] for inf in infos if inf.get("sig")]
    if not vals:
        notify("⚠️ دکمه‌ی قلب پیدا نشد؛ لایک نزدم.")
        return
    common = Counter(vals).most_common(1)[0][0]
    ok = skipped = failed = 0
    for inf in infos:
        if inf.get("sig") != common:
            skipped += 1
            continue
        try:
            row = pg.locator(ROW).nth(inf["i"])
            if short(row.locator("p.body").first.inner_text(), 30) != short(inf["body"], 30):
                row = row_by_key(pg, inf["key"])  # ترتیب عوض شده؛ با کلید پیداش می‌کنیم
            row.locator(HEART).first.click(timeout=5000)
            pg.wait_for_timeout(500)
            if heart_sig(row) != inf["sig"]:
                ok += 1
            else:
                failed += 1
        except Exception:
            failed += 1
    notify(f"❤️ لایک: {ok} تا ثبت شد، {skipped} تا رد شد (ظاهر قلبشون فرق داشت؛ شاید از قبل لایک بودن)، {failed} تا بی‌تغییر یا ناموفق.")
    if ok:
        pg.evaluate("window.scrollTo(0, 0)")
        notify_photo(shot(pg), "📸 بعد از لایک‌ها (برای چک کردن قلب‌ها)")


def pin_row(pg, key, label):
    row = row_by_key(pg, key)
    if row is None:
        notify(f"⚠️ پین «{label}»: کامنت پیدا نشد.")
        return False
    try:
        row.locator(MORE).first.click(timeout=5000)
        pg.wait_for_timeout(800)
        item = pg.get_by_text(re.compile(r"^\s*پین کردن دیدگاه\s*$"))
        if item.count() == 0:
            notify_photo(shot(pg), f"⚠️ پین «{label}»: گزینه‌ی «پین کردن دیدگاه» توی منو نبود (شاید از قبل پینه).")
            pg.keyboard.press("Escape")
            return False
        item.first.click(timeout=5000)
        pg.wait_for_timeout(1500)
        for name in ("تأیید", "تایید", "پین کردن", "بله"):  # اگه تأیید خواست
            b = pg.get_by_role("button", name=re.compile(rf"^\s*{name}\s*$"))
            if b.count():
                b.first.click()
                pg.wait_for_timeout(1500)
                break
        pg.evaluate("window.scrollTo(0, 0)")
        notify_photo(shot(pg), f"📌 پین «{label}» زده شد (برای چک کردن نتیجه)")
        return True
    except Exception as e:
        try:
            notify_photo(shot(pg), f"⚠️ پین «{label}» ناموفق ({type(e).__name__})")
        except Exception:
            notify(f"⚠️ پین «{label}» ناموفق ({type(e).__name__})")
        return False


GEM_SYSTEM = """تو دستیار صاحب یک کانال ویدیویی فارسی‌زبان در آپارات هستی (ویدیوهای سرگرمی و انیمیشن). برای هر کامنت بیننده یک جواب کوتاه، صمیمی و محترمانه به‌جای صاحب کانال بنویس.
قوانین:
- زبان جواب همون زبان کامنته (فارسی برای فارسی، انگلیسی برای انگلیسی).
- حداکثر ۱۶۰ کاراکتر، یک یا دو جمله، تک‌خطی. بدون لینک، بدون هشتگ، بدون اشاره به اینکه هوش مصنوعی هستی.
- چیزی از خودت درباره‌ی ویدیوها، تاریخ ویدیوی بعدی یا قول و وعده نساز. اگه سؤالی بود که جوابش رو نمی‌دونی، فقط تشکر کن و بگو نظرش دیده شد.
- کامنت فقط ایموجی: یک تشکر خیلی کوتاه با ایموجی.
- کامنت توهین، تبلیغ، اسپم یا نامفهوم: reply را خالی بگذار.
- جواب‌ها شبیه هم نباشن.
- best: شماره‌ی بهترین کامنت برای پین شدن (مثبت، مرتبط، مؤدب، بدون تبلیغ)؛ اگه کامنت مناسبی نبود null.
خروجی فقط JSON: {"best": عدد یا null, "items": [{"i": شماره, "reply": "متن جواب یا خالی"}]}"""


USED = {"model": ""}


def ask_gemini(items):
    lines = [f"{k}) {inf['author']}: {short(inf['body'], 300)}" for k, inf in enumerate(items)]
    res, last = None, None
    for m in dict.fromkeys([MODEL, MODEL2]):
        if not m:
            continue
        try:
            res = gemini_json(GEM_SYSTEM, "کامنت‌ها:\n" + "\n".join(lines), m)
            USED["model"] = m
            break
        except ModelUnavailable as e:
            last = e
            notify(f"ℹ️ مدل {m} در دسترس نبود یا سقفش پر بود؛ مدل بعدی.")
    if res is None:
        raise last or RuntimeError("مدلی برای کامنت‌ها تنظیم نشده")
    replies = {}
    for it in res.get("items") or []:
        try:
            k = int(it.get("i"))
        except Exception:
            continue
        t = re.sub(r"\s+", " ", str(it.get("reply") or "")).strip()
        if 0 <= k < len(items) and t:
            replies[k] = short(t, MAX_REPLY)
    best = res.get("best")
    best = best if isinstance(best, int) and 0 <= best < len(items) else None
    return best, replies


def run_mode(browser, ctx):
    pg = filtered_page(browser, ctx)
    if pg is None:
        return
    infos = read_all(pg)
    if not infos:
        notify("✅ کامنت بدون پاسخی پیدا نشد.")
        pg.close()
        return
    items = infos[:MAX_ITEMS]
    notify(f"💬 {len(infos)} کامنت بدون پاسخ پیدا شد. لایک و پین انجام می‌شه و برای {len(items)} تای اول پاسخ پیشنهاد می‌دم.")
    best, replies = None, {}
    try:
        best, replies = ask_gemini(items)
    except Exception as e:
        notify(f"⚠️ پیشنهاد پاسخ از Gemini ناموفق ({type(e).__name__}: {str(e)[:200]}). لایک و پین ادامه داره.")
    like_all(pg, infos)
    # پین: قدیمی‌ترین کامنت بدون پاسخ (آخر لیست) و بهترین انتخاب Gemini؛ بهترین آخر پین می‌شه
    oldest = infos[-1]
    pin_row(pg, oldest["key"], "قدیمی‌ترین")
    if best is not None and items[best]["key"] != oldest["key"]:
        pin_row(pg, items[best]["key"], "بهترین")
    pairs = [(items[k], replies[k]) for k in sorted(replies)]
    skipped = len(items) - len(pairs)
    pg.close()
    if not pairs:
        notify("ℹ️ پاسخ پیشنهادی‌ای نبود (همه رد شدن یا Gemini خطا داد).")
        return
    while True:
        lines = [f"💬 پیشنهاد پاسخ به {len(pairs)} کامنت (کانال {CHANNEL}، مدل {USED['model']})",
                 "«ارسال همه» همه‌ی این پاسخ‌ها رو یک‌جا می‌فرسته؛ «لغو» هیچ‌چیز ثبت نمی‌کنه." +
                 (f" ({skipped} کامنت بی‌پاسخ پیشنهادی موند: اسپم یا نامفهوم)" if skipped else ""), ""]
        for n, (inf, rep) in enumerate(pairs, 1):
            lines += [f"{n}) {inf['author']}: «{short(inf['body'], 50)}»", f"↳ {rep}", f"🔑 {inf['key']}", ""]
        text = "\n".join(lines).strip()
        if len(text) <= 3900 or len(pairs) <= 1:
            break
        pairs = pairs[:-1]
    kb = {"inline_keyboard": [[{"text": "✅ ارسال همه", "callback_data": f"cm:ok:{CHANNEL}"},
                               {"text": "❌ لغو", "callback_data": f"cm:no:{CHANNEL}"}]]}
    try:
        requests.post(API + "/sendMessage", json={"chat_id": CHAT, "text": text + f"\n\n{took()} تا اینجا", "reply_markup": kb}, timeout=20)
    except Exception:
        print("notify failed")


def read_plan(mid):
    """متن پیام طرح رو با forwardMessage می‌خونیم (بات نمی‌تونه پیام قدیمی رو با آیدی بخونه) و کپی فوروارد رو پاک می‌کنیم."""
    r = requests.post(API + "/forwardMessage", data={"chat_id": CHAT, "from_chat_id": CHAT, "message_id": mid}, timeout=20).json()
    if not r.get("ok"):
        raise RuntimeError("پیام طرح پیدا نشد")
    msg = r["result"]
    try:
        requests.post(API + "/deleteMessage", data={"chat_id": CHAT, "message_id": msg["message_id"]}, timeout=20)
    except Exception:
        pass
    return msg.get("text") or ""


def reply_to_row(pg, row, text):
    row.get_by_text(REPLY_RE).first.click(timeout=6000)
    pg.wait_for_timeout(800)
    box = pg.get_by_placeholder(re.compile(r"پاسخ خود را بنویسید"))
    if box.count() == 0:
        box = pg.locator("textarea, [contenteditable=true]")
    box = box.last
    box.wait_for(timeout=8000)
    box.fill(text)
    pg.wait_for_timeout(300)
    pg.get_by_role("button", name=re.compile(r"ارسال پاسخ")).first.click(timeout=8000)
    box.wait_for(state="hidden", timeout=15000)
    pg.wait_for_timeout(1200)


def inf_nested(pg, key):
    for inf in read_all(pg):
        if inf["key"] == key:
            return inf.get("nested", 1)
    return 1


def send_mode(browser, ctx):
    import time, random
    if not MSG_ID.isdigit():
        notify("❌ شماره‌ی پیام طرح نیومد.")
        return
    text = read_plan(int(MSG_ID))
    pairs = re.findall(r"↳ (.+?)\n🔑 ([0-9a-f]{8}(?:-\d+)?)", text, re.S)
    if not pairs:
        notify("❌ توی پیام، پاسخی پیدا نشد.")
        return
    pg = filtered_page(browser, ctx)
    if pg is None:
        return
    done = missing = failed = 0
    bad_in_row = 0
    for rep, key in pairs:
        rep = short(rep, 280)
        row = row_by_key(pg, key)
        if row is None:
            missing += 1  # کامنت دیگه توی «بدون پاسخ» نیست (جواب داده شده یا حذف شده)
            continue
        if inf_nested(pg, key) > 1:
            missing += 1  # داخلش جواب هست؛ دست نمی‌زنیم
            continue
        try:
            reply_to_row(pg, row, rep)
            done += 1
            bad_in_row = 0
        except Exception as e:
            failed += 1
            bad_in_row += 1
            try:
                notify_photo(shot(pg), f"⚠️ ارسال یک پاسخ ناموفق ({type(e).__name__})")
                cancel = pg.get_by_role("button", name=re.compile(r"انصراف"))
                if cancel.count():
                    cancel.first.click()
                    pg.wait_for_timeout(800)
            except Exception:
                pass
            if bad_in_row >= 2:
                notify("⛔ دو بار پشت‌سرهم ناموفق بود؛ ادامه ندادم.")
                break
        time.sleep(random.uniform(2, 4))
    pg.evaluate("window.scrollTo(0, 0)")
    notify_photo(shot(pg), f"✅ {done} پاسخ ارسال شد، {missing} تا رد شد (دیگه بی‌پاسخ نبودن)، {failed} تا ناموفق. {took()}")
    pg.close()


def main():
    if not (USER and PASS):
        k = CHANNEL.upper()
        notify(f"❌ برای کانال «{CHANNEL}» یوزر و رمز آپارات پیدا نشد (APARAT_USER_{k} و APARAT_PASS_{k}؛ برای main: APARAT_USER و APARAT_PASS).")
        sys.exit(1)
    if MODE not in ("scan", "run", "send"):
        notify(f"ℹ️ حالت «{MODE}» ناشناخته است (scan، run یا send).")
        sys.exit(0)
    if MODE == "run" and not GEMINI_KEY:
        notify("⚠️ GEMINI_API_KEY تنظیم نشده؛ پیشنهاد پاسخ نمی‌دم (لایک و پین ادامه داره).")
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
            {"scan": scan, "run": run_mode, "send": send_mode}[MODE](browser, ctx)
        except Exception as e:
            print("stage failed:", MODE)
            notify(f"❌ کامنت‌ها ({MODE}) ناموفق: {type(e).__name__}: {str(e)[:300]}")
            browser.close()
            sys.exit(1)
        cleanup_devices(ctx)
        browser.close()


main()

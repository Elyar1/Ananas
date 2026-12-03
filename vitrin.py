# آناناس: چرخش خودکار «ویترین کانال» آپارات.
# قاعده: اگه ویدیوی توی ویترین (بالای خانه‌ی کانال) به سقف بازدید رسید، از ویترین درمیاد و تازه‌ترین ویدیوی زیر سقف جاش میاد.
# خوندن بازدیدها از صفحه‌های عمومی و بدون لاگینه؛ فقط وقتی جابه‌جایی لازمه لاگین می‌شه (هر لاگین یکی از ۱۰ دستگاه مجاز آپارات رو می‌گیره).
# ریپو پابلیکه: هیچ متنی از صفحه توی لاگ چاپ نمی‌شه؛ گزارش‌ها فقط به چت مالک می‌رسه.
import os, re, sys, time, requests

TOKEN = os.environ.get("TG_BOT_TOKEN", "")
CHAT = os.environ.get("TG_OWNER_ID", "")
API = f"https://api.telegram.org/bot{TOKEN}"
# اسم عمومی کانال (بعد از aparat.com/) از GitHub Secret به اسم VITRIN_SLUG میاد؛ ریپو پابلیکه و اسم نباید توی کد یا ورودی‌های workflow باشه
SLUG = (os.environ.get("VITRIN_SLUG") or "").strip()
try:
    THRESH = max(1, int(os.environ.get("VITRIN_THRESH") or 250))
except ValueError:
    THRESH = 250
DRY = (os.environ.get("VITRIN_DRY") or "0").strip() == "1"
USER, PASS = os.environ.get("APARAT_USER", ""), os.environ.get("APARAT_PASS", "")
FA = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
T0 = time.time()
POPUP_BTN_RE = re.compile(r"^\s*(متوجه شدم|فهمیدم|بستن|بعداً|بعدا)\s*$")
REMOVE_RE = re.compile(r"^\s*حذف از ویترین\s*$")
ADD_RE = re.compile(r"^\s*ویترین کانال\s*$")

# کارت‌های ویدیو: هر کارت یک data-vid می‌گیره تا بعداً پیداش کنیم
CARDS_JS = r"""() => {
  const idOf = h => ((h || '').match(/\/v\/([A-Za-z0-9_-]+)/) || [])[1];
  const out = [], seen = new Set();
  for (const a of document.querySelectorAll('a[href*="/v/"]')) {
    const id = idOf(a.getAttribute('href'));
    if (!id || seen.has(id)) continue;
    seen.add(id);
    let best = a, cur = a.parentElement;
    while (cur && cur !== document.body) {
      const ids = new Set([...cur.querySelectorAll('a[href*="/v/"]')].map(x => idOf(x.getAttribute('href'))));
      if (ids.size > 1) break;
      best = cur; cur = cur.parentElement;
    }
    best.setAttribute('data-vid', id);
    out.push({ id: id, text: best.innerText || '' });
  }
  return out;
}"""
# ویدیوی بزرگِ بالای خانه‌ی کانال = ویترین (بین اولین لینک‌ها بزرگ‌ترین سطح)
FEATURED_JS = r"""() => {
  let best = null, area = 0, n = 0;
  for (const a of document.querySelectorAll('a[href*="/v/"]')) {
    const m = (a.getAttribute('href') || '').match(/\/v\/([A-Za-z0-9_-]+)/);
    if (!m) continue;
    const r = a.getBoundingClientRect();
    if (r.width * r.height > area) { area = r.width * r.height; best = m[1]; }
    if (++n >= 6) break;
  }
  return best;
}"""


def notify(text):
    try:
        requests.post(API + "/sendMessage", data={"chat_id": CHAT, "text": text[:4000]}, timeout=20)
    except Exception:
        print("notify failed")


def notify_photo(png, caption):
    try:
        requests.post(API + "/sendPhoto", data={"chat_id": CHAT, "caption": caption[:1000]}, files={"photo": ("p.png", png)}, timeout=60)
    except Exception:
        print("notify failed")


def to_int(s):
    s = str(s or "").translate(FA).replace("٬", ",").replace("٫", ".")
    m = re.search(r"(\d[\d,]*\.?\d*)\s*(هزار|میلیون|میلیارد)?", s)
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    v *= {"هزار": 1e3, "میلیون": 1e6, "میلیارد": 1e9}.get(m.group(2), 1)
    return int(round(v))


def parse_card(c):
    t = (c.get("text") or "").translate(FA)
    mv = re.search(r"(\d[\d,\.٬]*(?:\s*(?:هزار|میلیون|میلیارد))?)\s*بازدید", t)
    ma = re.search(r"(\d+\s*(?:ثانیه|دقیقه|ساعت|روز|هفته|ماه|سال)\s*پیش)", t)
    lines = [l.strip() for l in (c.get("text") or "").split("\n") if l.strip()]
    lines = [l for l in lines if not re.fullmatch(r"[\d:]+", l.translate(FA)) and "بازدید" not in l]  # مدت ویدیو و خط بازدید جزو عنوان نیست
    return {"id": c["id"], "title": " ".join(lines[:2])[:80], "views": to_int(mv.group(1)) if mv else None, "age": ma.group(1) if ma else ""}


def decide(featured_id, featured_views, items, thresh):
    """چه کاری لازمه؟ none = ویترین جاش خوبه؛ swap = ویترین باید عوض بشه (candidate می‌تونه None باشه: فقط برداشتن)."""
    if featured_views is None:
        return {"action": "unknown", "candidate": None}
    if featured_views < thresh:
        return {"action": "none", "candidate": None}
    cand = next((it for it in items if it["views"] is not None and it["views"] < thresh and it["id"] != featured_id), None)
    return {"action": "swap", "candidate": cand}


def dismiss_popups(pg, rounds=3):
    for _ in range(rounds):
        try:
            pg.wait_for_timeout(500)
            btn = pg.get_by_role("button", name=POPUP_BTN_RE)
            if btn.count() and btn.first.is_visible():
                btn.first.click(timeout=2500)
                pg.wait_for_timeout(700)
                continue
            dlg = pg.locator("[role=dialog], [class*=modal i]").first
            if dlg.count() and dlg.is_visible():
                pg.keyboard.press("Escape")
                pg.wait_for_timeout(700)
                continue
        except Exception:
            pass
        break


def cards(page):
    return [parse_card(c) for c in page.evaluate(CARDS_JS)]


def load_list(page, want=30, find=None):
    """لیست «تازه‌ترین» کانال؛ اسکرول تا want کارت یا پیدا شدن ویدیوی find"""
    page.goto(f"https://www.aparat.com/{SLUG}/videos", wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(3500)
    dismiss_popups(page)
    try:
        page.get_by_text(re.compile(r"^\s*تازه[\u200c ]?ترین\s*$")).first.click(timeout=4000)
        page.wait_for_timeout(2500)
    except Exception:
        pass
    best, still = [], 0
    for _ in range(70):
        cs = cards(page)
        if find and any(c["id"] == find for c in cs):
            return cs
        if not find and len(cs) >= want:
            return cs
        if len(cs) > len(best):
            best, still = cs, 0
        else:
            still += 1
        if still >= 8:
            break
        page.mouse.move(200, 600)
        page.mouse.wheel(0, 5000)
        page.keyboard.press("End")
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.evaluate("document.querySelectorAll('*').forEach(e => { if (e.scrollHeight > e.clientHeight + 50 && /(auto|scroll)/.test(getComputedStyle(e).overflowY)) e.scrollTop = e.scrollHeight; })")
        page.wait_for_timeout(1500)
    return best


def featured_of(page):
    page.goto(f"https://www.aparat.com/{SLUG}", wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(3500)
    dismiss_popups(page)
    return page.evaluate(FEATURED_JS)


def views_of(page, vid):
    page.goto(f"https://www.aparat.com/v/{vid}", wait_until="domcontentloaded", timeout=45000)
    try:
        page.wait_for_function("() => /بازدید/.test(document.body.innerText)", timeout=15000)
    except Exception:
        pass
    m = re.search(r"(\d[\d,\.٬]*(?:\s*(?:هزار|میلیون|میلیارد))?)\s*بازدید", (page.inner_text("body") or "").translate(FA))
    return to_int(m.group(1)) if m else None


def login(page):
    page.goto("https://www.aparat.com/login?returnUrl=/" + SLUG, timeout=45000)
    page.locator("input").first.fill(USER)
    page.get_by_role("button", name="ادامه").click()
    page.locator("input[type=password]").fill(PASS, timeout=15000)
    page.keyboard.press("Enter")
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)
    page.wait_for_timeout(2500)
    dismiss_popups(page)


def menu_state(page):
    for state, rx in (("remove", REMOVE_RE), ("add", ADD_RE)):
        try:
            if page.get_by_text(rx).first.is_visible():
                return state
        except Exception:
            pass
    return ""


def open_menu(page, vid):
    """منوی سه‌نقطه‌ی کارت ویدیو رو باز می‌کنه و حالتش رو برمی‌گردونه: remove (توی ویترین) / add / ''"""
    card = page.locator(f'[data-vid="{vid}"]').first
    card.scroll_into_view_if_needed(timeout=5000)
    btns = card.locator("button, [role=button]")
    cand = []
    for i in range(btns.count()):
        b = btns.nth(i)
        try:
            if not b.inner_text().strip() and b.is_visible():
                cand.append((b.bounding_box()["x"], i))
        except Exception:
            continue
    for _, i in sorted(cand):  # سه‌نقطه سمت چپ کارته: اول چپ‌ترین دکمه‌ی بدون متن
        btns.nth(i).click(timeout=4000)
        page.wait_for_timeout(1000)
        st = menu_state(page)
        if st:
            return st
        page.keyboard.press("Escape")
        page.wait_for_timeout(400)
    return ""


def click_menu_item(page, vid, want):
    """want = 'remove' یا 'add'؛ بعد از کلیک منتظر پیام موفقیت می‌مونه. خروجی: متن پیام یا ''"""
    st = open_menu(page, vid)
    if st != want:
        page.keyboard.press("Escape")
        return "state:" + (st or "none")
    page.get_by_text(REMOVE_RE if want == "remove" else ADD_RE).first.click(timeout=4000)
    try:
        t = page.get_by_text(re.compile("با موفقیت")).first
        t.wait_for(timeout=10000)
        return t.inner_text().strip()
    except Exception:
        return ""


def main():
    from playwright.sync_api import sync_playwright
    if not SLUG:
        notify("❌ ویترین: Secret به اسم VITRIN_SLUG ساخته نشده (اسم عمومی کانال، بعد از aparat.com/ توی آدرس کانال).")
        sys.exit(1)
    if not re.fullmatch(r"[A-Za-z0-9_.\-]{1,40}", SLUG):
        notify("❌ ویترین: مقدار VITRIN_SLUG معتبر نیست (فقط حرف انگلیسی، عدد، _ . -).")
        sys.exit(1)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(**(p.devices.get("Pixel 7") or p.devices["Pixel 5"]), locale="fa-IR", timezone_id="Asia/Tehran")
        ctx.route("**/*", lambda r: r.abort() if r.request.resource_type in ("image", "media", "font") else r.continue_())
        page = ctx.new_page()
        try:
            feat = featured_of(page)
            items = load_list(page, 30)
            if not feat or not items:
                notify_photo(page.screenshot(), f"❌ ویترین: ویدیوی ویترین یا لیست کانال خونده نشد (ویترین: {feat}، ویدیوها: {len(items)}).")
                sys.exit(1)
            byid = {it["id"]: it for it in items}
            fv = byid[feat]["views"] if feat in byid else views_of(page, feat)
            ftitle = byid[feat]["title"] if feat in byid else ""
            plan = decide(feat, fv, items, THRESH)
            print("featured views known:", fv is not None, "| action:", plan["action"])
            if plan["action"] == "unknown":
                notify(f"❌ ویترین: بازدید ویدیوی ویترین خونده نشد (id {feat}).")
                sys.exit(1)
            if plan["action"] == "none" and not DRY:
                return  # همه‌چی خوبه؛ ساکت
            cand = plan["candidate"]
            head = f"🪟 ویترین ({'آزمایشی' if DRY else 'واقعی'}، سقف {THRESH})\nویترین الان: {ftitle or feat}  ({fv if fv is not None else '؟'} بازدید)\n"
            if plan["action"] == "none":
                notify(head + f"✅ زیر سقفه؛ تغییری لازم نیست. ({len(items)} ویدیو خونده شد، تازه‌ترین: {items[0]['title']})")
                return
            head += "نتیجه: باید عوض بشه.\n" + (f"ویدیوی بعدی: {cand['title']}  ({cand['views']} بازدید، {cand['age']})\n" if cand else "ویدیوی زیر سقف پیدا نشد؛ فقط از ویترین برداشته می‌شه.\n")
            # از اینجا لاگین لازمه
            if not (USER and PASS):
                notify(head + "❌ APARAT_USER و APARAT_PASS توی Secretها نیست.")
                sys.exit(1)
            login(page)
            lst = load_list(page, 30, find=feat)
            if not any(c["id"] == feat for c in lst):
                notify_photo(page.screenshot(), head + "❌ ویدیوی ویترین توی لیست کانال پیدا نشد (خیلی پایینه یا لیست بیشتر لود نشد).")
                sys.exit(1)
            if DRY:
                st = open_menu(page, feat)
                page.keyboard.press("Escape")
                st2 = ""
                if cand:
                    load_list(page, 30, find=cand["id"])
                    st2 = open_menu(page, cand["id"])
                    page.keyboard.press("Escape")
                notify_photo(page.screenshot(), head + f"🔬 منوی ویدیوی ویترین: {st or 'باز نشد'}\n🔬 منوی ویدیوی بعدی: {st2 or ('باز نشد' if cand else '—')}\n(هیچ کلیکی روی «ویترین» زده نشد)")
                return
            msgs = []
            st = open_menu(page, feat)
            page.keyboard.press("Escape")
            if st == "remove":
                r = click_menu_item(page, feat, "remove")
                msgs.append("برداشتن: " + (r or "پیام موفقیت دیده نشد"))
                page.wait_for_timeout(1500)
            else:
                msgs.append("ویدیوی بالا ویترین دستی نبود (پیش‌فرضه)؛ برداشتن لازم نبود.")
            if cand:
                load_list(page, 30, find=cand["id"])
                r = click_menu_item(page, cand["id"], "add")
                msgs.append("گذاشتن: " + (r or "پیام موفقیت دیده نشد"))
            ok = bool(cand) and "ویترین" in msgs[-1] and "موفقیت" in msgs[-1]
            notify_photo(page.screenshot(), head + "\n".join(msgs) + ("\n✅ تموم شد" if ok or not cand else "\n⚠️ نتیجه رو توی آپارات چک کن"))
        except SystemExit:
            raise
        except Exception as e:
            print("vitrin failed", type(e).__name__)
            try:
                notify_photo(page.screenshot(), f"❌ ویترین: خطا ({type(e).__name__}): {str(e)[:300]}")
            except Exception:
                notify(f"❌ ویترین: خطا ({type(e).__name__}): {str(e)[:300]}")
            sys.exit(1)
        finally:
            browser.close()


if __name__ == "__main__":
    main()

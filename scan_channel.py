# آناناس: اسکن عمومی یک کانال آپارات (بدون لاگین) برای مهندسی معکوس عنوان، برچسب و توضیحات.
# فقط داده‌ی عمومی خونده می‌شه و نتیجه فقط به چت مالک در تلگرام می‌رسه؛
# هیچ متنی از صفحه توی لاگ عمومی چاپ نمی‌شه (ریپو پابلیک است).
import os, re, io, csv, sys, json, time, random, statistics, requests

TOKEN = os.environ.get("TG_BOT_TOKEN", "")
CHAT = os.environ.get("TG_OWNER_ID", "")
API = f"https://api.telegram.org/bot{TOKEN}"
SLUG = (os.environ.get("SLUG") or "").strip()


def _n(name, default):
    try:
        return max(0, min(300, int(os.environ.get(name) or default)))
    except ValueError:
        return default


N_NEW, N_POP = _n("N_NEW", 100), _n("N_POP", 50)
FA = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
T0 = time.time()
NEW_RE = re.compile(r"^\s*تازه[\u200c ]?ترین\s*$")
POP_RE = re.compile(r"^\s*محبوب[\u200c ]?ترین\s*$")
SEP_RE = re.compile(r"[؛;,،:|/\\\-–—•·]+")
COLS = ["tab", "rank", "rank_pop", "id", "url", "title", "title_len", "doc_title", "og_title", "seps", "n_segments",
        "seg1_before_semicolon", "tags_n", "tags", "hashtags_n", "hashtags", "desc_len", "desc", "desc_src",
        "views", "likes", "like_pct", "published", "published_rel", "duration_s"]

# همه‌ی داده‌ی لازم رو با یک فراخوانی از صفحه می‌خونه
PAGE_JS = r"""() => {
  const m = n => { const e = document.querySelector('meta[property="' + n + '"],meta[name="' + n + '"]'); return e ? (e.content || '') : ''; };
  const chips = [...document.querySelectorAll('a')].map(a => (a.innerText || '').trim()).filter(t => t.startsWith('#') && t.length < 80);
  const h1 = document.querySelector('h1');
  return { doc_title: document.title || '', og_title: m('og:title'), og_desc: m('og:description'), meta_desc: m('description'),
           keywords: m('keywords'), h1: h1 ? (h1.innerText || '').trim() : '', body: document.body ? document.body.innerText : '',
           chips: chips, ld: [...document.querySelectorAll('script[type="application/ld+json"]')].map(s => s.textContent || '') };
}"""
ID_JS = r"""() => { const out = []; const seen = new Set();
  for (const a of document.querySelectorAll('a[href]')) {
    const m = (a.getAttribute('href') || '').match(/\/v\/([A-Za-z0-9_-]+)/);
    if (m && !seen.has(m[1])) { seen.add(m[1]); out.push(m[1]); }
  }
  return out; }"""


def took():
    return f"⏱ {int(time.time() - T0)} ثانیه"


def notify(text):
    try:
        requests.post(API + "/sendMessage", data={"chat_id": CHAT, "text": text[:4000]}, timeout=20)
    except Exception:
        print("notify failed")


def notify_photo(png, caption):
    try:
        requests.post(API + "/sendPhoto", data={"chat_id": CHAT, "caption": caption[:1000]},
                      files={"photo": ("p.png", png)}, timeout=60)
    except Exception:
        print("notify failed")


def notify_doc(name, data, caption=""):
    try:
        if isinstance(data, str):
            data = data.encode("utf-8")
        requests.post(API + "/sendDocument", data={"chat_id": CHAT, "caption": caption[:1000]},
                      files={"document": (name, data)}, timeout=90)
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


def iso_secs(s):
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", str(s or ""))
    if not m or not any(m.groups()):
        return None
    h, mi, se = (float(x) if x else 0 for x in m.groups())
    return int(h * 3600 + mi * 60 + se)


def clock_secs(s):
    p = [int(x) for x in s.split(":")]
    return sum(v * 60 ** i for i, v in enumerate(reversed(p)))


def video_ld(d):
    found = {}
    for t in d.get("ld") or []:
        try:
            j = json.loads(t)
        except Exception:
            continue
        for x in (j if isinstance(j, list) else [j]):
            if not isinstance(x, dict):
                continue
            g = x.get("@graph")
            for y in (g if isinstance(g, list) else [x]):
                if isinstance(y, dict) and "VideoObject" in json.dumps(y.get("@type", "")):
                    found = y
    return found


def stat_before(body, label):
    # عدد بالای برچسب («۱۱,۵۹۷ ⏎ بازدید») یا کنارش
    m = re.search(r"(\d[\d,\.٬]*(?:\s*(?:هزار|میلیون|میلیارد))?)\s*" + label, body.translate(FA))
    return to_int(m.group(1)) if m else None


def parse(d, vid, tab, rank):
    ld = video_ld(d)
    body = d.get("body") or ""
    title = (d.get("h1") or ld.get("name") or d.get("og_title") or d.get("doc_title") or "").strip()
    seps = SEP_RE.findall(title)
    segs = [s for s in SEP_RE.split(title) if s.strip()]
    chips = [c.lstrip("#").strip() for c in (d.get("chips") or [])]
    tags = list(dict.fromkeys(c for c in chips if c))
    hashtags = list(dict.fromkeys(re.findall(r"#[^\s#]+", body)))
    desc, desc_src = "", ""
    for src, val in (("ld", ld.get("description")), ("og", d.get("og_desc")), ("meta", d.get("meta_desc"))):
        if val and str(val).strip():
            desc, desc_src = str(val).strip(), src
            break
    views = None
    st = ld.get("interactionStatistic")
    for s in (st if isinstance(st, list) else [st] if st else []):
        if isinstance(s, dict) and s.get("userInteractionCount") not in (None, ""):
            if views is None or "Watch" in json.dumps(s.get("interactionType", "")):
                views = to_int(s["userInteractionCount"])
    if views is None:
        views = stat_before(body, "بازدید")
    likes = stat_before(body, r"پسند(?!ید)")
    rel = re.search(r"([^\n]{1,40})\n\s*تاریخ انتشار", body)
    dur = iso_secs(ld.get("duration"))
    if dur is None:
        m = re.search(r"\d{1,2}:\d{2}\s*/\s*(\d{1,2}:(?:\d{2}:)?\d{2})", body.translate(FA))
        dur = clock_secs(m.group(1)) if m else None
    return {
        "tab": tab, "rank": rank, "rank_pop": "", "id": vid, "url": f"https://www.aparat.com/v/{vid}",
        "title": title, "title_len": len(title), "doc_title": d.get("doc_title", ""), "og_title": d.get("og_title", ""),
        "seps": " ".join(seps), "n_segments": len(segs), "seg1_before_semicolon": title.split("؛")[0].strip() if "؛" in title else "",
        "tags_n": len(tags), "tags": " | ".join(tags), "hashtags_n": len(hashtags), "hashtags": " ".join(hashtags[:40]),
        "desc_len": len(desc), "desc": desc[:2000], "desc_src": desc_src,
        "views": views, "likes": likes, "like_pct": round(likes * 100 / views, 2) if views and likes is not None else "",
        "published": str(ld.get("uploadDate") or ""), "published_rel": rel.group(1).strip() if rel else "", "duration_s": dur,
    }


def to_csv(rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLS, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def summary(rows):
    n = len(rows)
    tl = [r["title_len"] for r in rows if r["title_len"]]
    vv = [r["views"] for r in rows if r["views"] is not None]
    tg = [r["tags_n"] for r in rows]
    semi = sum(1 for r in rows if "؛" in r["title"])
    med = lambda x: int(statistics.median(x)) if x else "؟"
    return (f"ویدیو: {n}\nمیانه‌ی طول عنوان: {med(tl)} کاراکتر\nعنوان دارای «؛»: {semi} از {n}\n"
            f"میانه‌ی تعداد برچسب: {med(tg)}\nمیانه‌ی بازدید: {med(vv)}")


def probe_report(r, d):
    def f(label, val):
        s = str(val)
        return f"{'✅' if val not in ('', None, 0) else '⚠️'} {label}: {s[:90]}"
    return "\n".join([
        "🔬 نمونه‌ی اول (برای تأیید سلکتورها):",
        f("عنوان", r["title"]), f("عنوان تب", r["doc_title"]), f("برچسب‌ها (تعداد)", f"{r['tags_n']}  {r['tags']}"),
        f("هشتگ‌های صفحه (تعداد)", r["hashtags_n"]), f("توضیحات (طول، منبع)", f"{r['desc_len']} {r['desc_src']}"),
        f("بازدید", r["views"]), f("پسند", r["likes"]), f("تاریخ", r["published"] or r["published_rel"]),
        f("مدت (ثانیه)", r["duration_s"]),
    ])


def probe_debug(d):
    ld = video_ld(d)
    return "\n".join([
        "doc_title: " + d.get("doc_title", ""), "h1: " + d.get("h1", ""), "og_title: " + d.get("og_title", ""),
        "keywords: " + d.get("keywords", ""), "chips: " + json.dumps(d.get("chips"), ensure_ascii=False),
        "ld_keys: " + ",".join(ld.keys()), "ld_blocks: " + str(len(d.get("ld") or [])),
        "---- body[:3500] ----", (d.get("body") or "")[:3500],
    ])


def collect(page, tab_re, want, required):
    page.goto(f"https://www.aparat.com/{SLUG}/videos", wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(3500)
    try:
        page.get_by_text(tab_re).first.click(timeout=8000)
        page.wait_for_timeout(3000)
    except Exception:
        if required:
            return None
    best, still = [], 0
    for _ in range(70):
        ids = page.evaluate(ID_JS)
        if len(ids) >= want:
            return ids
        if len(ids) > len(best):
            best, still = ids, 0
        else:
            still += 1
        if still >= 5:
            break
        page.mouse.wheel(0, 5000)
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(1200)
    return best


def load_video(page, vid):
    page.goto(f"https://www.aparat.com/v/{vid}", wait_until="domcontentloaded", timeout=45000)
    try:
        page.wait_for_function("() => { const h = document.querySelector('h1'); return h && h.innerText.trim().length > 3; }", timeout=15000)
    except Exception:
        pass
    page.wait_for_timeout(1200)
    return page.evaluate(PAGE_JS)


def main():
    from playwright.sync_api import sync_playwright
    if not re.fullmatch(r"[A-Za-z0-9_.\-]{1,40}", SLUG):
        notify("❌ اسم کانال معتبر نیست.")
        sys.exit(1)
    rows, done = [], {}
    stamp = time.strftime("%Y%m%d_%H%M")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(locale="fa-IR", timezone_id="Asia/Tehran", viewport={"width": 1280, "height": 2200})
        ctx.route("**/*", lambda r: r.abort() if r.request.resource_type in ("image", "media", "font") else r.continue_())
        page = ctx.new_page()
        try:
            lists = {}
            for tab, rx, n in (("new", NEW_RE, N_NEW), ("pop", POP_RE, N_POP)):
                if n <= 0:
                    continue
                ids = collect(page, rx, n, required=(tab == "pop"))
                if not ids:
                    notify_photo(page.screenshot(), f"❌ لیست «{tab}» خالیه یا تب پیدا نشد.")
                    sys.exit(1)
                lists[tab] = ids[:n]
            notify("📋 لیست‌ها خوانده شد: " + " | ".join(f"{k}: {len(v)} از {N_NEW if k == 'new' else N_POP}" for k, v in lists.items()) +
                   "\nدر حال خواندن صفحه‌ی ویدیوها (نمونه‌ی اول تا چند ثانیه‌ی دیگه میاد).")
            todo = [(t, i + 1, v) for t, ids in lists.items() for i, v in enumerate(ids)]
            fails = 0
            for k, (tab, rank, vid) in enumerate(todo):
                if vid in done:
                    done[vid]["tab"] = "new+pop"
                    done[vid]["rank_pop"] = rank
                    continue
                try:
                    d = load_video(page, vid)
                    r = parse(d, vid, tab, rank)
                    if tab == "pop":
                        r["rank_pop"], r["rank"] = rank, ""
                    if not r["title"]:
                        raise RuntimeError("no title")
                    fails = 0
                except Exception as e:
                    fails += 1
                    print("video failed", type(e).__name__)
                    if k == 0 or fails >= 5:
                        try:
                            notify_photo(page.screenshot(), f"❌ خواندن صفحه‌ی ویدیو شکست خورد ({type(e).__name__}). {'اولین ویدیو بود.' if k == 0 else '۵ بار پشت هم.'}")
                        except Exception:
                            pass
                        raise
                    continue
                rows.append(r)
                done[vid] = r
                if len(rows) == 1:
                    notify(probe_report(r, d))
                    notify_doc("probe_debug.txt", probe_debug(d))
                    try:
                        notify_photo(page.screenshot(), "صفحه‌ی اولین ویدیو (بدون تصویر و ویدیو)")
                    except Exception:
                        pass
                    if r["views"] is None:
                        notify("⚠️ بازدید خونده نشد؛ اسکن متوقف شد تا سلکتور درست بشه (probe_debug.txt رو نگاه کن).")
                        raise RuntimeError("probe failed")
                elif len(rows) % 25 == 0:
                    notify(f"⏳ {len(rows)} ویدیو خونده شد ({took()})")
                time.sleep(random.uniform(0.8, 1.6))
        except SystemExit:
            raise
        except Exception as e:
            notify(f"❌ اسکن نیمه‌کاره موند ({type(e).__name__}). تا اینجا {len(rows)} ویدیو خونده شد.")
        finally:
            if rows:
                notify_doc(f"scan_{SLUG}_{stamp}.csv", to_csv(rows), f"{SLUG}: {len(rows)} ویدیو")
                notify("✅ " + summary(rows) + f"\n{took()}")
            browser.close()


if __name__ == "__main__":
    main()

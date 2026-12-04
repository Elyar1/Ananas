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
        "views", "likes", "like_pct", "published", "published_rel", "age_min", "est_tehran", "time_prec", "duration_s", "panel", "retried"]

# همه‌ی داده‌ی لازم رو با یک فراخوانی از صفحه می‌خونه
PAGE_JS = r"""() => {
  const m = n => { const e = document.querySelector('meta[property="' + n + '"],meta[name="' + n + '"]'); return e ? (e.content || '') : ''; };
  const hash_elems = [...document.querySelectorAll('a,button,span,div,p,li')]
    .filter(e => e.children.length === 0 && (e.innerText || '').trim().startsWith('#') && (e.innerText || '').trim().length < 80)
    .slice(0, 80).map(e => { const c = (getComputedStyle(e).color.match(/\d+/g) || [0, 0, 0]).map(Number);
      return { t: e.innerText.trim(), tag: e.tagName, color: c.slice(0, 3).join(','), blue: e.tagName === 'A' || (c[2] > 150 && c[0] < 120) }; });
  const h1 = document.querySelector('h1');
  return { doc_title: document.title || '', og_title: m('og:title'), og_desc: m('og:description'), meta_desc: m('description'),
           keywords: m('keywords'), h1: h1 ? (h1.innerText || '').trim() : '', body: document.body ? document.body.innerText : '',
           hash_elems: hash_elems, ld: [...document.querySelectorAll('script[type="application/ld+json"]')].map(s => s.textContent || '') };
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
    m = re.search(r"(\d[\d,]*\.?\d*)\s*(هزار|میلیون|میلیارد|[KkMm])?", s)
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    v *= {"هزار": 1e3, "میلیون": 1e6, "میلیارد": 1e9, "K": 1e3, "M": 1e6}.get((m.group(2) or "").upper() if m.group(2) and m.group(2).isascii() else m.group(2), 1)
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


FOLLOW_RE = re.compile(r"دنبال[\u200c ]?کننده")


AD_RES = [re.compile(r"نکات مهم این درس[\s\S]*?امتحان کن\n?"), re.compile(r"با آپارات موزیک[\s\S]*?دانلود اپلیکیشن\n?")]


def strip_ads(text):
    # ویجت‌های تبلیغاتی آپارات (فیلیمو مدرسه، آپارات موزیک) که اول توضیحات میان
    for rx in AD_RES:
        text = rx.sub("", text)
    return text


def desc_from_body(body, chips):
    # شروع: بعد از ردیف برچسب‌ها (خط‌هایی که دقیقاً «#برچسب» هستن)؛ پایان: قبل از «دیدگاه ها» یا بخش «N لحظه»
    lines = [l.strip() for l in body.split("\n")]
    chip_set = {"#" + c for c in chips}
    idx = [i for i, l in enumerate(lines) if l in chip_set]
    start = -1
    if idx:
        start = idx[0]
        while start + 1 in idx:
            start += 1
    else:
        for i, l in enumerate(lines):
            if l in ("تاریخ انتشار", "پسند"):
                start = i
    if start < 0:
        return ""
    out = []
    for i in range(start + 1, len(lines)):
        l = lines[i]
        if re.fullmatch(r"دیدگاه[\u200c ]?ها", l) or FOLLOW_RE.search(l):
            break
        if re.fullmatch(r"\d+\s*لحظه", l):
            if out:
                out.pop()  # عنوان تکراری بخش لحظه‌ها
            break
        out.append(l)
    while out and out[-1] in ("", "نمایش بیشتر", "بیشتر"):
        out.pop()
    return strip_ads("\n".join(out)).strip()


def likes_desktop(body):
    # توی نمای دسکتاپ شمار پسند بدون برچسبه: خط عددی بعد از «دنبال کردن» که بعدش «دیدگاه‌ها» میاد
    L = [l.strip() for l in body.split("\n")]
    for i, l in enumerate(L):
        if "دنبال کردن" in l and i + 2 < len(L) and re.fullmatch(r"[\d۰-۹][\d۰-۹,\.٬]*\s*[KkMmهزارمیلیون]*", L[i + 1]) and "دیدگاه" in L[i + 2]:
            return to_int(L[i + 1])
    return None


def parse(d, vid, tab, rank):
    ld = video_ld(d)
    body = d.get("body") or ""
    title = (d.get("h1") or ld.get("name") or d.get("og_title") or d.get("doc_title") or "").strip()
    seps = SEP_RE.findall(title)
    segs = [s for s in SEP_RE.split(title) if s.strip()]
    chips = [e["t"].lstrip("#").strip() for e in (d.get("hash_elems") or []) if e.get("blue")]
    tags = list(dict.fromkeys(c for c in chips if c))
    hashtags = []
    desc, desc_src = "", ""
    for src, val in (("ld", ld.get("description")), ("og", d.get("og_desc")), ("meta", d.get("meta_desc"))):
        if val and str(val).strip():
            desc, desc_src = str(val).strip(), src
            break
    if not desc:
        desc = desc_from_body(body, tags)
        desc_src = "body" if desc else ""
    hashtags = list(dict.fromkeys(re.findall(r"#[^\s#]+", desc)))
    views = None
    st = ld.get("interactionStatistic")
    for s in (st if isinstance(st, list) else [st] if st else []):
        if isinstance(s, dict) and s.get("userInteractionCount") not in (None, ""):
            if views is None or "Watch" in json.dumps(s.get("interactionType", "")):
                views = to_int(s["userInteractionCount"])
    if views is None:
        views = stat_before(body, "بازدید")
    likes = stat_before(body, r"پسند(?!ید)")
    if likes is None:
        likes = likes_desktop(body)
    rel = re.search(r"([^\n]{1,40})\n\s*تاریخ انتشار", body)
    rel_txt = rel.group(1).strip() if rel else ""
    if not rel_txt:
        m2 = re.search(r"(\d+\s*(?:ثانیه|دقیقه|ساعت|روز|هفته|ماه|سال)\s*پیش)", body.translate(FA))
        rel_txt = m2.group(1) if m2 else ""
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
        "published": str(ld.get("uploadDate") or ""), "published_rel": rel_txt, "duration_s": dur, "panel": "", "retried": "",
    }


# ---------- ساعت انتشار از روی «N ساعت پیش» ----------
UNITS = {"ثانیه": 1 / 60, "دقیقه": 1, "ساعت": 60, "روز": 1440, "هفته": 10080, "ماه": 43200, "سال": 525600}
WORD_N = {"یک": 1, "نیم": 0.5, "دو": 2, "سه": 3}


def age_minutes(rel):
    """از متن نسبی مثل «4 ساعت پیش» سن ویدیو رو به دقیقه و واحد برمی‌گردونه؛ (None, '') اگه نفهمید."""
    t = (rel or "").translate(FA)
    if "لحظ" in t:
        return 0.0, "دقیقه"
    m = re.search(r"(\d+(?:\.\d+)?)\s*(ثانیه|دقیقه|ساعت|روز|هفته|ماه|سال)\s*(?:پیش|قبل)", t)
    if m:
        return float(m.group(1)) * UNITS[m.group(2)], m.group(2)
    m = re.search(r"(یک|نیم|دو|سه)\s*(ثانیه|دقیقه|ساعت|روز|هفته|ماه|سال)\s*(?:پیش|قبل)", t)
    if m:
        return WORD_N[m.group(1)] * UNITS[m.group(2)], m.group(2)
    return None, ""


def tehran_str(ts):
    g = time.gmtime(ts + 12600)  # +03:30 (بدون ساعت تابستانی)
    return f"{g.tm_year}-{g.tm_mon:02d}-{g.tm_mday:02d} {g.tm_hour:02d}:{g.tm_min:02d}"


def add_time_fields(r, ts):
    """زمان انتشار تقریبی = لحظه‌ی خوندن صفحه منهای سن. دقت: دقیقه‌ای (زیر یک ساعت)، حدود ±۳۰ تا ۶۰ دقیقه (ساعتی)، فقط روز (قدیمی‌تر)."""
    mins, unit = age_minutes(r.get("published_rel"))
    r["age_min"], r["est_tehran"], r["time_prec"] = "", "", ""
    if mins is None:
        return
    r["age_min"] = round(mins, 1)
    if unit in ("ثانیه", "دقیقه"):
        r["time_prec"] = "minute"
    elif unit == "ساعت":
        r["time_prec"] = "hour"
    else:
        r["time_prec"] = "day"
    r["est_tehran"] = tehran_str(ts - mins * 60)
    r["_est_ts"] = ts - mins * 60


def time_report(rows):
    """گزارش ساعت‌های انتشار: فقط ویدیوهای با دقت دقیقه‌ای یا ساعتی (کمتر از حدود ۲۴ ساعت)."""
    timed = sorted([r for r in rows if r.get("time_prec") in ("minute", "hour") and r.get("_est_ts")], key=lambda r: r["_est_ts"])
    days = [r for r in rows if r.get("time_prec") == "day"]
    out = ["🕒 ساعت انتشار (وقت تهران) از روی «N ساعت پیش»"]
    if not timed:
        out.append("هیچ ویدیویی با سن کمتر از یک روز نبود؛ ساعت انتشار خونده نشد.")
        return "\n".join(out)
    out.append(f"{len(timed)} ویدیو با دقت ساعتی یا بهتر، {len(days)} ویدیوی قدیمی‌تر (فقط «N روز پیش»، ساعتشون معلوم نیست)")
    n_min = sum(1 for r in timed if r["time_prec"] == "minute")
    out.append(f"دقت: {n_min} تا دقیقه‌ای (زیر یک ساعت)، {len(timed) - n_min} تا حدود ±۳۰ تا ۶۰ دقیقه")
    # دسته‌ها: ویدیوهایی که فاصله‌شون از قبلی ≤ ۳۰ دقیقه‌ست یک دسته حساب می‌شن
    batches, cur = [], [timed[0]]
    for a, b in zip(timed, timed[1:]):
        if (b["_est_ts"] - a["_est_ts"]) / 60 <= 30:
            cur.append(b)
        else:
            batches.append(cur)
            cur = [b]
    batches.append(cur)
    out.append("")
    out.append(f"دسته‌ها ({len(batches)} دسته):")
    for bt in batches[:20]:
        t0, t1 = tehran_str(bt[0]["_est_ts"])[5:], tehran_str(bt[-1]["_est_ts"])[11:]
        out.append(f"• {t0}" + (f" تا {t1}" if len(bt) > 1 and t1 != t0[6:] else "") + f"  ({len(bt)} ویدیو)")
    if len(batches) > 20:
        out.append(f"… و {len(batches) - 20} دسته‌ی دیگه (توی CSV)")
    sgaps = [(bt2[0]["_est_ts"] - bt1[0]["_est_ts"]) / 3600 for bt1, bt2 in zip(batches, batches[1:])]
    out.append("")
    if len(sgaps) >= 3:
        mean = statistics.mean(sgaps)
        cv = statistics.pstdev(sgaps) / mean if mean else 9
        verdict = "تقریباً منظم" if cv < 0.3 else ("نیمه‌منظم" if cv < 0.6 else "نامنظم")
        out.append(f"فاصله‌ی شروع دسته‌ها: میانه {statistics.median(sgaps):.1f} ساعت، پراکندگی (CV) {cv:.2f} ← {verdict}")
    else:
        out.append("دسته‌ی کافی برای قضاوت درباره‌ی نظم نیست (حداقل ۴ دسته لازمه)؛ یک بار دیگه، چند ساعت بعد یا فردا، اسکن کن.")
    hist = {}
    for r in timed:
        h = int(r["est_tehran"][11:13])
        hist[h] = hist.get(h, 0) + 1
    out.append("ساعت‌های انتشار (تعداد): " + "، ".join(f"{h:02d}:{c}" for h, c in sorted(hist.items())))
    out.append("\nتوجه: نمونه کوچکه و فقط حدود یک روز اخیر رو می‌بینه؛ برای نتیجه‌ی مطمئن‌تر چند روز و چند ساعت مختلف اسکن کن.")
    return "\n".join(out)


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


def probe_report(r, d, how=""):
    def f(label, val):
        s = str(val)
        return f"{'✅' if val not in ('', None, 0) else '⚠️'} {label}: {s[:90]}"
    return "\n".join([
        "🔬 نمونه‌ی اول (برای تأیید سلکتورها): " + how,
        f("عنوان", r["title"]), f("عنوان تب", r["doc_title"]), f("برچسب‌ها (تعداد)", f"{r['tags_n']}  {r['tags']}"),
        f("هشتگ‌های صفحه (تعداد)", r["hashtags_n"]), f("توضیحات (طول، منبع)", f"{r['desc_len']} {r['desc_src']}"),
        f("بازدید", r["views"]), f("پسند", r["likes"]), f("تاریخ", r["published"] or r["published_rel"]),
        f("مدت (ثانیه)", r["duration_s"]),
    ])


def probe_debug(d, how=""):
    ld = video_ld(d)
    return "\n".join([
        "mode/expand: " + how,
        "doc_title: " + d.get("doc_title", ""), "h1: " + d.get("h1", ""), "og_title: " + d.get("og_title", ""),
        "keywords: " + d.get("keywords", ""), "hash_elems: " + json.dumps(d.get("hash_elems"), ensure_ascii=False),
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
        if still >= 8:
            break
        page.mouse.move(640, 700)
        page.mouse.wheel(0, 6000)
        page.keyboard.press("End")
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.evaluate("document.querySelectorAll('*').forEach(e => { if (e.scrollHeight > e.clientHeight + 50 && /(auto|scroll)/.test(getComputedStyle(e).overflowY)) e.scrollTop = e.scrollHeight; })")
        try:
            page.get_by_text(re.compile(r"^\s*(نمایش بیشتر|بارگذاری بیشتر|ویدیوهای بیشتر)\s*$")).first.click(timeout=400)
        except Exception:
            pass
        page.wait_for_timeout(1500)
    return best


VIEWS_RE = re.compile(r"[\d۰-۹][\d۰-۹,\.٬]*\s*(?:هزار|میلیون|میلیارد)?\s*بازدید")
MORE_RE = re.compile(r"^\s*(توضیحات|نمایش بیشتر|بیشتر)\s*$")
PANEL_OK_JS = """() => document.body.innerText.includes('تاریخ انتشار') || [...document.querySelectorAll('a,button,span,div,p,li')].some(e => e.children.length === 0 && (e.innerText || '').trim().startsWith('#'))"""
PREF = {"name": ""}  # روشی که اولین بار جواب داد، برای بقیه‌ی ویدیوها اول امتحان می‌شه


def expand(page):
    # پنل توضیحات (برچسب‌ها و توضیحات) پیش‌فرض بسته‌ست؛ با لمس خط بازدید یا عنوان باز می‌شه
    tries = {
        "views": lambda: page.get_by_text(VIEWS_RE).first,
        "title": lambda: page.locator("h1").first,
        "more": lambda: page.get_by_text(MORE_RE).first,
    }
    order = ([PREF["name"]] if PREF["name"] else []) + [k for k in tries if k != PREF["name"]]
    for name in order:
        try:
            tries[name]().click(timeout=2500)
            page.wait_for_timeout(1300)
            if page.evaluate(PANEL_OK_JS):
                PREF["name"] = name
                return name
        except Exception:
            continue
    return ""


def load_video(page, vid):
    page.goto(f"https://www.aparat.com/v/{vid}", wait_until="domcontentloaded", timeout=45000)
    try:
        page.wait_for_function("() => { const h = document.querySelector('h1'); return h && h.innerText.trim().length > 3; }", timeout=15000)
        page.wait_for_function("() => /بازدید/.test(document.body.innerText)", timeout=10000)
    except Exception:
        pass
    page.wait_for_timeout(1500)
    how = expand(page)
    return page.evaluate(PAGE_JS), how


def make_ctx(browser, p, mobile):
    kw = dict(locale="fa-IR", timezone_id="Asia/Tehran")
    if mobile:
        c = browser.new_context(**(p.devices.get("Pixel 7") or p.devices["Pixel 5"]), **kw)
    else:
        c = browser.new_context(viewport={"width": 1280, "height": 2200}, **kw)
    c.route("**/*", lambda r: r.abort() if r.request.resource_type in ("image", "media", "font") else r.continue_())
    return c


def main():
    from playwright.sync_api import sync_playwright
    if not re.fullmatch(r"[A-Za-z0-9_.\-]{1,40}", SLUG):
        notify("❌ اسم کانال معتبر نیست.")
        sys.exit(1)
    rows, done = [], {}
    stamp = time.strftime("%Y%m%d_%H%M")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = make_ctx(browser, p, False)
        page = ctx.new_page()
        mode = "دسکتاپ"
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
                if len(ids) < n:
                    notify_photo(page.screenshot(), f"⚠️ از «{tab}» فقط {len(ids)} از {n} لینک لود شد؛ اسکرول بیشتر لود نکرد.")
            notify("📋 لیست‌ها خوانده شد: " + " | ".join(f"{k}: {len(v)} از {N_NEW if k == 'new' else N_POP}" for k, v in lists.items()) +
                   "\nدر حال خواندن صفحه‌ی ویدیوها (نمونه‌ی اول تا چند ثانیه‌ی دیگه میاد).")
            todo = [(t, i + 1, v) for t, ids in lists.items() for i, v in enumerate(ids)]
            fails = 0
            for k, (tab, rank, vid) in enumerate(todo):
                if time.time() - T0 > 33 * 60:  # سقف زمان workflow ۴۰ دقیقه‌ست؛ قبلش نتیجه‌ی ناقص رو می‌فرستیم
                    notify("⏱ زمان اسکن به ۳۳ دقیقه رسید؛ نتیجه‌ی ناقص فرستاده می‌شه.")
                    break
                if vid in done:
                    done[vid]["tab"] = "new+pop"
                    done[vid]["rank_pop"] = rank
                    continue
                try:
                    d, how = load_video(page, vid)
                    r = parse(d, vid, tab, rank)
                    r["panel"] = how
                    if len(rows) > 0 and r["views"] is not None and not r["tags_n"]:
                        # بدون برچسب: یک بار دوباره بارگذاری (ممکنه پنل باز نشده باشه)
                        d_b, how_b = load_video(page, vid)
                        r_b = parse(d_b, vid, tab, rank)
                        if r_b["tags_n"]:
                            d, how, r = d_b, how_b, r_b
                        r["panel"], r["retried"] = how, 1
                    if len(rows) == 0 and not (r["tags_n"] or r["hashtags_n"]):
                        # دسکتاپ برچسب نداد: همون ویدیو رو با نمای موبایل امتحان می‌کنیم و اگه جواب داد، بقیه هم موبایلی خونده می‌شن
                        ctx2 = make_ctx(browser, p, True)
                        page2 = ctx2.new_page()
                        PREF["name"] = ""
                        d2, how2 = load_video(page2, vid)
                        r2 = parse(d2, vid, tab, rank)
                        if r2["tags_n"] or r2["hashtags_n"]:
                            page, ctx, d, how, r, mode = page2, ctx2, d2, how2, r2, "موبایل"
                            r["panel"] = how
                        else:
                            ctx2.close()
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
                add_time_fields(r, time.time())
                rows.append(r)
                done[vid] = r
                if len(rows) == 1:
                    how_txt = f"حالت {mode}، باز کردن پنل: {how or 'نشد'}"
                    notify(probe_report(r, d, how_txt))
                    notify_doc("probe_debug.txt", probe_debug(d, how_txt))
                    try:
                        notify_photo(page.screenshot(), "صفحه‌ی اولین ویدیو (بدون تصویر و ویدیو)")
                    except Exception:
                        pass
                    if r["views"] is None or not (r["tags_n"] or r["hashtags_n"]):
                        notify("⚠️ بازدید یا برچسب‌ها خونده نشد؛ اسکن متوقف شد تا سلکتور درست بشه (probe_debug.txt و اسکرین‌شات رو نگاه کن).")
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
                try:
                    notify(time_report(rows))
                except Exception as e:
                    print("time_report failed", type(e).__name__)
            browser.close()


if __name__ == "__main__":
    main()

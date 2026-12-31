import math, textwrap, os, re, sys, json, time, base64, wave, importlib, traceback, atexit, difflib, random, shutil, subprocess, threading, datetime as dt
from collections import Counter
import jdatetime
import requests
from playwright.sync_api import sync_playwright

TOKEN = os.environ["TG_BOT_TOKEN"]
OWNER = os.environ["TG_OWNER_ID"]
CHAT = OWNER  # گیرنده‌ی پیام‌ها؛ بعد از دانلود پیام اول با چت فرستنده‌ی ویدیو عوض می‌شه
CHANNEL = (os.environ.get("CHANNEL") or "main").strip().lower() or "main"

def aparat_creds(ch):
    # main: APARAT_USER / APARAT_PASS؛ بقیه: APARAT_USER_<KEY> / APARAT_PASS_<KEY> از ALL_SECRETS
    try:
        sec = {k.upper(): v for k, v in json.loads(os.environ.get("ALL_SECRETS") or "{}").items()}
    except Exception:
        sec = {}
    if ch == "main":
        return (os.environ.get("APARAT_USER") or sec.get("APARAT_USER", "")), (os.environ.get("APARAT_PASS") or sec.get("APARAT_PASS", ""))
    k = ch.upper()
    return sec.get("APARAT_USER_" + k, ""), sec.get("APARAT_PASS_" + k, "")

USER, PASS = aparat_creds(CHANNEL)


def brand_name(ch):
    # Secret اختیاری: BRAND برای main، BRAND_<KEY> برای بقیه
    try:
        sec = {k.upper(): v for k, v in json.loads(os.environ.get("ALL_SECRETS") or "{}").items()}
    except Exception:
        return ""
    return str(sec.get("BRAND" if ch == "main" else "BRAND_" + ch.upper(), "")).strip()


BRAND = brand_name(CHANNEL)


GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")


def channel_gemini_key(ch):
    # Secret اختیاری GEMINI_KEY_<KEY>؛ اگه نباشه همون GEMINI_API_KEY
    try:
        sec = {k.upper(): v for k, v in json.loads(os.environ.get("ALL_SECRETS") or "{}").items()}
    except Exception:
        return GEMINI_KEY
    return str(sec.get("GEMINI_KEY_" + ch.upper(), "")).strip() or GEMINI_KEY


GEMINI_KEY = channel_gemini_key(CHANNEL)

MODEL = os.environ.get("MODEL") or "gemini-3.5-flash-lite"
SCHED_START = os.environ.get("SCHED_START", "").strip()
SCHED_STEP = int(os.environ.get("SCHED_STEP") or 0)
DESC_AI = (os.environ.get("DESC_AI") or "1").strip() != "0"  # /tozih off: جمینای توضیحات نمی‌نویسه
NEWLIST = (os.environ.get("NEWLIST") or "0").strip() == "1"  # /newlist on: لیست پخش پر → لیست بعدی با شماره
_OPTS = (os.environ.get("ONVAN") or "0").strip().split("+")  # مثلاً «2+sub»: حالت عنوان و گزینه‌ی زیرنویس
SUB_ON = "sub" in _OPTS[1:]  # /sub on
# /wm on : لوگو و اسم؛ لوگوی داخل کد مال «کانال تک» (کلید main) است و روی کانال دیگه نمی‌شینه
LOGO_CHANNEL, LOGO_NAME = "main", "کانال تک"
WM_ON = "wm" in _OPTS[1:] and (os.environ.get("CHANNEL") or "main").strip().lower() == LOGO_CHANNEL
PROMO_ON = "promo" in _OPTS[1:]  # /promo on : پیام حمایت
DUB = "multi" if "dub" in _OPTS[1:] else "one" if "dub1" in _OPTS[1:] else "fast" if "dubfast" in _OPTS[1:] else ""  # /dub on | /dub one
ONVAN_PRO = _OPTS[0] == "1"  # /onvan pro on: پرامپت «عنوان پرو»
HYBRID = _OPTS[0] == "3"  # /onvan mix: فرمول ترکیبی (داستان / عبارت سری جدید / دسته)
ONVAN_MAX = _OPTS[0] == "2"  # /onvan max on: «پرو مکس»، عنوان و برچسب با فرمول ثابت
DEVICE_RE = re.compile(os.environ.get("DEVICE_PATTERN") or "Linux")
MIN_TAGS, MAX_TAGS = 3, 5
PL_MAX, PL_WARN = 100, 90
API = f"https://api.telegram.org/bot{TOKEN}"
STATE = {"cats": None, "playlists": {}, "last_slot": None, "created": set()}
SEQ = {"n": 0}  # شماره‌ی ویدیوی در حال آپلود (بخش‌های بریده‌شده هم جدا شمرده می‌شن)
procs = {}
TEHRAN = dt.timezone(dt.timedelta(hours=3, minutes=30))

def parse_items(s):
    out, seen = [], set()
    for part in re.split(r"[,\s]+", s):
        if not part.strip():
            continue
        v, _, c = part.partition("+")
        v = int(v)
        if v in seen:
            continue
        seen.add(v)
        out.append((v, int(c) if c.strip() else None))
    return out

ITEMS = parse_items(os.environ["MESSAGE_IDS"])

FALLBACK_CATS = ["خانه و زندگی", "محیط زیست", "مالی و اقتصادی", "اجتماعی", "علوم پایه",
                 "فرهنگ و هنر", "استایل و مد", "سلامت و تندرستی", "غذا و نوشیدنی",
                 "خودرو و وسایل نقلیه", "کودک و خانواده", "قانون و سیاست",
                 "فناوری و رایانه", "سفر و گردشگری", "حیوانات", "کسب و کار"]
MONTHS = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
          "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]
HDR = re.compile("(" + "|".join(MONTHS) + r")\s+([0-9۰-۹]{4})")

KEYS = {"عنوان": "title", "توضیحات": "description", "دسته": "category",
        "برچسب": "tags", "انتشار": "mode", "کانال": "channel"}
PAT = re.compile(r"^\s*(عنوان|توضیحات|دسته|برچسب(?:\u200c?ها)?|انتشار|کانال)\s*[:：]\s*(.*)$")
LINK_RE = re.compile(r"(?:https?://)?(?:www\.)?aparat\.com/v/([A-Za-z0-9_-]+)")

SYSTEM = """You write Aparat (Persian video site) metadata in natural Persian so the video ranks well in Google and Aparat search.
Return ONLY a JSON object with keys: title, description, category, tags, playlist.
- First choose the main search phrase: what a Persian-speaking viewer would type in Google to find this video (2-4 words, taken from the caption). Never invent facts, numbers or links.
- title: use the space well: 45 to 60 characters (never more than 60; a title under 40 characters is too short). Start with the main search phrase, then add specific details such as what happens, the theme, names from owner_note or the caption, or the kind of video. Honest, readable by a human, no keyword stuffing, no clickbait. Persian letters only: no English letters anywhere in the title (write foreign names in Persian letters).
- description: 3-5 short sentences, max 1000 characters. The first sentence contains the main search phrase and says what the video is about. Then say what the viewer sees or learns, using related search phrases naturally. End with a short friendly call to comment or follow. No links, no hashtags, no repeated words.
- tags: exactly 5 different short tags written ONLY in Persian letters (1-4 words, no commas, no English letters: write foreign names in Persian letters): the main search phrase; the main phrase plus جدید or another true modifier; a type word plus the name (کارتون X, بازی X, آموزش X, برنامه کودک X); a related search with the context of the video; and one common alternative spelling or joined form that people really type, only if it is real.
- You only see the caption, not the video. The caption may be copied from a downloader bot and contain junk (bot usernames, quality like 480p, language codes, foreign words, arrows, emojis): ignore the junk and use only the real title and hashtags.
- series_name (optional): the series, game or character name chosen by the owner, in Persian letters. It MUST be the first phrase of the title (exactly as written) and the first tag; build the rest of the title and the other tags around it.
- known_names (optional): exact Persian spellings of names that appear in the caption or owner_note; whenever such a name is needed, write it exactly like this, in Persian letters.
- owner_note (optional): extra facts written by the channel owner, for example names of characters in the video. It is the most reliable source; use it for title, description and tags. If it is missing, rely on the caption.
- An image (the video cover) may be attached. Use it only to understand the topic; name a cartoon, game, comic or anime character only if you are completely sure; if a character only looks similar to another one, do NOT name it and use a general word instead (for example سوپرقهرمان‌ها, شخصیت‌های کارتونی). Never name real people, and never invent anything that is not in the caption, owner_note or image.
- Write correct Persian word order; a title that is a question ends with ؟.
- category: MUST be copied exactly from CATEGORIES.
- playlist: MUST be copied exactly from PLAYLISTS, or "" if none fits.
- If a field is listed in already_provided, repeat it unchanged."""

# «عنوان پرو» (/onvan pro on): الگوی کانال‌های پربازدید که از اسکن رنگارنگ درآمد (۷۸ ویدیو):
# عنوان تا ۱۰۰ کاراکتر از چند عبارت جستجوی کوتاه با جداکننده‌ی مختلف؛ بخش اول تا «؛» همون عبارت دقیق جستجو؛ موضوع خاص ویدیو آخر؛
# ۵ برچسب شامل املای جایگزین؛ توضیحات با ستون هشتگ. همه‌ی کلمه‌ها باید درباره‌ی خود ویدیو راست باشن.
SYSTEM_PRO = """You write Aparat (Persian video site) metadata in Persian so the video ranks well in Google and Aparat search. Keyword-rich titles are wanted, but every word must be true for this video.
Return ONLY a JSON object with keys: title, description, category, tags, playlist.
- First choose the main search phrase: exactly what a Persian-speaking viewer would type in Google to find this video (2-4 words, in its most common spelling, taken from the caption or owner_note). Never invent facts, numbers or links.
- title: a keyword title of 95 to 100 characters: as close to 100 as possible and NEVER more than 100 (count carefully). It is NOT a sentence: it is 4 to 6 short search phrases joined by separators. Rules: (1) the first phrase is the main search phrase exactly as people type it: the series, game or character name (at most one extra word), in Persian letters; (2) the next phrases are other things people search for the same video: the main phrase or a character/game/series name plus a modifier that is TRUE for this video, such as جدید, کارتون, برنامه کودک, انیمیشن, بازی, آموزش (طولانی, دوبله فارسی, کامل, قسمت only if the caption or owner_note supports it); (3) put what is specific to THIS video (what happens, the challenge, the level, the song or episode name) as the LAST phrase, 2-5 words, so no two videos get the same title; (4) join the phrases ONLY with the separators listed in title_separators, copied exactly including their spaces; if two separators are listed use both; never use ؛ unless it is in the list; (5) never end with a separator, no emoji, no question marks, never repeat the same phrase twice; NEVER write the word آپارات anywhere in the title; no filler adjectives that nobody searches for (با کیفیت, جذاب, عالی, فوق‌العاده, بهترین, زیبا); (6) PERSIAN LETTERS ONLY: no English letters anywhere in the title, even if the caption or chapter title is English: translate it or write foreign names in Persian letters (use known_names).
- description: max 1200 characters. First line: one short sentence with the main search phrase saying what the video is about. Then 2-3 short sentences about what the viewer sees, using related search phrases. Then a column of 8 to 15 hashtags, one per line, Persian letters only, words joined with underscores, all about this video: the main phrase, the phrase plus جدید, the phrase plus طولانی (only if true), the character/game/series name, کارتون_ and برنامه_کودک_ variants when they fit, and one common alternative spelling. No links, nothing invented.
- tags: exactly 5 different short tags written ONLY in Persian letters (1-4 words, no commas, no English letters: write foreign names in Persian letters): the main search phrase; the main phrase plus جدید or another true modifier; a type word plus the name (کارتون X, بازی X, آموزش X, برنامه کودک X); a related search with the context of the video; and one common alternative spelling or joined form that people really type (for example ماینکرفت and ماین کرافت). Never invent a spelling nobody uses.
- You only see the caption, not the video. The caption may be copied from a downloader bot and contain junk (bot usernames, quality like 480p, language codes, foreign words, arrows, emojis): ignore the junk and use only the real title and hashtags.
- series_name (optional): the series, game or character name chosen by the owner, in Persian letters. It MUST be the first phrase of the title (exactly as written) and the first tag; build the rest of the title and the other tags around it.
- known_names (optional): exact Persian spellings of names that appear in the caption or owner_note; whenever such a name is needed, write it exactly like this, in Persian letters.
- owner_note (optional): extra facts written by the channel owner, for example names of characters or the game in the video. It is the most reliable source; use it for title, description and tags. If it is missing, rely on the caption.
- An image (the video cover) may be attached. Use it only to understand the topic; name a cartoon, game, comic or anime character only if you are completely sure; if a character only looks similar to another one, do NOT name it and use a general word instead (for example سوپرقهرمان‌ها, شخصیت‌های کارتونی). Never name real people, and never invent anything that is not in the caption, owner_note or image.
- category: MUST be copied exactly from CATEGORIES.
- playlist: MUST be copied exactly from PLAYLISTS, or "" if none fits.
- If a field is listed in already_provided, repeat it unchanged."""

SYSTEM_TAGS = """Return ONLY a JSON object {"tags": [...]}. Give exactly need_tags NEW short Persian tags for an Aparat video: Persian letters only (no English letters, write foreign names in Persian letters), 1-4 words, no commas, different from every tag in existing_tags. Use the same pattern as a good tag set: the main search phrase, the phrase plus جدید or another true modifier, a type word plus the name (کارتون X, بازی X, آموزش X, برنامه کودک X), a related search, one common alternative spelling that people really type. Use only facts from caption and owner_note; never invent anything."""

SYSTEM_TITLE_FA = """Return ONLY a JSON object {"title": "..."}. The Persian video title current_title contains English letters. Rewrite it with Persian letters ONLY: translate English words into Persian and write foreign names in Persian letters (use the exact spellings in known_names when they apply). Keep the same structure, the same order of phrases, the same separators and about the same length (never more than 100 characters), and do not add facts that are not in caption or owner_note."""

SYSTEM_TITLE_FIX = """Return ONLY a JSON object {"title": "..."}. You get a Persian keyword title for an Aparat video (current_title), the facts about the video (caption, owner_note), the allowed separators (title_separators) and the titles already used (used_titles). Rewrite the title so that: it is 95 to 100 characters long (NEVER more than 100, count carefully); it is not identical to any title in used_titles; it keeps the first phrase and the video-specific last phrase of current_title; it only adds phrases that are true for this video (the main phrase or the name plus a modifier like جدید, کارتون, برنامه کودک, بازی; طولانی only if the caption says so); it is joined only with the separators in title_separators (copied exactly with their spaces); no phrase repeated twice, never contains the word آپارات, no emoji, no filler adjectives nobody searches for (با کیفیت, جذاب, عالی, فوق‌العاده, بهترین), never ends with a separator, Persian letters only (no English letters; use known_names)."""

# جداکننده‌های عنوان با وزن نزدیک به فراوانی‌شون توی اسکن رنگارنگ (،  ,  -  بیشتر؛ ؛ فقط توی چند سری، پس اینجا نیست).
# هر ویدیو ۱ یا ۲ تا از این‌ها رو تصادفی می‌گیره تا عنوان‌ها شبیه هم نشن.
SEP_POOL = [(" ، ", 6), ("،", 3), (" , ", 5), (",", 3), (" - ", 5), ("-", 4), ("/", 2), (" : ", 1), ("::", 1)]
USED_TITLES = set()  # عنوان‌های همین ران؛ برای جلوگیری از عنوان تکراری توی یک دسته


def pick_separators():
    pool = SEP_POOL[:]
    out = []
    for _ in range(random.choice((1, 2, 2))):
        sep = random.choices([p[0] for p in pool], weights=[p[1] for p in pool])[0]
        out.append(sep)
        pool = [p for p in pool if p[0].strip() != sep.strip()]
    return out


def drop_word(t, seps, word="آپارات"):
    """عبارتی که فقط «آپارات» باشه (اول، وسط یا آخر عنوان) همراه یکی از جداکننده‌هاش حذف می‌شه."""
    seps_all = sorted({s for s in (list(seps or []) + [" - ", " ، ", " | ", "، ", " ؛ "]) if s}, key=len, reverse=True)
    parts = re.split("(" + "|".join(re.escape(s) for s in seps_all) + ")", t)
    phrases, joins = parts[0::2], parts[1::2]
    out, out_joins = [], []
    for i, ph in enumerate(phrases):
        if ph.strip() == word:
            continue
        if out:
            out_joins.append(joins[i - 1] if i - 1 < len(joins) else seps_all[0])
        out.append(ph)
    res = "".join(x for pair in zip(out, out_joins + [""]) for x in pair)
    return res.strip() or t


def pad_title(t, tags, seps, n=100, goal=96):
    """جمینای معمولاً عنوان رو کوتاه‌تر از ۱۰۰ می‌نویسه؛ عبارت‌های راست از برچسب‌های همین ویدیو ته عنوان اضافه می‌شن تا نزدیک سقف برسه (کلمه‌ی «آپارات» اضافه نمی‌شه)."""
    t = fit_title(t, n)
    sep = (seps or [" - "])[-1]
    for extra in list(tags):
        if len(t) >= goal:
            break
        e = str(extra).strip()
        if not e or e in t:
            continue
        cand = t + sep + e
        if len(cand) <= n:
            t = cand
    return t


# املای فارسیِ اسم‌های معروف (از اسکن رنگارنگ و عنوان‌های خود کانال)؛ اگه اسم توی کپشن یا owner_note باشه همین املا به جمینای داده می‌شه
NAME_HINTS = {
    "vlad and niki": "ولاد و نیکی", "vlad niki": "ولاد و نیکی", "vlad & niki": "ولاد و نیکی",
    "diana and roma": "دیانا و روما", "kids diana show": "دیانا و روما", "like nastya": "ناستیا",
    "spongebob": "باب اسفنجی", "sponge bob": "باب اسفنجی", "patrick": "پاتریک",
    "spider man": "اسپایدرمن", "spiderman": "اسپایدرمن", "cocomelon": "کوکوملون",
    "minecraft": "ماینکرفت", "sprunki": "اسپرانکی", "roblox": "روبلاکس", "backrooms": "بک رومز",
}


def names_for(text):
    t = re.sub(r"[_\-]+", " ", str(text or "").lower())
    return {k: v for k, v in NAME_HINTS.items() if k in t}


def strip_latin(t):
    """آخرین چاره: کلمه‌های لاتین از عنوان حذف می‌شن و جداکننده‌های تکراری مرتب."""
    t = re.sub(r"[A-Za-z][A-Za-z0-9'’!?.:&\-]*", " ", str(t or ""))
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"(\s*[،,/:\-]+\s*)(?:[،,/:\-]+\s*)+", r"\1", t)
    return t.strip(" ،,/:-")


def ensure_alt_spelling(tags):
    """برچسب جایگزین: شکل چسبیده‌ی اسم اصلی (ماین کرافت ← ماینکرافت)؛ اگه جمینای نذاشته باشه جای آخرین برچسب میاد."""
    if len(tags) < 2:
        return tags
    main = tags[0]
    w = main.split()
    if not (len(w) == 2 or (len(w) == 3 and w[1] == "و")):
        return tags
    joined = "".join(w)
    norm = lambda x: x.replace(" ", "").replace("\u200c", "")
    if len(joined) < 6 or any(norm(t) == norm(main) and t != main for t in tags[1:]):
        return tags
    out = list(tags)
    if len(out) >= MAX_TAGS:
        out[-1] = joined
    else:
        out.append(joined)
    return out


SERIES_RE = re.compile(r"^\s*(?:سری|سریال|series)\s*[:：]\s*(.+?)\s*$", re.I | re.M)


def parse_series(*texts):
    """خط «سری: اسم» توی کپشن کاور (یا کپشن ویدیو)؛ فقط اسم فارسی قبول می‌شه."""
    for t in texts:
        m = SERIES_RE.search(str(t or ""))
        if m:
            v = re.sub(r"\s+", " ", m.group(1)).strip()[:40]
            if v and not re.search(r"[A-Za-z]", v):
                return v
    return ""


def put_series_first(title, series, seps, n=100):
    """اسم سری اولین عبارت عنوان بشه؛ اگه از ۱۰۰ بلندتر شد، عبارت‌های وسط حذف می‌شن (اولی و آخری که موضوع ویدیوئه می‌مونن)."""
    t = str(title or "").strip()
    if t.startswith(series):
        return t
    parts = [x.strip() for x in re.split(r"\s*[،,/:؛\-]+\s*", t) if x.strip() and x.strip() != series]
    seps = seps or [" - "]
    def join(ph):
        out = ph[0]
        for i, x in enumerate(ph[1:]):
            out += seps[i % len(seps)] + x
        return out
    ph = [series] + parts
    while len(join(ph)) > n and len(ph) > 3:
        ph.pop(len(ph) // 2)
    return fit_title(join(ph), n)


def put_series_tag(tags, series):
    return ([series] + [t for t in tags if t != series])[:MAX_TAGS]


def persian_tag(t):
    t = re.sub(r"\s+", " ", str(t or "").replace("#", " ").replace("،", " ").replace(",", " ")).strip()
    return t if t and not re.search(r"[A-Za-z]", t) else ""

# ---------------- helpers ----------------
def notify(text):
    try:
        requests.post(API + "/sendMessage", data={"chat_id": CHAT, "text": text[:4000]}, timeout=20)
    except Exception:
        print("notify failed")

def notify_owner(text):
    # خلاصه برای مالک وقتی ویدیو مال کاربر دیگه‌ایه
    if str(CHAT) == str(OWNER):
        return
    try:
        requests.post(API + "/sendMessage", data={"chat_id": OWNER, "text": text[:4000]}, timeout=20)
    except Exception:
        print("notify failed")

def resolve_chat(mid, wait=45):
    """tg_fetch بعد از خوندن پیام، آیدی چت فرستنده رو توی chat_<id>.txt می‌نویسه (آیدی چت توی ورودی‌های عمومی workflow نمی‌ره)."""
    global CHAT
    fn = f"chat_{mid}.txt"
    end = time.time() + wait
    while time.time() < end:
        if os.path.exists(fn):
            try:
                with open(fn, encoding="utf-8") as fh:
                    v = fh.read().strip()
                os.remove(fn)
                if v:
                    CHAT = v
                    return
            except Exception:
                pass
        pr = procs.get(mid)
        if pr is not None and pr.poll() is not None:
            return
        time.sleep(0.5)

def notify_photo(png, caption):
    try:
        requests.post(API + "/sendPhoto", data={"chat_id": CHAT, "caption": caption[:1000]},
                      files={"photo": ("e.png", png)}, timeout=60)
    except Exception:
        print("notify failed")

FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
def fa(n):
    return str(n).translate(FA_DIGITS)

def to_int(s):
    s = s.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    m = re.search(r"\d+", s)
    return int(m.group()) if m else 0

def to_float(s):
    s = s.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫،", "01234567890123456789.."))
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return 0.0

# ---------------- نوار وضعیت زنده (یک پیام که ویرایش می‌شه و پین می‌شه) ----------------
STATUS_PIN = os.environ.get("STATUS_PIN", "1") != "0"
UP_RE = re.compile(r"([0-9۰-۹][0-9۰-۹.,٫]*)\s*مگ\s*از\s*([0-9۰-۹][0-9۰-۹.,٫]*)\s*مگ")

def fmt_elapsed(sec):
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return fa(f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}")

class Status:
    def __init__(self, total):
        self.total, self.t0 = total, time.time()
        self.done, self.idx, self.label, self.frac = 0, None, "", 0.0
        self.mid, self.last_text, self.last_t = None, "", 0.0
        self.pinned, self.finished = False, False

    def overall(self):
        return max(0.0, min(1.0, (self.done + self.frac) / max(self.total, 1)))

    def render(self, head=None, frac=None):
        f = self.overall() if frac is None else frac
        n = int(round(f * 10))
        bar = "█" * n + "░" * (10 - n)
        if head is None:
            head = "⚙️ " + (f"گروه {fa(self.total)} ویدیویی" if self.total > 1 else "آپلود ویدیو")
            if CHANNEL != "main":
                head += f" ({CHANNEL})"
            where = f"ویدیو {fa(self.idx)} از {fa(self.total)}: " if self.idx else ""
            body = f"\n{where}{self.label}"
        else:
            body = ""
        return f"{head}\n{bar} {fa(int(f * 100))}٪{body}\n⏱ {fmt_elapsed(time.time() - self.t0)}"

    def _send(self, text):
        try:
            if self.mid is None:
                r = requests.post(API + "/sendMessage", data={
                    "chat_id": CHAT, "text": text, "disable_notification": "true"}, timeout=20)
                self.mid = r.json()["result"]["message_id"]
                if STATUS_PIN:
                    pr = requests.post(API + "/pinChatMessage", data={
                        "chat_id": CHAT, "message_id": self.mid, "disable_notification": "true"}, timeout=20)
                    self.pinned = bool(pr.json().get("ok"))
            else:
                requests.post(API + "/editMessageText", data={
                    "chat_id": CHAT, "message_id": self.mid, "text": text}, timeout=20)
            self.last_text, self.last_t = text, time.time()
        except Exception:
            pass  # نوار وضعیت هیچ‌وقت نباید آپلود رو خراب کنه

    def push(self, gap=4.0):
        if self.finished:
            return
        if self.mid is not None and time.time() - self.last_t < gap:
            return
        text = self.render()
        if text != self.last_text:
            self._send(text)

    def set(self, idx, label, frac):
        changed = (idx, label) != (self.idx, self.label)
        self.idx, self.label, self.frac = idx, label, frac
        self.push(1.5 if changed else 4.0)

    def _unpin(self):
        if self.pinned and self.mid is not None:
            try:
                requests.post(API + "/unpinChatMessage", data={"chat_id": CHAT, "message_id": self.mid}, timeout=20)
            except Exception:
                pass
            self.pinned = False

    def finish(self, head, frac=1.0):
        if self.finished:
            return
        self._send(self.render(head=head, frac=frac))
        self.finished = True
        self._unpin()

    def close(self):  # atexit: اگه اجرا وسط کار تموم شد، پیام و پین کهنه نمونه
        if not self.finished and self.mid is not None:
            self.finish("⚠️ اجرا نیمه‌کاره تموم شد", frac=self.overall())

# ---------- سرور اجرا: کشور و شهر و شرکت + تأخیر تا آپارات (فقط گزارش؛ هر خطایی بی‌صدا نادیده گرفته می‌شه) ----------
# هدف: پیدا کردن اینکه رانرهای GitHub از کجا باز می‌شن و آپلود از کجاها سریع‌تره (کنار سرعت آپلود توی پیام «منتشر شد»).
RUNNER = {"text": ""}


def _geo():
    import urllib.request
    for url in ("https://ipinfo.io/json", "https://ipwho.is/"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "curl/8"})
            d = json.loads(urllib.request.urlopen(req, timeout=6).read().decode())
            cc = d.get("country") if "ipinfo" in url else d.get("country_code")
            org = d.get("org") or (d.get("connection") or {}).get("org") or ""
            org = re.sub(r"^AS\d+\s+", "", str(org))
            if cc:
                return " · ".join(x for x in (str(cc), d.get("city") or "", org) if x)
        except Exception:
            continue
    return ""


def _aparat_rtt():
    import socket
    v = []
    for _ in range(3):
        try:
            t = time.time()
            socket.create_connection(("www.aparat.com", 443), timeout=5).close()
            v.append(int((time.time() - t) * 1000))
        except Exception:
            pass
    return sorted(v)[len(v) // 2] if v else None


def probe_runner():
    try:
        txt = _geo() or "نامشخص"
        rtt = _aparat_rtt()
        if rtt is not None:
            txt += f" | تأخیر تا آپارات {rtt}ms"
        RUNNER["text"] = txt
    except Exception:
        pass


try:
    threading.Thread(target=probe_runner, daemon=True).start()
except Exception:
    pass

S = Status(len(ITEMS))
atexit.register(S.close)

def upload_pct(page):
    try:
        m = UP_RE.search(page.inner_text("body"))
    except Exception:
        return None
    if not m:
        return None
    a, b = to_float(m.group(1)), to_float(m.group(2))
    return min(a / b, 1.0) if b else None

def wait_ready(page, idx):
    """منتظر پایان آپلود به آپارات (تا ۴۵ دقیقه) و نمایش درصد آپلود روی نوار وضعیت."""
    ready = page.get_by_text("آماده انتشار").first
    deadline = time.time() + 45 * 60
    while time.time() < deadline:
        try:
            if ready.is_visible():
                return
        except Exception:
            pass
        pct = upload_pct(page)
        if pct is not None:
            S.set(idx, f"آپلود به آپارات {fa(int(pct * 100))}٪", 0.3 + 0.55 * pct)
        page.wait_for_timeout(4000)
    raise RuntimeError("آپلود به آپارات بیشتر از ۴۵ دقیقه طول کشید")

def parse_caption(text):
    data, cur = {}, None
    for line in text.splitlines():
        m = PAT.match(line)
        if m:
            k = m.group(1)
            cur = KEYS["برچسب" if k.startswith("برچسب") else k]
            data[cur] = m.group(2)
        elif cur:
            data[cur] += "\n" + line
    data = {k: v.strip() for k, v in data.items()}
    data["tags"] = [t.strip() for t in re.split(r"[،,\n]", data.get("tags", "")) if t.strip()]
    return data

# ---------------- فصل‌ها: تشخیص از کپشن کاور و برش با ffmpeg ----------------
# توضیحات یوتیوب رو توی کپشن کاور می‌ذاری؛ خط‌هایی که با زمان شروع می‌شن (00:00 عنوان) فصل حساب می‌شن و ویدیو به همون بخش‌ها بریده می‌شه.
FA2EN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")  # فارسی به انگلیسی؛ جدا از FA_DIGITS (انگلیسی به فارسی) که fa() ازش استفاده می‌کنه
CH_RE = re.compile(r"^\s*[-•▪\u2022]?\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\b\s*[-–—:|.)]*\s*(.*\S)\s*$")
MIN_PART = 45  # ثانیه؛ بخش کوتاه‌تر به بخش قبلی می‌چسبه


def parse_chapters(text):
    seen, out = set(), []
    for line in str(text or "").translate(FA2EN).splitlines():
        m = CH_RE.match(line)
        if not m:
            continue
        h, mi, se, title = m.groups()
        if int(se) > 59:
            continue
        sec = int(h or 0) * 3600 + int(mi) * 60 + int(se)
        if sec in seen:
            continue
        seen.add(sec)
        out.append((sec, title.strip()))
    return sorted(out) if len(out) >= 2 else []


def notes_without_chapters(text, limit=700):
    keep = [l.strip() for l in str(text or "").translate(FA2EN).splitlines() if l.strip() and not CH_RE.match(l)]
    return "\n".join(keep)[:limit]


def fit_chapters(chs, dur, min_len=MIN_PART):
    """[(شروع، عنوان)] + طول ویدیو -> [{start,end,title}]؛ اولی از صفر شروع می‌شه و بخش‌های کوتاه ادغام می‌شن. کمتر از ۲ بخش = بدون برش."""
    chs = list(chs)
    if chs and chs[0][0] > 0:
        chs[0] = (0, chs[0][1])
    out = []
    for i, (st, t) in enumerate(chs):
        if st >= dur - 1:
            break
        en = min(chs[i + 1][0] if i + 1 < len(chs) else dur, dur)
        out.append({"start": st, "end": en, "title": t})
    merged = []
    for c in out:
        if merged and c["end"] - c["start"] < min_len:
            merged[-1]["end"] = c["end"]
        else:
            merged.append(c)
    if len(merged) >= 2 and merged[0]["end"] - merged[0]["start"] < min_len:
        merged[1]["start"] = merged[0]["start"]
        merged = merged[1:]
    return merged if len(merged) >= 2 else []


def fmt_ts(sec):
    sec = int(sec)
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60:02d}:{sec % 60:02d}"


FF = {"ffmpeg": "ffmpeg", "ffprobe": "ffprobe", "tried": False, "ok": False, "reason": ""}


def _apt_ffmpeg():
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    try:
        # خطای «apt-get update» (مثلاً یک مخزن خراب) نباید جلوی نصب رو بگیره؛ منتظر آزاد شدن قفل apt هم می‌مونیم
        subprocess.run(["sudo", "-n", "apt-get", "-o", "DPkg::Lock::Timeout=180", "update", "-qq"], capture_output=True, text=True, timeout=240, env=env)
        r = subprocess.run(["sudo", "-n", "apt-get", "-o", "DPkg::Lock::Timeout=180", "install", "-y", "-qq", "--no-install-recommends", "ffmpeg"],
                           capture_output=True, text=True, timeout=480, env=env)
    except Exception as e:
        return False, f"apt: {type(e).__name__}"
    if r.returncode == 0 and shutil.which("ffmpeg"):
        return True, ""
    return False, "apt: " + ((r.stderr or r.stdout or "")[-160:]).replace("\n", " ")


def _pip_ffmpeg():
    # راه دوم: فایل اجرایی ffmpeg که داخل بسته‌ی پایتونی imageio-ffmpeg میاد (بدون apt؛ ffprobe نداره)
    try:
        r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check", "imageio-ffmpeg"],
                           capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            return None, "pip: " + ((r.stderr or "")[-120:]).replace("\n", " ")
        import importlib
        exe = importlib.import_module("imageio_ffmpeg").get_ffmpeg_exe()
        return (exe, "") if exe and os.path.exists(exe) else (None, "pip: exe not found")
    except Exception as e:
        return None, f"pip: {type(e).__name__}"


def ensure_ffmpeg():
    """ffmpeg آماده‌ست؟ اول چیزی که روی ران هست، بعد apt، بعد pip. بار اول نتیجه رو ذخیره می‌کنیم تا برای هر ویدیو دوباره تلاش نشه."""
    if FF["tried"]:
        return FF["ok"]
    FF["tried"] = True
    if shutil.which("ffmpeg"):
        FF["ok"] = True
        FF["ffprobe"] = "ffprobe" if shutil.which("ffprobe") else None
        return True
    ok, why1 = _apt_ffmpeg()
    if ok:
        FF["ok"], FF["ffprobe"] = True, ("ffprobe" if shutil.which("ffprobe") else None)
        return True
    exe, why2 = _pip_ffmpeg()
    if exe:
        FF["ok"], FF["ffmpeg"], FF["ffprobe"] = True, exe, None
        return True
    FF["reason"] = f"{why1} | {why2}"[:300]
    return False


def probe_duration(path):
    if FF.get("ffprobe"):
        r = subprocess.run([FF["ffprobe"], "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", path],
                           capture_output=True, text=True, timeout=60)
        if not r.stdout.strip():
            raise RuntimeError("مدت فایل خونده نشد: " + (r.stderr or "")[-200:])
        return float(r.stdout.strip())
    r = subprocess.run([FF["ffmpeg"], "-hide_banner", "-i", path], capture_output=True, text=True, timeout=60)  # بدون ffprobe: مدت از خروجی ffmpeg
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr or "")
    if not m:
        raise RuntimeError("مدت ویدیو خونده نشد")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def cut_part(src, start, end, dst):
    # بدون دوباره‌کدگذاری (سریع)؛ شروع برش روی نزدیک‌ترین کی‌فریم قبلی می‌افته و ممکنه چند ثانیه جابه‌جا باشه
    r = subprocess.run([FF["ffmpeg"], "-y", "-loglevel", "error", "-ss", str(start), "-i", src, "-t", str(max(end - start, 1)), "-c", "copy",
                        "-avoid_negative_ts", "make_zero", "-movflags", "+faststart", dst], capture_output=True, text=True, timeout=900)
    if r.returncode != 0 or not os.path.exists(dst) or os.path.getsize(dst) < 10000:
        raise RuntimeError("برش ناموفق: " + (r.stderr or "")[-200:])


def grab_frame(src, at, dst):
    r = subprocess.run([FF["ffmpeg"], "-y", "-loglevel", "error", "-ss", str(max(at, 0)), "-i", src, "-frames:v", "1", "-q:v", "3", dst],
                       capture_output=True, text=True, timeout=120)
    return r.returncode == 0 and os.path.exists(dst) and os.path.getsize(dst) > 1000


def closest(v, options):
    v = (v or "").strip()
    if v in options:
        return v
    m = difflib.get_close_matches(v, options, n=1, cutoff=0.6)
    return m[0] if m else ""

def start_fetch(mid, cid=None):
    # ویدیو و کاورش توی یک پروسه و یک اتصال دانلود می‌شن (یک لاگین تلگرام، نه دو تا)
    if mid not in procs:
        args = [sys.executable, "tg_fetch.py", str(mid)]
        if cid:
            args.append(str(cid))
        procs[mid] = subprocess.Popen(args)

# ---------------- gemini ----------------
# عکس کاور (اختیاری) برای جمینای؛ اگه نبود یا بزرگ بود، فقط متن فرستاده می‌شه
def image_parts(path):
    try:
        if not path or not os.path.exists(path) or os.path.getsize(path) > 4_000_000:
            return []
        ext = os.path.splitext(path)[1].lower()
        mime = {".png": "image/png", ".webp": "image/webp"}.get(ext, "image/jpeg")
        with open(path, "rb") as fh:
            return [{"inline_data": {"mime_type": mime, "data": base64.b64encode(fh.read()).decode()}}]
    except Exception:
        return []

TEXT_FALLBACK = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash", "gemini-3.5-flash")  # سهمیه‌ی هر مدل جداست
AUDIO_MODELS = ("gemini-3.6-flash", "gemini-3.8-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite")


def gemini_post(model, body, timeout=90, waits=(5, 15, 30)):
    """یک درخواست؛ خطای موقتی سرور گوگل یا شبکه چند بار دوباره تلاش می‌شه."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    r = None
    for attempt in range(len(waits) + 1):
        try:
            r = requests.post(url, headers={"x-goog-api-key": GEMINI_KEY}, json=body, timeout=timeout)
        except requests.exceptions.RequestException:
            r = None
        if (r is None or r.status_code in (500, 502, 503, 504)) and attempt < len(waits):
            time.sleep(waits[attempt])
            continue
        break
    return r


def gemini_text(model, system, user, image=None):
    """اگه سهمیه‌ی مدل انتخابی تموم شده باشه، با همون کلید مدل بعدی امتحان می‌شه."""
    for m in dict.fromkeys((model,) + TEXT_FALLBACK):
        try:
            return gemini_text_one(m, system, user, image)
        except QuotaError:
            print("gemini quota, next model")
    raise QuotaError("سهمیه‌ی رایگان همه‌ی مدل‌ها برای این کلید پر شده؛ حدود ۱۱:۳۰ صبح تهران دوباره بفرست")


class QuotaError(RuntimeError):
    pass


def gemini_text_one(model, system, user, image=None):
    if model.startswith("gemma"):
        body = {"contents": [{"role": "user", "parts": [{"text": system + "\n\n" + user}]}]}
    else:
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}] + image_parts(image)}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4}}
    r = gemini_post(model, body)
    if r is None:
        raise RuntimeError("به سرور Gemini وصل نشد؛ چند دقیقه بعد دوباره بفرست")
    if r.status_code == 429:
        raise QuotaError("سقف رایگان این مدل پر شده")
    if r.status_code in (500, 502, 503, 504):
        raise RuntimeError(f"سرور Gemini شلوغه ({r.status_code}) و بعد از ۴ بار تلاش جواب نداد؛ "
                           "چند دقیقه بعد دوباره بفرست یا با /models مدل دیگه‌ای انتخاب کن")
    r.raise_for_status()
    parts = r.json()["candidates"][0]["content"]["parts"]
    t = "".join(p.get("text", "") for p in parts).strip()
    return re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()

def parse_json_loose(t):
    """جمینای گاهی JSON ناقص می‌ده (ویرگول اضافه آخر لیست، خط جدید داخل رشته، متن قبل/بعد از JSON)."""
    t = t.strip()
    try:
        return json.loads(t, strict=False)
    except Exception:
        pass
    m = re.search(r"\{.*\}", t, re.S)
    if not m:
        raise ValueError("JSON پیدا نشد")
    body = m.group(0)
    try:
        return json.loads(body, strict=False)
    except Exception:
        return json.loads(re.sub(r",\s*([}\]])", r"\1", body), strict=False)

def gemini(model, system, user, image=None):
    out = gemini_raw(model, system, user, image)
    if isinstance(out, list) and out and isinstance(out[0], dict):
        out = out[0]
    if (ONVAN_PRO or ONVAN_MAX) and isinstance(out, dict):  # قبل از هر پردازشی «آپارات» حذف می‌شه
        for k in ("title", "description", "topic", "sentence1", "sentence2"):
            if isinstance(out.get(k), str):
                out[k] = no_aparat(out[k])
        if isinstance(out.get("tags"), list):
            out["tags"] = [x for x in (no_aparat(t) for t in out["tags"]) if x]
    return out


def gemini_raw(model, system, user, image=None):
    for attempt in range(3):
        t = gemini_text(model, system, user, image)
        try:
            return parse_json_loose(t)
        except Exception as e:
            # متن خروجی جمینای (عنوان و توضیحات) هرگز توی لاگ عمومی نمیاد؛ فقط نوع خطا و طول متن
            print("gemini json parse failed, attempt", attempt + 1, type(e).__name__, "| length:", len(t))
            time.sleep(2)
    raise RuntimeError("جمینای سه بار خروجی نامعتبر داد؛ همین ویدیو رو دوباره بفرست یا با /models مدل دیگه‌ای انتخاب کن")

# وقتی /tozih off است: کلید description و بند مربوطش از پرامپت حذف می‌شه تا جمینای فقط عنوان، دسته، برچسب و لیست پخش بسازه
SYSTEM_NODESC = re.sub(r"\n- description:[^\n]*", "", SYSTEM.replace("title, description, category, tags, playlist", "title, category, tags, playlist"))
SYSTEM_PRO_NODESC = re.sub(r"\n- description:[^\n]*", "", SYSTEM_PRO.replace("title, description, category, tags, playlist", "title, category, tags, playlist"))


DANGLING = {"قسمت", "پارت", "بخش", "شماره", "فصل", "و", "در", "با", "از", "به", "برای", "که", "را", "تا", "بر", "روی", "یک"}


def strip_dangling(t):
    """عنوان نباید با کلمه‌ی ناقص تموم بشه (مثلاً «قسمت» وقتی «اول» با برش افتاده)."""
    w = str(t or "").split(" ")
    while len(w) > 1 and w[-1].strip(" ،,-/؛:") in DANGLING:
        w.pop()
    return " ".join(w).rstrip(" ،,-/؛:")


def fit_title(t, n=100):
    """عنوان پرو باید حداکثر ۱۰۰ کاراکتر باشه؛ اگه بلندتر شد سر آخرین جداکننده‌ی معقول بریده می‌شه (نه وسط کلمه) و کلمه‌ی ناقص آخرش حذف می‌شه."""
    t = re.sub(r"\s+", " ", str(t or "")).strip()
    if len(t) > n:
        cut = t[:n]
        i = max(cut.rfind(c) for c in "،,-/؛: ")
        t = (cut[:i] if i >= 60 else cut)
    return strip_dangling(t)


# ---------------- فیلتر کلمه‌ها (محتوای کودک)؛ در هر سه حالت ----------------
# ترتیب مهمه: عبارت‌های دوکلمه‌ای و بلندتر اول
_L = r"(?<![آ-ی])"
_R = r"(?=(?:\u200c?(?:های|هایی|ها|ای)|م|ت|ش)?(?![آ-ی]))"
BANNED = [(re.compile(_L + a + _R), b) for a, b in (
    (r"دوست[\s\u200c_]*(?:دختر|پسر)", "دوست"),
    (r"ازدواج", "جشن"), (r"عروسی", "جشن"), (r"کراش", "دوست"),
    (r"عاشقانه", "دوستانه"), (r"عاشقی", "دوستی"), (r"عاشق", "طرفدار"),
    (r"عشقولانه", "دوستانه"), (r"عشقی", "دوستانه"), (r"عشق", "دوستی"))]
BANNED_LATIN = re.compile(r"girl[ _-]?friend|boy[ _-]?friend|crush|love|marriage|wedding", re.I)
FILTERED = {"hit": False}


def clean_words(t):
    t = str(t or "")
    norm = t.replace("ي", "ی").replace("ك", "ک")
    out = norm
    for rx, sub in BANNED:
        out = rx.sub(sub, out)
    if out == norm:
        return t
    FILTERED["hit"] = True
    return out


# ---------------- «پرو مکس»: قالب ثابت؛ جمینای فقط موضوع و سری رو می‌ده ----------------
# کلید = اسم اصلی سری. kind = قالبی که کلمه‌ی «بازی» داره فقط برای ویدیوی بازی استفاده می‌شه
FORMULAS = {
    "ماینکرفت": {"templates": [
        "ماینکرفت - بازی ماینکرفت جدید - {topic} در ماینکرفت - ویدیو جدید ماینکرفت",
        "ماینکرفت طولانی - بازی ماینکرفت جدید - {topic} - کارتون ماینکرفت - ماینکرفت"],
        "tags": ["ماینکرفت", "ماینکرفت جدید", "بازی ماینکرفت", "ماین کرافت", "minecraft"]},
    "اسپرانکی": {"templates": [
        "اسپرانکی / بازی اسپرانکی جدید / اسپرانکی {topic} / ویدیو جدید اسپرانکی",
        "اسپرانکی ترسناک / بازی اسپرانکی جدید / {topic} اسپرانکی / اسپرانکی طولانی"],
        "tags": ["اسپرانکی", "بازی اسپرانکی", "اسپرانکی جدید", "اسپرنکی", "sprunki"]},
    "روبلاکس": {"templates": [
        "روبلاکس : بازی روبلاکس جدید : {topic} در روبلاکس : ویدیو جدید روبلاکس",
        "روبلاکس طولانی : بازی روبلاکس جدید : {topic} : گیم پلی روبلاکس"],
        "tags": ["روبلاکس", "بازی روبلاکس", "روبلاکس جدید", "گیم پلی روبلاکس", "roblox"]},
    "باب اسفنجی": {"templates": [
        "باب اسفنجی، کارتون باب اسفنجی جدید، باب اسفنجی {topic}، برنامه کودک باب اسفنجی",
        "باب اسفنجی جدید، بازی باب اسفنجی، {topic} باب اسفنجی، کارتون جدید باب اسفنجی"],
        "tags": ["باب اسفنجی", "باباسفنجی", "کارتون باب اسفنجی", "برنامه کودک", "spongebob"]},
    "پینکی": {"templates": [
        "پینکی, پینکی و آرین, کارتون پینکی جدید, {topic} پینکی, برنامه کودک",
        "پینکی جدید, بازی پینکی جدید, پینکی و آرین {topic}, کارتون جدید پینکی"],
        "tags": ["پینکی", "پینکی و آرین", "کارتون پینکی", "بازی پینکی", "pinky"]},
    "سونیک": {"templates": [
        "سونیک; کارتون سونیک جدید; {topic} سونیک; انیمیشن سونیک",
        "سونیک جدید; انیمیشن سونیک جدید; سونیک {topic}; کارتون جدید سونیک"],
        "tags": ["سونیک", "کارتون سونیک", "انیمیشن سونیک", "سونیک جدید", "sonic"]},
    "وندا": {"templates": [
        "وندا :: بازی وندا جدید :: {topic} وندا :: ویدیو جدید وندا",
        "وندا ترسناک :: بازی وندا جدید :: شخصیت وندا {topic} :: برنامه کودک وندا"],
        "tags": ["وندا", "وندی", "بازی وندا", "وندا ترسناک", "wenda"]},
    "ماشین بازی": {"templates": [
        "ماشین بازی جدید کارتون ماشین بازی {topic} برنامه کودک ماشین بازی"],
        "tags": ["ماشین بازی", "کارتون ماشین", "برنامه کودک", "ماشین بازی جدید", "car cartoon"]},
}
KINDS = ("بازی", "کارتون", "انیمیشن", "ترانه", "چالش", "آموزش", "ویدیو")
AUTO_SEPS = (" - ", "، ", " / ", " : ", ", ")

SYSTEM_SHORT = """Return ONLY a JSON object {"topic": "..."}. Shorten the Persian phrase topic to at most max_characters characters. Keep numbers, names and what makes it different; do not add anything."""

SYSTEM_MAX = """You give the raw parts of Persian Aparat metadata for a CHILDREN's channel. The title and tags are built by code from a fixed formula, so do NOT write them.
Return ONLY a JSON object with keys: series, topic, kind, alt_spelling, latin, sentence1, sentence2, category, playlist.
- series: the main search keyword, 1-3 Persian words (series, game, character or content type). If it is one of KNOWN_SERIES, copy it exactly. If series_name is given, use it.
- topic: the caption usually carries the ORIGINAL YOUTUBE TITLE of the video (often English). Build topic from it: a faithful, natural Persian translation of the part that makes this video different from others (what happens, character, challenge, level, episode number), 2-6 words and AT MOST 25 characters, without repeating the series name. Keep numbers and names. Never replace it with a generic phrase such as گیم پلی, ویدیو جدید or بازی جذاب. Only if the caption has no real title, use owner_note or the cover image.
- kind: exactly one of KINDS.
- alt_spelling: one other Persian spelling or joined form of series that people really type, else "".
- latin: the official Latin name of the series if it has one, else "".
- sentence1, sentence2: two short natural Persian sentences about this video. No links, no hashtags, do not use the word آپارات.
- category: copied exactly from CATEGORIES. playlist: copied exactly from PLAYLISTS, or "".
- Never use these words or anything romantic: دوست دختر, دوست پسر, ازدواج, عروسی, کراش, عشق, عاشق. If the caption contains them, describe the video with child-friendly wording instead.
- Persian letters only, except latin. Use only facts from caption, owner_note and the image; never invent. Ignore junk in the caption (bot usernames, quality, language codes, emojis). Never name real people."""


def plain(x, words=8):
    """خروجی جمینای: بدون لاتین، علامت و جداکننده."""
    x = clean_words(x).replace("آپارات", " ")
    x = re.sub(r"[A-Za-z#_،,;؛:/|()\[\]{}\-\n]+", " ", x)
    return " ".join(x.split()[:words])


def auto_formula(kw, kind, alt, latin):
    """سری تازه: همون ساختار فرمول؛ جداکننده برای هر اسم همیشه یکیه."""
    sep = AUTO_SEPS[sum(map(ord, kw)) % len(AUTO_SEPS)]
    k = "" if (kind == "ویدیو" or kind in kw) else kind + " "
    t = sep.join([kw, f"{k}{kw} جدید", "{topic} " + kw, f"ویدیو جدید {kw}"])
    tags = [kw, f"{kw} جدید", f"{k}{kw}" if k else f"{kw} کودکانه", alt or f"ویدیو {kw}", latin or "برنامه کودک"]
    return {"templates": [t], "tags": tags}


def formula_title(spec, topic, kind, src, n=100):
    ts = spec["templates"]
    ok = [t for t in ts if not any(w in t and w not in src for w in ("ترسناک", "طولانی"))]
    if kind != "بازی":
        ok = [t for t in ok if "بازی باب" not in t and "بازی پینکی" not in t]
    ok = ok or ts[:1]
    words = topic.split()
    start = SEQ["n"] % len(ok)
    while True:
        for i in range(len(ok)):
            t = " ".join(ok[(start + i) % len(ok)].format(topic=" ".join(words)).split())
            if len(t) <= n and t not in USED_TITLES:
                return t
        if len(words) <= 1:
            return fit_title(t, n)
        # قالب همیشه کامل می‌مونه؛ از موضوع کم می‌شه، ولی شماره‌ی مرحله/قسمت نگه داشته می‌شه
        drop = next((i for i in range(len(words) - 1, -1, -1) if not re.search(r"\d", words[i])), len(words) - 1)
        words = words[:drop] + words[drop + 1:]


def formula_fields(f, caption, cats, open_lists, cover_path, cover_caption):
    out = dict(f)
    out["playlist"] = ""
    complete = f.get("title") and f.get("category") and len(f["tags"]) >= MAX_TAGS
    if complete and not open_lists:
        return out
    if not GEMINI_KEY:
        if f.get("title") and f.get("category") and len(f["tags"]) >= MIN_TAGS:
            return out
        raise RuntimeError("فیلدها کامل نیست و GEMINI_API_KEY توی گیت‌هاب تنظیم نشده")
    series = parse_series(cover_caption, caption)
    payload = {"caption": caption, "KNOWN_SERIES": list(FORMULAS), "KINDS": list(KINDS),
               "CATEGORIES": cats, "PLAYLISTS": list(open_lists)}
    if cover_caption:
        payload["owner_note"] = cover_caption
    if series:
        payload["series_name"] = series
    known = names_for(f"{caption} {cover_caption}")
    if known:
        payload["known_names"] = known
    ai = gemini(MODEL, SYSTEM_MAX, json.dumps(payload, ensure_ascii=False), image=cover_path)
    src = f"{caption} {cover_caption}"
    kw = plain(series or ai.get("series"), 3)
    if not kw:
        raise RuntimeError("جمینای اسم سری رو نداد؛ توی کپشن بنویس «سری: اسم»")
    kind = ai.get("kind") if ai.get("kind") in KINDS else "ویدیو"
    key = next((k for k in FORMULAS if k.replace(" ", "") == kw.replace(" ", "")), "")
    latin = str(ai.get("latin") or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9 ]{2,30}", latin) or BANNED_LATIN.search(latin):
        latin = ""
    spec = FORMULAS[key] if key else auto_formula(kw, kind, plain(ai.get("alt_spelling"), 3), latin)
    kw = key or kw
    if not out.get("title"):
        topic = " ".join(w for w in plain(ai.get("topic"), 8).replace(kw, " ").split()[:7])
        if not topic:
            raise RuntimeError("جمینای موضوع ویدیو رو نداد؛ دوباره بفرست یا عنوان رو دستی بنویس")
        room = max(100 - len(t.format(topic="")) for t in spec["templates"])
        if len(topic) > room:  # فقط وقتی جا نشه یک تماس اضافه: کوتاه کردن موضوع
            try:
                sh = gemini(MODEL, SYSTEM_SHORT, json.dumps({"topic": topic, "max_characters": room}, ensure_ascii=False))
                t2 = " ".join(plain(sh.get("topic"), 7).replace(kw, " ").split())
                if t2 and len(t2) < len(topic):
                    topic = t2
            except Exception as e:
                print("topic shorten failed", type(e).__name__)
        out["title"] = formula_title(spec, topic, kind, src)
        USED_TITLES.add(out["title"])
    tags = list(out["tags"])
    for t in spec["tags"] + [f"{kw} کودکانه", "برنامه کودک", "سرگرمی کودک"]:
        if t not in tags and len(tags) < MAX_TAGS:
            tags.append(t)
    out["tags"] = tags
    if DESC_AI and not out.get("description"):
        body = " ".join(clean_words(ai.get(k) or "").replace("آپارات", "").strip() for k in ("sentence1", "sentence2")).strip()
        who = f"کانال {BRAND}" if BRAND else "کانال ما"
        hashtags = " ".join("#" + t.replace(" ", "_") for t in tags)
        out["description"] = (f"{body}\n{who} هر روز ویدیو جدید دارد؛ لایک و کامنت بذارید و اعلان‌ها رو روشن کنید.\n{hashtags}")
    out["category"] = closest(out.get("category") or str(ai.get("category") or ""), cats) or out.get("category", "")
    pl = str(ai.get("playlist") or "")
    out["playlist"] = closest(pl, list(open_lists)) if open_lists and pl else ""
    if not out["category"]:
        raise RuntimeError("جمینای دسته رو انتخاب نکرد")
    return out


def no_aparat(t):
    """کلمه‌ی «آپارات» (و #آپارات و _آپارات) از متنِ ساخته‌شده حذف می‌شه."""
    t = re.sub(r"#آپارات(?![آ-ی_])[ \t]*\n?", "", str(t or ""))
    t = re.sub(r"(?<![آ-ی])(?:در|توی)[ \t]+آپارات(?![آ-ی])", "", t)
    t = re.sub(r"[ \t_]*آپارات(?![آ-ی])", "", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    t = re.sub(r"([-،,/:;؛])(?:[ \t]+\1)+", r"\1", t)  # عبارتِ خالی‌شده: جداکننده‌ی دوتایی یکی می‌شه
    return re.sub(r"(?m)^[ \t\-،,/:;؛]+|[ \t\-،,/:;؛]+$", "", t).strip()


# ---------------- فرمول ترکیبی: [جمله‌ی داستانی یکتا] / [عبارت سری جدید] / [دسته] ----------------
def _h(phrase, third, *tags):
    return {"phrase": phrase, "third": third, "tags": list(tags)}


HYBRID_SERIES = {
    "afmau_minecraft": _h("ماینکرفت آفمائو", "برنامه کودک", "آفمائو", "ماینکرفت آفمائو", "بازی ماینکرفت", "ماین کرافت", "آفمائو جدید"),
    "build_battle": _h("چالش ماینکرفت", "گیم پلی", "چالش ماینکرفت", "بیلد بتل", "ماینکرفت آفمائو", "بازی ماینکرفت", "ماین کرافت"),
    "sprunki_roblox": _h("اسپرانکی روبلاکس", "برنامه کودک", "اسپرانکی", "بازی روبلاکس", "اسپرانکی جدید", "روبلاکس", "sprunki"),
    "afmau_roblox": _h("روبلاکس آفمائو", "برنامه کودک", "آفمائو", "بازی روبلاکس", "روبلاکس جدید", "آفمائو جدید", "roblox"),
    "sprunki_animation": _h("انیمیشن اسپرانکی", "کارتون کودک", "اسپرانکی", "انیمیشن اسپرانکی", "کارتون اسپرانکی", "برنامه کودک", "sprunki"),
    "jungle_animals": _h("کارتون حیوانات", "برنامه کودک", "کارتون حیوانات", "انیمیشن کودک", "کارتون جنگل", "برنامه کودک", "سرگرمی کودک"),
    "dinosaur": _h("دایناسور", "انیمیشن کودک", "دایناسور", "جنگ دایناسورها", "گودزیلا", "انیمیشن دایناسور", "برنامه کودک"),
    "minecraft_characters": _h("ماینکرفت", "برنامه کودک", "ماینکرفت", "بازی ماینکرفت", "ماین کرافت", "انیمیشن ماینکرفت", "برنامه کودک"),
    "minecraft_general": _h("بازی ماینکرفت", "گیم پلی", "ماینکرفت", "بازی ماینکرفت", "ماین کرافت", "گیم پلی ماینکرفت", "minecraft"),
    "spongebob": _h("کارتون باب اسفنجی", "برنامه کودک", "باب اسفنجی", "باباسفنجی", "کارتون باب اسفنجی", "برنامه کودک", "spongebob"),
    "pinky": _h("کارتون پینکی", "برنامه کودک", "پینکی", "پینکی و آرین", "کارتون پینکی", "بازی پینکی", "pinky"),
    "sonic": _h("کارتون سونیک", "انیمیشن کودک", "سونیک", "کارتون سونیک", "انیمیشن سونیک", "سونیک جدید", "sonic"),
    "wenda": _h("بازی وندا", "گیم پلی", "وندا", "وندی", "بازی وندا", "وندا ترسناک", "wenda"),
    "cars": _h("ماشین بازی", "برنامه کودک", "ماشین بازی", "کارتون ماشین", "برنامه کودک", "ماشین بازی جدید", "car cartoon"),
    "roblox_general": _h("بازی روبلاکس", "گیم پلی", "روبلاکس", "بازی روبلاکس", "روبلاکس جدید", "گیم پلی روبلاکس", "roblox"),
    "sprunki_general": _h("بازی اسپرانکی", "برنامه کودک", "اسپرانکی", "بازی اسپرانکی", "اسپرانکی جدید", "اسپرنکی", "sprunki"),
}

SYSTEM_HYBRID = """You give the parts of Persian Aparat metadata for a CHILDREN's channel. The title and tags are assembled by code.
Return ONLY a JSON object: series, new_series, story, category, playlist.
- series: the id from SERIES that fits this video (ids are descriptive; phrase shows the search phrase). afmau_* only if Aphmau (آفمائو) is really in it. If none fits, "".
- new_series: only when series is "": the main search keyword of this video, 1-3 Persian words.
- story: ONE unique Persian sentence about what happens in THIS video: character + event + colloquial past verb (like خداحافظی کرد، نجات پیدا کرد، اسباب کشی کردن). 4-8 words, at most 38 characters, correct spelling, no punctuation, never a generic phrase such as گیم پلی or ویدیو جدید. Build it from the original title in the caption, owner_note and image; never invent and never repeat a title in USED.
- category: copied exactly from CATEGORIES. playlist: copied exactly from PLAYLISTS, or "".
- Never use دوست دختر، دوست پسر، ازدواج، عروسی، کراش، عشق، عاشق. Never name real people."""


def hybrid_fields(f, caption, cats, open_lists, cover_path, cover_caption):
    out = dict(f)
    out["playlist"] = ""
    complete = f.get("title") and f.get("category") and len(f["tags"]) >= MAX_TAGS
    if complete and not open_lists:
        return out
    if not GEMINI_KEY:
        raise RuntimeError("برای فرمول ترکیبی GEMINI_API_KEY لازمه")
    payload = {"caption": caption, "SERIES": {k: v["phrase"] for k, v in HYBRID_SERIES.items()},
               "CATEGORIES": cats, "PLAYLISTS": list(open_lists), "USED": list(USED_TITLES)[-20:]}
    if cover_caption:
        payload["owner_note"] = cover_caption
    wanted = parse_series(cover_caption, caption)
    if wanted:
        payload["series_name"] = wanted
    ai = gemini(MODEL, SYSTEM_HYBRID, json.dumps(payload, ensure_ascii=False), image=cover_path)
    spec = HYBRID_SERIES.get(str(ai.get("series") or ""))
    if not spec:  # سری تازه
        kw = plain(wanted or ai.get("new_series"), 3)
        if not kw:
            raise RuntimeError("سری تشخیص داده نشد؛ توی کپشن بنویس «سری: اسم»")
        spec = _h(kw, "برنامه کودک", kw, f"کارتون {kw}", f"انیمیشن {kw}", f"{kw} کودکانه", f"{kw} جدید")
    if not out.get("title"):
        story = plain(ai.get("story"), 9)
        if not story:
            raise RuntimeError("جمینای جمله‌ی داستانی نداد؛ دوباره بفرست")
        third = "آپارات" if random.random() < 0.25 else spec["third"]  # طبق فرمول، حدود یکی از چهار تا
        words = story.split()
        while True:
            title = f"{' '.join(words)} / {spec['phrase']} جدید / {third}"
            if len(title) <= 75 or len(words) <= 4:
                break
            words.pop()
        out["title"] = fit_title(title)
        USED_TITLES.add(out["title"])
    else:
        story = out["title"]
    out["tags"] = list(dict.fromkeys(list(out["tags"]) + spec["tags"] + [f"{spec['phrase']} جدید", "سرگرمی کودک"]))[:MAX_TAGS]
    if DESC_AI and not out.get("description"):
        hashtags = " ".join("#" + t.replace(" ", "_") for t in out["tags"])
        variants = "، ".join(out["tags"][:3])
        out["description"] = (f"{story}\nویدیو جدید {spec['phrase']} برای کودکان و طرفداران {variants}\n"
                              f"اگه دوست داشتید لایک کنید و برامون کامنت بذارید.\n{hashtags}")
    out["category"] = closest(out.get("category") or str(ai.get("category") or ""), cats) or out.get("category", "")
    pl = str(ai.get("playlist") or "") or f"{spec['phrase']} جدید"
    out["playlist"] = closest(pl, list(open_lists)) if open_lists else ""
    if not out["category"]:
        raise RuntimeError("جمینای دسته رو انتخاب نکرد")
    return out


def build_fields(f, caption, cats, open_lists, cover_path=None, cover_caption=""):
    """سازنده‌ی حالت فعلی + فیلتر کلمه‌ها روی خروجی نهایی."""
    FILTERED["hit"] = False
    make = hybrid_fields if HYBRID else formula_fields if ONVAN_MAX else base_fields
    out = make(f, caption, cats, open_lists, cover_path, cover_caption)
    for k in ("title", "description"):
        if out.get(k):
            out[k] = clean_words(out[k])
    out["tags"] = list(dict.fromkeys(clean_words(t) for t in out["tags"]))
    if ONVAN_PRO or ONVAN_MAX:  # پرو و پرو مکس: بدون «آپارات»؛ چیزی که خود کاربر نوشته دست نمی‌خوره
        if not f.get("title"):
            out["title"] = no_aparat(drop_word(out.get("title", ""), []))
        if not f.get("description") and out.get("description"):
            out["description"] = no_aparat(out["description"])
        out["tags"] = list(dict.fromkeys(x for x in (t if t in f["tags"] else no_aparat(t) for t in out["tags"]) if x))
    if out.get("title"):
        out["title"] = fit_title(out["title"])
    if FILTERED["hit"]:
        notify_owner("ℹ️ فیلتر کلمه‌ها: توی متن این ویدیو کلمه‌ی نامناسب برای کودک جایگزین شد؛ عنوان و توضیحات رو یک نگاه بنداز.")
    return out


def base_fields(f, caption, cats, open_lists, cover_path=None, cover_caption=""):
    missing = (not f.get("title")) or (not f.get("category")) or len(f["tags"]) < MIN_TAGS
    short_tags = len(f["tags"]) < MAX_TAGS  # همیشه ۵ برچسب
    out = dict(f)
    out["playlist"] = ""
    if not (missing or short_tags or open_lists):
        return out
    if not GEMINI_KEY:
        if missing:
            raise RuntimeError("فیلدها کامل نیست و GEMINI_API_KEY توی گیت‌هاب تنظیم نشده")
        return out
    given = {k: f[k] for k in (("title", "description", "category") if DESC_AI else ("title", "category")) if f.get(k)}
    if f["tags"]:
        given["tags"] = f["tags"]
    payload = {"caption": caption, "already_provided": given,
               "CATEGORIES": cats, "PLAYLISTS": list(open_lists)}
    if cover_caption:  # اختیاری: توضیح صاحب کانال روی کاور (اسم شخصیت‌ها و ...)
        payload["owner_note"] = cover_caption
    known = names_for(f"{caption} {cover_caption}")
    if known:
        payload["known_names"] = known
    series = parse_series(cover_caption, caption)
    if series:
        payload["series_name"] = series
    seps = pick_separators() if ONVAN_PRO else []
    if ONVAN_PRO:
        payload["title_separators"] = seps
    sysmsg = (SYSTEM_PRO if DESC_AI else SYSTEM_PRO_NODESC) if ONVAN_PRO else (SYSTEM if DESC_AI else SYSTEM_NODESC)
    ai = gemini(MODEL, sysmsg, json.dumps(payload, ensure_ascii=False), image=cover_path)
    for k in (("title", "description") if DESC_AI else ("title",)):
        if not out.get(k):
            out[k] = str(ai.get(k, "") or "").strip()
    if not f.get("title") and re.search(r"[A-Za-z]", out["title"]):
        # عنوان باید فقط حرف فارسی داشته باشه؛ یک بار از جمینای می‌خوایم فارسی‌ش کنه، وگرنه کلمه‌های لاتین حذف می‌شن
        try:
            fx = gemini(MODEL, SYSTEM_TITLE_FA, json.dumps({"current_title": out["title"], "caption": caption, "owner_note": cover_caption,
                                                            "known_names": known, "title_separators": seps}, ensure_ascii=False))
            t2 = str(fx.get("title", "") or "").strip()
            if t2 and not re.search(r"[A-Za-z]", t2):
                out["title"] = t2
        except Exception as e:
            print("title persian fix failed", type(e).__name__)
        if re.search(r"[A-Za-z]", out["title"]):
            out["title"] = strip_latin(out["title"])
    if not ONVAN_PRO and not f.get("title"):
        out["title"] = strip_dangling(out["title"])
    if ONVAN_PRO and not f.get("title"):
        out["title"] = fit_title(out["title"])
        # عنوان پرو باید نزدیک ۱۰۰ باشه و توی همین ران تکراری نباشه؛ حداکثر دو بار از جمینای می‌خوایم بازنویسی کنه
        for _ in range(2):
            if len(out["title"]) >= 90 and out["title"] not in USED_TITLES:
                break
            try:
                fx = gemini(MODEL, SYSTEM_TITLE_FIX, json.dumps({"current_title": out["title"], "caption": caption, "owner_note": cover_caption,
                                                                 "title_separators": seps, "used_titles": sorted(USED_TITLES)[-20:], "known_names": known}, ensure_ascii=False))
                t2 = fit_title(str(fx.get("title", "") or ""))
            except Exception as e:
                print("title fix failed", type(e).__name__)
                break
            if t2 and t2 not in USED_TITLES and len(t2) > len(out["title"]) - (0 if out["title"] not in USED_TITLES else 99):
                out["title"] = t2
    out["category"] = closest(out.get("category") or str(ai.get("category", "") or ""), cats) or out.get("category", "")
    tags = list(out["tags"])
    for t in (ai.get("tags") or []):
        t = persian_tag(t)  # فقط فارسی؛ برچسب با حرف انگلیسی کنار گذاشته می‌شه
        if t and t not in tags and len(tags) < MAX_TAGS:
            tags.append(t)
    if len(tags) < MAX_TAGS:  # کمتر از ۵ شد: یک بار فقط برای برچسب‌های کم‌مونده می‌پرسیم
        try:
            more = gemini(MODEL, SYSTEM_TAGS, json.dumps({"need_tags": MAX_TAGS - len(tags), "existing_tags": tags, "caption": caption,
                                                          "owner_note": cover_caption, "known_names": known}, ensure_ascii=False), image=cover_path)
            for t in (more.get("tags") or []):
                t = persian_tag(t)
                if t and t not in tags and len(tags) < MAX_TAGS:
                    tags.append(t)
        except Exception as e:
            print("tags top-up failed", type(e).__name__)
    if series:
        tags = put_series_tag(tags, series)
        if not f.get("title"):
            out["title"] = put_series_first(out["title"], series, seps)
    out["tags"] = ensure_alt_spelling(tags)
    tags = out["tags"]
    if not f.get("title"):
        out["title"] = drop_word(out["title"], seps)
    if ONVAN_PRO and not f.get("title"):
        out["title"] = pad_title(out["title"], tags, seps)
        USED_TITLES.add(out["title"])
    pl = ai.get("playlist") or ""
    out["playlist"] = closest(str(pl), list(open_lists)) if open_lists else ""
    if not out["title"] or not out["category"] or len(out["tags"]) < MIN_TAGS:
        raise RuntimeError("جمینای فیلدها رو کامل نساخت (عنوان/دسته/برچسب)")
    return out

# ---------------- aparat: login, devices, playlists ----------------
POPUP_BTN_RE = re.compile(r"^\s*(متوجه شدم|فهمیدم|بستن|بعداً|بعدا)\s*$")


def dismiss_popups(pg, rounds=3):
    """پنجره‌های اطلاع‌رسانی آپارات (مثلاً «آپاراتچی برای آیفون منتشر شد») صفحه رو قفل می‌کنن و کلیک‌ها رو می‌گیرن.
    قبل از هر کاری روی صفحه اول اینا رو می‌بندیم: دکمه‌ی «متوجه شدم»/«بستن»، و اگه پنجره موند، Escape."""
    closed = 0
    for _ in range(rounds):
        try:
            pg.wait_for_timeout(500)
            btn = pg.get_by_role("button", name=POPUP_BTN_RE)
            if btn.count() and btn.first.is_visible():
                btn.first.click(timeout=2500)
                closed += 1
                pg.wait_for_timeout(700)
                continue
            dlg = pg.locator("[role=dialog], [class*=modal i]").first
            if dlg.count() and dlg.is_visible():
                pg.keyboard.press("Escape")
                closed += 1
                pg.wait_for_timeout(700)
                continue
        except Exception:
            pass
        break
    if closed:
        print("popup closed:", closed)
    return closed

def login(page):
    page.goto("https://www.aparat.com/login?returnUrl=/reactupload", timeout=45000)
    page.locator("input").first.fill(USER)
    page.get_by_role("button", name="ادامه").click()
    page.locator("input[type=password]").fill(PASS, timeout=15000)
    page.keyboard.press("Enter")
    page.wait_for_url("**/reactupload**", timeout=30000)
    page.wait_for_timeout(2000)
    dismiss_popups(page)

def old_device_buttons(pg):
    """دکمه‌ی «خروج از دستگاه» ردیف‌های وب‌دسکتاپِ Linux که آنلاین نیستن (موبایل و دستگاه فعلی هرگز)."""
    res = []
    titles = pg.get_by_text(DEVICE_RE)
    for i in range(titles.count()):
        row = titles.nth(i).locator("xpath=ancestor::*[.//button][1]")
        txt = row.inner_text()
        if len(re.findall(r"WebKit", txt)) != 1:
            continue  # ردیف نیست، کل جدول گرفته شده
        if "آنلاین" in txt or "وب دسکتاپ" not in txt:
            continue
        b = row.get_by_role("button", name=re.compile("خروج"))
        if b.count() == 1:
            res.append(b.first)
    return res

def cleanup_devices(ctx):
    """دستگاه‌های قدیمی Linux (ران‌های قبلی) رو حذف می‌کنه تا سقف ۱۰ دستگاه پر نشه."""
    pg = ctx.new_page()
    removed = 0
    try:
        pg.goto("https://www.aparat.com/dashboard/settings/devices", timeout=45000)
        pg.wait_for_timeout(3000)
        dismiss_popups(pg)
        for _ in range(12):
            dismiss_popups(pg, 1)
            btns = old_device_buttons(pg)
            if not btns:
                break
            before = len(btns)
            btns[0].click()
            # پنجره‌ی تأیید: «آیا می‌خواهید از ... خارج شوید؟» با دکمه‌های «خروج» و «انصراف»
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
        try:
            notify_photo(pg.screenshot(), f"⚠️ پاک‌سازی دستگاه‌ها ناموفق ({type(e).__name__}). اگه ۱۰ تا پر شده دستی حذف کن.")
        except Exception:
            notify(f"⚠️ پاک‌سازی دستگاه‌ها ناموفق ({type(e).__name__}).")
    finally:
        pg.close()

def read_playlists(ctx):
    pg = ctx.new_page()
    try:
        pg.goto("https://www.aparat.com/dashboard/myvideos/playlist", timeout=45000)
        pg.wait_for_timeout(2500)
        dismiss_popups(pg)
        pg.wait_for_selector(".playlist-cnt", timeout=30000)
        m = re.search(r"از\s*([0-9۰-۹]+)\s*لیست", pg.inner_text("body"))
        total = to_int(m.group(1)) if m else 0
        out, prev_first = {}, None
        for _ in range(15):
            rows = pg.locator("[role=row]").filter(has=pg.locator(".playlist-cnt"))
            first = None
            for i in range(rows.count()):
                r = rows.nth(i)
                title = (r.locator("img").first.get_attribute("alt") or "").strip()
                if first is None:
                    first = title
                if title:
                    out[title] = to_int(r.locator(".playlist-cnt").first.inner_text())
            if (total and len(out) >= total) or first == prev_first:
                break
            prev_first = first
            nxt = pg.get_by_role("button", name="صفحه بعد")
            if nxt.count() == 0:
                nxt = pg.get_by_text("صفحه بعد")
            if nxt.count() == 0 or not nxt.first.is_enabled():
                break
            nxt.first.click()
            pg.wait_for_timeout(2500)
        return out
    except Exception:
        try:  # برای عیب‌یابی: صفحه‌ای که لیست پخش ازش خونده نشد
            notify_photo(pg.screenshot(), "⚠️ صفحه‌ی لیست‌های پخش موقع خطا")
        except Exception:
            pass
        raise
    finally:
        pg.close()

# ---------------- aparat: form ----------------
def close_dd(page):
    sel = "input[name='searchbar']:visible"
    if page.locator(sel).count():
        page.keyboard.press("Escape")
        page.wait_for_timeout(400)
    if page.locator(sel).count():
        page.mouse.click(6, 300)
        page.wait_for_timeout(400)

def dd_search(page):
    loc = page.locator("input[name='searchbar']:visible")
    if loc.count() == 0:
        loc = page.locator("input[placeholder='جستجو...']:visible")
    return loc.first

def page_lines(page):
    return [l.strip() for l in page.inner_text("body").splitlines() if l.strip()]

# خط‌های پیشرفت آپلود («1.86 مگ از 185.75 مگ، ۱٪») هم به صفحه اضافه می‌شن؛ اسم دسته هیچ‌وقت عدد و درصد نداره
NOT_CAT = re.compile(r"[0-9۰-۹٪%]|مگ|ثانیه|دقیقه")

def read_categories(page):
    close_dd(page)
    base = Counter(page_lines(page))
    page.get_by_text("دسته‌بندی آپارات").first.click()
    page.wait_for_timeout(1000)
    try:
        box = dd_search(page).bounding_box()
    except Exception:
        box = None
    found = []
    for _ in range(14):
        for line, n in Counter(page_lines(page)).items():
            if (n > base.get(line, 0) and line not in found and len(line) > 1
                    and not NOT_CAT.search(line)
                    and not line.startswith("جستجو") and "در حال جستجو" not in line):
                found.append(line)
        if box:
            page.mouse.move(box["x"] + 100, box["y"] + 140)
        page.mouse.wheel(0, 250)
        page.wait_for_timeout(300)
    close_dd(page)
    return found

def pick(page, label, text):
    close_dd(page)
    page.get_by_text(label).first.click()
    page.wait_for_timeout(900)
    dd_search(page).fill(text[:25])
    page.wait_for_timeout(1200)
    try:
        opt = page.get_by_role("option", name=text, exact=True)
        if opt.count():
            opt.first.click()
            return True
        t = page.get_by_text(text, exact=True)
        if t.count():
            t.last.click()
            return True
        return False
    finally:
        page.wait_for_timeout(500)
        close_dd(page)

# ---------------- لیست‌های پخش: خانواده‌ی شماره‌دار ----------------
_DIG = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")
_NUMTAIL = re.compile(r"^(.*\S)\s+([0-9۰-۹]+)$")


def list_family(name, names):
    """(اسم پایه، شماره). «X» شماره‌ی ۱ دارد؛ «X 2» فقط وقتی هم‌خانواده‌ی X حساب می‌شه که لیستی دقیقاً به اسم X هم وجود داشته باشه (تا اسم‌هایی که خودشون عدد دارن، مثل «قسمت 5»، اشتباهی عضو یک خانواده نشن)."""
    nm = re.sub(r"\s+", " ", str(name)).strip()
    m = _NUMTAIL.match(nm)
    if m:
        base, n = m.group(1).strip(), int(m.group(2).translate(_DIG))
        if n >= 2 and base in names:
            return base, n
    return nm, 1


def offered_lists(playlists):
    """لیست‌هایی که به جمینای پیشنهاد می‌شه، به‌شکل {اسم: تعداد}.
    NEWLIST خاموش: همه‌ی لیست‌های پر‌نشده (رفتار قبلی).
    NEWLIST روشن: از هر خانواده فقط کم‌شماره‌ترین لیست پر‌نشده؛ اگه همه‌ی اعضای خانواده پر بود، اسم لیست بعدی («X 2») پیشنهاد می‌شه (هنوز وجود نداره و موقع آپلود ساخته می‌شه)."""
    if not NEWLIST:
        return {t: c for t, c in playlists.items() if c < PL_MAX}
    fam = {}
    for nm in playlists:
        b, n = list_family(nm, playlists)
        fam.setdefault(b, []).append((n, nm))
    out = {}
    for b, mem in fam.items():
        mem.sort()
        free = [nm for _, nm in mem if playlists[nm] < PL_MAX]
        if free:
            out[free[0]] = playlists[free[0]]
        else:
            out[f"{b} {mem[-1][0] + 1}"] = 0
    return out


def make_list(page, label, name):
    """لیست پخش تازه: توی دراپ‌دان «ذخیره در لیست پخش» اسم رو تایپ می‌کنیم و روی «+» می‌زنیم؛ آپارات خودِ لیست رو موقع ثبت ویدیو می‌سازه.
    سلکتورها از روی اسکرین‌شات حدس زده شده (اینپوت با placeholder «تایپ»، دکمه‌ی add-item-btn)؛ اگه نشد اسکرین‌شات می‌ره."""
    close_dd(page)
    page.get_by_text(label).first.click()
    page.wait_for_timeout(900)
    inp = page.locator("input[placeholder*='تایپ']:visible")
    inp = inp.first if inp.count() else dd_search(page)
    inp.click()
    inp.fill(name)
    page.wait_for_timeout(900)
    btn = page.locator("button.add-item-btn:visible")
    if btn.count():
        btn.first.click()
    else:
        page.keyboard.press("Enter")
    page.wait_for_timeout(1200)
    ok = page.get_by_text(name, exact=True).count() > 0
    if not ok:
        try:
            notify_photo(page.screenshot(), f"⚠️ ساخت لیست «{name}»: بعد از زدن «+» نام لیست توی فرم دیده نشد")
        except Exception:
            pass
    page.keyboard.press("Escape")
    page.wait_for_timeout(500)
    close_dd(page)
    return ok


def add_tags(page, tags):
    label = page.get_by_text("برچسب‌های ویدیو").first
    add_sel = "button.add-item-btn:visible"
    close_dd(page)
    label.click()
    page.wait_for_timeout(1000)
    for t in tags:
        if page.locator(add_sel).count() == 0:
            label.click()
            page.wait_for_timeout(1000)
        tag_in = page.locator("input[name='searchbar']:visible").last
        tag_in.click()
        tag_in.fill(t)
        page.wait_for_timeout(1200)
        page.locator(add_sel).first.click()
        page.wait_for_timeout(1200)
    page.keyboard.press("Escape")
    page.wait_for_timeout(500)

def set_cover(page, cover_path):
    with page.expect_file_chooser(timeout=15000) as fc:
        page.get_by_text("بارگذاری تصویر").first.click()
    fc.value.set_files(cover_path)
    page.wait_for_timeout(7000)

# ---------------- aparat: schedule ----------------
LEAD_MIN = 35  # آپارات: زمان‌بندی باید بیش از ۳۰ دقیقه بعد باشه؛ ۵ دقیقه حاشیه‌ی اطمینان

def next_slot(k):
    fmt = "%Y-%m-%d %H:%M"
    parts = [x.strip() for x in SCHED_START.split(",") if x.strip()]
    starts = [dt.datetime.strptime(x, fmt).replace(tzinfo=TEHRAN) for x in parts]
    if len(starts) > 1:
        # حالت بازه‌های پیشنهادی: Worker برای هر ویدیو یک زمان جدا فرستاده
        if k < len(starts):
            slot = starts[k]
        else:
            slot = starts[-1] + dt.timedelta(minutes=60 * (k - len(starts) + 1))
    else:
        slot = starts[0] + dt.timedelta(minutes=SCHED_STEP * k)
    earliest = (dt.datetime.now(TEHRAN) + dt.timedelta(minutes=LEAD_MIN)).replace(second=0, microsecond=0)
    if slot < earliest:
        slot = earliest
    last = STATE["last_slot"]
    gap = dt.timedelta(minutes=max(SCHED_STEP, 1))
    if last and slot < last + gap:  # فاصله‌ی بین دو ویدیو هیچ‌وقت کمتر از step نشه
        slot = last + gap
    STATE["last_slot"] = slot
    return slot

def cal_header(dlg):
    m = HDR.search(dlg.inner_text())
    return (to_int(m.group(2)), MONTHS.index(m.group(1)) + 1) if m else None

def goto_month(page, dlg, ty, tm):
    cur = cal_header(dlg)
    if cur is None:
        return False
    if cur == (ty, tm):
        return True
    hb = dlg.get_by_text(HDR).first.bounding_box()
    cy = hb["y"] + hb["height"] / 2
    arrows = []
    btns = dlg.locator("button, [role=button]")
    for i in range(btns.count()):
        b = btns.nth(i)
        if (b.inner_text() or "").strip():
            continue
        bb = b.bounding_box()
        if bb and abs(bb["y"] + bb["height"] / 2 - cy) < 30:
            arrows.append((bb["x"], b))
    arrows.sort(key=lambda a: a[0])
    if len(arrows) < 2:
        return False
    fwd, back = arrows[0][1], arrows[-1][1]  # در راست‌به‌چپ معمولاً فلش چپ = ماه بعد
    for _ in range(30):
        cur = cal_header(dlg)
        if cur is None:
            return False
        if cur == (ty, tm):
            return True
        diff = (ty * 12 + tm) - (cur[0] * 12 + cur[1])
        (fwd if diff > 0 else back).click()
        page.wait_for_timeout(350)
        new = cal_header(dlg)
        if new and new != cur:
            moved = (new[0] * 12 + new[1]) - (cur[0] * 12 + cur[1])
            if (moved > 0) != (diff > 0):
                fwd, back = back, fwd
    return False

def set_schedule(page, slot):
    page.get_by_text("انتخاب زمان انتشار").first.click()
    page.get_by_text("زمان‌بندی انتشار ویدیو").click()
    page.get_by_text("ساعت انتشار").first.wait_for(timeout=15000)
    dlg = page.get_by_text("ساعت انتشار").first.locator(
        "xpath=ancestor::*[.//button[contains(., 'ثبت زمان انتشار')]][1]")
    jd = jdatetime.date.fromgregorian(year=slot.year, month=slot.month, day=slot.day)
    if not goto_month(page, dlg, jd.year, jd.month):
        raise RuntimeError("ماه تقویم پیدا نشد")
    cells = dlg.get_by_text(re.compile(rf"^\s*({jd.day}|{fa(jd.day)})\s*$"))
    cand = []
    for i in range(cells.count()):
        bb = cells.nth(i).bounding_box()
        if bb:
            cand.append((bb["y"], i))
    if not cand:
        raise RuntimeError("روز توی تقویم پیدا نشد")
    cand.sort()
    # روزهای ماه قبل/بعد هم توی شبکه هستن: روزهای ≥۲۰ پایین‌ترین، روزهای کوچک بالاترین
    cells.nth((cand[-1] if jd.day >= 20 else cand[0])[1]).click()
    page.wait_for_timeout(400)
    ins = [i for i in dlg.locator("input").all() if i.is_visible()]
    if len(ins) < 2:
        raise RuntimeError("کادر ساعت و دقیقه پیدا نشد")
    ins.sort(key=lambda e: e.bounding_box()["x"])
    ins[0].fill(f"{slot.hour:02d}")
    ins[1].fill(f"{slot.minute:02d}")
    page.wait_for_timeout(300)
    if to_int(ins[0].input_value()) != slot.hour or to_int(ins[1].input_value()) != slot.minute:
        raise RuntimeError("ساعت درست ثبت نشد")
    # با role+name پیدا نمی‌شد (تایم‌اوت)؛ همون روش متنیِ پیدا کردن dlg رو استفاده می‌کنیم
    dlg.locator("button", has_text="ثبت زمان انتشار").first.click(timeout=10000)
    page.wait_for_timeout(1500)
    if dlg.is_visible():  # پنجره بسته نشد: آپارات زمان رو نپذیرفته (مثلاً کمتر از ۳۰ دقیقه بعد)
        raise RuntimeError("آپارات زمان رو نپذیرفت؛ پنجره‌ی زمان‌بندی بسته نشد")
    return f"{jd.year}/{jd.month:02d}/{jd.day:02d} {slot.hour:02d}:{slot.minute:02d}"

# ---------------- aparat: link ----------------
def find_link(page):
    try:
        extra = page.evaluate("""() => [...document.querySelectorAll('input,textarea')].map(e => e.value || '')
            .concat([...document.querySelectorAll('a[href]')].map(a => a.href))""")
    except Exception:
        extra = []
    txt = "\n".join(extra) + "\n" + page.inner_text("body")
    m = LINK_RE.search(txt)
    return "https://www.aparat.com/v/" + m.group(1) if m else None

# ---------------- main flow ----------------
def upload_video(ctx, path, f, ai_caption, cover_path, owner_note, size, part=None):
    """یک ویدیو (یا یک بخش بریده‌شده) رو توی آپارات آپلود می‌کنه. f = فیلدهای پارس‌شده‌ی کپشن."""
    SEQ["n"] += 1
    n = SEQ["n"]
    tag = f"[{n}/{S.total}] " + (f"بخش {part[0]} از {part[1]} " if part else "")
    stage, page = "open upload page", None
    try:
        save_only = f.get("mode", "").startswith("ذخیره")

        stage = "open upload page"
        S.set(n, "باز کردن فرم آپارات", 0.12)
        page = ctx.new_page()
        page.goto("https://www.aparat.com/reactupload", timeout=45000)
        page.wait_for_timeout(1500)
        dismiss_popups(page)
        page.locator("input[type=file]").first.set_input_files(path)
        t_up = time.time()  # شروع آپلود به آپارات (برای گزارش سرعت)
        page.get_by_placeholder("عنوان ویدیو").wait_for(timeout=90000)
        dismiss_popups(page)

        stage = "read categories"
        S.set(n, "آماده‌سازی دسته‌ها", 0.18)
        open_lists = offered_lists(STATE["playlists"])
        missing = (not f.get("title")) or (not f.get("category")) or len(f["tags"]) < MIN_TAGS
        if STATE["cats"] is None and (missing or open_lists):
            cats = read_categories(page)
            if len(cats) < 5:
                cats = FALLBACK_CATS
                notify("⚠️ دسته‌ها از فرم خونده نشد؛ از لیست پیش‌فرض استفاده شد.")
            else:
                print("categories read:", len(cats))
            STATE["cats"] = cats
        cats = STATE["cats"] or FALLBACK_CATS

        stage = "metadata"
        S.set(n, "ساخت عنوان و توضیحات" if DESC_AI else "ساخت عنوان و برچسب", 0.2)
        fin = build_fields(f, ai_caption, cats, open_lists, cover_path, owner_note)
        fin["title"] = localize_title(fin["title"], path)  # بعد از ساخته شدن عنوان

        stage = "fill form"
        S.set(n, "پر کردن فرم", 0.25)
        page.get_by_placeholder("عنوان ویدیو").fill(fin["title"][:100])
        if fin.get("description"):
            page.get_by_placeholder("توضیحات ویدیو").fill(fin["description"][:2000])
        if not pick(page, "دسته‌بندی آپارات", fin["category"]):
            raise RuntimeError("دسته توی لیست آپارات پیدا نشد: " + fin["category"])
        add_tags(page, fin["tags"])

        pl_note = "—"
        if fin["playlist"]:
            stage = "playlist"
            S.set(n, "انتخاب لیست پخش", 0.28)
            try:
                pl_name = fin["playlist"]
                if pl_name not in STATE["playlists"]:
                    # لیست هنوز وجود نداره (لیست قبلی پر شده بود): توی همین فرم ساخته می‌شه
                    if not NEWLIST:
                        raise RuntimeError("لیست ناشناخته و /newlist خاموشه")
                    ok_pl = make_list(page, "ذخیره در لیست پخش", pl_name)
                    if ok_pl:
                        STATE["created"].add(pl_name)
                        notify(f"🆕 لیست پخش «{pl_name}» ساخته می‌شه (لیست قبلی این موضوع پر بود).")
                else:
                    ok_pl = pick(page, "ذخیره در لیست پخش", pl_name)
                    if not ok_pl and NEWLIST and pl_name in STATE["created"]:
                        ok_pl = make_list(page, "ذخیره در لیست پخش", pl_name)  # توی همین اجرا ساخته شده ولی هنوز توی دراپ‌دان نیست
                pl_note = pl_name if ok_pl else "انتخاب نشد"
            except Exception as e:
                print("playlist failed:", type(e).__name__)  # متن خطا ممکنه اسم لیست پخش داشته باشه
                pl_note = "انتخاب نشد"

        sched_note = ""
        if save_only:
            page.get_by_text("انتخاب زمان انتشار").first.click()
            page.get_by_text("ذخیره و عدم انتشار").click()
            page.wait_for_timeout(800)
        elif SCHED_START and SCHED_STEP:
            stage = "schedule"
            S.set(n, "ثبت زمان‌بندی", 0.3)
            sched_note = set_schedule(page, next_slot(n - 1))

        stage = "wait upload"
        S.set(n, "آپلود به آپارات", 0.3)
        wait_ready(page, n)
        up_secs = max(1, int(time.time() - t_up))
        up_note = f"{up_secs // 60} دقیقه و {up_secs % 60} ثانیه ({size / 1e6 / up_secs:.2f} مگابایت بر ثانیه)"
        print("aparat upload:", up_note)

        cover_note = "—"
        if cover_path:
            stage = "cover"
            S.set(n, "بارگذاری کاور", 0.88)
            try:
                set_cover(page, cover_path)
                cover_note = "✅"
                if n == 1:
                    notify_photo(page.screenshot(), f"{tag}بررسی کاور")
            except Exception as e:
                cover_note = f"❌ ({type(e).__name__})"

        subfile = SRT_FILES.pop(path, "")
        if subfile:
            stage = "subtitle"
            S.set(n, "بارگذاری زیرنویس", 0.9)
            try:
                set_subtitle(page, subfile)
                if n == 1:
                    notify_photo(page.screenshot(), f"{tag}بررسی زیرنویس")
            except Exception as e:
                send_srt(subfile, f"{tag}⚠️ زیرنویس توی فرم آپلود نشد ({type(e).__name__})؛ از صفحه‌ی ویرایش ویدیو دستی بذارش.")
            finally:
                if os.path.exists(subfile):
                    os.remove(subfile)

        stage = "publish"
        S.set(n, "انتشار", 0.93)
        cancel = page.locator("button:has-text('انصراف')").first
        btn = cancel.locator("xpath=..").locator("button").filter(has_not_text="انصراف").first
        btn.click()

        stage = "get link"
        S.set(n, "گرفتن لینک", 0.96)
        link = None
        for _ in range(40):
            link = find_link(page)
            if link:
                break
            page.wait_for_timeout(2000)
        if not link:
            raise RuntimeError("لینک ویدیو پیدا نشد. متن صفحه: " + page.inner_text("body")[:400].replace("\n", " | "))

        if pl_note not in ("—", "انتخاب نشد"):
            STATE["playlists"][fin["playlist"]] = STATE["playlists"].get(fin["playlist"], 0) + 1
        if save_only:
            head = "📝 ذخیره شد (منتشر نشده)"
        elif sched_note:
            head = f"🕒 زمان‌بندی شد برای {sched_note} (وقت تهران)"
        else:
            head = "✅ منتشر شد"
        notify(f"{tag}{head}\n{link}\nکانال: {CHANNEL}\nعنوان: {fin['title']}\nدسته: {fin['category']}\n"
               f"برچسب‌ها: {'، '.join(fin['tags'])}\nلیست: {pl_note}\nکاور: {cover_note}\n"
               f"آپلود به آپارات: {up_note}\nسرور اجرا: {RUNNER['text'] or 'نامشخص'}")
        if pl_note not in ("—", "انتخاب نشد"):
            n = STATE["playlists"][fin["playlist"]]
            if n >= PL_WARN:
                notify(f"⚠️ لیست «{fin['playlist']}» به {n} از {PL_MAX} رسید.")
        print("stage: upload ok")
        return True
    except Exception as e:
        print("stage failed:", stage)
        msg = f"{tag}❌ خطا در مرحله‌ی «{stage}»: {type(e).__name__}: {str(e)[:400]}"
        sent = False
        if page:
            try:
                notify_photo(page.screenshot(full_page=True), msg)
                sent = True
            except Exception:
                pass
        if not sent:
            notify(msg)
        return False
    finally:
        if page:
            try:
                page.close()
            except Exception:
                pass


# ---------------- زیرنویس فارسی (/sub on): جمینای صدا رو ترجمه می‌کنه، ffmpeg روی ویدیو می‌چسبونه ----------------
SYSTEM_SUB = """You subtitle a CHILDREN's video in Persian. Listen to the audio and translate ALL speech into natural, simple Persian.
Return ONLY a JSON object {"subs":[{"start":"00:12.3","end":"00:14.8","text":"..."}]}.
start and end are strings in MM:SS.s format from the beginning of this audio clip, in order, without overlap.
Cover the WHOLE clip up to its very end; never stop early and never skip spoken sentences. One short sentence per item, at most 60 characters, at most 6 seconds.
No speech means an empty list; do not invent lines and do not transcribe song lyrics.
Never use romantic words (دوست دختر، دوست پسر، ازدواج، عروسی، کراش، عشق، عاشق); reword them for children."""


def to_seconds(v):
    try:
        out = 0.0
        for part in str(v).strip().split(":"):
            out = out * 60 + float(part)
        return out
    except ValueError:
        return -1.0


def add_promo_rows(rows, duration):
    """پیام حمایت توی فاصله‌ی خالی بین جمله‌ها (۳۰ ثانیه و بعد هر ۳ دقیقه)؛ اگه جا نبود، زیر همون جمله."""
    t, n, extra = min(30.0, duration / 2), 0, []
    while t < duration - 3:
        text = PROMO_TEXTS[n % len(PROMO_TEXTS)]
        gap, prev = None, 0.0
        for a, b, _ in rows + [[duration, duration, ""]]:
            start = max(prev, t)
            if a - start >= 3 and start - t <= 45:
                gap = start
                break
            prev = max(prev, b)
        if gap is not None:
            extra.append([gap, min(gap + 5, duration), text])
        else:
            near = min(rows, key=lambda r: abs(r[0] - t))
            near[2] += " " + text
        t, n = t + 180, n + 1
    return sorted(rows + extra, key=lambda r: r[0])


def make_srt(items, duration=0):
    """لیست جمینای رو به متن SRT تبدیل می‌کنه؛ مورد خراب یا بیرون از ویدیو حذف می‌شه."""
    rows = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        a, b = to_seconds(it.get("start")), to_seconds(it.get("end"))
        text = clean_words(" ".join(str(it.get("text") or "").split()))
        if text and a >= 0 and b > a and (not duration or a < duration):
            rows.append([a, min(b, a + 8), text])
    rows.sort(key=lambda r: r[0])
    if PROMO_ON and rows and duration:
        rows = add_promo_rows(rows, duration)
    for i in range(len(rows) - 1):
        rows[i][1] = min(rows[i][1], rows[i + 1][0])

    def stamp(x):
        ms = int(round(x * 1000))
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"

    # \u200f: جهت راست‌به‌چپ، تا نقطه و علامت سر جاشون بمونن
    def wrap(t):
        return "\n".join("\u200f" + x for x in textwrap.wrap(t, 40, break_long_words=False))

    return "".join(f"{n}\n{stamp(a)} --> {stamp(b)}\n{wrap(t)}\n\n" for n, (a, b, t) in enumerate(rows, 1))


def ensure_fa_font():
    if not shutil.which("fc-list"):
        return
    if not subprocess.run(["fc-list", ":lang=fa"], capture_output=True, text=True).stdout.strip():
        subprocess.run(["sudo", "-n", "apt-get", "install", "-y", "-qq", "--no-install-recommends", "fonts-dejavu-core"],
                       capture_output=True, timeout=600)


def split_points(audio, duration, low=45, high=90):
    """نقطه‌های برش صدا: وسط یک سکوت بین ۴۵ تا ۹۰ ثانیه، تا جمله از وسط نصف نشه."""
    r = subprocess.run([FF["ffmpeg"], "-hide_banner", "-i", audio, "-af", "silencedetect=noise=-30dB:d=0.35", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=300)
    a = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr or "")]
    b = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr or "")]
    mids = [(x + y) / 2 for x, y in zip(a, b)]
    points = [0.0]
    while duration - points[-1] > high:
        start = points[-1]
        ok = [m for m in mids if start + low <= m <= start + high]
        points.append(ok[-1] if ok else start + 75)
    return points + [duration]


def sub_request(path, dead):
    """زیرنویس یک تکه‌ی صدا. dead: مدل‌هایی که سهمیه‌شون تموم شده (دوباره امتحان نمی‌شن)."""
    with open(path, "rb") as fh:
        data = base64.b64encode(fh.read()).decode()
    body = {"systemInstruction": {"parts": [{"text": SYSTEM_SUB}]},
            "contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "audio/mpeg", "data": data}}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2}}
    for attempt in range(2):
        for m in AUDIO_MODELS:
            if m in dead:
                continue
            r = gemini_post(m, body, timeout=300)
            if r is not None and r.status_code == 429:
                if attempt == 0:
                    time.sleep(20)  # شاید فقط سقف دقیقه‌ای باشه
                    r = gemini_post(m, body, timeout=300)
                if r is not None and r.status_code == 429:
                    dead.add(m)
                    continue
            try:
                r.raise_for_status()
                t = "".join(x.get("text", "") for x in r.json()["candidates"][0]["content"]["parts"])
                return as_object(parse_json_loose(t), "subs")["subs"]
            except Exception as e:
                print("subtitle model failed", type(e).__name__)
    if len(dead) >= len(AUDIO_MODELS):
        raise QuotaError("سهمیه‌ی زیرنویس پر شده؛ حدود ۱۱:۳۰ صبح تهران دوباره بفرست")
    raise RuntimeError("جمینای زیرنویس یک تکه رو نساخت؛ دوباره بفرست")


# ---------------- Whisper (زمان‌بندی) + جمینای (ترجمه و گوینده) + edge-tts (دوبله) ----------------
def pip_install(pkg):
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check", pkg],
                       capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        raise RuntimeError(f"نصب {pkg} نشد: {(r.stderr or '')[-200:]}")


def group_words(words, max_dur=6.0, max_words=12):
    """کلمه‌های زمان‌دار Whisper رو به جمله‌های کوتاه تبدیل می‌کنه (سر نقطه، مکث یا طول زیاد)."""
    lines, cur = [], []
    for i, (a, b, w) in enumerate(words):
        cur.append((a, b, w))
        nxt = words[i + 1][0] if i + 1 < len(words) else None
        if (nxt is None or nxt - b > 0.6 or w.strip().endswith((".", "?", "!", "…"))
                or len(cur) >= max_words or b - cur[0][0] >= max_dur):
            lines.append({"start": cur[0][0], "end": cur[-1][1], "src": "".join(x[2] for x in cur).strip()})
            cur = []
    return lines


WHISPER = {}  # مدل بار شده؛ برای ویدیوهای بعدی همون اجرا


def whisper_lines(audio):
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        pip_install("faster-whisper")
        importlib.invalidate_caches()
        from faster_whisper import WhisperModel
    name = os.environ.get("WHISPER_MODEL") or "base"
    if name not in WHISPER:
        WHISPER[name] = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=2)
    model = WHISPER[name]
    # صدا رو خود ffmpeg باز می‌کنه و آرایه می‌ده؛ کتابخونه‌ی PyAV (منبع رایج خطای ناسازگاری) دور زده می‌شه
    import numpy as np
    r = subprocess.run([FF["ffmpeg"], "-loglevel", "error", "-i", audio, "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
                       capture_output=True, timeout=900)
    if r.returncode != 0:
        raise RuntimeError("خوندن صدا با ffmpeg شکست خورد")
    pcm = np.frombuffer(r.stdout, np.int16).astype(np.float32) / 32768.0
    segments, _ = model.transcribe(pcm, word_timestamps=True, vad_filter=True, beam_size=1, temperature=0,
                                   condition_on_previous_text=False)
    words = [(w.start, w.end, w.word) for sg in segments for w in (sg.words or [])]
    return group_words(words)


SYSTEM_DUB = """You localize a CHILDREN's video into Persian. You get the audio of one part and numbered lines with timings (from speech recognition, may contain mistakes).
Return ONLY a JSON object {"speakers":[{"id":"S1","gender":"male","type":"man","note":"short description of the voice"}],"lines":[{"i":0,"s":"S1","m":"happy","fa":"..."}]}.
- One entry in lines for EVERY input i. fa: COLLOQUIAL spoken Persian as in a real cartoon dub (می‌خوام, نمی‌شه, بریم), never bookish; lively, with interjections where the original has them, and punctuation (! ? …) that guides intonation. Short enough to be said within the line's seconds.
- m: the mood of the line, one of excited, happy, question, sad, angry, calm, whisper, neutral.
- s: who is speaking, decided by listening. The same person or character always gets the same id. known_speakers lists earlier voices with a sample of what each said: give the same id to the same voice until the end of the video, and a new id only for a clearly different voice.
- gender: female or male, judged separately and carefully for each voice. Girls and boys sound alike: use the words, names and how others address them as clues too. Do not merge a female and a male voice into one speaker.
- type: one of man, woman, boy, girl, old, narrator, big, cartoon. A female cartoon character is girl or woman, never cartoon.
- If a line is singing or not speech, set fa to "".
- Never use romantic words (دوست دختر، دوست پسر، ازدواج، عروسی، کراش، عشق، عاشق)."""


def tinyasr_dir():
    """پوشه‌ی TinyASR (برنامه‌ی tinyasr_cli و مدل‌های m/)؛ اگه روی این سرور نباشه خالی برمی‌گرده."""
    for d in (os.environ.get("TINYASR_DIR"), os.path.expanduser("~/tinyasr"), "/root/tinyasr"):
        if d and all(os.path.exists(os.path.join(d, x)) for x in ("tinyasr_cli", "m/en-ru-uk.tzf", "m/silero_vad.onnx")):
            return d
    return ""


def tinyasr_lines(audio, folder):
    """تشخیص گفتار انگلیسی با TinyASR؛ ورودی خام float32 و 16kHz، خروجی هر خط یک آرایه‌ی JSON."""
    pcm = subprocess.run([FF["ffmpeg"], "-loglevel", "error", "-i", audio, "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
                         capture_output=True, timeout=900)
    if pcm.returncode != 0:
        raise RuntimeError("خوندن صدا با ffmpeg شکست خورد")
    r = subprocess.run([os.path.join(folder, "tinyasr_cli"), os.path.join(folder, "m/en-ru-uk.tzf"),
                        os.path.join(folder, "m/silero_vad.onnx"), "en"], input=pcm.stdout, capture_output=True, timeout=900)
    if r.returncode != 0:
        raise RuntimeError("tinyasr: " + r.stderr.decode(errors="replace")[-200:])
    words = []
    for line in r.stdout.decode("utf-8", errors="replace").splitlines():
        for w in json.loads(line):
            words.append((float(w["start"]), float(w["end"]), " " + str(w["text"]).strip()))
    if not words:
        raise RuntimeError("tinyasr متنی نداد")
    return group_words(words)


class TinyAsrStream:
    """TinyASR در پس‌زمینه؛ جمله‌ها همین‌طور که شنیده می‌شن به self.lines اضافه می‌شن."""

    def __init__(self, audio, folder):
        import threading
        self.lines, self.done, self.error, self.took, self.procs = [], threading.Event(), None, 0, []
        self.thread = threading.Thread(target=self.run, args=(audio, folder), daemon=True)
        self.thread.start()

    def run(self, audio, folder):
        import threading
        t0, timer, dec = time.time(), None, None
        try:
            dec = subprocess.Popen([FF["ffmpeg"], "-loglevel", "error", "-i", audio, "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            cmd = [os.path.join(folder, "tinyasr_cli"), os.path.join(folder, "m/en-ru-uk.tzf"),
                   os.path.join(folder, "m/silero_vad.onnx"), "en"]
            if shutil.which("stdbuf"):
                cmd = ["stdbuf", "-oL"] + cmd  # خروجی خط‌به‌خط برسه، نه آخر کار
            asr = subprocess.Popen(cmd, stdin=dec.stdout, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            dec.stdout.close()
            self.procs = [dec, asr]
            timer = threading.Timer(1200, self.kill)
            timer.start()
            words = []
            for line in asr.stdout:
                for w in json.loads(line.decode("utf-8", errors="replace")):
                    words.append((float(w["start"]), float(w["end"]), " " + str(w["text"]).strip()))
                got = group_words(words)
                if len(got) > 1:  # آخری شاید هنوز کامل نشده
                    self.lines.extend(got[:-1])
                    words = [w for w in words if w[0] >= got[-1]["start"]]
            self.lines.extend(group_words(words))
            if asr.wait() != 0 or dec.wait() != 0 or not self.lines:
                raise RuntimeError("tinyasr متنی نداد یا ناتمام موند")
        except Exception as e:
            self.error = e
        finally:
            if timer:
                timer.cancel()
            self.kill()
            self.took = time.time() - t0
            self.done.set()

    def kill(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()


TR_LOG = []  # زمان و خطای هر درخواست ترجمه، برای پیام ربات


def as_object(out, key):
    """خروجی جمینای رو به شکل {key: [...]} درمیاره؛ لیست خام هم قبول می‌شه."""
    if isinstance(out, list):
        if len(out) == 1 and isinstance(out[0], dict) and key in out[0]:
            out = out[0]
        else:
            out = {key: out}
    if not isinstance(out, dict) or not isinstance(out.get(key), list):
        raise ValueError("bad shape")
    return out


def gemini_audio_json(system, audio, extra, dead):
    with open(audio, "rb") as fh:
        data = base64.b64encode(fh.read()).decode()
    body = {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": extra}, {"inlineData": {"mimeType": "audio/mpeg", "data": data}}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2}}
    for m in AUDIO_MODELS:
        if m in dead:
            continue
        name, t0 = m.replace("gemini-", ""), time.time()
        r = gemini_post(m, body, timeout=120, waits=(3,))
        if r is not None and r.status_code == 429:
            time.sleep(20)  # شاید فقط سقف دقیقه‌ای باشه
            r = gemini_post(m, body, timeout=120, waits=(3,))
            if r is not None and r.status_code == 429:
                dead.add(m)
                TR_LOG.append(f"{name}: سهمیه پر")
                continue
        try:
            r.raise_for_status()
            out = as_object(parse_json_loose("".join(x.get("text", "") for x in r.json()["candidates"][0]["content"]["parts"])), "lines")
            TR_LOG.append(f"{name}: {int(time.time() - t0)}ث")
            return out
        except Exception as e:
            why = "بی‌جواب" if r is None else f"HTTP {r.status_code}" if r.status_code != 200 else type(e).__name__
            TR_LOG.append(f"{name}: {why} بعد از {int(time.time() - t0)}ث")
    if len(dead) >= len(AUDIO_MODELS):
        raise QuotaError("سهمیه‌ی ترجمه پر شده؛ حدود ۱۱:۳۰ صبح تهران دوباره بفرست")
    raise RuntimeError("جمینای ترجمه رو نساخت؛ دوباره بفرست")


def translate_lines(audio, lines, on_batch=None, done=None):
    """ترجمه + تشخیص گوینده، در بسته‌های حداکثر ۶ دقیقه‌ای؛ فهرست گوینده‌ها بین بسته‌ها منتقل می‌شه."""
    speakers, dead, i = {}, set(), 0
    while True:
        finished = done is None or done.is_set()  # قبل از شمردن خونده می‌شه تا جمله‌ای جا نمونه
        n = len(lines)
        j = i + 1
        while j < n and j - i < 100 and lines[j]["end"] - lines[i]["start"] <= 360:
            j += 1
        if i >= n or (j == n and not finished):
            if finished:
                break
            time.sleep(0.5)  # بسته هنوز پر نشده؛ منتظر تشخیص گفتار
            continue
        progress(f"ترجمه {i} تا {j} از {n} جمله" + ("" if finished else " (هم‌زمان با شنیدن)"), 0.15 + 0.15 * i / n)
        t0 = max(lines[i]["start"] - 0.2, 0)
        piece = os.path.splitext(audio)[0] + "_t.mp3"
        r = subprocess.run([FF["ffmpeg"], "-y", "-loglevel", "error", "-ss", f"{t0:.2f}", "-i", audio,
                            "-t", f"{lines[j - 1]['end'] - t0 + 0.2:.2f}", "-c", "copy", piece], capture_output=True, timeout=300)
        if r.returncode != 0:
            raise RuntimeError("برش صدا شکست خورد")
        try:
            todo = list(range(i, j))
            for _ in range(2):  # جا افتاده‌ها یک بار دیگه پرسیده می‌شن
                extra = json.dumps({"known_speakers": list(speakers.values()), "lines": [
                    {"i": k, "from": round(lines[k]["start"] - t0, 1), "seconds": round(lines[k]["end"] - lines[k]["start"], 1),
                     "heard": lines[k]["src"]} for k in todo]}, ensure_ascii=False)
                out = gemini_audio_json(SYSTEM_DUB, piece, extra, dead)
                for sp in out.get("speakers") or []:
                    if isinstance(sp, dict) and sp.get("id"):
                        speakers.setdefault(str(sp["id"]), sp)
                for it in out.get("lines") or []:
                    k = it.get("i") if isinstance(it, dict) else None
                    if k in todo:
                        lines[k]["text"] = clean_words(" ".join(str(it.get("fa") or "").split()))
                        lines[k]["speaker"] = str(it.get("s") or "S1")
                        lines[k]["mood"] = str(it.get("m") or "neutral")
                        speakers.get(lines[k]["speaker"], {}).setdefault("sample", lines[k]["src"][:80])
                        todo.remove(k)
                if not todo:
                    break
            if len(todo) > max(1, (j - i) // 10):
                raise RuntimeError(f"ترجمه ناقص بود ({len(todo)} جمله جا افتاد)؛ دوباره بفرست")
        finally:
            if os.path.exists(piece):
                os.remove(piece)
        if on_batch:
            on_batch(lines[:j], speakers)
        i = j
    return speakers


# صدای هر نوع گوینده؛ عدد = شماره‌ی نمونه‌ی /voice. گوینده‌ی دوم از همون نوع، صدای بعدی لیست رو می‌گیره
# اولین انتخاب همیشه صدای خام (بدون فیلتر)؛ شماره‌ها: 20 امیر، 21 گایرو، 22 گنجی، 23 آوا
VOICE_BY_TYPE = {"narrator": (20, 21), "man": (20, 21), "old": (22,), "woman": (23,), "girl": (23,),
                 "boy": (20, 21), "big": (22, 20), "cartoon": (21, 20)}


VOICE_LOCK = {}  # گوینده -> شماره‌ی صدا؛ از اولین باری که دیده می‌شه تا آخر ویدیو عوض نمی‌شه
# اول خام‌ها؛ فیلتردارها (و بعد edge) فقط برای گوینده‌های اضافه
FEMALE_POOL, MALE_POOL = (23, 27, 4, 7, 6), (20, 21, 22, 26, 25, 24, 5, 9, 18, 8)


def assign_voices(lines, speakers):
    """هر گوینده صدای خودش رو داره؛ تا وقتی صدای استفاده‌نشده هست، دو نفر صدای یکسان نمی‌گیرن."""
    count = {}
    for x in lines:
        count[x.get("speaker", "S1")] = count.get(x.get("speaker", "S1"), 0) + len(x.get("text") or "x")  # حجم متن
    for sp in sorted(count, key=lambda k: -count[k]):  # پرحرف‌ترها اول صدا برمی‌دارن
        if sp in VOICE_LOCK:
            continue
        if DUB == "one":
            VOICE_LOCK[sp] = 20
            continue
        info = speakers.get(sp, {})
        t = str(info.get("type") or "narrator")
        female = str(info.get("gender")).lower() == "female" or t in ("girl", "woman")
        if female and t not in ("girl", "woman"):
            t = "woman" if t in ("man", "narrator") else "girl"  # صدای زنانه هیچ‌وقت صدای مردانه نمی‌گیره
        pool = FEMALE_POOL if female else MALE_POOL
        want = VOICE_BY_TYPE.get(t, VOICE_BY_TYPE["narrator"])
        if DUB == "fast":  # فقط edge
            pool = (4, 7, 6) if female else (5, 9, 18, 8)
            want = {"girl": (4,), "boy": (5,), "cartoon": (18, 8), "big": (9,)}.get(t, ())
        order = [n for n in want if n in pool] + list(pool)
        used = list(VOICE_LOCK.values())
        if not female and DUB != "fast" and 20 not in used:
            VOICE_LOCK[sp] = 20  # مرد یا پسرِ اصلی (پرحرف‌ترین) همیشه امیر
            continue
        VOICE_LOCK[sp] = min(order, key=used.count)  # کم‌استفاده‌ترین، به ترتیب مناسب بودن
    return {x.get("speaker", "S1"): VOICE_LOCK[x.get("speaker", "S1")] for x in lines}


def tts_all(jobs, parallel=12):
    """صداهای روی سرور یکی‌یکی ساخته می‌شن؛ هرکدوم شکست بخوره با edge خونده می‌شه."""
    edge, done = [], set()
    for text, voice, speed, out, pitch in jobs:
        if voice.startswith("piper:") or voice == "ava":
            if LOCAL.say(text, voice, out):
                done.add(out)
                if len(done) % 10 == 0:
                    progress(f"صداسازی روی سرور {len(done)}", 0.6)
                continue
            voice = DILARA if voice == "ava" else FARID
        edge.append((text, voice, speed, out, pitch))
    return done | (edge_all(edge, parallel) if edge else set())


def edge_all(jobs, parallel):
    """jobs: [(متن، صدا، سرعت، فایل، زیروبمی)]؛ خروجی: اسم فایل‌هایی که ساخته شدن."""
    import asyncio
    import edge_tts

    async def run():
        sem, done = asyncio.Semaphore(parallel), set()

        async def one(text, voice, speed, out, pitch="+0Hz"):
            async with sem:
                for _ in range(3):
                    try:
                        await asyncio.wait_for(edge_tts.Communicate(text, voice, rate=speed, pitch=pitch).save(out), 60)
                        done.add(out)
                        if len(done) % 10 == 0:
                            progress(f"صداسازی {len(done)} از {len(jobs)}", 0.3 + 0.4 * len(done) / len(jobs))
                        return
                    except Exception as e:
                        print("tts failed", type(e).__name__)
                        await asyncio.sleep(2)

        await asyncio.gather(*(one(*j) for j in jobs))
        return done

    # مرورگر (Playwright) توی همین رشته یک حلقه‌ی async باز داره؛ صداسازی باید توی رشته‌ی جدا اجرا بشه
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(1) as ex:
        return ex.submit(lambda: asyncio.run(run())).result()


DUCK, BED = 0.03, 0.5  # صدای اصلی موقع مکالمه / بقیه‌ی وقت‌ها (۱ یعنی دست‌نخورده)
PROG = {"fn": None}  # نوار وضعیت زنده


def progress(label, frac):
    if PROG["fn"]:
        PROG["fn"](label, frac)


def make_envelope(lines, duration, path, rate=48000):
    """فایل «ضریب بلندی»: در بازه‌ی حرف‌ها DUCK و بقیه BED، با لبه‌ی نرم."""
    import numpy as np
    env = np.full(int(duration * rate) + rate, BED, dtype=np.float32)
    ramp = int(0.15 * rate)
    for x in lines:
        if not x.get("text"):
            continue  # آواز و غیرگفتار کم نمی‌شه
        a, b = int(x["start"] * rate), int(max(x["end"], x.get("dub_end", 0)) * rate)
        lo, hi = max(a - ramp, 0), min(b + ramp, len(env))
        if hi <= lo:
            continue
        part = np.full(hi - lo, DUCK, dtype=np.float32)
        n = min(ramp, len(part) // 2)
        if n:
            part[:n] = np.linspace(BED, DUCK, n, dtype=np.float32)
            part[-n:] = np.linspace(DUCK, BED, n, dtype=np.float32)
        env[lo:hi] = np.minimum(env[lo:hi], part)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        for i in range(0, len(env), rate * 30):
            w.writeframes((env[i:i + rate * 30] * 32767).astype(np.int16).tobytes())


# لحن هر جمله: (درصد سرعت، هرتز زیر و بمی)
MOODS = {"excited": (8, 12), "happy": (4, 8), "question": (0, 6), "sad": (-10, -8), "angry": (6, -4),
         "calm": (-6, -2), "whisper": (-8, -4), "neutral": (0, 0)}


def merge_for_dub(lines, max_gap=0.6, max_dur=9.0, max_chars=180):
    """جمله‌های پشت‌سرهمِ یک گوینده یکی می‌شن: درخواست کمتر و لحن پیوسته‌تر."""
    out = []
    for x in lines:
        g = out[-1] if out else None
        if (g and g["speaker"] == x.get("speaker", "S1") and x["start"] - g["end"] <= max_gap
                and x["end"] - g["start"] <= max_dur and len(g["text"]) + len(x["text"]) < max_chars):
            g["text"] += " " + x["text"]
            g["end"] = x["end"]
            g["last"] = x
        else:
            out.append({"start": x["start"], "end": x["end"], "text": x["text"], "last": x,
                        "speaker": x.get("speaker", "S1"), "mood": x.get("mood"),
                        "hz": x.get("hz", 0), "gain": x.get("gain", 1.0)})
    return out


DUB_TIMES = {}  # ثانیه‌ی دریافت صدا و پردازشش، برای پیام ربات


TONE_ON = "tone" in _OPTS[1:]  # /tone on: زیروبمی و بلندی صدای اصلی روی دوبله
TONE_BASE = {}  # گوینده -> (زیروبمی، بلندی) معمولش؛ یک بار تعیین می‌شه


def measure_tone(audio, lines):
    """برای هر جمله‌ی اصلی، زیروبمی (Hz) و بلندی رو اندازه می‌گیره و توی خود جمله می‌ذاره."""
    import numpy as np
    r = subprocess.run([FF["ffmpeg"], "-loglevel", "error", "-i", audio, "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
                       capture_output=True, timeout=900)
    if r.returncode != 0:
        return
    pcm = np.frombuffer(r.stdout, np.int16).astype(np.float32) / 32768.0
    size, hop, lo, hi = 640, 320, 16000 // 500, 16000 // 70
    for x in lines:
        a = pcm[int(x["start"] * 16000):int(x["end"] * 16000)]
        if len(a) < size:
            continue
        fr = np.stack([a[i:i + size] for i in range(0, len(a) - size + 1, hop)])
        fr = fr - fr.mean(axis=1, keepdims=True)
        ac = np.fft.irfft(np.abs(np.fft.rfft(fr, 2048)) ** 2)[:, :hi + 1]
        lag = ac[:, lo:].argmax(axis=1) + lo
        voiced = (ac[np.arange(len(fr)), lag] > 0.35 * ac[:, 0]) & (ac[:, 0] > 0.05)
        x["rms"] = float(np.sqrt((a ** 2).mean()))
        if voiced.sum() >= 3:
            x["f0"] = float(np.median(16000 / lag[voiced]))


def apply_tone(lines):
    """تفاوت هر جمله با حالت معمول همون گوینده -> تغییر زیروبمی (Hz) و ضریب بلندی."""
    from statistics import median
    for x in lines:
        sp = x.get("speaker", "S1")
        if sp not in TONE_BASE:
            same = [y for y in lines if y.get("speaker", "S1") == sp]
            f = [y["f0"] for y in same if y.get("f0")]
            v = [y["rms"] for y in same if y.get("rms")]
            TONE_BASE[sp] = (median(f) if f else 0, median(v) if v else 0)
        f0, vol = TONE_BASE[sp]
        x["hz"], x["gain"] = 0, 1.0
        if f0 and x.get("f0"):
            semi = max(-6.0, min(6.0, 12 * math.log2(x["f0"] / f0)))  # پرش‌های اندازه‌گیری محدود می‌شه
            x["hz"] = int(round(semi * 6 / 4)) * 4  # گام ۴ هرتز، حداکثر ±۳۶
        if vol and x.get("rms"):
            x["gain"] = max(0.65, min(1.4, (x["rms"] / vol) ** 0.6))


def tts_job(x, voices):
    """(متن، صدا، سرعت، زیروبمی) برای یک تکه؛ کلید کش هم هست."""
    v = VOICES[voices[x["speaker"]] - 1]
    dr, dp = MOODS.get(x["mood"], (0, 0))
    if TONE_ON:  # زیروبمی اندازه‌گیری‌شده از صدای اصلی جای حدسِ حس رو می‌گیره
        dp = x.get("hz", 0)
    return (x["text"], v[1], f"{int(v[2].rstrip('%')) + dr:+d}%", f"{dp:+d}Hz")


class Prefetch:
    """هر بسته‌ی ترجمه که آماده شد، صداش همون موقع در پس‌زمینه گرفته می‌شه."""

    def __init__(self, base):
        from concurrent.futures import ThreadPoolExecutor
        self.base, self.files, self.n, self.pending = base, {}, 0, []
        self.pcm = {}  # فایل -> صدای پردازش‌شده
        self.ex = ThreadPoolExecutor(1)

    def add(self, lines, speakers):
        items = [x for x in lines if x.get("text")]
        if not items:
            return
        voices, jobs, chains = assign_voices(items, speakers), [], {}
        if TONE_ON:
            apply_tone(items)
        for x in merge_for_dub(items):
            key = tts_job(x, voices)
            if key in self.files:
                continue
            self.files[key] = f"{self.base}_c{self.n}.mp3"
            self.n += 1
            jobs.append((key[0], key[1], key[2], self.files[key], key[3]))
            chains[self.files[key]] = voice_chain(voices[x["speaker"]])
        if jobs:
            self.pending.append(self.ex.submit(self.fetch_and_render, jobs, chains))

    def fetch_and_render(self, jobs, chains):
        made = tts_all(jobs)
        try:
            self.pcm.update(render_clips({f: (f, chains[f]) for f in made}, 24000, quiet=True))
        except Exception as e:  # بعداً دوباره پردازش می‌شن
            print("early render failed", type(e).__name__)
        return made

    def wait(self):
        """خروجی: کلید -> فایل، فقط برای اون‌هایی که ساخته شدن."""
        made = set()
        for f in self.pending:
            try:
                made |= f.result()
            except Exception as e:
                print("prefetch failed", type(e).__name__)
        return {k: v for k, v in self.files.items() if v in made}

    def close(self):
        self.ex.shutdown(wait=True, cancel_futures=True)
        for f in self.files.values():
            if os.path.exists(f):
                os.remove(f)


def render_clips(tasks, rate, size=20, quiet=False):
    """tasks: [(فایل ورودی، فیلتر)]؛ هر ۲۰ تا با یک بار اجرای ffmpeg پردازش می‌شن."""
    def run(group):
        cmd = [FF["ffmpeg"], "-y", "-loglevel", "error"]
        for _, (src, _f) in group:
            cmd += ["-i", src]
        graph = ";".join(f"[{i}:a]{flt}[o{i}]" for i, (_, (_s, flt)) in enumerate(group))
        cmd += ["-filter_complex", graph]
        outs = [f"{src}.{i}.raw" for i, (_n, (src, _f)) in enumerate(group)]
        for i, o in enumerate(outs):
            cmd += ["-map", f"[o{i}]", "-ac", "1", "-ar", str(rate), "-f", "s16le", o]
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=300)
            if r.returncode != 0:
                if len(group) == 1:
                    raise RuntimeError("ساخت صدای جمله با ffmpeg شکست خورد")
                return [x for item in group for x in run([item])]  # یکی خرابه: تک‌تک
            data = []
            for (n, _), o in zip(group, outs):
                with open(o, "rb") as fh:
                    data.append((n, fh.read()))
            return data
        finally:
            for o in outs:
                if os.path.exists(o):
                    os.remove(o)

    items = list(tasks.items())
    out = {}
    for i in range(0, len(items), size):
        out.update(run(items[i:i + size]))
        if not quiet:
            progress(f"پردازش صدا {min(i + size, len(items))} از {len(items)}", 0.7)
    return out


def voice_chain(num):
    """فیلتر ffmpeg صدای شماره‌ی num برای دوبله (با بریدن سکوت اول)."""
    flt = _pitch(DUB_SOFT[num]) if num in DUB_SOFT else VOICES[num - 1][3]
    return (flt + "," if flt else "") + "silenceremove=start_periods=1:start_threshold=-45dB"


def make_dub_track(lines, voices, duration, base, prefetch=None):
    """صدای هر جمله با edge-tts ساخته و سر زمان خودش گذاشته می‌شه؛ خروجی یک wav هم‌طول ویدیو."""
    try:
        import edge_tts  # noqa: F401
    except ImportError:
        pip_install("edge-tts")
    rate = 24000
    buf = bytearray(int(duration * rate) * 2)
    todo = merge_for_dub([x for x in lines if x.get("text")])
    t0 = time.time()
    ready = prefetch.wait() if prefetch else {}
    paths, jobs = [], []
    for n, x in enumerate(todo):
        key = tts_job(x, voices)
        if key in ready:
            paths.append(ready[key])
        else:  # از قبل گرفته نشده (مثلاً مرز دو بسته)
            paths.append(f"{base}_l{n}.mp3")
            jobs.append((key[0], key[1], key[2], paths[-1], key[3]))
    made = (tts_all(jobs) if jobs else set()) | set(ready.values())
    DUB_TIMES["get"], t0 = time.time() - t0, time.time()
    progress("آماده‌سازی صداها", 0.7)

    def chain_for(x):
        return voice_chain(voices[x["speaker"]])

    try:
        early = prefetch.pcm if prefetch else {}  # موقع انتظار ترجمه پردازش شده
        pcms = {n: early[paths[n]] for n in range(len(todo)) if paths[n] in early}
        pcms.update(render_clips({n: (paths[n], chain_for(x)) for n, x in enumerate(todo)
                                  if paths[n] in made and n not in pcms}, rate))
        faster = {}  # تکه‌هایی که جا نمی‌شن: یک دور دیگه، کمی تندتر
        for n, pcm in pcms.items():
            nxt = todo[n + 1]["start"] if n + 1 < len(todo) else duration
            need = len(pcm) / 2 / rate / max(nxt - todo[n]["start"], 0.8)
            if need > 1.02:
                faster[n] = (paths[n], chain_for(todo[n]) + f",atempo={min(need, 1.45):.3f}")
        pcms.update(render_clips(faster, rate))
        clips = [pcms.get(n) for n in range(len(todo))]
    finally:
        for j in jobs:
            if os.path.exists(j[3]):
                os.remove(j[3])
    failed, cursor = 0, 0.0
    for x, pcm in zip(todo, clips):
        if pcm is None:
            failed += 1
            continue
        start = max(x["start"], cursor)  # دو جمله روی هم نمی‌افتن
        if x.get("gain", 1.0) != 1.0:
            import numpy as np
            pcm = np.clip(np.frombuffer(pcm, np.int16) * x["gain"], -32768, 32767).astype(np.int16).tobytes()
        a = int(start * rate) * 2
        pcm = pcm[:max(len(buf) - a, 0)]
        buf[a:a + len(pcm)] = pcm
        cursor = start + len(pcm) / 2 / rate
        x["last"]["dub_end"] = cursor
    DUB_TIMES["proc"] = time.time() - t0
    if not todo or failed > max(1, len(todo) // 10):
        raise RuntimeError(f"دوبله ساخته نشد ({failed} از {len(todo)} جمله خطا داد)")
    DUB_TIMES["n"] = len(todo)
    path = base + "_dub.wav"
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(buf))
    return path


def gemini_sub_lines(audio, base, duration):
    """راه پشتیبان وقتی Whisper کار نکنه: خود جمینای تکه‌تکه گوش می‌ده (بدون تشخیص گوینده)."""
    points, items, dead = split_points(audio, duration), [], set()
    for i in range(len(points) - 1):
        t0, t1 = points[i], points[i + 1]
        piece = f"{base}_a{i}.mp3"
        try:
            r = subprocess.run([FF["ffmpeg"], "-y", "-loglevel", "error", "-ss", f"{t0:.2f}", "-i", audio,
                                "-t", f"{t1 - t0:.2f}", "-c", "copy", piece], capture_output=True, timeout=300)
            if r.returncode != 0:
                raise RuntimeError("برش صدا شکست خورد")
            for it in sub_request(piece, dead):
                if not isinstance(it, dict):
                    continue
                x, y = to_seconds(it.get("start")), to_seconds(it.get("end"))
                if 0 <= x < t1 - t0 and y > x:
                    items.append({"start": x + t0, "end": min(y, t1 - t0) + t0,
                                  "text": clean_words(it.get("text") or ""), "speaker": "S1"})
        finally:
            if os.path.exists(piece):
                os.remove(piece)
    return items


LOGO_PNG = "iVBORw0KGgoAAAANSUhEUgAAALQAAAC0CAMAAAAKE/YAAAABgFBMVEVg4eejnpxfY2LSrZkjV2IumqWg3t475dby5NNiJRdA4tLi4abZlWFgTTQYLCNA4tJan58+3s6kl2yjVTczzdwYb4w887tC49IgMUkvtcw+vr5T+auhbGI+3s4wTDBVqqoA/3/Ea1ZOtslxeYVuk2GrznWz15TGusQA/wC4ucL///8Af384xbhUx7aPOx+FfIp1PUGGPULPdDnS2X0AAP9/f39khTl//3+Kgz/lhjwAAAD1uI0xJiwSCBBB49MqFhkZEhopGyNRNjPvqoQVGCdIKilB3s7p6uw83c5wRTfspXwZJDPTh2svN0hpOS4qCQhSRko64tHll3aQRjdPJRlqSEOPV0n6w5b39vWuZ1GoVUpHGRHK2eXVlnKUSEQyNDYPNlHW5etU//6WZU+QVjcA//81Q1KxdVNJ8uvLe2VwVU2kTUYKRmexeGb4x6YQKUY2IhtA49N///9E8N6whW7Jd1nmnIM72ctrKifhi26KOjfPyM1KPEONeG7S1dYOVnAd+6zHAAAAgHRSTlP7////////Gv//pP////9f/1b///n/BSX//wQD/5b/AwL/////////Af8BAv//////////AQL/Av//AP////3//////////f/8///////////+/////////////////////wP//wH//////////////88C/////xH//////////7WQxfAAAC4rSURBVHjazZ2JQ9rY2vAhgIKCUvdau8y009nnbt8qCYFAUAQSlEWRQVQQKi1u1bYzLv3X32c5CUGx2k7vfd/TRYpWf3ny7OfkHNfiVxx7z3bnh4efnjztvfX06dOZ4fndk72v+XNcX4v30fz8zz3U3fc0hod7X7E7s/vz/yDon3fnWZCzs+MPRh6PjIwcR6PLMKLR1AiOB+MW/e78yf8A6L2njDE7+2DkOBWNRl+9jV4bb19Fo6vRY0Cfpf8y/2jvvxP6h6fz+GF4fOQYpIq0y6upFMo4JUaUXqPM6fPHIwy+u7v33wR9sos/fnZ8hHiWoykAjt4yUqnVaIrQLfDdpz/8x6H3UFa7s6i9AJxatnFXBwwbfTXK4IJ77z8KvYdCnh0/BhGDBqScuIDmcrmGxICXrt5n+MsYfGT20Rdjfwn03jwSj9Bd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"

PROMO_TEXTS = ("بچه‌ها! اگه خوشتون اومد، لایک کنید و برامون کامنت بذارید",
               "دوست داشتید؟ کانال رو دنبال کنید تا ویدیوی بعدی رو ببینید",
               "به نظرتون قسمت بعد چی بسازیم؟ توی کامنت بگید")


def video_height(path):
    r = subprocess.run([FF["ffmpeg"], "-hide_banner", "-i", path], capture_output=True, text=True, timeout=120)
    m = re.search(r"Video:.*?\b(\d{2,5})x(\d{2,5})\b", r.stderr or "")
    return int(m.group(2)) if m else 720


def make_overlay_ass(duration, out_path, logo_px_ratio=0.13):
    """اسم کانال (زیر لوگو) و پیام‌های حمایت؛ فارسی رو libass درست می‌چینه."""
    def t(x):
        return f"{int(x // 3600)}:{int(x // 60) % 60:02d}:{x % 60:05.2f}"

    head = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1280\nPlayResY: 720\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Name,DejaVu Sans,26,&H30FFFFFF,&H60000000,&H60000000,1,1,2,0,9,20,20,120,1\n"
            "Style: Promo,DejaVu Sans,36,&H00FFFFFF,&H30702000,&H30702000,1,3,8,0,8,200,200,40,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Text\n")
    rows = []
    if WM_ON:
        rows.append(f"Dialogue: 0,{t(0)},{t(duration)},Name,\u200f{BRAND or LOGO_NAME}")
    if PROMO_ON and not SUB_ON:
        start, n = min(30.0, max(duration / 2 - 3, 0)), 0
        while start < duration - 2:
            rows.append(f"Dialogue: 1,{t(start)},{t(min(start + 6, duration))},Promo,\u200f{PROMO_TEXTS[n % len(PROMO_TEXTS)]}")
            start, n = start + 180, n + 1
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(head + "\n".join(rows) + "\n")


def render_args(path, base, duration, srt=None):
    """همه‌ی چیزهای تصویری (کوچک‌سازی، زیرنویس، پیام، لوگو) در یک رندر."""
    h = min(video_height(path), 720)
    chain = ["scale=-2:'min(720,ih)'"]
    if srt:
        chain.append(f"subtitles={srt}:force_style='Fontsize=18,Outline=2,MarginV=24'")
    if WM_ON or (PROMO_ON and not SUB_ON):
        make_overlay_ass(duration, base + "_o.ass")
        chain.append(f"subtitles={base}_o.ass")
    graph = "[0:v]" + ",".join(chain) + "[v0]"
    if WM_ON:
        logo = base + "_logo.png"
        with open(logo, "wb") as fh:
            fh.write(base64.b64decode(LOGO_PNG))
        px, margin = max(int(h * 0.13) // 2 * 2, 32), max(h // 36, 6)
        graph += f";movie={logo},scale={px}:{px},format=rgba,colorchannelmixer=aa=0.85[lg];[v0][lg]overlay=W-w-{margin}:{margin}:format=auto,format=yuv420p[vout]"
    else:
        graph += ";[v0]format=yuv420p[vout]"
    codec = ["-c:v", "libx264", "-preset", "superfast", "-crf", "23", "-threads", "2"]
    return graph, codec


def cleanup_overlay(base):
    for p in (base + "_o.ass", base + "_logo.png"):
        if os.path.exists(p):
            os.remove(p)


def overlay_only(path, tag=""):
    """بدون زیرنویس و دوبله: فقط لوگو/پیام (کلید جمینای و Whisper لازم نیست)."""
    if not ensure_ffmpeg():
        raise RuntimeError("ffmpeg نصب نشد")
    ensure_fa_font()
    base = os.path.splitext(os.path.basename(path))[0]
    out, duration = base + "_loc.mp4", probe_duration(path)
    if not duration:
        raise RuntimeError("مدت ویدیو خونده نشد")
    try:
        progress("رندر لوگو و پیام", 0.5)
        graph, codec = render_args(path, base, duration)
        t0 = time.time()
        r = subprocess.run([FF["ffmpeg"], "-y", "-loglevel", "error", "-i", path, "-filter_complex", graph,
                            "-map", "[vout]", "-map", "0:a?", *codec, "-c:a", "copy", "-movflags", "+faststart", out],
                           capture_output=True, timeout=5400)
        if r.returncode != 0:
            raise RuntimeError("چسبوندن لوگو/پیام با ffmpeg شکست خورد")
        notify(f"{tag}⏱ رندر {int(time.time() - t0)} ثانیه")
        return out
    finally:
        cleanup_overlay(base)


SRT_FILES = {}  # مسیر ویدیو -> فایل زیرنویسی که باید همراهش آپلود بشه


LOCALIZED = {}  # مسیر ویدیو -> (زیرنویس دارد، دوبله دارد)


def localize_title(title, path, n=100):
    """«دوبله فارسی» / «زیرنویس فارسی» فقط وقتی واقعاً ساخته شده؛ در فرمول ترکیبی کنار بخش دوم."""
    sub, dub = LOCALIZED.pop(path, (False, False))
    extra = []
    if HYBRID and not (sub or dub) and (probe_duration(path) or 0) >= 1200 and "طولانی" not in title:
        extra.append("طولانی")
    if sub or dub:
        extra.append("دوبله و زیرنویس فارسی" if sub and dub else "دوبله فارسی" if dub else "زیرنویس فارسی")
    if not title or not extra:
        return title
    clean = re.sub(r"\s*(دوبله و زیرنویس|دوبله|زیرنویس) فارسی", "", title).strip()
    add = " ".join(extra)
    parts = clean.split(" / ")
    if len(parts) >= 3:
        head, rest = parts[0].split(), " / ".join([parts[1] + " " + add] + parts[2:])
        while len(head) > 2 and len(" ".join(head) + " / " + rest) > n:
            head.pop()
        return fit_title(" ".join(head) + " / " + rest, n)
    return fit_title(clean, n - len(add) - 3) + " - " + add


def set_subtitle(page, srt_path):
    """فیلد «فایل زیرنویس» فرم آپلود آپارات."""
    box = page.locator("xpath=(//*[contains(text(),'فایل زیرنویس')]/ancestor::*[.//button or .//input[@type='file']][1])[1]")
    box.scroll_into_view_if_needed(timeout=10000)
    field = box.locator("input[type=file]")
    if field.count():
        field.first.set_input_files(srt_path)
    else:
        with page.expect_file_chooser(timeout=15000) as fc:
            box.locator("button").first.click()
        fc.value.set_files(srt_path)
    page.wait_for_timeout(4000)


def send_srt(srt_path, caption):
    try:
        with open(srt_path, "rb") as fh:
            requests.post(API + "/sendDocument", data={"chat_id": OWNER, "caption": caption},
                          files={"document": ("subtitle.srt", fh, "application/x-subrip")}, timeout=60)
    except Exception as e:
        print("srt send failed", type(e).__name__)


def add_subtitles(path, tag=""):
    """زیرنویس و/یا دوبله. خروجی: فایل تازه، یا خود path اگه حرفی نبود. خطا یعنی این ویدیو آپلود نشه."""
    if not (SUB_ON or DUB):
        return overlay_only(path, tag)
    if not GEMINI_KEY:
        raise RuntimeError("برای زیرنویس و دوبله کلید Gemini لازمه")
    if not ensure_ffmpeg():
        raise RuntimeError("ffmpeg نصب نشد")
    base = os.path.splitext(os.path.basename(path))[0]
    audio, srt, out, dubwav = base + "_a.mp3", base + "_fa.srt", base + "_loc.mp4", None
    t_start, prefetch = time.time(), None
    try:
        r = subprocess.run([FF["ffmpeg"], "-y", "-loglevel", "error", "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", audio],
                           capture_output=True, timeout=900)
        if r.returncode != 0:
            notify(f"{tag}ℹ️ ویدیو صدا نداره؛ بدون زیرنویس و دوبله.")
            return overlay_only(path, tag) if (WM_ON or PROMO_ON) else path
        duration = probe_duration(audio) or probe_duration(path)
        if not duration:
            raise RuntimeError("مدت ویدیو خونده نشد")
        engine, speakers, lines, streamed = "Whisper", {}, None, False
        VOICE_LOCK.clear()
        TONE_BASE.clear()
        TR_LOG.clear()
        if DUB:
            try:
                import edge_tts  # noqa: F401
            except ImportError:
                pip_install("edge-tts")
        LOCAL.errors, LOCAL.secs = [], 0.0
        folder = tinyasr_dir()
        if folder and not TONE_ON:  # تشخیص گفتار و ترجمه هم‌زمان
            stream = TinyAsrStream(audio, folder)
            prefetch = Prefetch(base) if DUB else None
            try:
                progress("تشخیص گفتار و ترجمه", 0.05)
                speakers = translate_lines(audio, stream.lines, prefetch.add if prefetch else None, stream.done)
            finally:
                stream.kill()
            if stream.error:
                notify(f"{tag}⚠️ TinyASR کار نکرد ({str(stream.error)[:200]})؛ با Whisper ادامه می‌دم.")
                if prefetch:
                    prefetch.close()
                    prefetch = None
                VOICE_LOCK.clear()
                speakers, folder = {}, ""
            else:
                lines, engine, streamed = stream.lines, "TinyASR", True
                t_heard = stream.took
                t_tr = max(time.time() - t_start - t_heard, 0)  # فقط وقتی که بعد از شنیدن منتظر ترجمه موندیم
        if not streamed:
            try:
                lines = None
                if folder and TONE_ON:
                    try:
                        progress("تشخیص گفتار (TinyASR)", 0.05)
                        lines, engine = tinyasr_lines(audio, folder), "TinyASR"
                    except Exception as e:
                        notify(f"{tag}⚠️ TinyASR کار نکرد ({str(e)[:200]})؛ با Whisper ادامه می‌دم.")
                if lines is None:
                    progress("تشخیص گفتار (Whisper)", 0.05)
                    lines = whisper_lines(audio)
            except Exception as e:
                tb = traceback.extract_tb(e.__traceback__)
                where = " > ".join(f"{os.path.basename(x.filename)}:{x.lineno}" for x in tb[-3:])
                notify(f"{tag}⚠️ Whisper کار نکرد ({type(e).__name__}: {str(e)[:200]} | {where})؛ با جمینای ادامه می‌دم.")
                engine, lines = "Gemini", None
            t_heard, t_tr = time.time() - t_start, 0
            if lines is None:
                lines = gemini_sub_lines(audio, base, duration)
            elif lines:
                if DUB:
                    prefetch = Prefetch(base)
                    if TONE_ON:
                        try:
                            measure_tone(audio, lines)
                        except Exception as e:
                            notify(f"{tag}⚠️ لحن‌سنجی کار نکرد ({type(e).__name__})؛ بدون اون ادامه می‌دم.")
                speakers = translate_lines(audio, lines, prefetch.add if prefetch else None)
            t_tr = time.time() - t_start - t_heard
        items = [x for x in lines if x.get("text")]
        if not items:
            notify(f"{tag}ℹ️ حرفی توی ویدیو پیدا نشد؛ بدون زیرنویس و دوبله.")
            return overlay_only(path, tag) if (WM_ON or PROMO_ON) else path
        if DUB:  # انتخاب موقتِ موقع ترجمه کنار می‌ره؛ حالا که کل متن هست، شخصیت اصلی اول صدا برمی‌داره
            VOICE_LOCK.clear()
        voices = assign_voices(items, speakers) if DUB else {}
        if DUB and TONE_ON:
            apply_tone(items)
        t0 = time.time()
        if DUB:
            dubwav = make_dub_track(items, voices, duration, base, prefetch)
        t_tts = time.time() - t0
        notify(f"{tag}📝 {engine}: {len(items)} جمله، تا {fmt_ts(int(items[-1]['end']))} از {fmt_ts(int(duration))}"
               + (f"\n🎙 گوینده‌ها: {len(voices)} (صداهای {'، '.join(str(v) for v in voices.values())})" if DUB else "")
               + f"\n⏱ تشخیص گفتار {int(t_heard)}، ترجمه {int(t_tr)}، صداسازی {int(t_tts)} ثانیه"
               + (f" (دریافت {int(DUB_TIMES.get('get', 0))}، پردازش {int(DUB_TIMES.get('proc', 0))}، {DUB_TIMES.get('n', 0)} تکه)" if DUB else "")
               + (f"\n🗣 صداسازی روی سرور {int(LOCAL.secs)} ثانیه" if LOCAL.secs else "")
               + (f"\n⚠️ صدای محلی: {LOCAL.errors[0]} ({len(LOCAL.errors)} خطا، با edge خونده شد)" if LOCAL.errors else "")
               + (f"\n🌐 درخواست‌های ترجمه: {' | '.join(TR_LOG)}" if TR_LOG else ""))
        graph, codec, subfile = "", [], ""
        if SUB_ON:  # رندر نمی‌شه؛ فایل srt موقع آپلود به آپارات داده می‌شه
            subfile = base + "_fa_up.srt"
            with open(subfile, "w", encoding="utf-8") as fh:
                fh.write(make_srt(items, duration))
            if not (DUB or WM_ON):  # پیام حمایت داخل خود زیرنویسه
                SRT_FILES[path] = subfile
                LOCALIZED[path] = (True, False)
                return path
        if WM_ON or (PROMO_ON and not SUB_ON):
            ensure_fa_font()
            graph, codec = render_args(path, base, duration)
        vmap = ["-map", "[vout]"] if graph else ["-map", "0:v:0"]
        cmd = [FF["ffmpeg"], "-y", "-loglevel", "error", "-i", path]
        if DUB:
            envwav = base + "_env.wav"
            make_envelope(items, duration, envwav)
            mix = ("[0:a]aresample=48000,aformat=channel_layouts=stereo[orig];[2:a]aformat=channel_layouts=stereo[env];"
                   "[orig][env]amultiply[bg];[1:a]aresample=48000,aformat=channel_layouts=stereo[voice];"
                   "[bg][voice]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]")
            cmd += ["-i", dubwav, "-i", envwav, "-filter_complex", (graph + ";" if graph else "") + mix, *vmap, "-map", "[a]"]
            cmd += codec or ["-c:v", "copy"]
            cmd += ["-c:a", "aac", "-aac_coder", "fast", "-b:a", "160k"]
        else:
            cmd += ["-filter_complex", graph, *vmap, "-map", "0:a?", *codec, "-c:a", "copy"]
        progress("رندر ویدیو", 0.75)
        t0 = time.time()
        r = subprocess.run(cmd + ["-movflags", "+faststart", out], capture_output=True, timeout=5400)
        if r.returncode != 0:
            raise RuntimeError("ساخت ویدیوی نهایی با ffmpeg شکست خورد")
        notify(f"{tag}⏱ رندر {int(time.time() - t0)} ثانیه، کل آماده‌سازی {int(time.time() - t_start)} ثانیه")
        if subfile:
            SRT_FILES[out] = subfile
        LOCALIZED[out] = (bool(subfile), bool(DUB))
        return out
    finally:
        if prefetch:
            prefetch.close()
        cleanup_overlay(base)
        for p in (audio, srt, dubwav, base + "_env.wav"):
            if p and os.path.exists(p):
                os.remove(p)


def process(ctx, idx, total, mid, cid, proc, start_next):
    """یک آیتم صف: دانلود از تلگرام، برش به فصل‌ها (اگه فصل داشت)، آپلود هر ویدیو. خروجی: (تعداد موفق، تعداد ویدیوهای این آیتم)"""
    tag = f"[{idx}/{S.total}] "
    path, cover_path = None, None
    try:
        S.set(idx, "دانلود از تلگرام", 0.02)
        while proc.poll() is None:
            S.push()
            time.sleep(3)
        rc = proc.wait()
        start_next()  # دانلود ویدیوی بعدی هم‌زمان با آپلود این یکی
        if rc != 0:
            print("stage failed: download")
            S.done += 1
            S.frac = 0.0
            return 0, 1  # tg_fetch خودش خطا رو گزارش کرده
        mf = f"meta_{mid}.json"
        with open(mf, encoding="utf-8") as fh:
            meta = json.load(fh)
        os.remove(mf)
        path, caption = meta["path"], meta["caption"]
        cover_caption = meta.get("cover_caption", "")
        notify(f"{tag}⬇️ دانلود شد ({meta['size']/1e6:.0f} MB، {meta['secs']} ثانیه). آپلود شروع شد.")
        if meta.get("cover"):
            cover_path = meta["cover"]
        elif cid:
            notify(f"{tag}⚠️ کاور دانلود نشد؛ بدون کاور ادامه می‌دم.")
        f = parse_caption(caption)
        if len(f["tags"]) > MAX_TAGS:
            raise RuntimeError(f"حداکثر {MAX_TAGS} برچسب مجازه")

        # فصل‌ها: اول کپشن کاور (توضیحات یوتیوب)، بعد کپشن خود ویدیو
        chs = parse_chapters(cover_caption) or parse_chapters(caption)
        chapters = []
        if chs:
            S.set(idx, "برش ویدیو به فصل‌ها", 0.05)
            if ensure_ffmpeg():
                chapters = fit_chapters(chs, probe_duration(path))
            else:
                notify(f"{tag}⚠️ ffmpeg نصب نشد؛ ویدیو بدون برش آپلود می‌شه.\nدلیل: {FF['reason'] or 'نامشخص'}")
        if not chapters:
            up, size = path, meta["size"]
            if SUB_ON or DUB or WM_ON or PROMO_ON:
                S.set(idx, "زیرنویس / دوبله", 0.05)
                PROG["fn"] = lambda label, frac: S.set(idx, label, frac)
                up = add_subtitles(path, tag)
                size = os.path.getsize(up) if up != path else size
            try:
                ok = upload_video(ctx, up, f, caption, cover_path, cover_caption, size)
            finally:
                if up != path and os.path.exists(up):
                    os.remove(up)
            S.done += 1
            S.frac = 0.0
            return (1 if ok else 0), 1

        n_parts = len(chapters)
        S.total += n_parts - 1
        lines = [f"{k}) {fmt_ts(c['start'])}–{fmt_ts(c['end'])}  {c['title'][:60]}" for k, c in enumerate(chapters, 1)]
        notify(f"{tag}✂️ ویدیو به {n_parts} بخش بریده می‌شه (فصل‌های کپشن؛ برش روی کی‌فریم، چند ثانیه جابه‌جایی ممکنه):\n" + "\n".join(lines))
        base_note = notes_without_chapters(cover_caption or caption)
        ok_n = 0
        for k, c in enumerate(chapters, 1):
            part_path = f"part_{mid}_{k}.mp4"
            part_cover, own_cover = None, False
            try:
                S.set(SEQ["n"] + 1, f"برش بخش {k} از {n_parts}", 0.05)
                cut_part(path, c["start"], c["end"], part_path)
                if k == 1 and cover_path:
                    part_cover = cover_path  # کاوری که فرستادی برای بخش اول
                else:
                    pc = f"part_{mid}_{k}.jpg"
                    if grab_frame(path, c["start"] + (c["end"] - c["start"]) * 0.35, pc):
                        part_cover, own_cover = pc, True
                fp = dict(f)
                fp["title"], fp["description"] = "", ""  # عنوان و توضیحات هر بخش از اسم فصل ساخته می‌شه
                note = (base_note + f"\nOriginal video caption (series name and hashtags): {caption[:300]}"
                        + f"\nThis video is part {k} of {n_parts} of a longer video. Its own chapter title is: {c['title']}").strip()
                up = add_subtitles(part_path, tag) if (SUB_ON or DUB or WM_ON or PROMO_ON) else part_path
                try:
                    ok = upload_video(ctx, up, fp, c["title"], part_cover, note, os.path.getsize(up), part=(k, n_parts))
                finally:
                    if up != part_path and os.path.exists(up):
                        os.remove(up)
                ok_n += 1 if ok else 0
            except Exception as e:
                print("stage failed: split part")
                notify(f"{tag}❌ بخش {k} از {n_parts}: {type(e).__name__}: {str(e)[:300]}")
            finally:
                for pth in (part_path, part_cover if own_cover else None):
                    if pth and os.path.exists(pth):
                        os.remove(pth)
                S.done += 1
                S.frac = 0.0
        return ok_n, n_parts
    except Exception as e:
        print("stage failed: process")
        where = " > ".join(f"{x.name}:{x.lineno}" for x in traceback.extract_tb(e.__traceback__)[-3:])
        notify(f"{tag}❌ خطا: {type(e).__name__}: {str(e)[:400]}\n📍 {where}")
        S.done += 1
        S.frac = 0.0
        return 0, 1
    finally:
        for pth in (path, cover_path):
            if pth and os.path.exists(pth):
                os.remove(pth)

# ---------------- /voice: نمونه‌ی صداهای edge-tts با فیلتر ffmpeg؛ فقط برای مالک ----------------
VOICE_TEXT = "سلام بچه‌ها! امروز می‌خوایم با هم یه قلعه‌ی بزرگ بسازیم. آماده‌اید؟ پس بزن بریم!"
DILARA, FARID = "fa-IR-DilaraNeural", "fa-IR-FaridNeural"


def _pitch(f):
    """زیر و بمی و رنگ صدا با هم عوض می‌شه، سرعت گفتار ثابت می‌مونه."""
    return f"aresample=24000,asetrate={int(24000 * f)},aresample=24000,atempo={1 / f:.4f}"


# (اسم فارسی، صدا، سرعت، فیلتر ffmpeg)
VOICES = (
    ("دلآرا معمولی", DILARA, "+0%", ""),
    ("فرید معمولی", FARID, "+0%", ""),
    ("دختربچه ملایم", DILARA, "+0%", _pitch(1.15)),
    ("دختربچه", DILARA, "+0%", _pitch(1.28) + ",treble=g=2"),
    ("پسربچه", FARID, "+0%", _pitch(1.35) + ",treble=g=2"),
    ("کوچولوی آروم", DILARA, "-12%", _pitch(1.22) + ",lowpass=f=8000"),
    ("قهرمان کارتونی پرانرژی", DILARA, "+15%", _pitch(1.22) + ",treble=g=4,acompressor"),
    ("سنجاب بامزه", DILARA, "+0%", _pitch(1.55)),
    ("غول مهربون", FARID, "-8%", _pitch(0.75) + ",bass=g=5"),
    ("هیولای غار", FARID, "-10%", _pitch(0.72) + ",aecho=0.8:0.7:90|180:0.35|0.2"),
    ("پدربزرگ", FARID, "-18%", _pitch(0.88) + ",vibrato=f=5.5:d=0.18"),
    ("مادربزرگ", DILARA, "-18%", _pitch(0.9) + ",vibrato=f=6:d=0.2"),
    ("ربات", DILARA, "+0%", "afftfilt=real='hypot(re,im)':imag='0':win_size=512:overlap=0.75,volume=1.4"),
    ("آدم‌فضایی", DILARA, "+0%", _pitch(1.12) + ",flanger=delay=5:depth=4:speed=0.6"),
    ("قصه‌گوی گرم", FARID, "-10%", _pitch(0.94) + ",bass=g=3,aecho=0.8:0.5:40:0.15"),
    ("بی‌سیم", FARID, "+0%", "highpass=f=400,lowpass=f=3000,acompressor,volume=1.5"),
    ("زیر آب", DILARA, "+0%", "lowpass=f=900,tremolo=f=7:d=0.5,volume=1.8"),
    ("پرانرژی جیغ‌جیغو", FARID, "+22%", _pitch(1.6) + ",vibrato=f=7:d=0.08,treble=g=5,acompressor"),
    ("دوست تنبل و بامزه", FARID, "-14%", _pitch(0.86) + ",vibrato=f=4:d=0.12,bass=g=4"),
)


# در دوبله تغییر زیروبمی ملایم‌تره تا صدا رباتی نشه (نمونه‌های /voice دست نمی‌خورن)
DUB_SOFT = {}  # خالی: دوبله از همون فیلترهای قوی /voice استفاده می‌کنه تا صداها از هم جدا باشن


# ---------------- /voice local: نمونه‌ی Piper و tiny-ava (هر دو روی خود سرور) با زمان ساخت ----------------
PIPER_VOICES = ("amir", "gyro", "ganji", "reza_ibrahim")  # همه fa_IR-*-medium

# کد g2p و سنتز از README پروژه‌ی mallahyari/tiny-ava (Apache-2.0؛ وزن‌ها CC BY 4.0)
TINYAVA_SCRIPT = r"""
import json, sys, time, wave
import numpy as np
import onnxruntime as ort
root, out_prefix, text = sys.argv[1], sys.argv[2], sys.argv[3]
t0 = time.time()
enc = ort.InferenceSession(root + "/demo/assets/g2p/g2p_encoder.onnx")
dec = ort.InferenceSession(root + "/demo/assets/g2p/g2p_decoder.onnx")
tts = ort.InferenceSession(root + "/models/parisa/tiny-ava-parisa.onnx")
meta = json.load(open(root + "/models/parisa/tiny-ava-parisa.json", encoding="utf-8"))
sym2id = {s: i for i, s in enumerate(meta["symbols"])}
phones = set(meta["symbols"][17:])
vowels = {"a", "e", "o", "i", "u", "ɑ"}
ipa = {"a": "a", "A": "ɑ", "e": "e", "o": "o", "i": "i", "u": "u", "p": "p", "b": "b", "t": "t", "d": "d", "k": "k",
       "g": "ɡ", "q": "q", "?": "ʔ", "f": "f", "v": "v", "s": "s", "z": "z", "S": "ʃ", "Z": "ʒ", "x": "x", "h": "h",
       "C": "tʃ", "j": "dʒ", "m": "m", "n": "n", "l": "l", "r": "r", "y": "j"}

def g2p(t):
    ids = np.array([[b + 3 for b in t.encode("utf-8")] + [1]], dtype=np.int64)
    attn = np.ones_like(ids)
    (eh,) = enc.run(None, {"input_ids": ids, "attention_mask": attn})
    out = [0]
    for _ in range(256):
        (lg,) = dec.run(None, {"decoder_input_ids": np.array([out], dtype=np.int64),
                               "encoder_hidden_states": eh, "encoder_attention_mask": attn})
        n = int(lg[0, -1].argmax())
        if n == 1:
            break
        out.append(n)
    return bytes(i - 3 for i in out[1:] if 3 <= i <= 258).decode("utf-8", errors="ignore").strip()

syms, stress = ["<bos>"], [0]
for rw in g2p(text).split():
    if syms[-1] in phones:
        syms.append("<sp>"); stress.append(0)
    stem, ez = (rw[:-3], "ye") if rw.endswith("-ye") else (rw[:-2], "e") if rw.endswith("-e") else (rw, "")
    stem = stem.replace("-", "")
    if len(stem) >= 2 and stem[0] == "?" and stem[1] in "aAeoiu":
        stem = stem[1:]
    ph = [[ipa[c], 0] for c in stem if c in ipa]
    for i in range(len(ph) - 1, -1, -1):
        if ph[i][0] in vowels:
            ph[i][1] = 1
            break
    ph += [[ipa[c], 2 if ipa[c] in vowels else 0] for c in ez if c in ipa]
    for a, b in ph:
        syms.append(a); stress.append(b)
syms += [".", "<eos>"]; stress += [0, 0]
for n, pitch in enumerate((0.0, 3.0)):
    audio, _ = tts.run(None, {"tokens": np.array([[sym2id[x] for x in syms]], dtype=np.int64),
        "stress": np.array([stress], dtype=np.int64), "voice": np.array([0], dtype=np.int64),
        "speed": np.array([1.0], dtype=np.float32), "pitch_shift": np.array([pitch], dtype=np.float32),
        "pitch_range": np.array([1.05 if n == 0 else 1.3], dtype=np.float32)})
    pcm = (np.clip(audio[0], -0.99, 0.99) * 32767).astype(np.int16)
    with wave.open(out_prefix + str(n) + ".wav", "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(pcm.tobytes())
    print(time.time() - t0); t0 = time.time()
"""


def send_sample(path, title):
    out = "sample_send.mp3"
    r = subprocess.run([FF["ffmpeg"], "-y", "-loglevel", "error", "-i", path, "-b:a", "96k", out], capture_output=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError("تبدیل صدا شکست خورد")
    try:
        with open(out, "rb") as fh:
            requests.post(API + "/sendAudio", data={"chat_id": OWNER, "title": title, "caption": title},
                          files={"audio": (out, fh, "audio/mpeg")}, timeout=60)
    finally:
        os.remove(out)


def local_voice_demo():
    notify("🎙 نمونه‌ی صداهای روی سرور (Piper و tiny-ava)؛ بار اول دانلود داره...")
    if not ensure_ffmpeg():
        return notify("❌ ffmpeg نصب نشد")
    voices_dir, ava = os.path.expanduser("~/piper-voices"), os.path.expanduser("~/tiny-ava")
    os.makedirs(voices_dir, exist_ok=True)
    errors = []
    try:
        pip_install("piper-tts")
        for name in PIPER_VOICES:
            model, wav = f"fa_IR-{name}-medium", f"piper_{name}.wav"
            try:
                if not os.path.exists(os.path.join(voices_dir, model + ".onnx")):
                    subprocess.run([sys.executable, "-m", "piper.download_voices", model, "--data-dir", voices_dir],
                                   capture_output=True, timeout=600, check=True)
                t0 = time.time()
                r = subprocess.run([sys.executable, "-m", "piper", "-m", model, "--data-dir", voices_dir, "-f", wav,
                                    "--", VOICE_TEXT], capture_output=True, text=True, timeout=300)
                if r.returncode != 0:
                    raise RuntimeError((r.stderr or "")[-150:])
                send_sample(wav, f"Piper {name}: ساخت {time.time() - t0:.1f}ث برای {probe_duration(wav):.1f}ث صدا")
            except Exception as e:
                errors.append(f"{name}: {str(e)[:150]}")
            finally:
                if os.path.exists(wav):
                    os.remove(wav)
    except Exception as e:
        errors.append(f"Piper: {str(e)[:200]}")
    try:
        pip_install("onnxruntime")
        if not os.path.exists(ava + "/models/parisa/tiny-ava-parisa.onnx"):
            subprocess.run(["git", "clone", "--depth", "1", "https://github.com/mallahyari/tiny-ava.git", ava],
                           capture_output=True, timeout=600, check=True)
        r = subprocess.run([sys.executable, "-c", TINYAVA_SCRIPT, ava, "ava_", VOICE_TEXT], capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise RuntimeError((r.stderr or "")[-250:])
        for n, secs in enumerate(r.stdout.split()):
            wav = f"ava_{n}.wav"
            send_sample(wav, f"tiny-ava {'معمولی' if n == 0 else 'زیرتر'}: ساخت {float(secs):.1f}ث برای {probe_duration(wav):.1f}ث صدا")
            os.remove(wav)
    except Exception as e:
        errors.append(f"tiny-ava: {str(e)[:250]}")
    notify("✅ تموم شد. اسم هرکدوم که خوب بود رو بگو.\nPowered by tiny-ava (Mehdi Allahyari)"
           + ("\n⚠️ " + "\n⚠️ ".join(errors) if errors else ""))


# 20 به بعد: صداهای روی خود سرور که مالک تأیید کرد (لحن طبیعی‌تر)
VOICES += (
    ("امیر", "piper:amir", "+0%", ""),
    ("گایرو", "piper:gyro", "+0%", ""),
    ("پیرمرد (گنجی)", "piper:ganji", "+0%", ""),
    ("آوا", "ava", "+0%", ""),
    ("گایرو جیغ‌جیغو", "piper:gyro", "+0%", VOICES[17][3]),
    ("گایرو کارتونی", "piper:gyro", "+0%", VOICES[6][3]),
    ("گایرو پسربچه", "piper:gyro", "+0%", VOICES[4][3]),
    ("آوا دختربچه", "ava", "+0%", VOICES[3][3]),
)

# پروسه‌ی ماندگار: هر مدل یک بار بار می‌شه؛ هر خط ورودی یک جمله
LOCAL_WORKER = r"""
import json, os, sys, wave
import numpy as np
import onnxruntime as ort
_Session = ort.InferenceSession
def _limited(path, sess_options=None, *a, **k):
    # پیش‌فرض به تعداد هسته‌های کل ماشین رشته می‌سازه و زیر سقف 1.25 هسته خیلی کند می‌شه
    o = sess_options or ort.SessionOptions()
    o.intra_op_num_threads, o.inter_op_num_threads = 2, 1
    return _Session(path, o, *a, **k)
ort.InferenceSession = _limited
PV, AVA = {}, {}

def piper(name, text, out):
    if name not in PV:
        from piper import PiperVoice
        PV[name] = PiperVoice.load(os.path.expanduser("~/piper-voices/fa_IR-%s-medium.onnx" % name))
    with wave.open(out, "wb") as w:
        if hasattr(PV[name], "synthesize_wav"):
            PV[name].synthesize_wav(text, w)
        else:  # نسخه‌ی قدیمی piper
            PV[name].synthesize(text, w)

def ava(text, out):
    root = os.path.expanduser("~/tiny-ava")
    if not AVA:
        meta = json.load(open(root + "/models/parisa/tiny-ava-parisa.json", encoding="utf-8"))
        AVA.update(enc=ort.InferenceSession(root + "/demo/assets/g2p/g2p_encoder.onnx"),
                   dec=ort.InferenceSession(root + "/demo/assets/g2p/g2p_decoder.onnx"),
                   tts=ort.InferenceSession(root + "/models/parisa/tiny-ava-parisa.onnx"),
                   ids={s: i for i, s in enumerate(meta["symbols"])}, phones=set(meta["symbols"][17:]))
    ipa = {"a": "a", "A": "ɑ", "e": "e", "o": "o", "i": "i", "u": "u", "p": "p", "b": "b", "t": "t", "d": "d", "k": "k",
           "g": "ɡ", "q": "q", "?": "ʔ", "f": "f", "v": "v", "s": "s", "z": "z", "S": "ʃ", "Z": "ʒ", "x": "x", "h": "h",
           "C": "tʃ", "j": "dʒ", "m": "m", "n": "n", "l": "l", "r": "r", "y": "j"}
    vowels = {"a", "e", "o", "i", "u", "ɑ"}
    ids = np.array([[b + 3 for b in text.encode("utf-8")] + [1]], dtype=np.int64)
    attn = np.ones_like(ids)
    (eh,) = AVA["enc"].run(None, {"input_ids": ids, "attention_mask": attn})
    got = [0]
    for _ in range(384):
        (lg,) = AVA["dec"].run(None, {"decoder_input_ids": np.array([got], dtype=np.int64),
                                      "encoder_hidden_states": eh, "encoder_attention_mask": attn})
        n = int(lg[0, -1].argmax())
        if n == 1:
            break
        got.append(n)
    roman = bytes(i - 3 for i in got[1:] if 3 <= i <= 258).decode("utf-8", errors="ignore").strip()
    syms, stress = ["<bos>"], [0]
    for rw in roman.split():
        if syms[-1] in AVA["phones"]:
            syms.append("<sp>"); stress.append(0)
        stem, ez = (rw[:-3], "ye") if rw.endswith("-ye") else (rw[:-2], "e") if rw.endswith("-e") else (rw, "")
        stem = stem.replace("-", "")
        if len(stem) >= 2 and stem[0] == "?" and stem[1] in "aAeoiu":
            stem = stem[1:]
        ph = [[ipa[c], 0] for c in stem if c in ipa]
        for i in range(len(ph) - 1, -1, -1):
            if ph[i][0] in vowels:
                ph[i][1] = 1
                break
        ph += [[ipa[c], 2 if ipa[c] in vowels else 0] for c in ez if c in ipa]
        for a, b in ph:
            syms.append(a); stress.append(b)
    syms += ["?" if text.rstrip().endswith(("?", "؟")) and "?" in AVA["ids"] else ".", "<eos>"]; stress += [0, 0]
    audio, _ = AVA["tts"].run(None, {"tokens": np.array([[AVA["ids"][x] for x in syms]], dtype=np.int64),
        "stress": np.array([stress], dtype=np.int64), "voice": np.array([0], dtype=np.int64),
        "speed": np.array([1.0], dtype=np.float32), "pitch_shift": np.array([0.0], dtype=np.float32),
        "pitch_range": np.array([1.1], dtype=np.float32)})
    pcm = (np.clip(audio[0], -0.99, 0.99) * 32767).astype(np.int16)
    with wave.open(out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(pcm.tobytes())

for line in sys.stdin:
    j = json.loads(line)
    try:
        if j["voice"] == "ava":
            ava(j["text"], j["out"])
        else:
            piper(j["voice"].split(":")[1], j["text"], j["out"])
        print("@ok", flush=True)
    except Exception as e:
        print("@err %s: %s" % (type(e).__name__, str(e)[:150]), flush=True)
"""


def has_module(name):
    import importlib.util
    return importlib.util.find_spec(name) is not None


class LocalTTS:
    def __init__(self):
        import threading
        self.lock, self.proc, self.ready, self.broken, self.errors, self.secs = threading.Lock(), None, set(), set(), [], 0.0

    def prepare(self, voice):
        """نصب و دانلود مدل؛ فقط بار اول."""
        if voice in self.ready:
            return
        if voice == "ava":
            if not has_module("onnxruntime"):
                pip_install("onnxruntime")
            root = os.path.expanduser("~/tiny-ava")
            if not os.path.exists(root + "/models/parisa/tiny-ava-parisa.onnx"):
                subprocess.run(["git", "clone", "--depth", "1", "https://github.com/mallahyari/tiny-ava.git", root],
                               capture_output=True, timeout=600, check=True)
        else:
            folder, model = os.path.expanduser("~/piper-voices"), f"fa_IR-{voice.split(':')[1]}-medium"
            if not os.path.exists(os.path.join(folder, model + ".onnx")):
                if not has_module("piper"):
                    pip_install("piper-tts")
                os.makedirs(folder, exist_ok=True)
                subprocess.run([sys.executable, "-m", "piper.download_voices", model, "--data-dir", folder],
                               capture_output=True, timeout=600, check=True)
        self.ready.add(voice)

    def say(self, text, voice, out):
        import threading
        with self.lock:
            if voice in self.broken:
                return False
            try:
                self.prepare(voice)
                if not self.proc or self.proc.poll() is not None:
                    self.proc = subprocess.Popen([sys.executable, "-c", LOCAL_WORKER], stdin=subprocess.PIPE,
                                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
                t0 = time.time()
                self.proc.stdin.write(json.dumps({"text": text, "voice": voice, "out": os.path.abspath(out)}) + "\n")
                self.proc.stdin.flush()
                timer = threading.Timer(90, self.proc.kill)
                timer.start()
                try:
                    answer = "x"
                    while answer and not answer.startswith("@"):
                        answer = self.proc.stdout.readline()
                finally:
                    timer.cancel()
                self.secs += time.time() - t0
                if not answer.startswith("@ok"):
                    raise RuntimeError(answer.strip() or "پروسه‌ی صدا بسته شد")
                return True
            except Exception as e:
                self.errors.append(f"{voice}: {str(e)[:120]}")
                if sum(x.startswith(voice + ":") for x in self.errors) >= 3:
                    self.broken.add(voice)  # این صدا کار نمی‌کنه؛ بقیه‌ی جمله‌هاش با edge
                return False


LOCAL = LocalTTS()


def mix_voice_demo():
    """/voice mix: فیلترهای جیغ‌جیغو، کارتونی، پسربچه و دختربچه روی Piper (امیر و گایرو) و tiny-ava معمولی."""
    notify("🎙 دارم فیلترها رو روی Piper و آوا می‌ذارم...")
    if not ensure_ffmpeg():
        return notify("❌ ffmpeg نصب نشد")
    voices_dir, ava = os.path.expanduser("~/piper-voices"), os.path.expanduser("~/tiny-ava")
    os.makedirs(voices_dir, exist_ok=True)
    bases, errors, sent = [], [], 0
    try:
        pip_install("piper-tts")
        for name, label in (("amir", "امیر"), ("gyro", "گایرو")):
            model, wav = f"fa_IR-{name}-medium", f"base_{name}.wav"
            try:
                if not os.path.exists(os.path.join(voices_dir, model + ".onnx")):
                    subprocess.run([sys.executable, "-m", "piper.download_voices", model, "--data-dir", voices_dir],
                                   capture_output=True, timeout=600, check=True)
                subprocess.run([sys.executable, "-m", "piper", "-m", model, "--data-dir", voices_dir, "-f", wav,
                                "--", VOICE_TEXT], capture_output=True, timeout=300, check=True)
                bases.append((label, wav))
            except Exception as e:
                errors.append(f"{name}: {str(e)[:150]}")
    except Exception as e:
        errors.append(f"Piper: {str(e)[:200]}")
    try:
        pip_install("onnxruntime")
        if not os.path.exists(ava + "/models/parisa/tiny-ava-parisa.onnx"):
            subprocess.run(["git", "clone", "--depth", "1", "https://github.com/mallahyari/tiny-ava.git", ava],
                           capture_output=True, timeout=600, check=True)
        subprocess.run([sys.executable, "-c", TINYAVA_SCRIPT, ava, "base_ava_", VOICE_TEXT], capture_output=True, timeout=600, check=True)
        bases.append(("آوا", "base_ava_0.wav"))
    except Exception as e:
        errors.append(f"tiny-ava: {str(e)[:200]}")
    styles = (("جیغ‌جیغو", 18), ("کارتونی", 7), ("پسربچه", 5), ("دختربچه", 4))
    for label, wav in bases:
        for style, num in styles:
            out = "mix_tmp.wav"
            try:
                r = subprocess.run([FF["ffmpeg"], "-y", "-loglevel", "error", "-i", wav, "-af", VOICES[num - 1][3], out],
                                   capture_output=True, text=True, timeout=120)
                if r.returncode != 0:
                    raise RuntimeError((r.stderr or "")[-150:])
                send_sample(out, f"{label} - {style}")
                sent += 1
            except Exception as e:
                errors.append(f"{label} {style}: {str(e)[:100]}")
            finally:
                if os.path.exists(out):
                    os.remove(out)
    for f in ("base_amir.wav", "base_gyro.wav", "base_ava_0.wav", "base_ava_1.wav"):
        if os.path.exists(f):
            os.remove(f)
    notify(f"✅ {sent} نمونه فرستاده شد. اسم هرکدوم که خوب بود رو بگو." + ("\n⚠️ " + "\n⚠️ ".join(errors) if errors else ""))


def voice_demo():
    if "mix" in _OPTS[1:]:
        return mix_voice_demo()
    if "local" in _OPTS[1:]:
        return local_voice_demo()
    notify("🎙 در حال ساخت نمونه‌ی صداها...")
    if not ensure_ffmpeg():
        return notify("❌ ffmpeg نصب نشد؛ " + (FF["reason"] or ""))
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check", "edge-tts"],
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        return notify("❌ نصب edge-tts نشد: " + (r.stderr or "")[-300:])
    sent, raw_cache, last = 0, {}, ""
    for n, (name, voice, rate, flt) in enumerate(VOICES[:19], 1):
        raw, out = raw_cache.get((voice, rate)), f"voice_{n:02d}.mp3"
        try:
            if not raw:
                raw = f"voice_raw_{len(raw_cache)}.mp3"
                r = subprocess.run([sys.executable, "-m", "edge_tts", "--voice", voice, f"--rate={rate}",
                                    "--text", VOICE_TEXT, "--write-media", raw], capture_output=True, text=True, timeout=90)
                if r.returncode != 0:
                    raise RuntimeError("edge-tts: " + (r.stderr or "").strip()[-200:])
                raw_cache[(voice, rate)] = raw
            cmd = [FF["ffmpeg"], "-y", "-loglevel", "error", "-i", raw] + (["-af", flt] if flt else []) + ["-b:a", "96k", out]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
            if r.returncode != 0:
                raise RuntimeError("ffmpeg: " + (r.stderr or "")[-200:])
            with open(out, "rb") as fh:
                res = requests.post(API + "/sendAudio", data={"chat_id": OWNER, "title": f"{n}) {name}", "caption": f"{n}) {name}"},
                                    files={"audio": (out, fh, "audio/mpeg")}, timeout=60)
            sent += 1 if res.json().get("ok") else 0
        except Exception as e:
            last = f"{type(e).__name__}: {str(e)[:250]}"
            if n == 1:
                break  # سرویس در دسترس نیست؛ بقیه رو امتحان نکن
        finally:
            if os.path.exists(out):
                os.remove(out)
    for raw in raw_cache.values():
        os.remove(raw)
    notify(f"✅ {sent} از 19 نمونه فرستاده شد. شماره‌ی هرکدوم که خوشت اومد رو بگو." + (f"\n⚠️ آخرین خطا: {last}" if last else ""))


# ---------------- نصب TinyASR از فایلی که مالک به ربات داده (tinyasr.tgz) ----------------
def fetch_owner_file(mid, dest):
    import asyncio
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    async def run():
        client = TelegramClient(StringSession(os.environ.get("TG_SESSION", "").strip()),
                                int(os.environ["TG_API_ID"]), os.environ["TG_API_HASH"])
        await client.start(bot_token=os.environ["TG_BOT_TOKEN"])
        try:
            msg = await client.get_messages(None, ids=mid)
            if not msg or not msg.document or str(msg.sender_id) != str(OWNER):
                raise RuntimeError("پیام فایل پیدا نشد")
            await client.download_media(msg, file=dest)
        finally:
            await client.disconnect()

    asyncio.run(run())


def unpack_tinyasr(tgz, folder):
    """فقط همین سه فایل برداشته می‌شن؛ بقیه‌ی محتوا نادیده گرفته می‌شه."""
    import tarfile, shutil
    wanted = ("tinyasr_cli", "m/en-ru-uk.tzf", "m/silero_vad.onnx")
    os.makedirs(os.path.join(folder, "m"), exist_ok=True)
    with tarfile.open(tgz) as t:
        found = {m.name[2:] if m.name.startswith("./") else m.name: m for m in t.getmembers() if m.isfile()}
        missing = [w for w in wanted if w not in found]
        if missing:
            raise RuntimeError("توی فایل نیست: " + ", ".join(missing))
        for w in wanted:
            tmp = os.path.join(folder, w) + ".new"
            with t.extractfile(found[w]) as src, open(tmp, "wb") as out:
                shutil.copyfileobj(src, out)
            os.replace(tmp, os.path.join(folder, w))
    os.chmod(os.path.join(folder, "tinyasr_cli"), 0o755)


def install_tinyasr():
    tgz, folder = "tinyasr.tgz", os.path.expanduser("~/tinyasr")
    try:
        notify("📦 دارم TinyASR رو دانلود و نصب می‌کنم...")
        fetch_owner_file(ITEMS[0][0], tgz)
        unpack_tinyasr(tgz, folder)
        r = subprocess.run([os.path.join(folder, "tinyasr_cli"), os.path.join(folder, "m/en-ru-uk.tzf"),
                            os.path.join(folder, "m/silero_vad.onnx"), "en"], input=bytes(640000), capture_output=True, timeout=120)
        if r.returncode != 0:
            raise RuntimeError(f"تست شکست خورد ({r.returncode}): " + r.stderr.decode(errors="replace")[-300:])
        notify("✅ TinyASR نصب شد و تستش گذشت. از دوبله‌ی بعدی استفاده می‌شه.")
    except Exception as e:
        notify(f"❌ نصب TinyASR نشد: {type(e).__name__}: {str(e)[:300]}")
    finally:
        if os.path.exists(tgz):
            os.remove(tgz)


# ---------------- تست Pocket TTS فارسی (کلون صدای خود مالک)؛ پوشه و venv جدا ----------------
POCKET_PINS = ("onnxruntime==1.32.0", "numpy==2.6.0", "scipy==1.18.1", "sentencepiece==0.2.3",
               "soundfile==0.14.0", "huggingface_hub==2.9.0", "typer==0.34.0")
POCKET_TEXT = "سلام، من ائلیارم. این صدای کلون‌شدهٔ من است. اگر لحن و کیفیتش خوب باشد، برای کلیپ‌های مرد گچی از همین صدا استفاده می‌کنیم."

POCKET_SCRIPT = r"""import json, os, sys, time
from pathlib import Path
import onnxruntime as ort
_Session = ort.InferenceSession
def _limited(path, sess_options=None, *a, **k):
    o = sess_options or ort.SessionOptions()
    o.intra_op_num_threads, o.inter_op_num_threads = 2, 1
    return _Session(path, o, *a, **k)
ort.InferenceSession = _limited
os.environ["PARSIGO_EP"] = "cpu"
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "persian_tts" / "scripts"))
from tts_onnx import OnnxTts
import soundfile as sf
TEXT = """ + '"""' + r"""__TEXT__""" + '"""' + r"""
REF, OUT, SEED = ROOT / "elyar-ref-4s.wav", ROOT / "elyar-clone-pocket.wav", 42
t0 = time.perf_counter()
eng = OnnxTts(seed=SEED)
t1 = time.perf_counter()
audio = eng.synthesize_text(TEXT, str(REF), mode="split")
t2 = time.perf_counter()
sf.write(str(OUT), audio, eng.sample_rate, subtype="PCM_16")
sec = len(audio) / eng.sample_rate
print("@" + json.dumps({"seconds": sec, "rate": eng.sample_rate, "load": t1 - t0, "synth": t2 - t1,
                        "rtf": (t2 - t1) / sec, "device": str(eng.device_label)}))
"""


def pick_reference(src, out):
    """حداکثر ۵ ثانیه گفتار پیوسته. فایل ۲۰.۲ ثانیه‌ای اصلی مالک: همون بازه‌ی ۱۱.۶۲ تا ۱۵.۶۲ با ۱۲dB تقویت."""
    dur = probe_duration(src)
    if abs(dur - 20.2) < 0.4:
        start, length, gain = 11.62, 4.0, "volume=12dB"
    else:
        r = subprocess.run([FF["ffmpeg"], "-hide_banner", "-i", src, "-af", "silencedetect=noise=-35dB:d=0.3", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=300)
        a = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr or "")]
        b = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr or "")]
        speech, cur = [], 0.0
        for i, s0 in enumerate(a):
            speech.append((cur, max(s0, 0.0)))
            cur = b[i] if i < len(b) else dur
        speech.append((cur, dur))
        x, y = max(speech, key=lambda p: min(p[1] - p[0], 4.5))
        start, length, gain = x, max(min(y - x, 4.5), min(dur - x, 2.0)), "loudnorm=I=-18:TP=-2"
    af = f"{gain},afade=t=in:st=0:d=0.01,afade=t=out:st={length - 0.01:.2f}:d=0.01"
    r = subprocess.run([FF["ffmpeg"], "-y", "-loglevel", "error", "-ss", f"{start:.2f}", "-i", src, "-t", f"{length:.2f}",
                        "-ac", "1", "-ar", "24000", "-af", af, "-c:a", "pcm_s16le", out], capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise RuntimeError("ساخت نمونه‌ی مرجع شکست خورد: " + (r.stderr or "")[-200:])
    return start, length


def machine_report():
    mem = dict(re.findall(r"(\w+):\s+(\d+)", open("/proc/meminfo").read()))
    try:
        quota, period = open("/sys/fs/cgroup/cpu.max").read().split()
        cap = "بدون سقف" if quota == "max" else f"{int(quota) / int(period):.2f}"
    except Exception:
        cap = "؟"
    free = shutil.disk_usage(os.path.expanduser("~")).free / 1e9
    return (f"Python {sys.version.split()[0]} | هسته {os.cpu_count()} (سقف {cap}) | "
            f"RAM {int(mem['MemTotal']) / 1e6:.1f}GB (آزاد {int(mem['MemAvailable']) / 1e6:.1f}) | دیسک آزاد {free:.1f}GB"), free


def pocket_test():
    root = os.path.expanduser("~/pocket-tts-farsi")
    # کد بیرونی بررسی‌نشده اجرا می‌شه؛ توکن‌ها و رمزها به محیطش داده نمی‌شن
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL") if k in os.environ}
    env["PYTHONIOENCODING"] = "utf-8"

    def run(cmd, what, timeout=1800):
        r = subprocess.run(cmd, cwd=root, env=env, capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            raise RuntimeError(f"{what}: {(r.stderr or r.stdout or '')[-350:]}")
        return r.stdout

    src = "pocket_src.media"  # پسوند لازمه، وگرنه Telethon خودش پسوند اضافه می‌کنه و اسم عوض می‌شه
    try:
        report, free = machine_report()
        notify("🖥 " + report)
        if not (3, 11) <= sys.version_info[:2] <= (3, 14):
            raise RuntimeError("Python باید 3.11 تا 3.14 باشه")
        if free < 3:
            raise RuntimeError("فضای دیسک کمتر از ۳ گیگه")
        if not ensure_ffmpeg():
            raise RuntimeError("ffmpeg نصب نشد")
        os.makedirs(root, exist_ok=True)
        fetch_owner_file(ITEMS[0][0], src)
        if not os.path.exists(src) or os.path.getsize(src) < 1000:
            raise RuntimeError("فایل صدا دانلود نشد")
        start, length = pick_reference(src, os.path.join(root, "elyar-ref-4s.wav"))
        t0 = time.time()
        if not os.path.isdir(os.path.join(root, "persian_tts")):
            run(["git", "clone", "--depth", "1", "https://github.com/nimaone/persian_tts"], "git clone")
        py = os.path.join(root, ".venv", "bin", "python")
        if not os.path.exists(os.path.join(root, ".venv", "ready")):
            run([shutil.which("python3.12") or sys.executable, "-m", "venv", "--clear", ".venv"], "ساخت venv")
            run([py, "-m", "pip", "install", "-q", "--upgrade", "pip"], "pip")
            run([py, "-m", "pip", "install", "-q", *POCKET_PINS], "نصب کتابخونه‌ها")
            open(os.path.join(root, ".venv", "ready"), "w").close()
        if not os.path.exists(os.path.join(root, "persian_tts", "model", "onnx", ".done")):
            run([os.path.join(root, ".venv", "bin", "hf"), "download", "Nimaone/pocket-tts-farsi-v2-onnx",
                 "--local-dir", "persian_tts/model/onnx"], "دانلود مدل", 3600)
            open(os.path.join(root, "persian_tts", "model", "onnx", ".done"), "w").close()
        setup = time.time() - t0
        with open(os.path.join(root, "run_clone_test.py"), "w", encoding="utf-8") as fh:
            fh.write(POCKET_SCRIPT.replace("__TEXT__", POCKET_TEXT))
        out_text = run([py, "run_clone_test.py"], "ساخت صدا")
        j = json.loads(next(x for x in out_text.splitlines() if x.startswith("@"))[1:])
        wav = os.path.join(root, "elyar-clone-pocket.wav")
        probe = subprocess.run([FF["ffmpeg"], "-hide_banner", "-i", wav, "-af", "volumedetect", "-f", "null", "-"],
                               capture_output=True, text=True, timeout=120).stderr
        vol = ", ".join(re.findall(r"(?:mean|max)_volume: -?[\d.]+ dB", probe))
        with open(wav, "rb") as fh:
            requests.post(API + "/sendDocument", data={"chat_id": OWNER, "caption": "صدای کلون‌شده (Pocket)"},
                          files={"document": ("elyar-clone-pocket.wav", fh, "audio/wav")}, timeout=120)
        send_sample(os.path.join(root, "elyar-ref-4s.wav"), "نمونه‌ی مرجع")
        notify(f"✅ مدت {j['seconds']:.2f}ث | حجم {os.path.getsize(wav)} بایت | {j['rate']}Hz mono PCM16\n"
               f"⏱ بارگذاری {j['load']:.1f}ث | سنتز {j['synth']:.1f}ث | RTF {j['rtf']:.2f}\n"
               f"🔊 {vol}\nمرجع: از {start:.2f}ث به مدت {length:.1f}ث | نصب و دانلود {int(setup)}ث\n"
               "⚖️ مجوز مدل: CC-BY-NC-4.0 (فقط غیرتجاری)")
    except Exception as e:
        notify(f"❌ تست Pocket: {type(e).__name__}: {str(e)[:500]}")
    finally:
        if os.path.exists(src):
            os.remove(src)


def main():
    if "pocket" in _OPTS[1:]:
        return pocket_test()
    if "asr" in _OPTS[1:]:
        return install_tinyasr()
    if "voice" in _OPTS[1:]:
        return voice_demo()
    start_fetch(*ITEMS[0])  # دانلود اولی هم‌زمان با لاگین و خوندن لیست‌ها
    resolve_chat(ITEMS[0][0])  # گیرنده‌ی پیام‌ها = چت فرستنده‌ی ویدیو
    if not (USER and PASS):
        k = CHANNEL.upper()
        notify(f"❌ برای کانال «{CHANNEL}» یوزر و رمز آپارات پیدا نشد.\n"
               f"توی Secretهای گیت‌هاب باید این دو تا باشن: APARAT_USER_{k} و APARAT_PASS_{k} (برای main: APARAT_USER و APARAT_PASS).")
        for pr in procs.values():
            pr.kill()
        sys.exit(1)
    S.set(None, "ورود به آپارات", 0.0)
    S.push(0)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(locale="fa-IR", timezone_id="Asia/Tehran",
                                  viewport={"width": 1280, "height": 2200})
        pg = ctx.new_page()
        try:
            login(pg)
        except Exception as e:
            print("stage failed: login")
            msg = (f"❌ لاگین آپارات ناموفق (کانال {CHANNEL}): {type(e).__name__}\n"
                   "اگه ۱۰ دستگاه پر شده، از صفحه‌ی دستگاه‌های آپارات چند تا Linux-WebKit-Chrome رو حذف کن.")
            try:
                notify_photo(pg.screenshot(), msg)
            except Exception:
                notify(msg)
            S.finish("❌ لاگین آپارات ناموفق", frac=0.0)
            sys.exit(1)
        pg.close()
        S.set(None, "خواندن لیست‌های پخش", 0.0)
        try:
            STATE["playlists"] = read_playlists(ctx)
            full = [t for t, c in STATE["playlists"].items() if c >= PL_MAX]
            notify(f"ℹ️ {len(STATE['playlists'])} لیست پخش خونده شد" + (f" (پر: {len(full)})" if full else ""))
        except Exception as e:
            print("stage failed: playlists")
            notify(f"⚠️ لیست‌های پخش خونده نشد ({type(e).__name__}). ویدیوها بدون لیست آپلود می‌شن.")
        S.set(None, "پاک‌سازی دستگاه‌های قدیمی", 0.0)
        cleanup_devices(ctx)
        ok = 0
        for i, (mid, cid) in enumerate(ITEMS, 1):
            nxt = ITEMS[i] if i < len(ITEMS) else None
            start_next = (lambda n=nxt: start_fetch(*n)) if nxt is not None else (lambda: None)
            ok_n, _ = process(ctx, i, len(ITEMS), mid, cid, procs.pop(mid), start_next)
            ok += ok_n
        total_v = S.total  # با برش به فصل‌ها از تعداد آیتم‌ها بیشتر می‌شه
        S.finish(("✅" if ok == total_v else "⚠️") + f" تموم شد: {fa(ok)} از {fa(total_v)} ویدیو موفق")
        if total_v > 1:
            notify(f"پایان: {ok} از {total_v} ویدیو موفق")
        notify_owner(f"👤 چت {CHAT} ← کانال {CHANNEL}: {ok} از {total_v} ویدیو موفق")
        browser.close()
        sys.exit(0 if ok == total_v else 1)

main()

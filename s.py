import os
import json
import random
import asyncio
import re
import subprocess
from telethon import TelegramClient, events, Button

# ===================== إعدادات البوت =====================
BOT_API_ID = 24347380
BOT_API_HASH = "1ad5dea4dfdddfed44df611dcd0d1736"
BOT_TOKEN = "7807106283:AAEsm87PA5uaeTGE5qTzxuQt8Loxw1aC4k0"

# إعدادات السورس
APP_ID = 24347380
API_HASH = "1ad5dea4dfdddfed44df611dcd0d1736"
ALIVE_NAME = "."
COMMAND_HAND_LER = "."
SUDO_USERS = []
SUDO_COMMAND_HAND_LER = "."
PM_LOGGER_GROUP_ID = "-100636674245"
PRIVATE_GROUP_BOT_API_ID = "-100636674245"

OWNER_ID = 1490479382

# ===================== مسارات البيانات =====================
BASE_DIR = os.path.abspath(os.getcwd())
DATA_DIR = os.path.join(BASE_DIR, "data")
WORK_DIR = os.path.join(DATA_DIR, "workspaces")
SCREENS_FILE = os.path.join(DATA_DIR, "screens.json")           # { "<chat_id>": [ {name, repo, log}, ... ] }
AUTH_FILE = os.path.join(DATA_DIR, "authorized_users.json")     # { "owner_id": <int>, "users": [<int>, ...] }
REQ_FILE = os.path.join(DATA_DIR, "requirements.txt")

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(WORK_DIR, exist_ok=True)

# ===================== تهيئة التليثون =====================
bot = TelegramClient("installer_bot", BOT_API_ID, BOT_API_HASH).start(bot_token=BOT_TOKEN)

# حالات الإدخال المؤقتة لكل دردشة (تنصيب السورس)
user_inputs = {}      # { "<chat_id>": { "repo_path": "...", "string_session": "...", "bot_token": "..." } }

# حالات الإدخال المؤقتة لإدارة المستخدمين (خاص بالمالك)
pending_actions = {}  # { <owner_id>: { "type": "add_user"|"remove_user" } }

# ===================== دوال مساعدة عامة =====================
def load_json(path, default):
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return default

def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

# ------- إدارة الشاشات -------
def load_screens():
    return load_json(SCREENS_FILE, {})

def save_screens(data):
    save_json(SCREENS_FILE, data)

def get_user_screen_entries(chat_id):
    """تحويل أي صيغة قديمة (قائمة أسماء فقط) إلى قائمة قواميس موحدة."""
    screens = load_screens()
    raw_list = screens.get(str(chat_id), [])
    entries = []
    for item in raw_list:
        if isinstance(item, dict):
            # تأكد من المفاتيح الأساسية
            name = item.get("name")
            repo = item.get("repo")
            logp = item.get("log")
            if name:
                entries.append({"name": name, "repo": repo, "log": logp})
        elif isinstance(item, str):
            # توافق سابق: قديم كان فقط اسم
            entries.append({"name": item, "repo": None, "log": f"screenlog.{item}.log"})
    return entries

def user_owns_screen(chat_id, screen_name):
    return any(e["name"] == screen_name for e in get_user_screen_entries(chat_id))

def find_user_screen(chat_id, screen_name):
    for e in get_user_screen_entries(chat_id):
        if e["name"] == screen_name:
            return e
    return None

def add_screen_entry(chat_id, name, repo_path):
    screens = load_screens()
    entry = {
        "name": name,
        "repo": repo_path,
        "log": os.path.join(repo_path, f"screenlog.{name}.log")
    }
    screens.setdefault(str(chat_id), []).append(entry)
    save_screens(screens)

# ------- إدارة الصلاحيات -------
def load_auth():
    data = load_json(AUTH_FILE, {"owner_id": OWNER_ID, "users": []})
    # تأكيد تزامن OWNER_ID
    data["owner_id"] = OWNER_ID
    # إزالة التكرارات
    data["users"] = sorted(list(set([int(u) for u in data.get("users", []) if isinstance(u, int) or (isinstance(u, str) and u.isdigit())])))
    save_json(AUTH_FILE, data)
    return data

def save_auth(data):
    save_json(AUTH_FILE, data)

def is_owner(uid: int) -> bool:
    return int(uid) == int(OWNER_ID)

def is_authorized(uid: int) -> bool:
    a = load_auth()
    return is_owner(uid) or (int(uid) in a.get("users", []))

# ------- وظائف مساعدة -------
def safe_tail(path, lines=120):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read().splitlines()
        return "\n".join(content[-lines:])
    except Exception:
        return None

async def resolve_user_id_from_input(event):
    """
    يحاول استخراج آيدي المستخدم من:
    - الرد على رسالة المستخدم
    - @username
    - tg://user?id=123
    - أرقام مباشرة
    """
    # 1) الرد
    try:
        reply = await event.get_reply_message()
        if reply and getattr(reply, "sender_id", None):
            return int(reply.sender_id)
    except Exception:
        pass

    raw = (event.raw_text or "").strip()

    # 2) tg://user?id=123
    m = re.search(r'tg://user\?id=(\d+)', raw)
    if m:
        return int(m.group(1))

    # 3) @username
    if raw.startswith("@"):
        try:
            ent = await bot.get_entity(raw)
            if hasattr(ent, "id"):
                return int(ent.id)
        except Exception:
            pass

    # 4) أرقام مباشرة
    m2 = re.search(r'(\d{6,})', raw)
    if m2:
        try:
            return int(m2.group(1))
        except Exception:
            pass

    return None

async def send_main_menu(event):
    uid = event.sender_id
    if not is_authorized(uid):
        await event.respond("❌ لست مُخوّلًا لاستخدام هذا البوت.\nاطلب من المالك إضافتك إلى قائمة المستخدمين.", link_preview=False)
        return

    buttons = [
        [Button.inline("🚀 تنصيب وتشغيل السورس", b"install_source")],
        [Button.inline("🖥️ إدارة السكرينات", b"manage_screens")],
        [Button.inline("📦 تثبيت المكاتب تلقائيًا", b"install_requirements"), Button.url("🧪 استخراج جلسة تليجرام", "https://t.me/sesonhellas/2")],
        [Button.url("📤 استخراج ايبي هاش", "https://my.telegram.org"), Button.url("📖 شرح استخدام البوت", "https://t.me/sesonhellas")],
        [Button.url("👤 المطور", "https://t.me/t00t0"), Button.url("📢 قناة المطور", "https://t.me/HELLASUserBot")]
    ]
    # زر إدارة المستخدمين يظهر للمالك فقط
    if is_owner(uid):
        buttons.insert(1, [Button.inline("👥 إدارة المستخدمين", b"manage_users")])

    await event.respond(
        "⚙️ مرحبًا بك في مصنع سورس هيلاس!\n"
        "اختر العملية التي ترغب في تنفيذها من الأزرار أدناه:\n"
        "📡 تابعنا على قناة [𝐒𝐨𝐮𝐫𝐜𝐞 𝐇𝐞𝐥𝐥𝐚𝐬](https://t.me/HELLASUserBot)",
        buttons=buttons,
        link_preview=False
    )

# ===================== الأوامر =====================

@bot.on(events.NewMessage(pattern="/start"))
async def start(event):
    await send_main_menu(event)

# ---------- إدارة المستخدمين (للمالك فقط) ----------
@bot.on(events.CallbackQuery(data=b"manage_users"))
async def manage_users(event):
    if not is_owner(event.sender_id):
        return
    await event.answer()
    buttons = [
        [Button.inline("➕ إضافة مستخدم", b"add_user"), Button.inline("➖ حذف مستخدم", b"remove_user")],
        [Button.inline("📃 عرض المستخدمين", b"list_users")],
        [Button.inline("⬅️ رجوع", b"back_main")]
    ]
    await event.respond("👥 إدارة المستخدمين:", buttons=buttons)

@bot.on(events.CallbackQuery(data=b"back_main"))
async def back_main(event):
    await event.answer()
    await send_main_menu(event)

@bot.on(events.CallbackQuery(data=b"list_users"))
async def list_users(event):
    if not is_owner(event.sender_id):
        return
    await event.answer()
    a = load_auth()
    users = a.get("users", [])
    if not users:
        await event.respond("📃 لا يوجد مستخدمون مضافون بعد.")
        return
    lines = []
    for uid in users:
        lines.append(f"• [{uid}](tg://user?id={uid})")
    await event.respond("📃 **قائمة المستخدمين المخوّلين:**\n" + "\n".join(lines), link_preview=False)

@bot.on(events.CallbackQuery(data=b"add_user"))
async def add_user(event):
    if not is_owner(event.sender_id):
        return
    await event.answer()
    pending_actions[event.sender_id] = {"type": "add_user"}
    await event.respond("➕ **إضافة مستخدم**:\n- أرسل **@المعرف** أو **الآيدي** أو **ردّ** على رسالة المستخدم هنا.", link_preview=False)

@bot.on(events.CallbackQuery(data=b"remove_user"))
async def remove_user(event):
    if not is_owner(event.sender_id):
        return
    await event.answer()
    pending_actions[event.sender_id] = {"type": "remove_user"}
    await event.respond("➖ **حذف مستخدم**:\n- أرسل **@المعرف** أو **الآيدي** أو **ردّ** على رسالته هنا.", link_preview=False)

# ---------- تنصيب السورس ----------
@bot.on(events.CallbackQuery(data=b"install_source"))
async def install_source(event):
    if not is_authorized(event.sender_id):
        return
    await event.answer()
    chat_id = str(event.chat_id)
    user_id = str(event.sender_id)

    # إنشاء مجلد عمل خاص بالمستخدم وهذه العملية
    install_id = str(random.randint(1000, 9999))
    base_dir = os.path.join(WORK_DIR, user_id, install_id)
    os.makedirs(base_dir, exist_ok=True)

    repo_url = "https://github.com/aesareetcuu6jllk/algokkkarrr1222.git"
    # استنساخ الريبو داخل مجلد العملية
    try:
        subprocess.run(["git", "clone", repo_url], cwd=base_dir, check=True)
    except Exception:
        pass  # حتى لو فشل، نكمل بإرشاد المستخدم

    repo_path = os.path.join(base_dir, "algokkkarrr1222")

    # تهيئة حالة جمع المدخلات للمستخدم الحالي
    user_inputs[chat_id] = {"repo_path": repo_path}

    await bot.send_message(int(chat_id), """🔐 **لاستخراج جلسة STRING_SESSION الخاصة بك اتبع الخطوات التالية:**

1️⃣ افتح موقع استخراج الجلسة:
🌐 [telegram.tools](https://telegram.tools)

2️⃣ استخدم القيم التالية عند الطلب:

- 🆔 API_ID: 29827519
- 🔑 API_HASH: 9afadf1ec94457c6bb383139555a2bdc

3️⃣ بعد استخراج الجلسة، انسخها وأرسلها هنا.

📥 **أرسل الآن جلسة STRING_SESSION**""", link_preview=False)

# ---------- تثبيت المكاتب (للـ OWNER فقط) ----------
@bot.on(events.CallbackQuery(data=b"install_requirements"))
async def install_requirements(event):
    if not is_owner(event.sender_id):
        await event.answer()
        await event.respond("⚠️ هذه العملية متاحة للمالك فقط.", link_preview=False)
        return
    await event.answer()
    await event.edit("🔄 جاري تجهيز الشاشة وتثبيت المكاتب، الرجاء الانتظار...")

    # كتابة requirements داخل مجلد البيانات الآمن
    with open(REQ_FILE, "w", encoding="utf-8") as f:
        f.write("""Telethon==1.30.1
SQLAlchemy==2.0.29
psycopg2-binary
requests
aiohttp==3.9.5
asyncio
pyrogram
tgcrypto
beautifulsoup4
lxml
Pillow
Wand
python-dotenv
rich
uvloop
pyyaml
tqdm
gTTS
pydub
pyshorteners
humanize
ocrspace
ShazamAPI
selenium
setuptools
wheel
cloudscraper
speechrecognition
colour
qrcode
python-barcode
jotquote
glitch_this
cryptg
cowpy
cfscrape
cryptography
moviepy==1.0.3
pyquery
tswift
wikipedia
fontTools
emoji==1.7.0
geopy
gitpython
google-api-python-client
google-auth-httplib2
google-auth-oauthlib
gsearch
hachoir
heroku3
html-telegraph-poster
justwatch
kwot
lottie
covid
jikanpy
lyricsgenius
markdown
motor
patool
prettytable
psutil
pyfiglet
PyGithub
programmingquotes
pygments
pylast
pymediainfo
pySmartDL
pytuneteller
pytz
wget
urlextract
search-engine-parser
spamwatch
speedtest-cli
sqlalchemy-json
telegraph
validators
vcsi
ipaddress
ujson==5.8.0
randomstuff.py
git+https://github.com/redaiq90/py-googletrans
git+https://github.com/yt-dlp/yt-dlp
git+https://github.com/alexmercerind/youtube-search-python
""")

    # استخدام screen لتثبيت المكاتب
    cmd = f"""
screen -S install_hellas -dm bash -lc '
sudo apt update && sudo apt upgrade -y &&
sudo apt install --no-install-recommends -y curl git libffi-dev libjpeg-dev libwebp-dev python3-lxml python3-psycopg2 libpq-dev libcurl4-openssl-dev libxml2-dev libxslt1-dev python3-pip python3-sqlalchemy openssl wget python3 python3-dev libreadline-dev libyaml-dev gcc zlib1g ffmpeg libssl-dev libgconf-2-4 libxi6 unzip libopus0 libopus-dev python3-venv libmagickwand-dev pv tree mediainfo &&
sudo apt-get install libpq-dev libmagickwand-dev -y &&
pip3 install -r "{REQ_FILE}" || true
'
"""
    os.system(cmd)
    await event.edit("✅ تم إنشاء شاشة install_hellas لتثبيت المكاتب.\nاستخدم الأمر التالي لمتابعة التثبيت:\n\n`screen -r install_hellas`", parse_mode="md")

# ---------- تجميع مدخلات التنصيب + إدارة المستخدمين ----------
@bot.on(events.NewMessage)
async def collect_inputs(event):
    uid = event.sender_id
    chat_id = str(event.chat_id)

    # 1) معالجة طلبات إدارة المستخدمين (للـ OWNER فقط)
    if is_owner(uid) and uid in pending_actions:
        action = pending_actions[uid]["type"]
        target_id = await resolve_user_id_from_input(event)
        if target_id is None:
            await event.respond("❌ لم أستطع تحديد المستخدم. أرسل @المعرف أو الآيدي أو ردّ على رسالته.", link_preview=False)
            return

        a = load_auth()
        if action == "add_user":
            if int(target_id) in a.get("users", []):
                await event.respond(f"ℹ️ المستخدم [{target_id}](tg://user?id={target_id}) مضاف بالفعل.", link_preview=False)
            else:
                a.setdefault("users", []).append(int(target_id))
                save_auth(a)
                await event.respond(f"✅ تمت إضافة [{target_id}](tg://user?id={target_id}) إلى قائمة المستخدمين المخوّلين.", link_preview=False)
        elif action == "remove_user":
            if int(target_id) in a.get("users", []):
                a["users"] = [u for u in a["users"] if int(u) != int(target_id)]
                save_auth(a)
                await event.respond(f"✅ تمت إزالة [{target_id}](tg://user?id={target_id}) من قائمة المستخدمين.", link_preview=False)
            else:
                await event.respond(f"ℹ️ المستخدم [{target_id}](tg://user?id={target_id}) غير موجود بالقائمة.", link_preview=False)

        # إنهاء حالة الانتظار
        pending_actions.pop(uid, None)
        return

    # 2) منع غير المخوّلين من بقية الأوامر
    if not is_authorized(uid):
        return

    # 3) تجميع مدخلات التنصيب لكل مستخدم على حدة
    if chat_id not in user_inputs:
        return

    data = user_inputs[chat_id]

    # استلام STRING_SESSION
    if "string_session" not in data:
        data["string_session"] = event.raw_text.strip()
        await event.respond("""✅ **تم استلام جلسة STRING_SESSION بنجاح.**

🤖 **الآن لإنشاء بوت تليجرام:**
1️⃣ افتح هذا الرابط: [BotFather](https://t.me/BotFather)
2️⃣ أرسل الأمر: /newbot
3️⃣ قم بتحديد اسم للبوت.
4️⃣ ثم حدد معرف ينتهي بـ bot مثل: my_super_bot
5️⃣ سيعطيك التوكن الخاص بالبوت.

📩 **أرسل الآن توكن البوت الخاص بالسورس:**""", link_preview=False)
        return

    # استلام TG_BOT_TOKEN وإنهاء الإعداد
    if "bot_token" not in data:
        data["bot_token"] = event.raw_text.strip()

        # إعداد قاعدة البيانات
        db_number = random.randint(1000, 9999)
        db_name = f"jokkeerrr{db_number}"
        db_user = db_name
        db_pass = db_name
        db_uri = f"postgresql://{db_user}:{db_pass}@localhost:5432/{db_name}"

        db_command = f"""sudo su - postgres -c "psql -c \\"CREATE USER {db_user} WITH PASSWORD '{db_pass}';\\" && createdb {db_name} -O {db_user}" """
        os.system(db_command)
        await event.respond("📂 قاعدة البيانات تم إعدادها:\n")

        # إنشاء ملف الإعداد داخل مجلد الريبو الخاص بالمستخدم
        repo_path = data.get("repo_path") or BASE_DIR
        os.makedirs(repo_path, exist_ok=True)
        config_content = f"""from sample_config import Config
class Development(Config):
    APP_ID = {APP_ID}
    API_HASH = "{API_HASH}"
    ALIVE_NAME = "{ALIVE_NAME}"
    DB_URI = "{db_uri}"
    STRING_SESSION = "{data['string_session']}"
    TG_BOT_TOKEN = "{data['bot_token']}"
    COMMAND_HAND_LER = "{COMMAND_HAND_LER}"
    SUDO_USERS = {SUDO_USERS}
    SUDO_COMMAND_HAND_LER = "{SUDO_COMMAND_HAND_LER}"
    PM_LOGGER_GROUP_ID = "{PM_LOGGER_GROUP_ID}"
    PRIVATE_GROUP_BOT_API_ID = "{PRIVATE_GROUP_BOT_API_ID}"
"""
        with open(os.path.join(repo_path, "config.py"), "w", encoding="utf-8") as f:
            f.write(config_content)

        await event.respond("✅ تم إنشاء ملف config.py بنجاح")
        await asyncio.sleep(1)

        # تشغيل السورس داخل Screen باسـم مميَّز للمستخدم
        screen_name = f"u{uid}_{random.randint(1000,9999)}"
        log_path = os.path.join(repo_path, f"screenlog.{screen_name}.log")
        run_cmd = f'cd "{repo_path}" && python3 -m JoKeRUB || bash'
        os.system(f'screen -L -Logfile "{log_path}" -dmS "{screen_name}" bash -lc \'{run_cmd}\'')

        # حفظ الشاشة ضمن حساب هذا المستخدم
        add_screen_entry(chat_id, screen_name, repo_path)

        await event.respond(
            f"✅ تم إنشاء شاشة **{screen_name}** وتشغيل السورس.\n"
            f"📟 للدخول:\n"
            f"`screen -r {screen_name}`",
            parse_mode="md"
        )

        # إنهاء حالة التنصيب لهذا المستخدم
        del user_inputs[chat_id]

# ---------- إدارة السكرينات ----------
@bot.on(events.CallbackQuery(data=b"manage_screens"))
async def manage_screens(event):
    if not is_authorized(event.sender_id):
        return
    await event.answer()
    chat_id = str(event.chat_id)
    entries = get_user_screen_entries(chat_id)

    if not entries:
        await event.respond("🚫 لا توجد شاشات محفوظة لك.")
        return

    output = os.popen("screen -ls").read()
    active_entries = [e for e in entries if any(e["name"] in line for line in output.splitlines())]

    if not active_entries:
        await event.respond("🚫 لا توجد شاشات نشطة حالياً.")
        return

    buttons = []
    for e in active_entries:
        buttons.append([Button.inline(f"🖥 {e['name']}", f"screen_menu_{e['name']}".encode())])

    await event.respond("🔧 اختر الشاشة التي تريد إدارتها:", buttons=buttons)

@bot.on(events.CallbackQuery(pattern=b"screen_menu_"))
async def screen_menu(event):
    if not is_authorized(event.sender_id):
        return
    await event.answer()
    screen_name = event.data.decode().split("_", 2)[2]

    if not user_owns_screen(event.chat_id, screen_name):
        await event.respond("❌ لا تملك هذه الشاشة.", link_preview=False)
        return

    buttons = [
        [Button.inline("📋 عرض المحتوى", f"view_{screen_name}".encode())],
        [Button.inline("📄 إرسال اللوج", f"logfile_{screen_name}".encode())],
        [Button.inline("🔄 إعادة تشغيل", f"restart_{screen_name}".encode())],
        [Button.inline("❌ حذف الشاشة", f"kill_{screen_name}".encode())]
    ]
    await event.respond(f"🔍 إدارة الشاشة {screen_name}:", buttons=buttons)

@bot.on(events.CallbackQuery(pattern=b"view_"))
async def view_screen(event):
    if not is_authorized(event.sender_id):
        return
    screen_name = event.data.decode().split("_", 1)[1]

    if not user_owns_screen(event.chat_id, screen_name):
        await event.respond("❌ لا تملك هذه الشاشة.", link_preview=False)
        return

    entry = find_user_screen(event.chat_id, screen_name)
    log_file = (entry or {}).get("log")
    repo = (entry or {}).get("repo")

    # تحديد مسار اللوج
    candidates = []
    if log_file:
        if os.path.isabs(log_file):
            candidates.append(log_file)
        if repo:
            candidates.append(os.path.join(repo, log_file))
    candidates.append(os.path.join(BASE_DIR, f"screenlog.{screen_name}.log"))

    content = None
    for p in candidates:
        content = safe_tail(p, lines=120)
        if content:
            break

    if not content:
        await bot.send_message(event.chat_id, f"⚠️ لم أستطع قراءة لوج الشاشة {screen_name}.")
        return

    # إرسال آخر 120 سطر (بدون Markdown لتفادي مشاكل الهروب)
    await bot.send_message(event.chat_id, f"🧾 محتوى الشاشة {screen_name} (آخر 120 سطر):\n\n{content}")

@bot.on(events.CallbackQuery(pattern=b"logfile_"))
async def send_log_file(event):
    if not is_authorized(event.sender_id):
        return
    screen_name = event.data.decode().split("_", 1)[1]

    if not user_owns_screen(event.chat_id, screen_name):
        await event.respond("❌ لا تملك هذه الشاشة.", link_preview=False)
        return

    entry = find_user_screen(event.chat_id, screen_name)
    log_file = (entry or {}).get("log")
    repo = (entry or {}).get("repo")

    candidates = []
    if log_file:
        if os.path.isabs(log_file):
            candidates.append(log_file)
        if repo:
            candidates.append(os.path.join(repo, log_file))
    candidates.append(os.path.join(BASE_DIR, f"screenlog.{screen_name}.log"))

    for p in candidates:
        if os.path.exists(p):
            await bot.send_file(event.chat_id, p, caption=f"📄 لوج السكرين {screen_name}")
            return

    await bot.send_message(event.chat_id, "⚠️ لا يوجد ملف لوج.")

@bot.on(events.CallbackQuery(pattern=b"kill_"))
async def kill_screen(event):
    if not is_authorized(event.sender_id):
        return
    screen_name = event.data.decode().split("_", 1)[1]

    if not user_owns_screen(event.chat_id, screen_name):
        await event.respond("❌ لا تملك هذه الشاشة.", link_preview=False)
        return

    os.system(f"screen -S {screen_name} -X quit")
    await event.respond(f"🛑 تم إيقاف الشاشة {screen_name}")

@bot.on(events.CallbackQuery(pattern=b"restart_"))
async def restart_screen(event):
    if not is_authorized(event.sender_id):
        return
    screen_name = event.data.decode().split("_", 1)[1]

    if not user_owns_screen(event.chat_id, screen_name):
        await event.respond("❌ لا تملك هذه الشاشة.", link_preview=False)
        return

    entry = find_user_screen(event.chat_id, screen_name)
    repo = (entry or {}).get("repo") or BASE_DIR
    log_path = os.path.join(repo, f"screenlog.{screen_name}.log")

    # إيقاف إن وجدت
    os.system(f"screen -S {screen_name} -X quit")
    # تشغيل مجددًا داخل مجلد الريبو الخاص بهذه الشاشة
    run_cmd = f'cd "{repo}" && python3 -m JoKeRUB || bash'
    os.system(f'screen -L -Logfile "{log_path}" -dmS "{screen_name}" bash -lc \'{run_cmd}\'')
    await event.respond(f"♻️ تم إعادة تشغيل الشاشة {screen_name}")

# ---------- تشغيل البوت ----------
if __name__ == "__main__":
    # تأكيد وجود ملف الصلاحيات
    load_auth()
    print("🚀 Bot Installer is running...")
    bot.run_until_disconnected()

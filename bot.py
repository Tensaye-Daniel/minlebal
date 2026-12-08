"""Minlebal - Telegram meal picker bot for students."""
import json, os, logging, sqlite3, threading
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("minlebal")

def _load_env():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))

_load_env()
TOKEN = os.environ.get("BOT_TOKEN")
if not TOKEN:
    raise SystemExit("BOT_TOKEN is not set. Add it to a .env file or the environment.")

DB = "minlebal.db"
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

# (name, price, fasting?)  1 = fasting food, 0 = normal food
DEFAULT = [
    ("Rice with vegetable", 130, 1), ("Special rice with vegetable", 150, 0),
    ("Pasta with vegetable", 130, 1), ("Pasta in red", 130, 1), ("Pasta with sauce", 130, 1),
    ("Egg sandwich", 130, 0), ("Egg crumb", 130, 0), ("Egg sauce", 150, 0),
    ("Tasty soya", 150, 1), ("Soya in red", 130, 1), ("Special tasty soya", 130, 0),
    ("Soya with tomato", 130, 0), ("Tomato lightly cooked", 140, 1), ("Tomato sauce", 130, 1),
    ("Shiro", 130, 1), ("Thick roasted chickpea stew", 130, 1), ("Cabbage with potatoes", 170, 1),
    ("Fried potatoes", 140, 1), ("Macaroni with egg", 140, 0), ("Macaroni", 150, 1),
    ("Macaroni with vegetable", 130, 1), ("Special macaroni", 130, 0), ("Injera crumb", 130, 1),
    ("Mild injera crumb", 130, 1), ("Bread crumb", 130, 1), ("Special crumb", 150, 0),
    ("Fried mixed vegetables", 150, 1), ("Normal ertib", 80, 1), ("Special ertib with egg", 110, 0),
    ("Ertib with egg", 100, 0), ("Ertib with avocado", 100, 1),
]

# ---------- storage (SQLite: safe for many users at once) ----------
_lock = threading.RLock()

def _connect():
    conn = sqlite3.connect(DB, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE IF NOT EXISTS users (uid TEXT PRIMARY KEY, data TEXT NOT NULL)")
    return conn

def _load_all():
    conn = _connect()
    try:
        return {uid: json.loads(data) for uid, data in conn.execute("SELECT uid, data FROM users")}
    finally:
        conn.close()

def save():
    with _lock:
        rows = [(uid, json.dumps(u, ensure_ascii=False)) for uid, u in store.items()]
        conn = _connect()
        try:
            conn.executemany(
                "INSERT INTO users(uid, data) VALUES(?, ?) "
                "ON CONFLICT(uid) DO UPDATE SET data = excluded.data",
                rows,
            )
            conn.commit()
        finally:
            conn.close()

try:
    store = _load_all()
except Exception as exc:
    logger.warning("Could not read database, starting fresh: %s", exc)
    store = {}

def user(uid):
    return store.setdefault(str(uid), {
        "menu": [{"n": n, "p": p, "f": bool(f)} for n, p, f in DEFAULT],
        "fast": [0, 0, 1, 0, 1, 0, 0], "budget": 1000, "mpd": 1, "cur": "birr",
        "incF": True, "recent": [], "plan": [],
    })

# ---------- commands ----------
HELP = (
    "Hi! I am Minlebal 🍽️ - I pick your food so you stop eating the same thing every day.\n\n"
    "/plan - plan my week from my budget\n"
    "/top3 [fast|non] [maxprice] - top 3 meals right now\n"
    "/budget 1000 - set weekly budget\n"
    "/meals 1 - meals per day (1-3)\n"
    "/fasting wed fri | all | none - set fasting days\n"
    "/menu - show my menu\n"
    "/add Shiro with injera 90 f - add food (f = fasting)\n"
    "/remove 3 - remove food number 3\n"
    "/import - paste a whole menu after the command, one per line: name, price, f\n"
    "/reset - back to the Yellow KK menu"
)

async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user(update.effective_user.id); save()
    await update.message.reply_text(HELP)

async def _post_init(app):
    await app.bot.set_my_commands([
        ("start", "welcome and help"),
        ("help", "show help"),
    ])

async def on_error(update, ctx):
    logger.error("Unhandled error", exc_info=ctx.error)
    try:
        if isinstance(update, Update) and update.effective_message:
            await update.effective_message.reply_text("Sorry, something went wrong. Try /help.")
    except Exception:
        pass

def main():
    app = Application.builder().token(TOKEN).post_init(_post_init).build()
    for name, fn in [("start", start), ("help", start)]:
        app.add_handler(CommandHandler(name, fn))
    app.add_error_handler(on_error)
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()

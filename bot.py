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

async def menu(update, ctx):
    u = user(update.effective_user.id)
    lines = [f'{i+1}. {"🌿 " if m["f"] else ""}{m["n"]} - {m["p"]}' for i, m in enumerate(u["menu"])]
    await update.message.reply_text("Your menu (🌿 = fasting):\n" + "\n".join(lines))

async def add(update, ctx):
    u = user(update.effective_user.id)
    t = list(ctx.args); f = False
    if t and t[-1].lower() in ("f", "fast", "fasting"):
        f = True; t.pop()
    try:
        price = float(t.pop()); name = " ".join(t).strip()
    except Exception:
        return await update.message.reply_text("Use: /add Shiro with injera 90 f   (f only if fasting)")
    if not name:
        return await update.message.reply_text("Use: /add Shiro with injera 90 f   (f only if fasting)")
    u["menu"].append({"n": name, "p": price, "f": f}); save()
    await update.message.reply_text(f'Added {name} ({price}){" 🌿" if f else ""}')

async def remove(update, ctx):
    u = user(update.effective_user.id)
    try:
        m = u["menu"].pop(int(ctx.args[0]) - 1); save()
        await update.message.reply_text(f'Removed {m["n"]}')
    except Exception:
        await update.message.reply_text("Use: /remove 3  (see numbers in /menu)")

async def import_menu(update, ctx):
    u = user(update.effective_user.id)
    body = update.message.text.split("\n")[1:]
    out = []
    for line in body:
        p = [x.strip() for x in line.split(",")]
        try:
            out.append({"n": p[0], "p": float(p[1]),
                        "f": len(p) > 2 and p[2].lower() in ("f", "fast", "fasting", "yes", "y", "1")})
        except Exception:
            pass
    if not out:
        return await update.message.reply_text("Send like:\n/import\nShiro, 90, f\nPasta, 100\nTibs, 220")
    u["menu"] = out; save()
    await update.message.reply_text(f"Imported {len(out)} foods. Check with /menu")

async def reset(update, ctx):
    store.pop(str(update.effective_user.id), None); user(update.effective_user.id); save()
    await update.message.reply_text("Reset to the Yellow KK menu.")

async def _post_init(app):
    await app.bot.set_my_commands([
        ("start", "welcome and help"),
        ("menu", "show my menu"),
        ("add", "add a food"),
        ("remove", "remove a food"),
        ("import", "import a whole menu"),
        ("reset", "reset to default menu"),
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
    for name, fn in [("start", start), ("help", start), ("menu", menu), ("add", add),
                     ("remove", remove), ("import", import_menu), ("reset", reset)]:
        app.add_handler(CommandHandler(name, fn))
    app.add_error_handler(on_error)
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()

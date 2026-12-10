"""Minlebal - Telegram meal picker bot for students."""
import json, os, random, logging, sqlite3, threading, html
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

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

DB = os.environ.get("DB_PATH", "minlebal.db")
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
DAY_ALIASES = {
    "mon": 0, "monday": 0, "ሰኞ": 0,
    "tue": 1, "tues": 1, "tuesday": 1, "ማክሰኞ": 1,
    "wed": 2, "weds": 2, "wednesday": 2, "ረቡዕ": 2,
    "thu": 3, "thur": 3, "thurs": 3, "thursday": 3, "ሐሙስ": 3, "ሀሙስ": 3,
    "fri": 4, "friday": 4, "ዓርብ": 4, "አርብ": 4,
    "sat": 5, "saturday": 5, "ቅዳሜ": 5,
    "sun": 6, "sunday": 6, "እሁድ": 6,
}
MENU_VERSION = 2

# (name, price, fasting?)  1 = fasting food, 0 = normal food
DEFAULT = [
    ("ሩዝ በአትክልት", 130, 1), ("ስፔሻል ሩዝ በአትክልት", 150, 0),
    ("ፓስታ በአትክልት", 130, 1), ("ፓስታ በቀይ", 130, 1), ("ፓስታ በእንቁላል", 150, 0),
    ("እንቁላል ሳንድዊች", 150, 0), ("እንቁላል ፍርፍር", 150, 0), ("እንቁላል ስልስ", 150, 0),
    ("ሶያ", 150, 1), ("ሶያ በቀይ", 130, 1), ("ስፔሻል ሶያ", 130, 0),
    ("ሶያ በቲማቲም", 130, 0), ("ቲማቲም ሰብሰብ", 140, 1), ("ቲማቲም ስልስ", 130, 1),
    ("ሽሮ", 130, 1), ("ተጋቢኖ", 130, 1), ("ጎመን በድንች", 170, 1),
    ("ድንች ጥብስ", 140, 1), ("ድንች በእንቁላል", 140, 0), ("መኮሮኒ", 130, 1),
    ("መኮሮኒ በአትክልት", 130, 1), ("ስፔሻል መኮሮኒ", 130, 0), ("እንጀራ ፍርፍር", 130, 1),
    ("ፍርፍር በአልጫ", 130, 1), ("ዳቦ ፍርፍር", 130, 1), ("ስፔሻል ፍርፍር", 150, 0),
    ("አትክልት ጥብስ", 150, 1), ("ኖርማል እርጥብ", 80, 1), ("ስፔሻል እርጥብ በእንቁላል", 110, 0),
    ("እርጥብ በእንቁላል", 100, 0), ("እርጥብ በአቮካዶ", 100, 1),
]

# English menu from older versions - used to upgrade users who never customized it.
OLD_DEFAULT = [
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

def _is_old_default(menu):
    if len(menu) != len(OLD_DEFAULT):
        return False
    for m, (name, price, fast) in zip(menu, OLD_DEFAULT):
        try:
            if (m.get("n") != name or int(m.get("p")) != int(price)
                    or bool(m.get("f")) != bool(fast)):
                return False
        except (TypeError, ValueError):
            return False
    return True

def _migrate(data):
    if data.get("mv", 1) < MENU_VERSION:
        if _is_old_default(data.get("menu", [])):
            data["menu"] = [{"n": n, "p": p, "f": bool(f)} for n, p, f in DEFAULT]
        data["mv"] = MENU_VERSION
    return data

def _load_all():
    conn = _connect()
    try:
        out, changed = {}, False
        for uid, data in conn.execute("SELECT uid, data FROM users"):
            rec = json.loads(data)
            before = json.dumps(rec, sort_keys=True, ensure_ascii=False)
            _migrate(rec)
            if json.dumps(rec, sort_keys=True, ensure_ascii=False) != before:
                changed = True
            out[uid] = rec
        return out, changed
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
    store, _changed = _load_all()
except Exception as exc:
    logger.warning("Could not read database, starting fresh: %s", exc)
    store, _changed = {}, False
if _changed:
    save()

def user(uid):
    return store.setdefault(str(uid), {
        "menu": [{"n": n, "p": p, "f": bool(f)} for n, p, f in DEFAULT],
        "fast": [0, 0, 1, 0, 1, 0, 0], "budget": 1000, "mpd": 1, "cur": "birr",
        "incF": True, "recent": [], "plan": [], "mv": MENU_VERSION,
    })

# ---------- planning logic ----------
def pool_for(u, d):
    allm = [m for m in u["menu"] if m["n"]]
    if u["fast"][d]:
        return [m for m in allm if m["f"]]
    return allm if u["incF"] else [m for m in allm if not m["f"]]

def pick(pool, cap, prev, used):
    ok = [m for m in pool if m["p"] <= cap]
    if not ok:
        return None
    c = [m for m in ok if m["n"] != prev and used.get(m["n"], 0) < 2] \
        or [m for m in ok if m["n"] != prev] or ok
    weights = [1 + round(m["p"] / max(cap, 1)) for m in c]
    return random.choices(c, weights)[0]

def generate(u):
    mpd, left = u["mpd"], u["budget"]
    pools = [pool_for(u, d) for d in range(7)]
    for d, p in enumerate(pools):
        if not p:
            kind = "fasting" if u["fast"][d] else "non-fasting"
            return None, f"No {kind} food on your menu for {DAYS[d]}. Use /add to add some."
    mins = [min(m["p"] for m in p) for p in pools]
    plan, prev, used = [], None, {}
    for d in range(7):
        day = []
        for s in range(mpd):
            reserve = (mpd - s - 1) * mins[d] + sum(mpd * mins[k] for k in range(d + 1, 7))
            slots_left = (7 - d) * mpd - s
            cap = max(min(left - reserve, left / slots_left * 1.3), mins[d])
            m = pick(pools[d], cap, prev, used)
            if m:
                day.append({"n": m["n"], "p": m["p"]})
                left -= m["p"]; prev = m["n"]; used[m["n"]] = used.get(m["n"], 0) + 1
        plan.append(day)
    return plan, None

def reroll(u, d):
    plan = u["plan"]
    other = sum(m["p"] for i, day in enumerate(plan) if i != d for m in day)
    prev = plan[d - 1][-1]["n"] if d > 0 and plan[d - 1] else None
    used = {}
    for i, day in enumerate(plan):
        if i != d:
            for m in day:
                used[m["n"]] = used.get(m["n"], 0) + 1
    left, day, p = max(u["budget"] - other, 0), [], prev
    for s in range(u["mpd"]):
        m = pick(pool_for(u, d), left / (u["mpd"] - s) * 1.5, p, used)
        if m:
            day.append({"n": m["n"], "p": m["p"]}); left -= m["p"]; p = m["n"]
            used[m["n"]] = used.get(m["n"], 0) + 1
    if day:
        plan[d] = day

def fmt_plan(u):
    lines, tot = [], 0
    for d, day in enumerate(u["plan"]):
        cost = sum(m["p"] for m in day); tot += cost
        label = DAYS[d] + (" 🌿" if u["fast"][d] else "")
        meals = " + ".join(f'{html.escape(m["n"])} — {m["p"]}' for m in day) or "—"
        subtotal = f"  ({cost})" if u["mpd"] > 1 else ""
        lines.append(f"<b>{label}</b>: {meals}{subtotal}")
    diff = u["budget"] - tot
    status = f"{diff} left" if diff >= 0 else f"{-diff} over"
    lines.append("")
    lines.append(f'<b>Total:</b> {tot} / {u["budget"]} {u["cur"]} ({status})')
    return "\n".join(lines)

def plan_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton(f"🎲 {d}", callback_data=f"rr:{i}")
                                  for i, d in enumerate(DAYS)]])

# ---------- commands ----------
HELP = (
    "Hi! I am Minlebal 🍽️ - I pick your food so you stop eating the same thing every day.\n\n"
    "/plan - plan my week from my budget\n"
    "/top3 [fast|non] [maxprice] - top 3 meals right now\n"
    "/budget 1000 - set weekly budget (commas ok: 1,000)\n"
    "/meals 1 - meals per day (1-3)\n"
    "/fasting wed fri | all | none - set fasting days (Amharic days ok)\n"
    "/menu - show my menu\n"
    "/add Shiro with injera 90 f - add food (f = fasting)\n"
    "/remove 3 - remove food number 3\n"
    "/import - paste a whole menu after the command, one per line: name, price, f\n"
    "/reset - back to the default menu"
)

async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user(update.effective_user.id); save()
    await update.message.reply_text(HELP)

async def budget(update, ctx):
    u = user(update.effective_user.id)
    if not ctx.args:
        return await update.message.reply_text(
            f'Your weekly budget is {u["budget"]} {u["cur"]}. Use /budget 1000 to change it.')
    raw = ctx.args[0].lower().replace(",", "").replace("ብር", "").replace("birr", "").strip()
    try:
        val = float(raw)
        if val <= 0:
            raise ValueError
    except ValueError:
        return await update.message.reply_text("Use: /budget 1000   (a positive number)")
    u["budget"] = int(val) if val == int(val) else val
    save()
    await update.message.reply_text(
        f'Weekly budget set to {u["budget"]} {u["cur"]}. Send /plan to see your week.')

async def meals(update, ctx):
    u = user(update.effective_user.id)
    words = {"1": 1, "2": 2, "3": 3, "one": 1, "two": 2, "three": 3}
    if not ctx.args:
        return await update.message.reply_text(
            f'You have {u["mpd"]} meal(s) per day. Use /meals 1, 2 or 3.')
    val = words.get(ctx.args[0].lower())
    if val is None:
        return await update.message.reply_text("Use: /meals 1   (1, 2 or 3)")
    u["mpd"] = val; save()
    await update.message.reply_text(f'{val} meal(s) per day.')

async def fasting(update, ctx):
    u = user(update.effective_user.id)
    a = [x.lower().strip() for x in ctx.args]
    current = ", ".join(DAYS[i] for i in range(7) if u["fast"][i]) or "none"
    if not a:
        return await update.message.reply_text(
            f'Fasting days: {current}\nUse: /fasting wed fri | all | none')
    if "all" in a or "everyday" in a:
        u["fast"] = [1] * 7; save()
        return await update.message.reply_text("Fasting days: " + ", ".join(DAYS) + " 🌿")
    if "none" in a or "no" in a:
        u["fast"] = [0] * 7; save()
        return await update.message.reply_text("Fasting days: none")
    days = [0] * 7; matched = []
    for tok in a:
        idx = DAY_ALIASES.get(tok)
        if idx is not None:
            days[idx] = 1; matched.append(DAYS[idx])
    if not matched:
        return await update.message.reply_text(
            "I didn't recognize any day: " + " ".join(a) +
            "\nUse day names like: /fasting wed fri  (or ረቡዕ ዓርብ), all, none")
    u["fast"] = days; save()
    await update.message.reply_text("Fasting days: " + ", ".join(matched) + " 🌿")

async def menu(update, ctx):
    u = user(update.effective_user.id)
    lines = [f'{i+1}. {"🌿 " if m["f"] else ""}{m["n"]} - {m["p"]}' for i, m in enumerate(u["menu"])]
    await update.message.reply_text("Your menu (🌿 = fasting):\n" + "\n".join(lines))

async def add(update, ctx):
    u = user(update.effective_user.id)
    t = [x for x in ctx.args if x.strip()]
    f = False
    if t and t[-1].lower() in ("f", "fast", "fasting"):
        f = True; t.pop()
    price, price_i = None, -1
    for i in range(len(t) - 1, -1, -1):
        raw = t[i].lower().replace(",", "").replace("ብር", "").replace("birr", "").strip()
        try:
            price = float(raw); price_i = i; break
        except ValueError:
            continue
    if price is not None:
        del t[price_i]
    name = " ".join(t).strip().strip(",").strip()
    if price is None or not name:
        return await update.message.reply_text("Use: /add Shiro with injera 90 f   (f only if fasting)")
    price = int(price) if price == int(price) else price
    u["menu"].append({"n": name, "p": price, "f": f}); save()
    await update.message.reply_text(f'Added {name} ({price}){" 🌿" if f else ""}')

async def remove(update, ctx):
    u = user(update.effective_user.id)
    usage = f'Use: /remove 3  (you have {len(u["menu"])} foods, see /menu)'
    if not ctx.args:
        return await update.message.reply_text(usage)
    try:
        idx = int(ctx.args[0].replace(",", "").strip())
        if idx < 1:
            raise ValueError
        m = u["menu"].pop(idx - 1); save()
        await update.message.reply_text(f'Removed {m["n"]}')
    except (ValueError, IndexError):
        await update.message.reply_text(usage)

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
    await update.message.reply_text("Reset to the default menu.")

async def plan(update, ctx):
    u = user(update.effective_user.id)
    p, err = generate(u)
    if err:
        return await update.message.reply_text(err)
    u["plan"] = p; save()
    await update.message.reply_text(fmt_plan(u), reply_markup=plan_keyboard(), parse_mode="HTML")

async def top3(update, ctx):
    u = user(update.effective_user.id)
    mode, cap = "any", u["budget"] / (7 * u["mpd"]) * 1.3
    for a in ctx.args:
        if a.lower() in ("fast", "non"): mode = a.lower()
        else:
            try: cap = float(a)
            except ValueError: pass
    c = [m for m in u["menu"] if m["p"] <= cap and (mode == "any" or (m["f"] if mode == "fast" else not m["f"]))]
    if not c:
        return await update.message.reply_text("Nothing fits. Try a higher max price: /top3 150")
    def score(m):
        pen = 0
        if m["n"] in u["recent"]:
            # more recently eaten = bigger penalty
            pen = 1 + u["recent"].index(m["n"]) / max(len(u["recent"]), 1)
        return 1 - abs(m["p"] - cap * 0.75) / max(cap, 1) - 0.8 * pen + random.random() * 0.35
    best = sorted(c, key=score, reverse=True)[:3]
    text = "<b>Top 3 for you:</b>\n" + "\n".join(
        f'{i+1}. {"🌿 " if m["f"] else ""}{html.escape(m["n"])} — {m["p"]} {u["cur"]}'
        for i, m in enumerate(best))
    kb = InlineKeyboardMarkup([[InlineKeyboardButton(f"I ate #{i+1}", callback_data=f'ate:{u["menu"].index(m)}')
                                for i, m in enumerate(best)]])
    await update.message.reply_text(text, reply_markup=kb, parse_mode="HTML")

async def button(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query; await q.answer()
    u = user(q.from_user.id); kind, val = q.data.split(":"); val = int(val)
    if kind == "rr" and u["plan"]:
        reroll(u, val); save()
        await q.edit_message_text(fmt_plan(u), reply_markup=plan_keyboard(), parse_mode="HTML")
    elif kind == "ate" and val < len(u["menu"]):
        u["recent"] = (u["recent"] + [u["menu"][val]["n"]])[-8:]; save()
        await q.message.reply_text(f'Noted: {u["menu"][val]["n"]} ✓ I will not suggest it again soon.')

async def _post_init(app):
    await app.bot.set_my_commands([
        ("start", "welcome and help"),
        ("plan", "plan my week from my budget"),
        ("top3", "top 3 meals right now"),
        ("budget", "set weekly budget"),
        ("meals", "meals per day (1-3)"),
        ("fasting", "set fasting days"),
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
    for name, fn in [("start", start), ("help", start), ("budget", budget), ("meals", meals),
                     ("fasting", fasting), ("menu", menu), ("add", add), ("remove", remove),
                     ("import", import_menu), ("reset", reset), ("plan", plan), ("top3", top3)]:
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(CallbackQueryHandler(button))
    app.add_error_handler(on_error)
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()

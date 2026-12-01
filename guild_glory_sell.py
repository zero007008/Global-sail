#!/usr/bin/env python3
"""
Premium Glory Service Bot - Telebot
Myanmar payment settings: KBZPay, WavePay and QR code.
User profile photo on start, full admin panel.
"""

import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton
import sqlite3
import random
import string
import re
import os
import logging
import threading
import functools
from typing import Dict, List, Optional

# ========== CONFIGURATION ==========
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = [int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()]
FORCE_JOIN_CHANNEL = os.getenv("FORCE_JOIN_CHANNEL", "").strip()
GLORY_PRICE = int(os.getenv("GLORY_PRICE", "110"))
DEFAULT_PHOTO_URL = os.getenv("DEFAULT_PHOTO_URL", "https://telegra.ph/file/3f3e7f8a0c5b2a1d0e9f7.png")

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN is missing. Add it in Railway Variables.")
if not ADMIN_IDS:
    raise RuntimeError("ADMIN_IDS is missing. Add your Telegram numeric user ID in Railway Variables.")

bot = telebot.TeleBot(BOT_TOKEN)

# ========== FSM STATE ==========
user_states = {}
user_data = {}

def set_state(user_id: int, state: str):
    user_states[user_id] = state
def get_state(user_id: int) -> str:
    return user_states.get(user_id)
def clear_state(user_id: int):
    user_states.pop(user_id, None)
    user_data.pop(user_id, None)
def set_user_data(user_id: int, key: str, value):
    if user_id not in user_data:
        user_data[user_id] = {}
    user_data[user_id][key] = value
def get_user_data(user_id: int, key: str = None):
    if key:
        return user_data.get(user_id, {}).get(key)
    return user_data.get(user_id, {})

# ========== DATABASE ==========
DB_PATH = "premium_glory.db"
DB_LOCK = threading.RLock()

def db_locked(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        with DB_LOCK:
            return func(*args, **kwargs)
    return wrapper

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

@db_locked
def init_db():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("PRAGMA busy_timeout = 60000")
    conn.execute("PRAGMA journal_mode = WAL")
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        full_name TEXT,
        balance INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        is_banned BOOLEAN DEFAULT 0,
        referral_code TEXT UNIQUE,
        referred_by INTEGER
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        guild_id TEXT,
        leader_uid TEXT,
        region TEXT DEFAULT 'N/A',
        guild_name TEXT DEFAULT 'Pending',
        level TEXT DEFAULT 'Pending',
        total_glory TEXT DEFAULT 'Pending',
        time_left TEXT DEFAULT '8 Hours',
        current_status TEXT DEFAULT 'Not Started',
        status TEXT DEFAULT 'pending_approval',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS deposits (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        amount INTEGER,
        utr TEXT,
        status TEXT DEFAULT 'pending',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        processed_at TIMESTAMP
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS admin_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        admin_id INTEGER,
        action TEXT,
        target_id INTEGER,
        details TEXT,
        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS transactions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        type TEXT,
        amount INTEGER,
        balance_after INTEGER,
        reference TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    # Insert default settings if empty
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('kbzpay_number', '')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('wavepay_number', '')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('qr_url', '')")
    conn.commit()
    conn.close()

def get_connection():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA busy_timeout = 60000")
    return conn

def dict_factory(cursor, row):
    d = {}
    for idx, col in enumerate(cursor.description):
        d[col[0]] = row[idx]
    return d

@db_locked
def get_user(user_id: int) -> Optional[Dict]:
    conn = get_connection()
    conn.row_factory = dict_factory
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    user = c.fetchone()
    conn.close()
    return user

@db_locked
def create_user(user_id: int, username: str, full_name: str):
    conn = get_connection()
    c = conn.cursor()
    ref_code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=8))
    c.execute("INSERT INTO users (user_id, username, full_name, referral_code) VALUES (?, ?, ?, ?)",
              (user_id, username, full_name, ref_code))
    conn.commit()
    conn.close()

@db_locked
def update_balance(user_id: int, amount: int, trans_type: str, reference: str = ""):
    conn = get_connection()
    c = conn.cursor()
    c.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, user_id))
    c.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,))
    new_balance = c.fetchone()[0]
    c.execute("INSERT INTO transactions (user_id, type, amount, balance_after, reference) VALUES (?, ?, ?, ?, ?)",
              (user_id, trans_type, amount, new_balance, reference))
    conn.commit()
    conn.close()
    return new_balance

@db_locked
def create_order(user_id: int, guild_id: str, leader_uid: str) -> int:
    conn = get_connection()
    c = conn.cursor()
    c.execute("INSERT INTO orders (user_id, guild_id, leader_uid, status) VALUES (?, ?, ?, 'pending_approval')",
              (user_id, guild_id, leader_uid))
    order_id = c.lastrowid
    conn.commit()
    conn.close()
    return order_id

@db_locked
def get_active_order(user_id: int) -> Optional[Dict]:
    conn = get_connection()
    conn.row_factory = dict_factory
    c = conn.cursor()
    c.execute("SELECT * FROM orders WHERE user_id = ? AND status IN ('pending_approval', 'processing') ORDER BY id DESC LIMIT 1", (user_id,))
    order = c.fetchone()
    conn.close()
    return order

@db_locked
def update_order_status(order_id: int, status: str):
    conn = get_connection()
    c = conn.cursor()
    c.execute("UPDATE orders SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (status, order_id))
    conn.commit()
    conn.close()

@db_locked
def update_order_details(order_id: int, **kwargs):
    if not kwargs:
        return
    conn = get_connection()
    c = conn.cursor()
    set_clause = ", ".join([f"{k} = ?" for k in kwargs.keys()])
    values = list(kwargs.values()) + [order_id]
    c.execute(f"UPDATE orders SET {set_clause}, updated_at = CURRENT_TIMESTAMP WHERE id = ?", values)
    conn.commit()
    conn.close()

@db_locked
def create_deposit(user_id: int, amount: int, utr: str) -> int:
    conn = get_connection()
    c = conn.cursor()
    c.execute("INSERT INTO deposits (user_id, amount, utr) VALUES (?, ?, ?)", (user_id, amount, utr))
    dep_id = c.lastrowid
    conn.commit()
    conn.close()
    return dep_id

@db_locked
def get_pending_deposits() -> List[Dict]:
    conn = get_connection()
    conn.row_factory = dict_factory
    c = conn.cursor()
    c.execute("SELECT * FROM deposits WHERE status = 'pending' ORDER BY created_at DESC")
    rows = c.fetchall()
    conn.close()
    return rows

@db_locked
def approve_deposit(deposit_id: int, admin_id: int):
    conn = get_connection()
    c = conn.cursor()
    try:
        c.execute("SELECT user_id, amount, status FROM deposits WHERE id = ?", (deposit_id,))
        deposit = c.fetchone()
        if not deposit or deposit[2] != "pending":
            conn.close()
            return None
        user_id, amount, _ = deposit
        c.execute("UPDATE deposits SET status = 'approved', processed_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'pending'", (deposit_id,))
        if c.rowcount != 1:
            conn.rollback()
            conn.close()
            return None
        c.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, user_id))
        c.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,))
        balance_after = c.fetchone()[0]
        c.execute("INSERT INTO transactions (user_id, type, amount, balance_after, reference) VALUES (?, ?, ?, ?, ?)",
                  (user_id, "deposit", amount, balance_after, f"Deposit ID {deposit_id}"))
        c.execute("INSERT INTO admin_logs (admin_id, action, target_id, details) VALUES (?, ?, ?, ?)",
                  (admin_id, "approve_deposit", user_id, f"Deposit {deposit_id}"))
        conn.commit()
        return user_id, amount
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

@db_locked
def reject_deposit(deposit_id: int):
    conn = get_connection()
    c = conn.cursor()
    c.execute("UPDATE deposits SET status = 'rejected', processed_at = CURRENT_TIMESTAMP WHERE id = ?", (deposit_id,))
    conn.commit()
    conn.close()

@db_locked
def get_setting(key: str) -> str:
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT value FROM settings WHERE key = ?", (key,))
    row = c.fetchone()
    conn.close()
    return row[0] if row else ""

@db_locked
def set_setting(key: str, value: str):
    conn = get_connection()
    c = conn.cursor()
    c.execute("REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
    conn.commit()
    conn.close()

@db_locked
def get_all_users() -> List[int]:
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT user_id FROM users")
    rows = c.fetchall()
    conn.close()
    return [row[0] for row in rows]

@db_locked
def get_statistics() -> Dict:
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM users")
    total_users = c.fetchone()[0]
    c.execute("SELECT SUM(amount) FROM deposits WHERE status = 'approved'")
    total_deposits = c.fetchone()[0] or 0
    c.execute("SELECT COUNT(*) FROM orders WHERE status = 'completed'")
    completed_orders = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM deposits WHERE status = 'pending'")
    pending_deposits = c.fetchone()[0]
    conn.close()
    return {
        "total_users": total_users,
        "total_deposits": total_deposits,
        "completed_orders": completed_orders,
        "pending_deposits": pending_deposits
    }

@db_locked
def log_admin_action(admin_id: int, action: str, target_id: int = None, details: str = ""):
    conn = get_connection()
    c = conn.cursor()
    c.execute("INSERT INTO admin_logs (admin_id, action, target_id, details) VALUES (?, ?, ?, ?)",
              (admin_id, action, target_id, details))
    conn.commit()
    conn.close()

# ========== KEYBOARDS ==========
def get_main_menu(user_id: int):
    markup = ReplyKeyboardMarkup(resize_keyboard=True)
    markup.row(KeyboardButton("🛒 Buy Glory"))
    markup.row(KeyboardButton("💰 Add Balance"), KeyboardButton("💼 My Balance"))
    markup.row(KeyboardButton("📊 My Status"), KeyboardButton("ℹ️ Help"))
    markup.row(KeyboardButton("🌟 Update Channel"))
    if user_id in ADMIN_IDS:
        markup.row(KeyboardButton("🛠 Admin Panel"))
    return markup

def get_admin_menu():
    markup = InlineKeyboardMarkup()
    markup.row(InlineKeyboardButton("👥 User Management", callback_data="admin_users"))
    markup.row(InlineKeyboardButton("💰 Deposit Management", callback_data="admin_deposits"))
    markup.row(InlineKeyboardButton("📦 Order Management", callback_data="admin_orders"))
    markup.row(InlineKeyboardButton("⚖️ Balance Management", callback_data="admin_balance"))
    markup.row(InlineKeyboardButton("📢 Broadcast", callback_data="admin_broadcast"))
    markup.row(InlineKeyboardButton("🔄 Update User Status", callback_data="admin_update_status"))
    markup.row(InlineKeyboardButton("📊 Send Personal Stats", callback_data="admin_send_stats"))
    markup.row(InlineKeyboardButton("💳 Payment Settings", callback_data="admin_payment"))
    markup.row(InlineKeyboardButton("📊 Statistics", callback_data="admin_stats"))
    return markup

def get_payment_settings_menu():
    markup = InlineKeyboardMarkup()
    markup.row(InlineKeyboardButton("✏️ Set KBZPay Number", callback_data="update_kbzpay"))
    markup.row(InlineKeyboardButton("✏️ Set WavePay Number", callback_data="update_wavepay"))
    markup.row(InlineKeyboardButton("🖼️ Update Payment QR", callback_data="update_qr"))
    markup.row(InlineKeyboardButton("🗑️ Remove Payment Info", callback_data="remove_payment"))
    markup.row(InlineKeyboardButton("🔙 Back to Admin Panel", callback_data="admin_panel"))
    return markup

def get_user_payment_methods_menu():
    markup = InlineKeyboardMarkup()
    if get_setting("kbzpay_number"):
        markup.row(InlineKeyboardButton("💳 KBZPay", callback_data="choose_payment_kbzpay"))
    if get_setting("wavepay_number"):
        markup.row(InlineKeyboardButton("💜 WavePay", callback_data="choose_payment_wavepay"))
    return markup

def get_deposit_actions(deposit_id: int):
    markup = InlineKeyboardMarkup()
    markup.row(InlineKeyboardButton("✅ Approve", callback_data=f"approve_deposit_{deposit_id}"),
               InlineKeyboardButton("❌ Reject", callback_data=f"reject_deposit_{deposit_id}"))
    return markup

def get_order_actions(order_id: int):
    markup = InlineKeyboardMarkup()
    markup.row(InlineKeyboardButton("✅ Approve Order", callback_data=f"approve_order_{order_id}"),
               InlineKeyboardButton("❌ Reject Order", callback_data=f"reject_order_{order_id}"))
    return markup

def get_help_inline():
    markup = InlineKeyboardMarkup()
    markup.row(InlineKeyboardButton("📞 Contact Admin", url="https://t.me/dg_drift"))
    return markup

def get_update_channels_inline():
    markup = InlineKeyboardMarkup()
    markup.row(InlineKeyboardButton("Join Channel 1", url="https://t.me/DGDRIFT"))
    markup.row(InlineKeyboardButton("Join Channel 2", url="https://t.me/DRIFTARMYFF"))
    return markup

# ========== USER HANDLERS ==========
def get_user_profile_photo(user_id: int):
    photos = bot.get_user_profile_photos(user_id, limit=1)
    if photos.total_count > 0:
        return photos.photos[0][-1].file_id
    return None

@bot.message_handler(commands=['start'])
def cmd_start(message):
    user_id = message.from_user.id
    user = get_user(user_id)
    if not user:
        create_user(user_id, message.from_user.username or "", message.from_user.full_name)
        user = get_user(user_id)
    balance = user['balance']
    order = get_active_order(user_id)
    order_status = "No active orders"
    if order:
        order_status = f"{order['current_status']} - {order['status']}"
    text = (f"━━━━━━━━━━━━━━━━━━\n"
            f"⚡️ Pʀᴇᴍɪᴜᴍ Gʟᴏʀʏ Sᴇʀᴠɪᴄᴇ ⚡️\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"😊 Hello, {message.from_user.full_name}!\n"
            f"Boost Your Guild Glory Instantly And Safely.\n\n"
            f"💸 Wallet Balance: MMK {balance}\n"
            f"📊 Order Status: {order_status}")
    photo_id = get_user_profile_photo(user_id)
    if photo_id:
        try:
            bot.send_photo(message.chat.id, photo_id, caption=text, reply_markup=get_main_menu(user_id))
            return
        except:
            pass
    try:
        bot.send_photo(message.chat.id, DEFAULT_PHOTO_URL, caption=text, reply_markup=get_main_menu(user_id))
    except:
        bot.send_message(message.chat.id, text, reply_markup=get_main_menu(user_id))

@bot.message_handler(func=lambda m: m.text == "🛒 Buy Glory")
def buy_glory(message):
    user_id = message.from_user.id
    user = get_user(user_id)
    if user['balance'] < GLORY_PRICE:
        bot.reply_to(message, f"Insufficient Balance. Minimum MMK {GLORY_PRICE} required.\nYour balance: MMK {user['balance']}")
        return
    set_state(user_id, "waiting_guild_id")
    bot.reply_to(message, "Step 1: Please send your **Guild ID** (e.g., 12345):")

@bot.message_handler(func=lambda m: get_state(m.from_user.id) == "waiting_guild_id")
def get_guild_id(message):
    user_id = message.from_user.id
    set_user_data(user_id, "guild_id", message.text.strip())
    set_state(user_id, "waiting_leader_uid")
    bot.reply_to(message, "Step 2: Please send your **Guild Leader Game UID**:")

@bot.message_handler(func=lambda m: get_state(m.from_user.id) == "waiting_leader_uid")
def get_leader_uid(message):
    user_id = message.from_user.id
    leader_uid = message.text.strip()
    guild_id = get_user_data(user_id, "guild_id")
    user = get_user(user_id)
    order_id = create_order(user_id, guild_id, leader_uid)
    for admin_id in ADMIN_IDS:
        bot.send_message(admin_id,
            f"🆕 New Order Pending!\nOrder ID: {order_id}\nUser: {user['full_name']} (@{user['username']})\n"
            f"User ID: {user_id}\nGuild ID: {guild_id}\nLeader UID: {leader_uid}\nBalance: MMK {user['balance']}",
            reply_markup=get_order_actions(order_id))
    bot.reply_to(message, "✅ Order submitted to admin for approval.")
    clear_state(user_id)

@bot.message_handler(func=lambda m: m.text == "💰 Add Balance")
def add_balance_start(message):
    methods = get_user_payment_methods_menu()
    if not methods.keyboard:
        bot.reply_to(message, "လက်ရှိ ငွေပေးချေမှုနည်းလမ်း မသတ်မှတ်ရသေးပါ။ Admin ကို ဆက်သွယ်ပါ။")
        return
    bot.send_message(message.chat.id, "💰 Balance ဖြည့်ရန် KBZPay သို့မဟုတ် WavePay ရွေးပါ။", reply_markup=methods)

@bot.callback_query_handler(func=lambda call: call.data in ("choose_payment_kbzpay", "choose_payment_wavepay"))
def choose_payment_method(call):
    if call.data == "choose_payment_kbzpay":
        method, number = "KBZPay", get_setting("kbzpay_number")
    else:
        method, number = "WavePay", get_setting("wavepay_number")
    if not number:
        bot.answer_callback_query(call.id, "ဒီ payment နည်းလမ်း မရနိုင်သေးပါ။")
        return
    set_user_data(call.from_user.id, "payment_method", method)
    set_state(call.from_user.id, "waiting_amount")
    qr = get_setting("qr_url")
    text = (f"💰 *Add Balance via {method}*\n📱 လက်ခံမည့်ဖုန်းနံပါတ်: `{number}`\n"
            "ငွေလွှဲပြီးနောက် Amount နဲ့ Transaction Reference ပို့ပါ။")
    if qr:
        try:
            bot.send_photo(call.message.chat.id, qr, caption=text, parse_mode="Markdown")
        except Exception:
            bot.send_message(call.message.chat.id, text, parse_mode="Markdown")
    else:
        bot.send_message(call.message.chat.id, text, parse_mode="Markdown")
    bot.send_message(call.message.chat.id, "ငွေလွှဲထားတဲ့ ပမာဏကို MMK နဲ့ ရိုက်ထည့်ပါ။ ဥပမာ 5000")
    bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: get_state(m.from_user.id) == "waiting_amount")
def process_amount(message):
    user_id = message.from_user.id
    try:
        amount = int(message.text)
        if amount <= 0:
            raise ValueError
        set_user_data(user_id, "amount", amount)
        set_state(user_id, "waiting_payment_ref")
        bot.reply_to(message, "ငွေလွှဲပြီးကြောင်း Transaction Reference နံပါတ်ကို ပို့ပါ။")
    except:
        bot.reply_to(message, "Invalid amount. Enter a positive number.")

@bot.message_handler(func=lambda m: get_state(m.from_user.id) == "waiting_payment_ref")
def process_payment_reference(message):
    user_id = message.from_user.id
    reference = (message.text or "").strip()
    if not re.match(r'^[A-Za-z0-9-]{4,40}

@bot.message_handler(func=lambda m: m.text == "💼 My Balance")
def my_balance(message):
    user = get_user(message.from_user.id)
    bot.reply_to(message, f"💸 *Wallet Balance:* MMK {user['balance']}\n\nUse '💰 Add Balance' to recharge.", parse_mode="Markdown")

@bot.message_handler(func=lambda m: m.text == "📊 My Status")
def my_status(message):
    order = get_active_order(message.from_user.id)
    if not order:
        bot.reply_to(message, "No active orders. Use '🛒 Buy Glory' to place one.")
        return
    text = (f"📊 *Your Order Status*\n━━━━━━━━━━━━━━━━━━\n"
            f"🌟 Region: {order['region']}\n🔗 Guild UID: {order['guild_id']}\n"
            f"👍 Guild Name: {order['guild_name']}\n🔝 Level: {order['level']}\n"
            f"❤️‍🔥 Total Glory: {order['total_glory']}\n📅 Time Left: {order['time_left']}\n\n"
            f"📌 Current Status: {order['current_status']}")
    bot.reply_to(message, text, parse_mode="Markdown")

@bot.message_handler(func=lambda m: m.text == "ℹ️ Help")
def help_command(message):
    text = ("🏵 *How To Use Bot:*\n\n"
            "1️⃣ *Add Balance:* Tap '💰 Add Balance', pay via KBZPay/WavePay, send transaction reference.\n"
            "2️⃣ *Buy Glory:* Ensure the required MMK balance, enter Guild ID and Leader UID.\n"
            "3️⃣ *Track Status:* Use '📊 My Status' for real-time progress.")
    bot.send_message(message.chat.id, text, parse_mode="Markdown", reply_markup=get_help_inline())

@bot.message_handler(func=lambda m: m.text == "🌟 Update Channel")
def update_channel(message):
    bot.send_message(message.chat.id, "🔗 Join Our Update Channels To Stay Tuned:", reply_markup=get_update_channels_inline())

@bot.message_handler(func=lambda m: m.text == "🛠 Admin Panel" and m.from_user.id in ADMIN_IDS)
def admin_panel_button(message):
    bot.send_message(message.chat.id, "🛠 *Admin Panel*", parse_mode="Markdown", reply_markup=get_admin_menu())

@bot.message_handler(commands=['admin'])
def admin_panel_cmd(message):
    if message.from_user.id not in ADMIN_IDS:
        bot.reply_to(message, "⛔ Unauthorized.")
        return
    bot.send_message(message.chat.id, "🛠 *Admin Panel*", parse_mode="Markdown", reply_markup=get_admin_menu())

# ========== ADMIN CALLBACKS ==========
@bot.callback_query_handler(func=lambda call: call.data == "admin_panel")
def back_to_admin(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    bot.edit_message_text("🛠 *Admin Panel*", call.message.chat.id, call.message.message_id,
                          parse_mode="Markdown", reply_markup=get_admin_menu())
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data == "admin_users")
def admin_users(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT user_id, full_name, username, balance FROM users ORDER BY created_at DESC LIMIT 10")
    users = c.fetchall()
    conn.close()
    text = "👥 *Recent Users:*\n\n"
    for u in users:
        text += f"`{u[0]}` - {u[1]} (@{u[2]}) - MMK {u[3]}\n"
    bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="Markdown")
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data == "admin_deposits")
def admin_deposits(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    deposits = get_pending_deposits()
    if not deposits:
        bot.edit_message_text("No pending deposits.", call.message.chat.id, call.message.message_id)
        bot.answer_callback_query(call.id)
        return
    for dep in deposits:
        text = f"Deposit #{dep['id']}\nUser: {dep['user_id']}\nAmount: MMK {dep['amount']}\nReference: {dep['utr']}"
        bot.send_message(call.message.chat.id, text, reply_markup=get_deposit_actions(dep['id']))
    bot.delete_message(call.message.chat.id, call.message.message_id)
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("approve_deposit_"))
def approve_deposit_cb(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    dep_id = int(call.data.split("_")[-1])
    result = approve_deposit(dep_id, call.from_user.id)
    if result:
        user_id, amount = result
        bot.send_message(user_id, f"✅ Your deposit of MMK {amount} has been approved and added to your wallet.")
        bot.edit_message_text(f"Deposit #{dep_id} approved.", call.message.chat.id, call.message.message_id)
    else:
        bot.edit_message_text("Failed to approve deposit.", call.message.chat.id, call.message.message_id)
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("reject_deposit_"))
def reject_deposit_cb(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    dep_id = int(call.data.split("_")[-1])
    reject_deposit(dep_id)
    bot.edit_message_text(f"Deposit #{dep_id} rejected.", call.message.chat.id, call.message.message_id)
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data == "admin_orders")
def admin_orders(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    conn = get_connection()
    conn.row_factory = dict_factory
    c = conn.cursor()
    c.execute("SELECT * FROM orders WHERE status = 'pending_approval'")
    orders = c.fetchall()
    conn.close()
    if not orders:
        bot.edit_message_text("No pending orders.", call.message.chat.id, call.message.message_id)
        bot.answer_callback_query(call.id)
        return
    for order in orders:
        text = f"Order #{order['id']}\nUser: {order['user_id']}\nGuild ID: {order['guild_id']}\nLeader UID: {order['leader_uid']}"
        bot.send_message(call.message.chat.id, text, reply_markup=get_order_actions(order['id']))
    bot.delete_message(call.message.chat.id, call.message.message_id)
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("approve_order_"))
def approve_order_cb(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    order_id = int(call.data.split("_")[-1])
    conn = get_connection()
    c = conn.cursor()
    try:
        # Keep balance deduction and order approval in one transaction.
        # Opening a second connection via update_balance() while this
        # connection holds a read transaction can cause SQLite "database is locked".
        with DB_LOCK:
            c.execute("SELECT user_id FROM orders WHERE id = ? AND status = 'pending_approval'", (order_id,))
            order = c.fetchone()
            if not order:
                conn.rollback()
                bot.edit_message_text("Order not found or already processed.", call.message.chat.id, call.message.message_id)
                bot.answer_callback_query(call.id)
                return
            user_id = order[0]
            c.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,))
            balance_row = c.fetchone()
            if not balance_row:
                conn.rollback()
                bot.edit_message_text("User wallet not found.", call.message.chat.id, call.message.message_id)
                bot.answer_callback_query(call.id)
                return
            balance = balance_row[0]
            if balance < GLORY_PRICE:
                conn.rollback()
                bot.edit_message_text("Insufficient balance. Order cannot be approved.", call.message.chat.id, call.message.message_id)
                bot.answer_callback_query(call.id)
                return
            c.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (GLORY_PRICE, user_id))
            c.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,))
            balance_after = c.fetchone()[0]
            c.execute("INSERT INTO transactions (user_id, type, amount, balance_after, reference) VALUES (?, ?, ?, ?, ?)",
                      (user_id, "order_payment", -GLORY_PRICE, balance_after, f"Order {order_id}"))
            c.execute("UPDATE orders SET status = 'processing', current_status = 'Processing', region = 'Global', time_left = '8 Hours', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'pending_approval'", (order_id,))
            if c.rowcount != 1:
                conn.rollback()
                bot.edit_message_text("Order was already processed. Please refresh.", call.message.chat.id, call.message.message_id)
                bot.answer_callback_query(call.id)
                return
            conn.commit()
    except Exception:
        conn.rollback()
        logging.exception("Failed to approve order %s", order_id)
        bot.edit_message_text("Approval failed due to a database error. Please retry.", call.message.chat.id, call.message.message_id)
        bot.answer_callback_query(call.id)
        return
    finally:
        conn.close()
    bot.send_message(user_id, f"✅ Your Glory order has been approved and is now processing. MMK {GLORY_PRICE} deducted.")
    bot.edit_message_text(f"Order #{order_id} approved.", call.message.chat.id, call.message.message_id)
    log_admin_action(call.from_user.id, "approve_order", user_id, f"Order {order_id}")
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("reject_order_"))
def reject_order_cb(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    order_id = int(call.data.split("_")[-1])
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT user_id FROM orders WHERE id = ?", (order_id,))
    user_id = c.fetchone()[0]
    c.execute("UPDATE orders SET status = 'rejected', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (order_id,))
    conn.commit()
    conn.close()
    bot.send_message(user_id, "❌ Your Glory order has been rejected by admin.")
    bot.edit_message_text(f"Order #{order_id} rejected.", call.message.chat.id, call.message.message_id)
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data == "admin_balance")
def admin_balance(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    text = ("⚖️ *Balance Management*\n\n"
            "Commands:\n`/addbalance <user_id> <amount>`\n`/removebalance <user_id> <amount>`\n"
            "Example: `/addbalance 123456789 500`")
    bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="Markdown")
    bot.answer_callback_query(call.id)

@bot.message_handler(commands=['addbalance'])
def cmd_add_balance(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    parts = message.text.split()
    if len(parts) != 3:
        bot.reply_to(message, "Usage: /addbalance <user_id> <amount>")
        return
    try:
        user_id = int(parts[1])
        amount = int(parts[2])
        update_balance(user_id, amount, "admin_add", f"Admin {message.from_user.id}")
        log_admin_action(message.from_user.id, "add_balance", user_id, f"Added MMK {amount}")
        bot.reply_to(message, f"✅ Added MMK {amount} to user {user_id}")
    except:
        bot.reply_to(message, "Invalid input.")

@bot.message_handler(commands=['removebalance'])
def cmd_remove_balance(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    parts = message.text.split()
    if len(parts) != 3:
        bot.reply_to(message, "Usage: /removebalance <user_id> <amount>")
        return
    try:
        user_id = int(parts[1])
        amount = int(parts[2])
        update_balance(user_id, -amount, "admin_remove", f"Admin {message.from_user.id}")
        log_admin_action(message.from_user.id, "remove_balance", user_id, f"Removed MMK {amount}")
        bot.reply_to(message, f"✅ Removed MMK {amount} from user {user_id}")
    except:
        bot.reply_to(message, "Invalid input.")

@bot.callback_query_handler(func=lambda call: call.data == "admin_broadcast")
def admin_broadcast(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    bot.edit_message_text("📢 Send the broadcast message to all users:", call.message.chat.id, call.message.message_id)
    set_state(call.from_user.id, "waiting_broadcast")
    bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: get_state(m.from_user.id) == "waiting_broadcast")
def process_broadcast(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    text = message.text
    users = get_all_users()
    success = 0
    for uid in users:
        try:
            bot.send_message(uid, text)
            success += 1
        except:
            pass
    bot.reply_to(message, f"Broadcast sent to {success}/{len(users)} users.")
    clear_state(message.from_user.id)

@bot.callback_query_handler(func=lambda call: call.data == "admin_update_status")
def admin_update_status_start(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    bot.edit_message_text("Enter the user ID to update order status:", call.message.chat.id, call.message.message_id)
    set_state(call.from_user.id, "waiting_status_user_id")
    bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: get_state(m.from_user.id) == "waiting_status_user_id")
def admin_update_status_user(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    try:
        user_id = int(message.text)
        order = get_active_order(user_id)
        if not order:
            bot.reply_to(message, "No active order for this user.")
            clear_state(message.from_user.id)
            return
        set_user_data(message.from_user.id, "target_user_id", user_id)
        set_user_data(message.from_user.id, "order_id", order['id'])
        markup = InlineKeyboardMarkup()
        markup.row(InlineKeyboardButton("Region", callback_data="upd_region"))
        markup.row(InlineKeyboardButton("Guild Name", callback_data="upd_guild_name"))
        markup.row(InlineKeyboardButton("Level", callback_data="upd_level"))
        markup.row(InlineKeyboardButton("Total Glory", callback_data="upd_total_glory"))
        markup.row(InlineKeyboardButton("Time Left", callback_data="upd_time_left"))
        markup.row(InlineKeyboardButton("Current Status", callback_data="upd_status"))
        bot.send_message(message.chat.id, "Select field to update:", reply_markup=markup)
        set_state(message.from_user.id, "waiting_status_field")
    except:
        bot.reply_to(message, "Invalid user ID.")
        clear_state(message.from_user.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("upd_"))
def admin_update_field(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    field_map = {
        "upd_region": "region",
        "upd_guild_name": "guild_name",
        "upd_level": "level",
        "upd_total_glory": "total_glory",
        "upd_time_left": "time_left",
        "upd_status": "current_status"
    }
    field = field_map.get(call.data)
    if field:
        set_user_data(call.from_user.id, "update_field", field)
        bot.edit_message_text(f"Send new value for {field}:", call.message.chat.id, call.message.message_id)
        set_state(call.from_user.id, "waiting_status_value")
    bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: get_state(m.from_user.id) == "waiting_status_value")
def admin_update_value(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    field = get_user_data(message.from_user.id, "update_field")
    order_id = get_user_data(message.from_user.id, "order_id")
    update_order_details(order_id, **{field: message.text})
    bot.reply_to(message, f"✅ {field} updated to: {message.text}")
    clear_state(message.from_user.id)

@bot.callback_query_handler(func=lambda call: call.data == "admin_send_stats")
def admin_send_stats_start(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    bot.edit_message_text("📊 *Send Personal Stats*\n\nEnter the **User ID** of the user you want to send stats to:",
                          call.message.chat.id, call.message.message_id, parse_mode="Markdown")
    set_state(call.from_user.id, "waiting_stats_user_id")
    bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: get_state(m.from_user.id) == "waiting_stats_user_id")
def admin_send_stats_user_id(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    try:
        user_id = int(message.text)
        user = get_user(user_id)
        if not user:
            bot.reply_to(message, "❌ User not found. Please enter a valid User ID.")
            return
        set_user_data(message.from_user.id, "target_user_id", user_id)
        set_user_data(message.from_user.id, "target_name", user['full_name'])
        bot.reply_to(message, f"User found: {user['full_name']} (@{user['username']})\n\nNow send the **stats message** you want to deliver to this user:")
        set_state(message.from_user.id, "waiting_stats_message")
    except:
        bot.reply_to(message, "Invalid User ID. Please send a numeric ID.")

@bot.message_handler(func=lambda m: get_state(m.from_user.id) == "waiting_stats_message")
def admin_send_stats_message(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    target_user_id = get_user_data(message.from_user.id, "target_user_id")
    target_name = get_user_data(message.from_user.id, "target_name")
    stats_text = message.text
    try:
        bot.send_message(target_user_id, f"📊 *Your Personal Stats Update*\n\n{stats_text}", parse_mode="Markdown")
        bot.reply_to(message, f"✅ Personal stats sent successfully to {target_name} (ID: {target_user_id})")
        log_admin_action(message.from_user.id, "send_personal_stats", target_user_id, stats_text[:100])
    except Exception as e:
        bot.reply_to(message, f"❌ Failed to send message. Error: {str(e)}")
    clear_state(message.from_user.id)

# ========== PAYMENT SETTINGS (simplified) ==========
@bot.callback_query_handler(func=lambda call: call.data == "admin_payment")
def admin_payment(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    kbz = get_setting("kbzpay_number")
    wave = get_setting("wavepay_number")
    qr = get_setting("qr_url")
    text = (f"💳 *Payment Settings*\n\nKBZPay: {kbz or 'မသတ်မှတ်ရသေး'}\n"
            f"WavePay: {wave or 'မသတ်မှတ်ရသေး'}\nQR Code: {qr or 'မသတ်မှတ်ရသေး'}")
    bot.edit_message_text(text, call.message.chat.id, call.message.message_id,
                          parse_mode="Markdown", reply_markup=get_payment_settings_menu())
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data in ("update_kbzpay", "update_wavepay"))
def update_local_payment_number(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    if call.data == "update_kbzpay":
        state, label = "waiting_new_kbzpay", "KBZPay"
    else:
        state, label = "waiting_new_wavepay", "WavePay"
    bot.edit_message_text(f"{label} လက်ခံမည့်ဖုန်းနံပါတ်ကို ပို့ပါ။",
                          call.message.chat.id, call.message.message_id)
    set_state(call.from_user.id, state)
    bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: get_state(m.from_user.id) in ("waiting_new_kbzpay", "waiting_new_wavepay"))
def save_local_payment_number(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    state = get_state(message.from_user.id)
    number = re.sub(r"[\s-]", "", message.text or "")
    if not re.match(r"^\+?[0-9]{7,15}$", number):
        bot.reply_to(message, "ဖုန်းနံပါတ် မမှန်ပါ။ ဥပမာ 09xxxxxxxxx")
        return
    key = "kbzpay_number" if state == "waiting_new_kbzpay" else "wavepay_number"
    set_setting(key, number)
    label = "KBZPay" if key == "kbzpay_number" else "WavePay"
    clear_state(message.from_user.id)
    bot.reply_to(message, f"✅ {label} နံပါတ် သိမ်းပြီးပါပြီ။")
    bot.send_message(message.chat.id, "💳 Payment Settings", reply_markup=get_payment_settings_menu())

@bot.callback_query_handler(func=lambda call: call.data == "update_qr")
def update_qr(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    bot.edit_message_text("Send the new **QR code image URL** (or type 'skip' to keep current):",
                          call.message.chat.id, call.message.message_id)
    set_state(call.from_user.id, "waiting_new_qr")
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data == "remove_payment")
def remove_payment(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    set_setting("kbzpay_number", "")
    set_setting("wavepay_number", "")
    set_setting("qr_url", "")
    bot.edit_message_text("✅ Payment information cleared. Users will see 'No payment method configured'.", 
                          call.message.chat.id, call.message.message_id)
    # Optionally go back to payment settings
    admin_payment(call)
    bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: get_state(m.from_user.id) == "waiting_new_qr")
def set_new_qr(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    new_qr = message.text.strip()
    if new_qr.lower() != "skip" and new_qr:
        set_setting("qr_url", new_qr)
        bot.reply_to(message, f"✅ QR code URL updated.")
    elif new_qr.lower() == "skip":
        bot.reply_to(message, "QR code unchanged.")
    else:
        bot.reply_to(message, "❌ Invalid URL. Not updated.")
    clear_state(message.from_user.id)
    bot.send_message(message.chat.id, "💳 *Payment Settings*", parse_mode="Markdown", reply_markup=get_payment_settings_menu())

@bot.callback_query_handler(func=lambda call: call.data == "admin_stats")
def admin_stats(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    stats = get_statistics()
    text = (f"📊 *Statistics Dashboard*\n\n"
            f"👥 Total Users: {stats['total_users']}\n"
            f"💰 Total Deposits: MMK {stats['total_deposits']}\n"
            f"✅ Completed Orders: {stats['completed_orders']}\n"
            f"⏳ Pending Deposits: {stats['pending_deposits']}")
    bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="Markdown")
    bot.answer_callback_query(call.id)

# ========== MAIN ==========
if __name__ == "__main__":
    init_db()
    print("Bot is running...")
    bot.infinity_polling(), reference):
        bot.reply_to(message, "Reference နံပါတ် မမှန်ပါ။ စာလုံး/ဂဏန်း 4 မှ 40 လုံးအတွင်း ပြန်ပို့ပါ။")
        return

    amount = get_user_data(user_id, "amount")
    method = get_user_data(user_id, "payment_method") or "Unknown"
    if not amount:
        clear_state(user_id)
        bot.reply_to(message, "Deposit session ပျက်သွားပါတယ်။ 💰 Add Balance ကနေ ပြန်စပါ။")
        return

    try:
        user = get_user(user_id)
        deposit_id = create_deposit(user_id, amount, reference)
    except Exception as e:
        print(f"DEPOSIT_SAVE_ERROR user={user_id}: {type(e).__name__}: {e}", flush=True)
        bot.reply_to(message, "⚠️ Deposit သိမ်းရာမှာ error ဖြစ်နေပါတယ်။ Reference ကို ထပ်မပို့ပါနဲ့။ ခဏနေရင် ပြန်စမ်းပါ။")
        return

    admin_sent = 0
    admin_errors = []
    admin_text = (
        f"💸 ငွေဖြည့်တောင်းဆိုမှုအသစ်\\nDeposit ID: {deposit_id}\\n"
        f"User: {user['full_name']} (@{user['username']})\\nUser ID: {user_id}\\n"
        f"Payment: {method}\\nAmount: {amount:,} MMK\\nReference: {reference}"
    )
    for admin_id in ADMIN_IDS:
        try:
            bot.send_message(admin_id, admin_text, reply_markup=get_deposit_actions(deposit_id))
            admin_sent += 1
        except Exception as e:
            admin_errors.append(f"{admin_id}:{type(e).__name__}:{e}")
            print(f"DEPOSIT_ADMIN_NOTIFY_ERROR deposit={deposit_id} admin={admin_id}: {type(e).__name__}: {e}", flush=True)

    clear_state(user_id)
    if admin_sent:
        bot.reply_to(message, "✅ ငွေဖြည့်တောင်းဆိုမှု Admin ဆီ ပို့ပြီးပါပြီ။ စစ်ဆေးပြီးရင် Balance ထည့်ပေးပါမယ်။")
    else:
        bot.reply_to(message, f"⚠️ Deposit #{deposit_id} သိမ်းပြီးပါပြီ၊ ဒါပေမယ့် Admin ဆီ message မပို့နိုင်သေးပါ။ Admin ကို Deposit ID ပြောပါ။")
        print(f"DEPOSIT_NO_ADMIN_DELIVERY deposit={deposit_id}; errors={'; '.join(admin_errors)}", flush=True)

@bot.message_handler(func=lambda m: m.text == "💼 My Balance")
def my_balance(message):
    user = get_user(message.from_user.id)
    bot.reply_to(message, f"💸 *Wallet Balance:* MMK {user['balance']}\n\nUse '💰 Add Balance' to recharge.", parse_mode="Markdown")

@bot.message_handler(func=lambda m: m.text == "📊 My Status")
def my_status(message):
    order = get_active_order(message.from_user.id)
    if not order:
        bot.reply_to(message, "No active orders. Use '🛒 Buy Glory' to place one.")
        return
    text = (f"📊 *Your Order Status*\n━━━━━━━━━━━━━━━━━━\n"
            f"🌟 Region: {order['region']}\n🔗 Guild UID: {order['guild_id']}\n"
            f"👍 Guild Name: {order['guild_name']}\n🔝 Level: {order['level']}\n"
            f"❤️‍🔥 Total Glory: {order['total_glory']}\n📅 Time Left: {order['time_left']}\n\n"
            f"📌 Current Status: {order['current_status']}")
    bot.reply_to(message, text, parse_mode="Markdown")

@bot.message_handler(func=lambda m: m.text == "ℹ️ Help")
def help_command(message):
    text = ("🏵 *How To Use Bot:*\n\n"
            "1️⃣ *Add Balance:* Tap '💰 Add Balance', pay via KBZPay/WavePay, send transaction reference.\n"
            "2️⃣ *Buy Glory:* Ensure the required MMK balance, enter Guild ID and Leader UID.\n"
            "3️⃣ *Track Status:* Use '📊 My Status' for real-time progress.")
    bot.send_message(message.chat.id, text, parse_mode="Markdown", reply_markup=get_help_inline())

@bot.message_handler(func=lambda m: m.text == "🌟 Update Channel")
def update_channel(message):
    bot.send_message(message.chat.id, "🔗 Join Our Update Channels To Stay Tuned:", reply_markup=get_update_channels_inline())

@bot.message_handler(func=lambda m: m.text == "🛠 Admin Panel" and m.from_user.id in ADMIN_IDS)
def admin_panel_button(message):
    bot.send_message(message.chat.id, "🛠 *Admin Panel*", parse_mode="Markdown", reply_markup=get_admin_menu())

@bot.message_handler(commands=['admin'])
def admin_panel_cmd(message):
    if message.from_user.id not in ADMIN_IDS:
        bot.reply_to(message, "⛔ Unauthorized.")
        return
    bot.send_message(message.chat.id, "🛠 *Admin Panel*", parse_mode="Markdown", reply_markup=get_admin_menu())

# ========== ADMIN CALLBACKS ==========
@bot.callback_query_handler(func=lambda call: call.data == "admin_panel")
def back_to_admin(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    bot.edit_message_text("🛠 *Admin Panel*", call.message.chat.id, call.message.message_id,
                          parse_mode="Markdown", reply_markup=get_admin_menu())
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data == "admin_users")
def admin_users(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT user_id, full_name, username, balance FROM users ORDER BY created_at DESC LIMIT 10")
    users = c.fetchall()
    conn.close()
    text = "👥 *Recent Users:*\n\n"
    for u in users:
        text += f"`{u[0]}` - {u[1]} (@{u[2]}) - MMK {u[3]}\n"
    bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="Markdown")
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data == "admin_deposits")
def admin_deposits(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    deposits = get_pending_deposits()
    if not deposits:
        bot.edit_message_text("No pending deposits.", call.message.chat.id, call.message.message_id)
        bot.answer_callback_query(call.id)
        return
    for dep in deposits:
        text = f"Deposit #{dep['id']}\nUser: {dep['user_id']}\nAmount: MMK {dep['amount']}\nReference: {dep['utr']}"
        bot.send_message(call.message.chat.id, text, reply_markup=get_deposit_actions(dep['id']))
    bot.delete_message(call.message.chat.id, call.message.message_id)
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("approve_deposit_"))
def approve_deposit_cb(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    dep_id = int(call.data.split("_")[-1])
    result = approve_deposit(dep_id, call.from_user.id)
    if result:
        user_id, amount = result
        bot.send_message(user_id, f"✅ Your deposit of MMK {amount} has been approved and added to your wallet.")
        bot.edit_message_text(f"Deposit #{dep_id} approved.", call.message.chat.id, call.message.message_id)
    else:
        bot.edit_message_text("Failed to approve deposit.", call.message.chat.id, call.message.message_id)
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("reject_deposit_"))
def reject_deposit_cb(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    dep_id = int(call.data.split("_")[-1])
    reject_deposit(dep_id)
    bot.edit_message_text(f"Deposit #{dep_id} rejected.", call.message.chat.id, call.message.message_id)
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data == "admin_orders")
def admin_orders(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    conn = get_connection()
    conn.row_factory = dict_factory
    c = conn.cursor()
    c.execute("SELECT * FROM orders WHERE status = 'pending_approval'")
    orders = c.fetchall()
    conn.close()
    if not orders:
        bot.edit_message_text("No pending orders.", call.message.chat.id, call.message.message_id)
        bot.answer_callback_query(call.id)
        return
    for order in orders:
        text = f"Order #{order['id']}\nUser: {order['user_id']}\nGuild ID: {order['guild_id']}\nLeader UID: {order['leader_uid']}"
        bot.send_message(call.message.chat.id, text, reply_markup=get_order_actions(order['id']))
    bot.delete_message(call.message.chat.id, call.message.message_id)
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("approve_order_"))
def approve_order_cb(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    order_id = int(call.data.split("_")[-1])
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT user_id, guild_id, leader_uid FROM orders WHERE id = ?", (order_id,))
    order = c.fetchone()
    if not order:
        bot.edit_message_text("Order not found.", call.message.chat.id, call.message.message_id)
        conn.close()
        bot.answer_callback_query(call.id)
        return
    user_id, guild_id, leader_uid = order
    c.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,))
    balance = c.fetchone()[0]
    if balance < GLORY_PRICE:
        bot.edit_message_text("Insufficient balance. Order cannot be approved.", call.message.chat.id, call.message.message_id)
        conn.close()
        bot.answer_callback_query(call.id)
        return
    update_balance(user_id, -GLORY_PRICE, "order_payment", f"Order {order_id}")
    c.execute("UPDATE orders SET status = 'processing', current_status = 'Processing', region = 'Global', time_left = '8 Hours', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (order_id,))
    conn.commit()
    conn.close()
    bot.send_message(user_id, f"✅ Your Glory order has been approved and is now processing. MMK {GLORY_PRICE} deducted.")
    bot.edit_message_text(f"Order #{order_id} approved.", call.message.chat.id, call.message.message_id)
    log_admin_action(call.from_user.id, "approve_order", user_id, f"Order {order_id}")
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("reject_order_"))
def reject_order_cb(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    order_id = int(call.data.split("_")[-1])
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT user_id FROM orders WHERE id = ?", (order_id,))
    user_id = c.fetchone()[0]
    c.execute("UPDATE orders SET status = 'rejected', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (order_id,))
    conn.commit()
    conn.close()
    bot.send_message(user_id, "❌ Your Glory order has been rejected by admin.")
    bot.edit_message_text(f"Order #{order_id} rejected.", call.message.chat.id, call.message.message_id)
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data == "admin_balance")
def admin_balance(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    text = ("⚖️ *Balance Management*\n\n"
            "Commands:\n`/addbalance <user_id> <amount>`\n`/removebalance <user_id> <amount>`\n"
            "Example: `/addbalance 123456789 500`")
    bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="Markdown")
    bot.answer_callback_query(call.id)

@bot.message_handler(commands=['addbalance'])
def cmd_add_balance(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    parts = message.text.split()
    if len(parts) != 3:
        bot.reply_to(message, "Usage: /addbalance <user_id> <amount>")
        return
    try:
        user_id = int(parts[1])
        amount = int(parts[2])
        update_balance(user_id, amount, "admin_add", f"Admin {message.from_user.id}")
        log_admin_action(message.from_user.id, "add_balance", user_id, f"Added MMK {amount}")
        bot.reply_to(message, f"✅ Added MMK {amount} to user {user_id}")
    except:
        bot.reply_to(message, "Invalid input.")

@bot.message_handler(commands=['removebalance'])
def cmd_remove_balance(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    parts = message.text.split()
    if len(parts) != 3:
        bot.reply_to(message, "Usage: /removebalance <user_id> <amount>")
        return
    try:
        user_id = int(parts[1])
        amount = int(parts[2])
        update_balance(user_id, -amount, "admin_remove", f"Admin {message.from_user.id}")
        log_admin_action(message.from_user.id, "remove_balance", user_id, f"Removed MMK {amount}")
        bot.reply_to(message, f"✅ Removed MMK {amount} from user {user_id}")
    except:
        bot.reply_to(message, "Invalid input.")

@bot.callback_query_handler(func=lambda call: call.data == "admin_broadcast")
def admin_broadcast(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    bot.edit_message_text("📢 Send the broadcast message to all users:", call.message.chat.id, call.message.message_id)
    set_state(call.from_user.id, "waiting_broadcast")
    bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: get_state(m.from_user.id) == "waiting_broadcast")
def process_broadcast(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    text = message.text
    users = get_all_users()
    success = 0
    for uid in users:
        try:
            bot.send_message(uid, text)
            success += 1
        except:
            pass
    bot.reply_to(message, f"Broadcast sent to {success}/{len(users)} users.")
    clear_state(message.from_user.id)

@bot.callback_query_handler(func=lambda call: call.data == "admin_update_status")
def admin_update_status_start(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    bot.edit_message_text("Enter the user ID to update order status:", call.message.chat.id, call.message.message_id)
    set_state(call.from_user.id, "waiting_status_user_id")
    bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: get_state(m.from_user.id) == "waiting_status_user_id")
def admin_update_status_user(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    try:
        user_id = int(message.text)
        order = get_active_order(user_id)
        if not order:
            bot.reply_to(message, "No active order for this user.")
            clear_state(message.from_user.id)
            return
        set_user_data(message.from_user.id, "target_user_id", user_id)
        set_user_data(message.from_user.id, "order_id", order['id'])
        markup = InlineKeyboardMarkup()
        markup.row(InlineKeyboardButton("Region", callback_data="upd_region"))
        markup.row(InlineKeyboardButton("Guild Name", callback_data="upd_guild_name"))
        markup.row(InlineKeyboardButton("Level", callback_data="upd_level"))
        markup.row(InlineKeyboardButton("Total Glory", callback_data="upd_total_glory"))
        markup.row(InlineKeyboardButton("Time Left", callback_data="upd_time_left"))
        markup.row(InlineKeyboardButton("Current Status", callback_data="upd_status"))
        bot.send_message(message.chat.id, "Select field to update:", reply_markup=markup)
        set_state(message.from_user.id, "waiting_status_field")
    except:
        bot.reply_to(message, "Invalid user ID.")
        clear_state(message.from_user.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("upd_"))
def admin_update_field(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    field_map = {
        "upd_region": "region",
        "upd_guild_name": "guild_name",
        "upd_level": "level",
        "upd_total_glory": "total_glory",
        "upd_time_left": "time_left",
        "upd_status": "current_status"
    }
    field = field_map.get(call.data)
    if field:
        set_user_data(call.from_user.id, "update_field", field)
        bot.edit_message_text(f"Send new value for {field}:", call.message.chat.id, call.message.message_id)
        set_state(call.from_user.id, "waiting_status_value")
    bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: get_state(m.from_user.id) == "waiting_status_value")
def admin_update_value(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    field = get_user_data(message.from_user.id, "update_field")
    order_id = get_user_data(message.from_user.id, "order_id")
    update_order_details(order_id, **{field: message.text})
    bot.reply_to(message, f"✅ {field} updated to: {message.text}")
    clear_state(message.from_user.id)

@bot.callback_query_handler(func=lambda call: call.data == "admin_send_stats")
def admin_send_stats_start(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    bot.edit_message_text("📊 *Send Personal Stats*\n\nEnter the **User ID** of the user you want to send stats to:",
                          call.message.chat.id, call.message.message_id, parse_mode="Markdown")
    set_state(call.from_user.id, "waiting_stats_user_id")
    bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: get_state(m.from_user.id) == "waiting_stats_user_id")
def admin_send_stats_user_id(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    try:
        user_id = int(message.text)
        user = get_user(user_id)
        if not user:
            bot.reply_to(message, "❌ User not found. Please enter a valid User ID.")
            return
        set_user_data(message.from_user.id, "target_user_id", user_id)
        set_user_data(message.from_user.id, "target_name", user['full_name'])
        bot.reply_to(message, f"User found: {user['full_name']} (@{user['username']})\n\nNow send the **stats message** you want to deliver to this user:")
        set_state(message.from_user.id, "waiting_stats_message")
    except:
        bot.reply_to(message, "Invalid User ID. Please send a numeric ID.")

@bot.message_handler(func=lambda m: get_state(m.from_user.id) == "waiting_stats_message")
def admin_send_stats_message(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    target_user_id = get_user_data(message.from_user.id, "target_user_id")
    target_name = get_user_data(message.from_user.id, "target_name")
    stats_text = message.text
    try:
        bot.send_message(target_user_id, f"📊 *Your Personal Stats Update*\n\n{stats_text}", parse_mode="Markdown")
        bot.reply_to(message, f"✅ Personal stats sent successfully to {target_name} (ID: {target_user_id})")
        log_admin_action(message.from_user.id, "send_personal_stats", target_user_id, stats_text[:100])
    except Exception as e:
        bot.reply_to(message, f"❌ Failed to send message. Error: {str(e)}")
    clear_state(message.from_user.id)

# ========== PAYMENT SETTINGS (simplified) ==========
@bot.callback_query_handler(func=lambda call: call.data == "admin_payment")
def admin_payment(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    kbz = get_setting("kbzpay_number")
    wave = get_setting("wavepay_number")
    qr = get_setting("qr_url")
    text = (f"💳 *Payment Settings*\n\nKBZPay: {kbz or 'မသတ်မှတ်ရသေး'}\n"
            f"WavePay: {wave or 'မသတ်မှတ်ရသေး'}\nQR Code: {qr or 'မသတ်မှတ်ရသေး'}")
    bot.edit_message_text(text, call.message.chat.id, call.message.message_id,
                          parse_mode="Markdown", reply_markup=get_payment_settings_menu())
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data in ("update_kbzpay", "update_wavepay"))
def update_local_payment_number(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    if call.data == "update_kbzpay":
        state, label = "waiting_new_kbzpay", "KBZPay"
    else:
        state, label = "waiting_new_wavepay", "WavePay"
    bot.edit_message_text(f"{label} လက်ခံမည့်ဖုန်းနံပါတ်ကို ပို့ပါ။",
                          call.message.chat.id, call.message.message_id)
    set_state(call.from_user.id, state)
    bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: get_state(m.from_user.id) in ("waiting_new_kbzpay", "waiting_new_wavepay"))
def save_local_payment_number(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    state = get_state(message.from_user.id)
    number = re.sub(r"[\s-]", "", message.text or "")
    if not re.match(r"^\+?[0-9]{7,15}$", number):
        bot.reply_to(message, "ဖုန်းနံပါတ် မမှန်ပါ။ ဥပမာ 09xxxxxxxxx")
        return
    key = "kbzpay_number" if state == "waiting_new_kbzpay" else "wavepay_number"
    set_setting(key, number)
    label = "KBZPay" if key == "kbzpay_number" else "WavePay"
    clear_state(message.from_user.id)
    bot.reply_to(message, f"✅ {label} နံပါတ် သိမ်းပြီးပါပြီ။")
    bot.send_message(message.chat.id, "💳 Payment Settings", reply_markup=get_payment_settings_menu())

@bot.callback_query_handler(func=lambda call: call.data == "update_qr")
def update_qr(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    bot.edit_message_text("Send the new **QR code image URL** (or type 'skip' to keep current):",
                          call.message.chat.id, call.message.message_id)
    set_state(call.from_user.id, "waiting_new_qr")
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data == "remove_payment")
def remove_payment(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    set_setting("kbzpay_number", "")
    set_setting("wavepay_number", "")
    set_setting("qr_url", "")
    bot.edit_message_text("✅ Payment information cleared. Users will see 'No payment method configured'.", 
                          call.message.chat.id, call.message.message_id)
    # Optionally go back to payment settings
    admin_payment(call)
    bot.answer_callback_query(call.id)

@bot.message_handler(func=lambda m: get_state(m.from_user.id) == "waiting_new_qr")
def set_new_qr(message):
    if message.from_user.id not in ADMIN_IDS:
        return
    new_qr = message.text.strip()
    if new_qr.lower() != "skip" and new_qr:
        set_setting("qr_url", new_qr)
        bot.reply_to(message, f"✅ QR code URL updated.")
    elif new_qr.lower() == "skip":
        bot.reply_to(message, "QR code unchanged.")
    else:
        bot.reply_to(message, "❌ Invalid URL. Not updated.")
    clear_state(message.from_user.id)
    bot.send_message(message.chat.id, "💳 *Payment Settings*", parse_mode="Markdown", reply_markup=get_payment_settings_menu())

@bot.callback_query_handler(func=lambda call: call.data == "admin_stats")
def admin_stats(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "Unauthorized")
        return
    stats = get_statistics()
    text = (f"📊 *Statistics Dashboard*\n\n"
            f"👥 Total Users: {stats['total_users']}\n"
            f"💰 Total Deposits: MMK {stats['total_deposits']}\n"
            f"✅ Completed Orders: {stats['completed_orders']}\n"
            f"⏳ Pending Deposits: {stats['pending_deposits']}")
    bot.edit_message_text(text, call.message.chat.id, call.message.message_id, parse_mode="Markdown")
    bot.answer_callback_query(call.id)

# ========== MAIN ==========
if __name__ == "__main__":
    init_db()
    print("Bot is running...")
    bot.infinity_polling()
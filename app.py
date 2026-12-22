import base64
import binascii
import hashlib
import html
import json
import os
import re
import sqlite3
import threading
from datetime import datetime, timezone, timedelta
from io import BytesIO
from typing import Any

import requests
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad
from flask import Flask, jsonify, request


BOT_TOKEN = os.environ.get("BOT_TOKEN", "9120533572:AAGUATHOQ95yT6m7zhX-jd6-0utmrQKFT7I")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "8269316828"))
CHANNEL_TITLE = "𝐂𝐘𝐁𝚬𝐑 𝐒𝐘𝚴𝐃𝚰𝐂𝚨𝐓𝚬"
CHANNEL_LINK = "https://t.me/+ZpS2vyRDRrAxNGRl"
DAILY_FREE_SEARCHES = 2
DB_PATH = os.environ.get("DB_PATH", "bot_data.sqlite3")

JUMBLE_KEY = "JLX9WML7d/5tjjPT8OtpByeWs2rIU2tdN9nPgk+zYb49ncqm7hHUSFMNcltgrZOY"
JUMBLE1_KEY = "bnHFiOtL8GYehNFcxfZ3JMHjU1CsG0wwnQt5AyxswZEP6h8PGHDElmOrFustMvhU"
JUMBLE3_KEY = "9xHNYm+waAGvK9jYOQlsVNoWnvue5SVOUOgaGf7Y/+SJM0D0dfug3Jz1GKtP7vn0"

ITERATIONS = 1989
KEY_SIZE_BYTES = 32
IV_SIZE_BYTES = 16

STATE_LIST: list[tuple[str, str]] = [
    ("ANDAMAN AND NICOBAR ISLANDS", "35"),
    ("ANDHRA PRADESH", "28"),
    ("ARUNACHAL PRADESH", "12"),
    ("ASSAM", "18"),
    ("BIHAR", "10"),
    ("CHANDIGARH", "4"),
    ("CHHATTISGARH", "22"),
    ("DELHI", "7"),
    ("GOA", "30"),
    ("GUJARAT", "24"),
    ("HARYANA", "6"),
    ("HIMACHAL PRADESH", "2"),
    ("JAMMU AND KASHMIR", "1"),
    ("JHARKHAND", "20"),
    ("KARNATAKA", "29"),
    ("KERALA", "32"),
    ("LADAKH", "37"),
    ("LAKSHADWEEP", "31"),
    ("MADHYA PRADESH", "23"),
    ("MAHARASHTRA", "27"),
    ("MANIPUR", "14"),
    ("MEGHALAYA", "17"),
    ("MIZORAM", "15"),
    ("NAGALAND", "13"),
    ("ODISHA", "21"),
    ("PUDUCHERRY", "34"),
    ("PUNJAB", "3"),
    ("RAJASTHAN", "8"),
    ("SIKKIM", "11"),
    ("TAMIL NADU", "33"),
    ("TELANGANA", "36"),
    ("THE DADRA AND NAGAR HAVELI AND DAMAN AND DIU", "38"),
    ("TRIPURA", "16"),
    ("UTTAR PRADESH", "9"),
    ("UTTARAKHAND", "5"),
    ("WEST BENGAL", "19"),
]

app = Flask(__name__)
db_lock = threading.Lock()


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    with db_lock:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT NOT NULL DEFAULT '',
                banned INTEGER NOT NULL DEFAULT 0,
                credits INTEGER NOT NULL DEFAULT 0,
                daily_date TEXT NOT NULL DEFAULT '',
                daily_used INTEGER NOT NULL DEFAULT 0,
                total_searches INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                user_id INTEGER PRIMARY KEY,
                step TEXT NOT NULL DEFAULT 'type',
                search_type TEXT NOT NULL DEFAULT 'aadhaar',
                state_code TEXT NOT NULL DEFAULT ''
            )
            """
        )
        conn.commit()
    return conn


DB = get_db()


def today_ist() -> str:
    now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    return now.strftime("%Y-%m-%d")


def get_user(user_id: int, username: str = "") -> dict[str, Any]:
    today = today_ist()
    with db_lock:
        row = DB.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if row is None:
            DB.execute(
                """
                INSERT INTO users (user_id, username, banned, credits, daily_date, daily_used, total_searches)
                VALUES (?, ?, 0, 0, ?, 0, 0)
                """,
                (user_id, username, today),
            )
            DB.commit()
            row = DB.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        user = dict(row)
        if username and user["username"] != username:
            DB.execute("UPDATE users SET username = ? WHERE user_id = ?", (username, user_id))
            user["username"] = username
        if user["daily_date"] != today:
            DB.execute(
                "UPDATE users SET daily_date = ?, daily_used = 0 WHERE user_id = ?",
                (today, user_id),
            )
            user["daily_date"] = today
            user["daily_used"] = 0
        DB.commit()
    return user


def update_user(user_id: int, **fields: Any) -> None:
    if not fields:
        return
    assignments = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [user_id]
    with db_lock:
        DB.execute(f"UPDATE users SET {assignments} WHERE user_id = ?", values)
        DB.commit()


def list_users() -> list[dict[str, Any]]:
    with db_lock:
        rows = DB.execute("SELECT * FROM users ORDER BY user_id ASC").fetchall()
    return [dict(r) for r in rows]


def get_session(user_id: int) -> dict[str, str]:
    with db_lock:
        row = DB.execute("SELECT * FROM sessions WHERE user_id = ?", (user_id,)).fetchone()
        if row is None:
            DB.execute(
                "INSERT INTO sessions (user_id, step, search_type, state_code) VALUES (?, 'type', 'aadhaar', '')",
                (user_id,),
            )
            DB.commit()
            row = DB.execute("SELECT * FROM sessions WHERE user_id = ?", (user_id,)).fetchone()
    return dict(row)


def set_session(user_id: int, step: str, search_type: str = "aadhaar", state_code: str = "") -> None:
    with db_lock:
        DB.execute(
            """
            INSERT INTO sessions (user_id, step, search_type, state_code)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                step = excluded.step,
                search_type = excluded.search_type,
                state_code = excluded.state_code
            """,
            (user_id, step, search_type, state_code),
        )
        DB.commit()


def derive_aes_key(key_str: str) -> bytes:
    return hashlib.sha256(key_str.encode("utf-8")).digest()


def encrypt_ecb(plain_text: str, key_str: str = JUMBLE3_KEY) -> str:
    key = derive_aes_key(key_str)
    cipher = AES.new(key, AES.MODE_ECB)
    encrypted = cipher.encrypt(pad(plain_text.encode("utf-8"), AES.block_size))
    return base64.b64encode(encrypted).decode("utf-8")


def decrypt_ecb(cipher_text_b64: str, key_str: str = JUMBLE3_KEY) -> str:
    key = derive_aes_key(key_str)
    cipher = AES.new(key, AES.MODE_ECB)
    decrypted = unpad(cipher.decrypt(base64.b64decode(cipher_text_b64)), AES.block_size)
    return decrypted.decode("utf-8")


def aes_util_encrypt(plain_text: str, passphrase: str = JUMBLE1_KEY) -> str:
    salt = os.urandom(KEY_SIZE_BYTES)
    iv = os.urandom(IV_SIZE_BYTES)
    key = hashlib.pbkdf2_hmac("sha1", passphrase.encode("utf-8"), salt, ITERATIONS, dklen=KEY_SIZE_BYTES)
    cipher = AES.new(key, AES.MODE_CBC, iv)
    ct_b64 = base64.b64encode(cipher.encrypt(pad(plain_text.encode("utf-8"), AES.block_size))).decode("utf-8")
    return salt.hex() + iv.hex() + ct_b64


def generate_random_did() -> str:
    timestamp_str = str(datetime.now().timestamp()).encode("utf-8")
    return hashlib.md5(timestamp_str).hexdigest()[:16]


def encrypt_token_data(device_unique_id: str, passphrase: str = JUMBLE_KEY) -> str:
    dt = datetime.now()
    weekday_2 = dt.strftime("%a")[:2]
    ms = f"{dt.microsecond // 1000:03d}"
    plain_text = f"{device_unique_id}{weekday_2}{dt.strftime('%m%Y%H%M%S')}{ms}"
    salt = os.urandom(KEY_SIZE_BYTES)
    iv = os.urandom(IV_SIZE_BYTES)
    key = hashlib.pbkdf2_hmac("sha1", passphrase.encode("utf-8"), salt, ITERATIONS, dklen=KEY_SIZE_BYTES)
    cipher = AES.new(key, AES.MODE_CBC, iv)
    ct_b64 = base64.b64encode(cipher.encrypt(pad(plain_text.encode("utf-8"), AES.block_size))).decode("utf-8")
    return salt.hex() + iv.hex() + ct_b64


def tg_api(method: str, payload: dict[str, Any] | None = None, files: dict[str, Any] | None = None) -> dict[str, Any]:
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
    if files:
        resp = requests.post(url, data=payload or {}, files=files, timeout=30)
    else:
        resp = requests.post(url, json=payload or {}, timeout=30)
    return resp.json()


def send_message(chat_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
    body: dict[str, Any] = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup:
        body["reply_markup"] = reply_markup
    tg_api("sendMessage", payload=body)


def edit_message(chat_id: int, message_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
    body: dict[str, Any] = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup:
        body["reply_markup"] = reply_markup
    tg_api("editMessageText", payload=body)


def is_channel_member(user_id: int) -> bool:
    match = re.search(r"t\.me/([A-Za-z0-9_]+)$", CHANNEL_LINK)
    if not match:
        return True
    res = tg_api("getChatMember", payload={"chat_id": f"@{match.group(1)}", "user_id": user_id})
    if not res.get("ok"):
        return True
    status = (res.get("result") or {}).get("status", "")
    return status in ("member", "administrator", "creator")


def join_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": f"Join {CHANNEL_TITLE}", "url": CHANNEL_LINK}],
            [{"text": "Verify Membership", "callback_data": "verify_join"}],
        ]
    }


def search_type_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "Search by ID", "callback_data": "type:aadhaar"},
                {"text": "Search by Ration", "callback_data": "type:ration"},
            ]
        ]
    }


def state_keyboard(page: int = 0) -> dict[str, Any]:
    page_size = 8
    total_pages = (len(STATE_LIST) + page_size - 1) // page_size
    safe_page = max(0, min(page, total_pages - 1))
    chunk = STATE_LIST[safe_page * page_size : (safe_page + 1) * page_size]
    rows = [[{"text": f"{name} ({code})", "callback_data": f"state:{code}"}] for name, code in chunk]
    nav = []
    if safe_page > 0:
        nav.append({"text": "Prev", "callback_data": f"state_page:{safe_page - 1}"})
    if safe_page < total_pages - 1:
        nav.append({"text": "Next", "callback_data": f"state_page:{safe_page + 1}"})
    if nav:
        rows.append(nav)
    return {"inline_keyboard": rows}


def decode_photo(payload: Any) -> tuple[bytes, str] | None:
    if not isinstance(payload, str):
        return None
    cleaned = payload.strip()
    if not cleaned:
        return None
    if cleaned.startswith("data:") and "," in cleaned:
        cleaned = cleaned.split(",", 1)[1]
    cleaned = re.sub(r"\s+", "", cleaned)
    if not cleaned:
        return None
    cleaned += "=" * (-len(cleaned) % 4)
    try:
        data = base64.b64decode(cleaned, validate=True)
    except binascii.Error:
        data = base64.b64decode(cleaned)
    if not data:
        return None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return data, "png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return data, "gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return data, "webp"
    return data, "jpg"


def fetch_pmjay_eligibility(search_type: str, state_code: str, id_value: str) -> dict[str, Any]:
    is_aadhaar = search_type == "aadhaar"
    did = generate_random_did()
    device_unique_id = aes_util_encrypt(did)
    app_package_name = aes_util_encrypt("com.beneficiaryapp")

    token_headers = {
        "User-Agent": "okhttp/4.12.0",
        "Accept": "application/json, text/plain, */*",
        "Accept-Encoding": "gzip",
        "Content-Type": "text/plain",
        "request-agent": "mobile",
        "deviceuniqueid": device_unique_id,
        "apppackagename": app_package_name,
        "appversion": "5.1.3",
        "appos": "Android",
        "appname": "BIS",
    }

    token_resp = requests.post(
        "https://apisprod.nha.gov.in/pmjay/prodbis/configbis/bis/token/data",
        data=encrypt_token_data(did),
        headers=token_headers,
        timeout=30,
    )
    auth_token = token_resp.text.strip()

    payload = {
        "id_type": encrypt_ecb("U" if is_aadhaar else "R"),
        "state_code": encrypt_ecb(state_code),
        "aadhaar_number": encrypt_ecb(id_value) if is_aadhaar else "",
        "rationcard_number": "" if is_aadhaar else encrypt_ecb(id_value),
        "mobile_number": "",
        "abha_id": "",
        "pmjay_id": "",
        "scheme": encrypt_ecb("PMJAY"),
    }

    check_headers = {
        "User-Agent": "okhttp/4.12.0",
        "Accept": "application/json, text/plain, */*",
        "Accept-Encoding": "gzip",
        "request-agent": "mobile",
        "deviceuniqueid": device_unique_id,
        "apppackagename": app_package_name,
        "appversion": "5.1.3",
        "appos": "Android",
        "appname": "BIS",
        "authorization": f"Bearer {auth_token}",
        "content-type": "application/json; charset=UTF-8",
    }

    resp = requests.post(
        "https://apisprod.nha.gov.in/pmjay/prodbis/sourcebissearch/V2/ben/checkEligibility",
        data=json.dumps(payload),
        headers=check_headers,
        timeout=30,
    )
    raw = resp.text.replace('"', "").strip()
    decrypted = decrypt_ecb(raw)
    try:
        return json.loads(decrypted)
    except json.JSONDecodeError:
        return {"raw_response": decrypted}


def deliver_beneficiary_cards(chat_id: int, result: dict[str, Any]) -> None:
    groups = result.get("rationDetails") if isinstance(result, dict) else None
    entries: list[dict[str, Any]] = []
    if isinstance(groups, list):
        for group in groups:
            if not isinstance(group, dict):
                continue
            rc = str(group.get("rationCardNumber") or "")
            state_name = str(group.get("stateName") or "")
            beneficiaries = group.get("beneficiaryDetails")
            if isinstance(beneficiaries, list):
                for ben in beneficiaries:
                    if isinstance(ben, dict):
                        item = dict(ben)
                        item.setdefault("rationCardNumber", rc)
                        item["stateName"] = state_name
                        entries.append(item)

    if not entries:
        compact = json.dumps(result, ensure_ascii=False)
        send_message(chat_id, f"<pre>{html.escape(compact[:3900])}</pre>")
        return

    for idx, ben in enumerate(entries, start=1):
        card_json = json.dumps(
            {
                "searchStatus": result.get("searchStatus"),
                "status": result.get("status"),
                "error_code": result.get("error_code"),
                "error_desc": result.get("error_desc"),
                "stateName": ben.get("stateName"),
                "rationCardNumber": ben.get("rationCardNumber"),
                "beneficiaryName": ben.get("beneficiaryName"),
                "pmjaycardNumber": ben.get("pmjaycardNumber"),
                "abhaID": ben.get("abhaID"),
                "aadhaarlastsixdigit": ben.get("aadhaarlastsixdigit"),
                "gender": ben.get("gender"),
                "age": ben.get("age"),
                "yob": ben.get("yob"),
                "relationWithHead": ben.get("relationWithHead"),
                "isPMJAYEligibleBenefeciary": ben.get("isPMJAYEligibleBenefeciary"),
                "isPMJAYCardHolder": ben.get("isPMJAYCardHolder"),
                "address": ben.get("address"),
            },
            ensure_ascii=False,
        )

        caption = (
            f"<b>#{idx} {html.escape(str(ben.get('beneficiaryName') or 'Beneficiary'))}</b>\n"
            f"Eligibility: <b>{html.escape(str(ben.get('isPMJAYEligibleBenefeciary') or '-'))}</b> | "
            f"Card: <b>{html.escape(str(ben.get('isPMJAYCardHolder') or '-'))}</b>\n"
            f"PMJAY ID: <code>{html.escape(str(ben.get('pmjaycardNumber') or '-'))}</code>\n"
            f"ABHA ID: <code>{html.escape(str(ben.get('abhaID') or '-'))}</code>\n"
            f"Ration: <code>{html.escape(str(ben.get('rationCardNumber') or '-'))}</code>\n"
            f"State: {html.escape(str(ben.get('stateName') or '-'))}\n"
            f"<code>{html.escape(card_json[:750])}</code>"
        )

        photo_info = decode_photo(ben.get("photo"))
        if photo_info:
            data, ext = photo_info
            tg_api(
                "sendPhoto",
                payload={
                    "chat_id": str(chat_id),
                    "caption": caption[:1024],
                    "parse_mode": "HTML",
                },
                files={"photo": (f"beneficiary_{idx}.{ext}", BytesIO(data))},
            )
        else:
            send_message(chat_id, caption)


def handle_admin_command(chat_id: int, user_id: int, text: str) -> bool:
    if user_id != ADMIN_ID:
        return False
    parts = text.strip().split()
    cmd = parts[0].lower()

    if cmd == "/add" and len(parts) >= 3:
        try:
            target_id = int(parts[1])
            qty = int(parts[2])
        except ValueError:
            send_message(chat_id, "Usage: /add &lt;user_id&gt; &lt;search_quantity&gt;")
            return True
        if qty <= 0:
            send_message(chat_id, "Quantity must be greater than 0.")
            return True
        user = get_user(target_id)
        new_credits = int(user["credits"]) + qty
        update_user(target_id, credits=new_credits)
        send_message(chat_id, f"Added <b>{qty}</b> credit(s) to <code>{target_id}</code>. Total: <b>{new_credits}</b>")
        return True

    if cmd == "/deduct" and len(parts) >= 3:
        try:
            target_id = int(parts[1])
            qty = int(parts[2])
        except ValueError:
            send_message(chat_id, "Usage: /deduct &lt;user_id&gt; &lt;search_quantity&gt;")
            return True
        if qty <= 0:
            send_message(chat_id, "Quantity must be greater than 0.")
            return True
        user = get_user(target_id)
        new_credits = max(0, int(user["credits"]) - qty)
        update_user(target_id, credits=new_credits)
        send_message(chat_id, f"Deducted <b>{qty}</b> credit(s) from <code>{target_id}</code>. Remaining: <b>{new_credits}</b>")
        return True

    if cmd == "/ban" and len(parts) >= 2:
        try:
            target_id = int(parts[1])
        except ValueError:
            send_message(chat_id, "Usage: /ban &lt;user_id&gt;")
            return True
        get_user(target_id)
        update_user(target_id, banned=1)
        send_message(chat_id, f"Banned user <code>{target_id}</code>.")
        return True

    if cmd == "/unban" and len(parts) >= 2:
        try:
            target_id = int(parts[1])
        except ValueError:
            send_message(chat_id, "Usage: /unban &lt;user_id&gt;")
            return True
        get_user(target_id)
        update_user(target_id, banned=0)
        send_message(chat_id, f"Unbanned user <code>{target_id}</code>.")
        return True

    if cmd == "/all":
        users = list_users()
        if not users:
            send_message(chat_id, "No users recorded yet.")
            return True
        lines = [
            f"• <code>{u['user_id']}</code> (@{html.escape(u['username'] or '-')}) | "
            f"Credits: <b>{u['credits']}</b> | Today: <b>{u['daily_used']}/{DAILY_FREE_SEARCHES}</b> | "
            f"Banned: <b>{'YES' if u['banned'] else 'NO'}</b>"
            for u in users
        ]
        send_message(chat_id, f"<b>Bot Users ({len(users)}):</b>\n" + "\n".join(lines)[:3800])
        return True

    return False


def process_update(update: dict[str, Any]) -> None:
    if "callback_query" in update:
        cb = update["callback_query"]
        msg = cb.get("message") or {}
        chat_id = (msg.get("chat") or {}).get("id")
        message_id = msg.get("message_id")
        user_obj = cb.get("from") or {}
        user_id = user_obj.get("id")
        data = str(cb.get("data") or "")

        tg_api("answerCallbackQuery", payload={"callback_query_id": cb.get("id")})
        if not chat_id or not user_id:
            return

        user = get_user(int(user_id), str(user_obj.get("username") or ""))
        if user["banned"] and int(user_id) != ADMIN_ID:
            send_message(int(chat_id), "You are banned from using this bot.")
            return

        if data == "verify_join":
            if not is_channel_member(int(user_id)):
                send_message(int(chat_id), f"Please join <b>{html.escape(CHANNEL_TITLE)}</b> first.", reply_markup=join_keyboard())
                return
            edit_message(int(chat_id), int(message_id), "Verified! Select search mode:", reply_markup=search_type_keyboard())
            return

        if data.startswith("type:"):
            search_type = data.split(":", 1)[1]
            set_session(int(user_id), "state", search_type, "")
            edit_message(int(chat_id), int(message_id), "Select State:", reply_markup=state_keyboard(0))
            return

        if data.startswith("state_page:"):
            page = int(data.split(":", 1)[1] or "0")
            edit_message(int(chat_id), int(message_id), "Select State:", reply_markup=state_keyboard(page))
            return

        if data.startswith("state:"):
            state_code = data.split(":", 1)[1]
            session = get_session(int(user_id))
            search_type = session.get("search_type") or "aadhaar"
            set_session(int(user_id), "id_value", search_type, state_code)
            prompt = "Enter Ration Card Number:" if search_type == "ration" else "Enter Identification Number:"
            edit_message(int(chat_id), int(message_id), prompt)
        return

    msg = update.get("message")
    if not msg or not msg.get("from"):
        return

    chat_id = int(msg["chat"]["id"])
    user_id = int(msg["from"]["id"])
    username = str(msg["from"].get("username") or "")
    text = str(msg.get("text") or "").strip()
    user = get_user(user_id, username)

    if user["banned"] and user_id != ADMIN_ID:
        send_message(chat_id, "You are banned from using this bot.")
        return

    if text.startswith("/") and handle_admin_command(chat_id, user_id, text):
        return

    if user_id != ADMIN_ID and not is_channel_member(user_id):
        send_message(
            chat_id,
            f"To use this bot, join <b>{html.escape(CHANNEL_TITLE)}</b> first and verify.",
            reply_markup=join_keyboard(),
        )
        return

    if text in ("/start", "/search"):
        set_session(user_id, "type", "aadhaar", "")
        free_left = max(0, DAILY_FREE_SEARCHES - int(user["daily_used"]))
        admin_block = (
            "\n\n<b>Admin Commands:</b>\n"
            "/add &lt;user_id&gt; &lt;qty&gt;\n"
            "/deduct &lt;user_id&gt; &lt;qty&gt;\n"
            "/ban &lt;user_id&gt;\n"
            "/unban &lt;user_id&gt;\n"
            "/all"
            if user_id == ADMIN_ID
            else ""
        )
        send_message(
            chat_id,
            f"Daily Free: <b>{free_left}/{DAILY_FREE_SEARCHES}</b> | Credits: <b>{user['credits']}</b>\n"
            f"Select search type:{admin_block}",
            reply_markup=search_type_keyboard(),
        )
        return

    session = get_session(user_id)
    if session.get("step") != "id_value" or not text:
        send_message(chat_id, "Use /start to choose search type and state.", reply_markup=search_type_keyboard())
        return

    free_left = max(0, DAILY_FREE_SEARCHES - int(user["daily_used"]))
    if user_id != ADMIN_ID and free_left <= 0 and int(user["credits"]) <= 0:
        send_message(chat_id, "Daily free limit reached. Contact admin for subscription credits.")
        return

    send_message(chat_id, "Searching...")

    try:
        result = fetch_pmjay_eligibility(session["search_type"], session["state_code"], text)
        if user_id != ADMIN_ID:
            if free_left > 0:
                update_user(
                    user_id,
                    daily_used=int(user["daily_used"]) + 1,
                    total_searches=int(user["total_searches"]) + 1,
                )
            else:
                update_user(
                    user_id,
                    credits=max(0, int(user["credits"]) - 1),
                    total_searches=int(user["total_searches"]) + 1,
                )
        set_session(user_id, "type", "aadhaar", "")
        deliver_beneficiary_cards(chat_id, result)
    except Exception as exc:
        err_json = json.dumps({"error": str(exc)}, indent=2, ensure_ascii=False)
        send_message(chat_id, f"<pre>{html.escape(err_json)}</pre>")


@app.get("/")
def health() -> Any:
    return jsonify({"status": "ok"})


@app.post("/webhook")
def webhook() -> Any:
    update = request.get_json(silent=True)
    if not isinstance(update, dict):
        return jsonify({"ok": False, "error": "Invalid JSON"}), 400
    threading.Thread(target=process_update, args=(update,), daemon=True).start()
    return jsonify({"ok": True})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "10000"))
    app.run(host="0.0.0.0", port=port)

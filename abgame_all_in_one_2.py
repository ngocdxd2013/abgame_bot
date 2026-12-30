import asyncio
import logging
import os
import random
import re
import sqlite3
import string
import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from telegram import (
    Bot,
    ChatPermissions,
    Dice,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.error import BadRequest, RetryAfter, TimedOut
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# --- CẤU HÌNH LOGGING ---
logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("telegram").setLevel(logging.WARNING)
logger = logging.getLogger("abgame_all_in_one")


def clean_env(key: str, default: str = "") -> str:
    """Đọc biến môi trường và tự động bỏ dấu ngoặc kép/khoảng trắng thừa trên a-Shell."""
    val = os.getenv(key, default)
    return val.strip().strip('"').strip("'").strip()


# --- CẤU HÌNH BOT ---
BOT_TOKEN_DEFAULT = "9024400377:AAEHtHGRHsGI55wiUdaGX5UbWSINmaAVq6Q"
APPROVE_BOT_TOKEN = clean_env("APPROVE_BOT_TOKEN", "9153832453:AAGig5kzSIpvUa0X3FmSLGJfIKiWdiHQhSk")
DB_PATH = clean_env("TX_DB_PATH", "tx_room.db")
DEFAULT_CHAT_ID = int(clean_env("TX_CHAT_ID", "-1005774711829"))
ADMIN_IDS: Set[int] = {
    int(x.strip())
    for x in clean_env("TX_ADMIN_IDS", "7951688646").split(",")
    if x.strip().isdigit()
}
QR_IMAGE_PATH = clean_env("TX_QR_PATH", "qr_nap.png")
QR_ACCOUNT_NAME = clean_env("TX_QR_NAME", "VUONG THE NGOC")
MAIN_BOT_LINK = clean_env("TX_MAIN_BOT_LINK", "https://t.me/abgame_vi_bot")
ROOM_LINK = clean_env("TX_ROOM_LINK", "https://t.me/ABGameTXGruop")
CSKH_LINK = clean_env("TX_CSKH_LINK", "https://t.me/ABCZUK")
CHANNEL_LINK = clean_env("TX_CHANNEL_LINK", "https://t.me/abgamechannel")

DEFAULT_BALANCE = 100_000
ROUND_DURATION = 50
AUTO_NEXT_DELAY = 5
MIN_BET = 1_000
MIN_DEPOSIT = 10_000
MAX_DEPOSIT = 50_000_000
MIN_WITHDRAW = 50_000
MAX_BET_PER_USER = 5_000_000
MAX_BET_PER_SIDE = 50_000_000
HISTORY_LIMIT = 50

ODDS_MAIN = 1.92
ODDS_XIEN = 3.2
ODDS_BAO_ANY = 30.0
ODDS_BAO_SPECIFIC = 150.0
ODDS_SUM: Dict[int, float] = {
    4: 60.0, 17: 60.0,
    5: 30.0, 16: 30.0,
    6: 18.0, 15: 18.0,
    7: 12.0, 14: 12.0,
    8: 8.0,  13: 8.0,
    9: 7.0,  12: 7.0,
    10: 7.0, 11: 7.0,
}

SIDE_LABELS = {
    "T": "Tài", "X": "Xỉu", "C": "Chẵn", "L": "Lẻ",
    "TC": "Tài + Chẵn", "TL": "Tài + Lẻ", "XC": "Xỉu + Chẵn", "XL": "Xỉu + Lẻ",
    "B": "Bão bất kỳ",
    "A1": "Bão 1", "A2": "Bão 2", "A3": "Bão 3", "A4": "Bão 4", "A5": "Bão 5", "A6": "Bão 6",
    **{f"D{i}": f"Điểm {i}" for i in range(4, 18)},
}

NUM_BADGES = {1: "1️⃣", 2: "2️⃣", 3: "3️⃣", 4: "4️⃣", 5: "5️⃣", 6: "6️⃣"}


def clean_name(text: str) -> str:
    return re.sub(r"[`*_\[\\]", "", text or "").strip() or "Player"


def mask_id(user_id: int) -> str:
    s = str(user_id)
    return f"*****{s[-5:]}" if len(s) > 5 else s


def mask_account(acc: str) -> str:
    s = (acc or "").strip()
    if len(s) <= 4:
        return s or "Chưa cài đặt"
    return f"{s[:4]}••••{s[-2:]}"


def fmt_num(n: int) -> str:
    return f"{int(n):,}".replace(",", ".")


def random_memo() -> str:
    style = random.randint(1, 4)
    if style == 1:
        prefixes = ["ab", "tt", "gd", "dh", "pay", "tx", "kh", "nap"]
        return f"{random.choice(prefixes)}{random.randint(100000, 999999)}{random.choice(string.ascii_uppercase)}"
    if style == 2:
        return "".join(random.choices(string.ascii_uppercase + string.digits, k=random.randint(8, 12)))
    if style == 3:
        return f"ab{''.join(random.choices(string.ascii_lowercase, k=3))}{random.randint(1000, 999999)}"
    return f"{''.join(random.choices(string.ascii_lowercase, k=4))}{random.randint(10000, 999999)}"


def find_qr_image() -> Optional[str]:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        QR_IMAGE_PATH,
        "qr_nap.png", "qr_nap.PNG", "qr_nap.png.PNG",
        "qr_nap.jpg", "qr_nap.jpeg", "qr_nap.JPG",
    ]
    seen = set()
    for p in candidates:
        if not p or p in seen:
            continue
        seen.add(p)
        if os.path.exists(p):
            return p
        full_p = os.path.join(base_dir, p)
        if os.path.exists(full_p):
            return full_p
    for folder in (os.getcwd(), base_dir):
        try:
            for fname in os.listdir(folder):
                low = fname.lower()
                if "qr" in low and low.endswith((".png", ".jpg", ".jpeg", ".webp")):
                    return os.path.join(folder, fname)
        except Exception:
            pass
    return None


def parse_amount(raw: str, user_balance: int = 0) -> Optional[int]:
    s = raw.strip().lower().replace(".", "").replace(",", "")
    if s == "all":
        return user_balance if user_balance >= MIN_BET else None
    m = re.fullmatch(r"(\d+)(k)?", s)
    if not m:
        return None
    val = int(m.group(1))
    return val * 1_000 if m.group(2) else val


def normalize_side(raw: str) -> Optional[str]:
    s = raw.strip().upper()
    mapping = {
        "T": "T", "TT": "T", "TAI": "T", "TÀI": "T",
        "X": "X", "XX": "X", "XIU": "X", "XỈU": "X",
        "C": "C", "CC": "C", "CHAN": "C", "CHẴN": "C",
        "L": "L", "LL": "L", "LE": "L", "LẺ": "L",
        "TC": "TC", "TL": "TL", "XC": "XC", "XL": "XL",
        "B": "B", "BAO": "B", "BÃO": "B",
    }
    if s in mapping:
        return mapping[s]
    if re.fullmatch(r"T?A[1-6]", s):
        return s[-2:]
    if re.fullmatch(r"T?D(?:[4-9]|1[0-7])", s):
        return s[1:] if s.startswith("TD") else s
    return None


def get_odds(side: str) -> float:
    if side in ("T", "X", "C", "L"):
        return ODDS_MAIN
    if side in ("TC", "TL", "XC", "XL"):
        return ODDS_XIEN
    if side == "B":
        return ODDS_BAO_ANY
    if side.startswith("A"):
        return ODDS_BAO_SPECIFIC
    if side.startswith("D"):
        return ODDS_SUM.get(int(side[1:]), 7.0)
    return 0.0


def is_admin(user_id: int) -> bool:
    return not ADMIN_IDS or user_id in ADMIN_IDS


def calc_vip(total_bet: int) -> Tuple[int, str, int, int]:
    tiers = [
        (0, "Mầm", 0),
        (1, "Chồi", 100_000),
        (2, "Lá", 500_000),
        (3, "Hoa", 2_000_000),
        (4, "Quả", 5_000_000),
        (5, "Rồng", 10_000_000),
    ]
    pts = total_bet // 10_000
    cur_lvl, cur_name = 0, "Mầm"
    for lvl, name, req in tiers:
        if total_bet >= req:
            cur_lvl, cur_name = lvl, name
    next_thresholds = [10, 50, 200, 500, 1000, 5000]
    next_pts = next_thresholds[min(cur_lvl, len(next_thresholds) - 1)]
    return cur_lvl, cur_name, pts, next_pts


async def safe_answer(query, text: str = "", show_alert: bool = False) -> None:
    try:
        await query.answer(text=text, show_alert=show_alert)
    except BadRequest:
        pass


# --- CƠ SỞ DỮ LIỆU SQLITE ---
class Database:
    def __init__(self, path: str) -> None:
        self.conn = sqlite3.connect(path, check_same_thread=False, timeout=10.0)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self.conn:
            self.conn.execute("PRAGMA journal_mode=WAL;")
            self.conn.execute("PRAGMA busy_timeout=5000;")
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS wallets (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    balance INTEGER NOT NULL DEFAULT 100000,
                    last_sign INTEGER NOT NULL DEFAULT 0,
                    last_deposit INTEGER NOT NULL DEFAULT 0,
                    total_won INTEGER NOT NULL DEFAULT 0,
                    total_bet INTEGER NOT NULL DEFAULT 0,
                    total_deposit INTEGER NOT NULL DEFAULT 0,
                    total_withdraw INTEGER NOT NULL DEFAULT 0,
                    withdraw_method TEXT NOT NULL DEFAULT 'BANK',
                    withdraw_account TEXT NOT NULL DEFAULT '',
                    referrer_id INTEGER
                )
                """
            )
            existing_cols = {
                row["name"] for row in self.conn.execute("PRAGMA table_info(wallets)").fetchall()
            }
            migrations = {
                "username": "TEXT",
                "balance": "INTEGER NOT NULL DEFAULT 100000",
                "last_sign": "INTEGER NOT NULL DEFAULT 0",
                "last_deposit": "INTEGER NOT NULL DEFAULT 0",
                "total_won": "INTEGER NOT NULL DEFAULT 0",
                "total_bet": "INTEGER NOT NULL DEFAULT 0",
                "total_deposit": "INTEGER NOT NULL DEFAULT 0",
                "total_withdraw": "INTEGER NOT NULL DEFAULT 0",
                "withdraw_method": "TEXT NOT NULL DEFAULT 'BANK'",
                "withdraw_account": "TEXT NOT NULL DEFAULT ''",
                "referrer_id": "INTEGER",
            }
            for col, ddl in migrations.items():
                if col not in existing_cols:
                    self.conn.execute(f"ALTER TABLE wallets ADD COLUMN {col} {ddl}")

            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    delta INTEGER NOT NULL,
                    balance_after INTEGER NOT NULL,
                    note TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS room_meta (
                    chat_id INTEGER PRIMARY KEY,
                    round_seq INTEGER NOT NULL DEFAULT 141821,
                    jackpot INTEGER NOT NULL DEFAULT 320820
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pending_bets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    username TEXT NOT NULL,
                    side TEXT NOT NULL,
                    amount INTEGER NOT NULL,
                    tx_code TEXT NOT NULL
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rounds (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL,
                    round_no INTEGER NOT NULL,
                    d1 INTEGER NOT NULL,
                    d2 INTEGER NOT NULL,
                    d3 INTEGER NOT NULL,
                    total INTEGER NOT NULL,
                    tx_outcome TEXT NOT NULL,
                    cl_outcome TEXT NOT NULL,
                    is_bao INTEGER NOT NULL DEFAULT 0,
                    total_win INTEGER NOT NULL DEFAULT 0,
                    total_loss INTEGER NOT NULL DEFAULT 0,
                    jackpot_after INTEGER NOT NULL DEFAULT 0,
                    created_at INTEGER NOT NULL
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS deposit_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    username TEXT NOT NULL,
                    amount INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    created_at INTEGER NOT NULL,
                    reviewed_by INTEGER
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS withdraw_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    username TEXT NOT NULL,
                    method TEXT NOT NULL,
                    account TEXT NOT NULL,
                    amount INTEGER NOT NULL,
                    fee INTEGER NOT NULL,
                    receive_amount INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    created_at INTEGER NOT NULL,
                    reviewed_by INTEGER
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS gift_codes (
                    code TEXT PRIMARY KEY,
                    amount INTEGER NOT NULL,
                    used_by INTEGER,
                    used_at INTEGER
                )
                """
            )

    def add_ledger(self, user_id: int, kind: str, delta: int, balance_after: int, note: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO ledger (user_id, kind, delta, balance_after, note, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, kind, delta, balance_after, note, int(time.time())),
            )

    def recent_ledger(self, user_id: int, limit: int = 10) -> List[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM ledger WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()

    def ensure_user(self, user_id: int, username: str, referrer_id: Optional[int] = None) -> sqlite3.Row:
        name = clean_name(username)
        existed = self.get_user(user_id)
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO wallets (user_id, username, balance, referrer_id)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET username = excluded.username
                """,
                (user_id, name, DEFAULT_BALANCE, referrer_id if referrer_id != user_id else None),
            )
        if not existed:
            self.add_ledger(user_id, "INIT", DEFAULT_BALANCE, DEFAULT_BALANCE, "Khởi tạo ví")
        return self.get_user(user_id)

    def count_referrals(self, user_id: int) -> int:
        row = self.conn.execute("SELECT COUNT(*) AS c FROM wallets WHERE referrer_id = ?", (user_id,)).fetchone()
        return int(row["c"]) if row else 0

    def get_user(self, user_id: int) -> Optional[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM wallets WHERE user_id = ?", (user_id,)).fetchone()

    def set_withdraw_account(self, user_id: int, method: str, account: str) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE wallets SET withdraw_method = ?, withdraw_account = ? WHERE user_id = ?",
                (method.upper(), clean_name(account), user_id),
            )

    def ensure_room(self, chat_id: int) -> sqlite3.Row:
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO room_meta (chat_id) VALUES (?)", (chat_id,))
        return self.conn.execute("SELECT * FROM room_meta WHERE chat_id = ?", (chat_id,)).fetchone()

    def next_round_no(self, chat_id: int) -> Tuple[int, int]:
        meta = self.ensure_room(chat_id)
        no = meta["round_seq"] + 1
        with self.conn:
            self.conn.execute("UPDATE room_meta SET round_seq = ? WHERE chat_id = ?", (no, chat_id))
        return no, meta["jackpot"]

    def update_jackpot(self, chat_id: int, delta: int, reset_to: Optional[int] = None) -> int:
        self.ensure_room(chat_id)
        with self.conn:
            if reset_to is not None:
                self.conn.execute("UPDATE room_meta SET jackpot = ? WHERE chat_id = ?", (reset_to, chat_id))
            else:
                self.conn.execute(
                    "UPDATE room_meta SET jackpot = MAX(0, jackpot + ?) WHERE chat_id = ?",
                    (delta, chat_id),
                )
        return self.ensure_room(chat_id)["jackpot"]

    def adjust_balance(self, user_id: int, delta: int, bet_delta: int = 0, win_delta: int = 0, kind: str = "GAME", note: str = "") -> int:
        with self.conn:
            self.conn.execute(
                """
                UPDATE wallets
                SET balance = balance + ?,
                    total_bet = total_bet + ?,
                    total_won = total_won + ?
                WHERE user_id = ?
                """,
                (delta, bet_delta, win_delta, user_id),
            )
        bal = self.get_user(user_id)["balance"]
        if delta != 0:
            self.add_ledger(user_id, kind, delta, bal, note or kind)
        return bal

    def add_pending_bet(self, chat_id: int, user_id: int, username: str, side: str, amount: int, tx_code: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO pending_bets (chat_id, user_id, username, side, amount, tx_code) VALUES (?, ?, ?, ?, ?, ?)",
                (chat_id, user_id, username, side, amount, tx_code),
            )

    def clear_pending_bets(self, chat_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM pending_bets WHERE chat_id = ?", (chat_id,))

    def refund_all_pending_bets(self) -> int:
        rows = self.conn.execute("SELECT * FROM pending_bets").fetchall()
        if not rows:
            return 0
        with self.conn:
            for r in rows:
                self.conn.execute("UPDATE wallets SET balance = balance + ? WHERE user_id = ?", (r["amount"], r["user_id"]))
            self.conn.execute("DELETE FROM pending_bets")
        return len(rows)

    def save_round(
        self, chat_id: int, round_no: int, dice: List[int], total: int,
        tx: str, cl: str, is_bao: bool, total_win: int, total_loss: int, jackpot_after: int
    ) -> None:
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO rounds (
                    chat_id, round_no, d1, d2, d3, total, tx_outcome, cl_outcome,
                    is_bao, total_win, total_loss, jackpot_after, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chat_id, round_no, dice[0], dice[1], dice[2], total,
                    tx, cl, int(is_bao), total_win, total_loss, jackpot_after, int(time.time()),
                ),
            )

    def recent_rounds(self, chat_id: int, limit: int = HISTORY_LIMIT) -> List[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM rounds WHERE chat_id = ? ORDER BY id DESC LIMIT ?", (chat_id, limit)).fetchall()

    def top_wallets(self, col: str, limit: int = 10) -> List[sqlite3.Row]:
        valid_cols = {"balance", "total_bet", "total_won", "total_deposit", "total_withdraw"}
        order_col = col if col in valid_cols else "total_bet"
        return self.conn.execute(
            f"SELECT user_id, username, {order_col} AS val FROM wallets ORDER BY {order_col} DESC LIMIT ?",
            (limit,),
        ).fetchall()

    def create_deposit_request(self, user_id: int, username: str, amount: int) -> int:
        with self.conn:
            self.ensure_user(user_id, username)
            cur = self.conn.execute(
                "INSERT INTO deposit_requests (user_id, username, amount, status, created_at) VALUES (?, ?, ?, 'PENDING', ?)",
                (user_id, clean_name(username), amount, int(time.time())),
            )
            return int(cur.lastrowid)

    def get_deposit_request(self, req_id: int) -> Optional[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM deposit_requests WHERE id = ?", (req_id,)).fetchone()

    def list_pending_deposits(self, limit: int = 20) -> List[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM deposit_requests WHERE status = 'PENDING' ORDER BY id ASC LIMIT ?", (limit,)).fetchall()

    def resolve_deposit_request(self, req_id: int, approve: bool, admin_id: int) -> Optional[sqlite3.Row]:
        row = self.get_deposit_request(req_id)
        if not row or row["status"] != "PENDING":
            return None
        new_status = "APPROVED" if approve else "REJECTED"
        with self.conn:
            self.conn.execute("UPDATE deposit_requests SET status = ?, reviewed_by = ? WHERE id = ?", (new_status, admin_id, req_id))
            if approve:
                self.ensure_user(row["user_id"], row["username"])
                bonus = int(row["amount"] * 0.02)
                self.conn.execute(
                    "UPDATE wallets SET balance = balance + ?, total_deposit = total_deposit + ?, last_deposit = ? WHERE user_id = ?",
                    (row["amount"] + bonus, row["amount"], int(time.time()), row["user_id"]),
                )
        if approve:
            bal = self.get_user(row["user_id"])["balance"]
            self.add_ledger(row["user_id"], "DEPOSIT", row["amount"] + int(row["amount"] * 0.02), bal, f"Nạp #{req_id}")
        return self.get_deposit_request(req_id)

    def create_withdraw_request(self, user_id: int, username: str, method: str, account: str, amount: int) -> Tuple[Optional[int], str]:
        row = self.ensure_user(user_id, username)
        if row["balance"] < amount:
            return None, "INSUFFICIENT"
        fee = max(1, int(round(amount * 0.01)))
        receive_amount = max(0, amount - fee)
        with self.conn:
            self.conn.execute("UPDATE wallets SET balance = balance - ? WHERE user_id = ?", (amount, user_id))
            cur = self.conn.execute(
                """
                INSERT INTO withdraw_requests (
                    user_id, username, method, account, amount, fee, receive_amount, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)
                """,
                (user_id, clean_name(username), method, account, amount, fee, receive_amount, int(time.time())),
            )
            req_id = int(cur.lastrowid)
        bal = self.get_user(user_id)["balance"]
        self.add_ledger(user_id, "WITHDRAW_HOLD", -amount, bal, f"Tạm giữ rút #{req_id}")
        return req_id, "OK"

    def get_withdraw_request(self, req_id: int) -> Optional[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM withdraw_requests WHERE id = ?", (req_id,)).fetchone()

    def resolve_withdraw_request(self, req_id: int, approve: bool, admin_id: int) -> Optional[sqlite3.Row]:
        row = self.get_withdraw_request(req_id)
        if not row or row["status"] != "PENDING":
            return None
        new_status = "APPROVED" if approve else "REJECTED"
        with self.conn:
            self.conn.execute("UPDATE withdraw_requests SET status = ?, reviewed_by = ? WHERE id = ?", (new_status, admin_id, req_id))
            if approve:
                self.conn.execute("UPDATE wallets SET total_withdraw = total_withdraw + ? WHERE user_id = ?", (row["amount"], row["user_id"]))
            else:
                self.conn.execute("UPDATE wallets SET balance = balance + ? WHERE user_id = ?", (row["amount"], row["user_id"]))
        bal = self.get_user(row["user_id"])["balance"]
        if not approve:
            self.add_ledger(row["user_id"], "WITHDRAW_REFUND", row["amount"], bal, f"Hoàn rút #{req_id}")
        return self.get_withdraw_request(req_id)

    def create_gift_code(self, code: str, amount: int) -> None:
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO gift_codes (code, amount, used_by, used_at) VALUES (?, ?, NULL, NULL)", (code.strip().upper(), amount))

    def redeem_gift_code(self, code: str, user_id: int, username: str) -> Tuple[str, int]:
        c = code.strip().upper()
        row = self.conn.execute("SELECT * FROM gift_codes WHERE code = ?", (c,)).fetchone()
        if not row:
            return "NOT_FOUND", 0
        if row["used_by"] is not None:
            return "USED", 0
        with self.conn:
            self.ensure_user(user_id, username)
            self.conn.execute("UPDATE gift_codes SET used_by = ?, used_at = ? WHERE code = ?", (user_id, int(time.time()), c))
            self.conn.execute("UPDATE wallets SET balance = balance + ? WHERE user_id = ?", (row["amount"], user_id))
        bal = self.get_user(user_id)["balance"]
        self.add_ledger(user_id, "GIFT_CODE", row["amount"], bal, f"Code {c}")
        return "OK", int(row["amount"])

    def close(self) -> None:
        self.conn.close()


@dataclass
class BetEntry:
    user_id: int
    username: str
    side: str
    amount: int
    odds: float
    tx_code: str


@dataclass
class RoomState:
    chat_id: int
    phase: str = "IDLE"
    round_no: int = 0
    ends_at: float = 0.0
    auto_loop: bool = False
    bets: List[BetEntry] = field(default_factory=list)
    task: Optional[asyncio.Task] = None


db = Database(DB_PATH)
rooms: Dict[int, RoomState] = {}
room_locks: Dict[int, asyncio.Lock] = {}
forced_next_outcome: Dict[int, str] = {}
bot_paused: Dict[int, bool] = {}


def get_lock(chat_id: int) -> asyncio.Lock:
    if chat_id not in room_locks:
        room_locks[chat_id] = asyncio.Lock()
    return room_locks[chat_id]


def is_bot_paused(chat_id: int) -> bool:
    return bool(bot_paused.get(chat_id, False))


def method_label(method: str) -> str:
    m = (method or "BANK").upper()
    if m == "MOMO":
        return "🌸 Ví MoMo"
    if m == "ZALOPAY":
        return "💙 Ví ZaloPay"
    return "💳 Ngân hàng"


def open_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("💰 Nạp tiền", callback_data="ui_deposit"),
            InlineKeyboardButton("🪙 Rút tiền", callback_data="ui_withdraw"),
        ]
    ])


def result_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("📊 Bảng kết quả", callback_data="ui_history")]])


def withdraw_menu_kb() -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton("51.000", callback_data="wd_amt:51000"),
            InlineKeyboardButton("100.000", callback_data="wd_amt:100000"),
            InlineKeyboardButton("200.000", callback_data="wd_amt:200000"),
        ],
        [
            InlineKeyboardButton("300.000", callback_data="wd_amt:300000"),
            InlineKeyboardButton("500.000", callback_data="wd_amt:500000"),
            InlineKeyboardButton("1.000.000", callback_data="wd_amt:1000000"),
        ],
        [
            InlineKeyboardButton("2.000.000", callback_data="wd_amt:2000000"),
            InlineKeyboardButton("3.000.000", callback_data="wd_amt:3000000"),
            InlineKeyboardButton("5.000.000", callback_data="wd_amt:5000000"),
        ],
        [InlineKeyboardButton("🧧 Rút tất cả", callback_data="wd_amt:all")],
        [InlineKeyboardButton("💹 Biến động số dư", callback_data="ui_ledger")],
        [
            InlineKeyboardButton("💳 Ngân hàng", callback_data="wd_m:BANK"),
            InlineKeyboardButton("🌸 MoMo", callback_data="wd_m:MOMO"),
            InlineKeyboardButton("💙 ZaloPay", callback_data="wd_m:ZALOPAY"),
        ],
        [
            InlineKeyboardButton("⬅️ < Rút", callback_data="ui_withdraw"),
            InlineKeyboardButton("👤 Tài khoản", callback_data="ui_account"),
        ],
    ]
    return InlineKeyboardMarkup(rows)


def main_reply_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("🎮 Game"), KeyboardButton("👤 Tài khoản")],
            [KeyboardButton("💰 Nạp"), KeyboardButton("🪙 Rút")],
            [KeyboardButton("🌸 Giới thiệu bạn bè"), KeyboardButton("🏆 BXH")],
            [KeyboardButton("💎 VIP"), KeyboardButton("🔍 Lệnh")],
        ],
        resize_keyboard=True,
    )


def game_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎲 Tài Xỉu", url=ROOM_LINK),
            InlineKeyboardButton("🃏 Baccarat", callback_data="gm_soon"),
        ],
        [
            InlineKeyboardButton("👥 Nhóm chơi", url=ROOM_LINK),
            InlineKeyboardButton("🕵️ Chơi riêng", callback_data="gm_soon"),
        ],
        [
            InlineKeyboardButton("🎲 Xúc xắc đơn", callback_data="gm_soon"),
            InlineKeyboardButton("⚔️ Solo", callback_data="gm_soon"),
        ],
        [InlineKeyboardButton("🎟️ Gói thẻ", callback_data="ui_code")],
        [
            InlineKeyboardButton("🎰 Slot PG", callback_data="gm_soon"),
            InlineKeyboardButton("⚡ Slot JILI", callback_data="gm_soon"),
        ],
        [
            InlineKeyboardButton("🎁 Điểm danh", callback_data="ui_sign"),
            InlineKeyboardButton("💹 Biến động", callback_data="ui_ledger"),
        ],
        [InlineKeyboardButton("👩‍💻 Liên hệ CSKH", url=CSKH_LINK)],
    ])


def account_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("💰 Nạp", callback_data="ui_deposit"),
            InlineKeyboardButton("🪙 Rút", callback_data="ui_withdraw"),
        ],
        [
            InlineKeyboardButton("🎁 Đổi mã", callback_data="ui_code"),
            InlineKeyboardButton("🎟️ Mua mã", callback_data="gm_soon"),
        ],
        [InlineKeyboardButton("🏆 Nhận thưởng giải ABGAME", callback_data="ui_bxh_rewards")],
        [
            InlineKeyboardButton("🎡 Vòng quay", callback_data="gm_soon"),
            InlineKeyboardButton("💹 Biến động", callback_data="ui_ledger"),
        ],
        [
            InlineKeyboardButton("🎁 Thẻ tuần", callback_data="gm_soon"),
            InlineKeyboardButton("🎁 Thẻ tháng", callback_data="gm_soon"),
        ],
        [
            InlineKeyboardButton("🚀 Nạp cược nhật", callback_data="gm_soon"),
            InlineKeyboardButton("📅 Điểm danh", callback_data="ui_sign"),
        ],
        [
            InlineKeyboardButton("💸 Hoàn cược", callback_data="gm_soon"),
            InlineKeyboardButton("🔔 Nhiệm vụ ngày", callback_data="gm_soon"),
        ],
        [InlineKeyboardButton("👩‍💻 Liên hệ CSKH", url=CSKH_LINK)],
    ])


def ref_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🎯 Nhận thưởng mốc", callback_data="gm_soon")],
        [InlineKeyboardButton("🎲 Nhận thưởng cược", callback_data="gm_soon")],
        [InlineKeyboardButton("💰 Nhận thưởng nạp bạn", callback_data="gm_soon")],
        [InlineKeyboardButton("📢 Chia sẻ", url=ROOM_LINK)],
    ])


def bxh_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎲 BXH cược", callback_data="bxh_tab:bet"),
            InlineKeyboardButton("💰 BXH nạp", callback_data="bxh_tab:dep"),
        ],
        [
            InlineKeyboardButton("🪙 BXH rút", callback_data="bxh_tab:wd"),
            InlineKeyboardButton("💬 Chat BXH", callback_data="gm_soon"),
        ],
        [
            InlineKeyboardButton("🏆 Nhận thưởng BXH", callback_data="ui_bxh_rewards"),
            InlineKeyboardButton("🎁 Nhận thưởng nạp", callback_data="gm_soon"),
        ],
    ])


def vip_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔄 Đổi hết", callback_data="ui_ledger"),
            InlineKeyboardButton("🎁 Nhận thưởng lên hạng", callback_data="gm_soon"),
        ],
        [
            InlineKeyboardButton("📖 Luật đổi", callback_data="ui_help"),
            InlineKeyboardButton("✨ Làm mới", callback_data="ui_vip"),
        ],
    ])


def format_dots(rows: List[sqlite3.Row], count: int = 10) -> str:
    chron = list(reversed(rows[:count]))
    if not chron:
        return "⚪⚪⚪⚪⚪⚪⚪⚪⚪⚪"
    tx_dots = "".join("👹" if r["is_bao"] else ("🔴" if r["tx_outcome"] == "T" else "🔵") for r in chron)
    cl_dots = "".join("⚪" if r["cl_outcome"] == "C" else "⚫" for r in chron)
    return f"{tx_dots}\n{cl_dots}"


async def safe_send(context: ContextTypes.DEFAULT_TYPE, chat_id: int, text: str, reply_markup=None, parse_mode: str = "HTML") -> None:
    for attempt in range(3):
        try:
            await context.bot.send_message(chat_id=chat_id, text=text, reply_markup=reply_markup, parse_mode=parse_mode)
            return
        except RetryAfter as e:
            await asyncio.sleep(float(e.retry_after) + 0.5)
        except TimedOut:
            await asyncio.sleep(1.5 * (attempt + 1))
        except BadRequest as e:
            logger.error("BadRequest gửi tới %s: %s", chat_id, e)
            return


async def set_group_locked(context: ContextTypes.DEFAULT_TYPE, chat_id: int, locked: bool) -> None:
    try:
        perms = ChatPermissions(
            can_send_messages=not locked,
            can_send_audios=not locked,
            can_send_documents=not locked,
            can_send_photos=not locked,
            can_send_videos=not locked,
            can_send_video_notes=not locked,
            can_send_voice_notes=not locked,
            can_send_polls=not locked,
            can_send_other_messages=not locked,
            can_add_web_page_previews=not locked,
        )
        await context.bot.set_chat_permissions(chat_id=chat_id, permissions=perms)
    except BadRequest as e:
        logger.warning("Không khóa/mở được chat %s: %s", chat_id, e)


def _generate_forced_dice(spec: str, current_vals: List[int]) -> List[int]:
    s = (spec or "").strip().upper()
    parts = set(s.replace("+", ""))
    need_bao = "B" in parts
    need_t = "T" in parts
    need_x = "X" in parts
    need_c = "C" in parts
    need_l = "L" in parts

    if need_bao:
        v = random.randint(1, 6)
        return [v, v, v]

    def ok(vals: List[int]) -> bool:
        tot = sum(vals)
        if len(set(vals)) == 1:
            return False
        if need_t and tot < 11:
            return False
        if need_x and tot > 10:
            return False
        if need_c and tot % 2 != 0:
            return False
        if need_l and tot % 2 == 0:
            return False
        return True

    if ok(current_vals):
        return current_vals

    for _ in range(300):
        cand = [random.randint(1, 6) for _ in range(3)]
        if ok(cand):
            return cand
    return current_vals


async def roll_three_dice(context: ContextTypes.DEFAULT_TYPE, chat_id: int) -> Tuple[List[int], int, str, str, bool]:
    vals: List[int] = []
    for _ in range(3):
        msg = await context.bot.send_dice(chat_id=chat_id, emoji=Dice.DICE)
        vals.append(msg.dice.value)
        await asyncio.sleep(0.45)
    await asyncio.sleep(3.2)

    target = forced_next_outcome.pop(chat_id, None)
    if target:
        vals = _generate_forced_dice(target, vals)

    total = sum(vals)
    is_bao = len(set(vals)) == 1
    tx = "B" if is_bao else ("T" if total >= 11 else "X")
    cl = "C" if total % 2 == 0 else "L"
    return vals, total, tx, cl, is_bao


def eval_bet(side: str, dice: List[int], total: int, tx: str, cl: str, is_bao: bool) -> bool:
    if side == "B":
        return is_bao
    if side.startswith("A"):
        return is_bao and dice[0] == int(side[1])
    if side.startswith("D"):
        return total == int(side[1:])
    if side in ("T", "X"):
        return not is_bao and side == tx
    if side in ("C", "L"):
        return side == cl
    if side == "TC":
        return not is_bao and tx == "T" and cl == "C"
    if side == "TL":
        return not is_bao and tx == "T" and cl == "L"
    if side == "XC":
        return not is_bao and tx == "X" and cl == "C"
    if side == "XL":
        return not is_bao and tx == "X" and cl == "L"
    return False


def format_open_card(round_no: int) -> str:
    return (
        f"👍 Bắt đầu nhận cược • Phiên <b>#{round_no}</b>\n"
        f"💰 Min {fmt_num(MIN_BET)} · Max/ng {fmt_num(MAX_BET_PER_USER)} · Max/cửa {fmt_num(MAX_BET_PER_SIDE)}\n\n"
        "🔥 <b>CỬA CƯỢC</b>\n"
        "🔴 Tài <code>T</code> | 🔵 Xỉu <code>X</code>\n"
        "⚪️ Chẵn <code>C</code> | ⚫️ Lẻ <code>L</code>\n"
        "🎯 Xiên: <code>TL</code> · <code>TC</code> · <code>XL</code> · <code>XC</code>\n"
        "🐉 Bão: <code>A1–A6</code>\n"
        "💕 Tổng điểm: <code>D4–D17</code>\n"
        "🥷 Ẩn danh: <code>TT</code> · <code>XX</code> · <code>CC</code> · <code>LL</code> · <code>TA1–TA6</code> · <code>TD4–TD17</code>\n\n"
        "✅ <b>Cách cược</b>\n"
        "<code>T 5.000</code> · <code>TL 5.000</code> · <code>A5 5.000</code> · <code>D12 5.000</code>\n\n"
        "💡 /sd Số dư · /bxh BXH · /bxhn Nạp · /bxhr Rút · /help Luật"
    )


async def run_round_lifecycle(context: ContextTypes.DEFAULT_TYPE, chat_id: int) -> None:
    try:
        while True:
            if is_bot_paused(chat_id):
                return
            async with get_lock(chat_id):
                room = rooms.setdefault(chat_id, RoomState(chat_id=chat_id))
                round_no, _ = db.next_round_no(chat_id)
                room.phase = "OPEN"
                room.round_no = round_no
                room.ends_at = time.time() + ROUND_DURATION
                room.bets.clear()
                db.clear_pending_bets(chat_id)

            await safe_send(context, chat_id, format_open_card(round_no), reply_markup=open_kb())

            for cp in (40, 20, 10):
                if cp >= ROUND_DURATION:
                    continue
                room = rooms.get(chat_id)
                if not room or room.phase != "OPEN" or is_bot_paused(chat_id):
                    return
                delay = (room.ends_at - cp) - time.time()
                if delay > 0:
                    await asyncio.sleep(delay)
                room = rooms.get(chat_id)
                if room and room.phase == "OPEN" and not is_bot_paused(chat_id):
                    await safe_send(context, chat_id, f"⏳ <b>Còn {cp} giây</b>\n└ Nhanh tay đặt cược!" if cp > 10 else f"⏳ <b>Còn {cp} giây</b>\n└ Còn ít giây — đặt nhanh!")

            room = rooms.get(chat_id)
            if room and room.ends_at > time.time():
                await asyncio.sleep(room.ends_at - time.time())

            if is_bot_paused(chat_id):
                return

            async with get_lock(chat_id):
                room = rooms.get(chat_id)
                if not room or room.phase != "OPEN":
                    return
                room.phase = "LOCKED"
                bets = list(room.bets)
                room.bets.clear()
                db.clear_pending_bets(chat_id)

            side_totals: Dict[str, int] = {}
            for b in bets:
                key = SIDE_LABELS[b.side] if b.side in ("T", "X", "C", "L") else "Khác"
                side_totals[key] = side_totals.get(key, 0) + b.amount

            summary_lines = [
                f"{emoji} {label}  <b>{fmt_num(side_totals[label])}</b>"
                for label, emoji in [("Tài", "🔴"), ("Xỉu", "🔵"), ("Chẵn", "⚪"), ("Lẻ", "⚫"), ("Khác", "🎯")]
                if label in side_totals
            ]
            summary_text = "\n".join(summary_lines) if summary_lines else "<i>Phiên này chưa có cược</i>"

            await safe_send(
                context,
                chat_id,
                f"<b>ABGAME | Mở thưởng</b>\n"
                f"🔒 Phiên <b>#{round_no} — Đã chốt</b>\n\n"
                f"<b>Tổng cược phiên này</b>\n{summary_text}\n\n"
                "🎲 Ngừng nhận cược, chuẩn bị đổ xúc xắc!\n\n"
                f"⚙️ Phiên <b>#{round_no} — Đang đổ xúc xắc......</b>",
            )

            await set_group_locked(context, chat_id, True)
            try:
                dice, total, tx, cl, is_bao = await roll_three_dice(context, chat_id)
            finally:
                await set_group_locked(context, chat_id, False)

            vol = sum(b.amount for b in bets)
            cong_hu = max(0, int(vol * 0.001)) if vol > 0 else 0
            jackpot = db.update_jackpot(chat_id, cong_hu)

            total_win = 0
            total_loss = 0
            for bet in bets:
                if eval_bet(bet.side, dice, total, tx, cl, is_bao):
                    payout = int(bet.amount * bet.odds)
                    profit = payout - bet.amount
                    total_win += payout
                    db.adjust_balance(bet.user_id, payout, win_delta=profit, kind="WIN", note=f"Thắng #{round_no}")
                else:
                    total_loss += bet.amount

            if is_bao and bets:
                winners = [b for b in bets if b.side == "B" or b.side == f"A{dice[0]}"]
                if winners:
                    share = jackpot // len(winners)
                    for w in winners:
                        db.adjust_balance(w.user_id, share, win_delta=share, kind="JACKPOT", note=f"Nổ hũ #{round_no}")
                    jackpot = db.update_jackpot(chat_id, 0, reset_to=250_000)

            db.save_round(chat_id, round_no, dice, total, tx, cl, is_bao, total_win, total_loss, jackpot)
            dots = format_dots(db.recent_rounds(chat_id, 10), 10)
            tx_label = "👹 Bão" if is_bao else ("Tài" if tx == "T" else "Xỉu")
            cl_label = "Chẵn" if cl == "C" else "Lẻ"

            result_card = (
                f"🎉 <b>Kết quả phiên #{round_no}</b>\n\n"
                f"🎲 {NUM_BADGES[dice[0]]}\n"
                f"🎲 {NUM_BADGES[dice[1]]}\n"
                f"🎲 {NUM_BADGES[dice[2]]}\n"
                f"🧮 Tổng điểm: <b>({total})</b>\n"
                f"{'🔴' if tx == 'T' else ('🔵' if tx == 'X' else '👹')} Tài/Xỉu: <b>{tx_label}</b>\n"
                f"{'⚪' if cl == 'C' else '⚫'} Chẵn/Lẻ: <b>{cl_label}</b>\n\n"
                f"💰 Tổng thắng: <b>{fmt_num(total_win)}</b>\n"
                f"📉 Tổng thua: <b>{fmt_num(total_loss)}</b>\n"
                f"🎁 Cộng hũ: <b>+{fmt_num(cong_hu)}</b>\n"
                f"🏺 Hũ hiện tại: <b>{fmt_num(jackpot)}</b>\n\n"
                f"📊 <b>10 phiên gần nhất</b>\n{dots}"
            )
            await safe_send(context, chat_id, result_card, reply_markup=result_kb())

            room = rooms.get(chat_id)
            if not (room and room.auto_loop) or is_bot_paused(chat_id):
                break
            await asyncio.sleep(AUTO_NEXT_DELAY)
    except asyncio.CancelledError:
        pass
    finally:
        async with get_lock(chat_id):
            room = rooms.get(chat_id)
            if room:
                room.phase = "IDLE"
                room.task = None


# --- HANDLERS ---
async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat.type != "private":
        return
    u = update.effective_user
    ref_id = None
    if context.args and context.args[0].startswith("ref_"):
        raw = context.args[0][4:]
        if raw.isdigit() and int(raw) != u.id:
            ref_id = int(raw)
    db.ensure_user(u.id, u.username or u.first_name or str(u.id), referrer_id=ref_id)

    bot_token_cur = (context.bot.token or "").strip()
    game_token_cur = clean_env("BOT_TOKEN", BOT_TOKEN_DEFAULT)
    if bot_token_cur == game_token_cur:
        bot_uname = f"@{context.bot.username}" if context.bot.username else "bot mở thưởng"
        await update.message.reply_text(
            f"Mình là bot mở thưởng <b>{bot_uname}</b> (chỉ xử lý cược &amp; mở thưởng trong nhóm).\n\n"
            f"Nạp / cộng tiền hãy dùng bot chính:\n👉 {MAIN_BOT_LINK}\n\n"
            f"Nhóm chơi:\n"
            f"• <b>AB</b> | 🎲🎲🎲 Câu lạc bộ Tài Xỉu: {ROOM_LINK}\n"
            f"• <b>AB</b> · 🎲 X1 viên: {ROOM_LINK}\n"
            f"• <b>AB</b> | 🐟🦐🦀 Bầu Cua Tôm Cá: {ROOM_LINK}\n"
            f"• <b>AB</b> 🟡🔴🔵 Baccarat Xúc Xắc: {ROOM_LINK}\n"
            f"• <b>AB</b> | 🔴🔵 Baccarat Hòa hoàn: {ROOM_LINK}\n\n"
            f"Kênh tin: {CHANNEL_LINK}",
            parse_mode="HTML",
            disable_web_page_preview=False,
        )
        return

    await update.message.reply_text(
        "🎲 <b>AB Ví · Sảnh game sẵn sàng!</b>\n"
        "• Chọn nút bên dưới để vào Game, Tài khoản, Nạp/Rút, Giới thiệu, BXH, VIP, Lệnh.",
        parse_mode="HTML",
        reply_markup=main_reply_kb(),
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id if update.effective_user else 0
    admin_section = ""
    if ADMIN_IDS and uid in ADMIN_IDS:
        admin_section = (
            "\n\n<b>Admin (chỉ bạn thấy):</b>\n"
            "• <code>/bot off|on|status</code> · <code>/setcau C|L|T|X|B|TC|TL|XC|XL|off</code>"
        )
    await update.message.reply_text(
        "📖 <b>HƯỚNG DẪN LỆNH</b>\n\n"
        "<b>Lệnh trong nhóm:</b>\n"
        "• /sd — Xem số dư\n"
        "• /bxh • /bxhn • /bxhr — BXH Cược / Nạp / Rút\n"
        "• /cau • /lichsu — Bảng kết quả\n"
        "• Cược: <code>T 5000</code>, <code>X 5000</code>, <code>C 5000</code>, <code>L 5000</code> (x1.92)\n"
        "• Xiên: <code>TC</code>, <code>TL</code>, <code>XC</code>, <code>XL</code> (x3.2)\n"
        "• Bão: <code>B</code> (x30) | <code>A1–A6</code> (x150)\n"
        "• Tổng điểm: <code>D4–D17</code> (x7–x60)\n\n"
        "<b>Lệnh chat riêng (Bot ví):</b>\n"
        "• /start • /sd • /sign • /nap &lt;số tiền&gt; • /rut &lt;số tiền|all&gt;\n"
        "• /settk BANK|MOMO|ZALOPAY &lt;TK&gt; • /code &lt;mã&gt;"
        + admin_section,
        parse_mode="HTML",
    )


async def bot_toggle_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or update.effective_chat.type != "private":
        return
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ Chỉ Admin mới được bật/tắt bot!")
        return

    chat_id = DEFAULT_CHAT_ID
    action = (context.args[0].strip().lower() if context.args else "status")

    if action in ("off", "stop", "tat", "tắt", "pause"):
        bot_paused[chat_id] = True
        async with get_lock(chat_id):
            room = rooms.get(chat_id)
            if room:
                room.auto_loop = False
                if room.task and not room.task.done():
                    room.task.cancel()
                room.phase = "IDLE"
        refunded = db.refund_all_pending_bets()
        await set_group_locked(context, chat_id, False)
        extra = f"\n💸 Đã hoàn <b>{refunded}</b> vé treo." if refunded else ""
        await update.message.reply_text(f"🔴 Đã <b>TẮT BOT</b> cho phòng <code>{chat_id}</code>.{extra}", parse_mode="HTML")
        return

    if action in ("on", "start", "mo", "mở", "resume"):
        bot_paused[chat_id] = False
        await update.message.reply_text(f"🟢 Đã <b>BẬT BOT</b> cho phòng <code>{chat_id}</code>.\nDùng <code>/auto on</code> nếu muốn chạy tự động.", parse_mode="HTML")
        return

    paused = is_bot_paused(chat_id)
    room = rooms.get(chat_id)
    phase = room.phase if room else "IDLE"
    auto = room.auto_loop if room else False
    await update.message.reply_text(
        f"🤖 Trạng thái bot phòng <code>{chat_id}</code>: <b>{'TẮT 🔴' if paused else 'BẬT 🟢'}</b>\n"
        f"• Phiên: <code>{phase}</code> · Auto: <code>{auto}</code>\n"
        "Dùng: <code>/bot off</code> | <code>/bot on</code> | <code>/bot status</code>",
        parse_mode="HTML",
    )


async def open_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ Chỉ Admin mới được mở phiên!")
        return
    chat_id = update.effective_chat.id
    if is_bot_paused(chat_id):
        await update.message.reply_text("🔴 Bot phòng đang tắt. Vào chat riêng với bot ví gõ <code>/bot on</code> để bật lại.", parse_mode="HTML")
        return
    async with get_lock(chat_id):
        room = rooms.setdefault(chat_id, RoomState(chat_id=chat_id))
        if room.phase != "IDLE":
            remain = max(0, int(room.ends_at - time.time()))
            await update.message.reply_text(f"Phiên #{room.round_no} đang chạy (~{remain}s).")
            return
        room.task = asyncio.create_task(run_round_lifecycle(context, chat_id))


async def stop_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ Chỉ Admin mới được tắt phiên!")
        return
    chat_id = DEFAULT_CHAT_ID if update.effective_chat.type == "private" else update.effective_chat.id
    async with get_lock(chat_id):
        room = rooms.get(chat_id)
        if not room:
            await update.message.reply_text("Phòng hiện không chạy phiên nào.")
            return
        room.auto_loop = False
        if room.task and not room.task.done():
            room.task.cancel()
        room.phase = "IDLE"
    await set_group_locked(context, chat_id, False)
    await update.message.reply_text("🛑 Đã dừng phiên và tắt Auto Room.")


async def setcau_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id) or update.effective_chat.type != "private":
        return
    valid = {"T", "X", "C", "L", "B", "TC", "TL", "XC", "XL", "CT", "LT", "CX", "LX"}
    if not context.args:
        cur = forced_next_outcome.get(DEFAULT_CHAT_ID, "Tự nhiên")
        await update.message.reply_text(
            f"🕵️ Cầu ẩn danh hiện tại: <b>{cur}</b>\n"
            "Dùng: <code>/setcau C</code> (Chẵn) · <code>/setcau L</code> (Lẻ)\n"
            "• Tài/Xỉu/Bão: <code>T</code> · <code>X</code> · <code>B</code>\n"
            "• Xiên: <code>TC</code> · <code>TL</code> · <code>XC</code> · <code>XL</code>\n"
            "• Tắt: <code>/setcau off</code>",
            parse_mode="HTML",
        )
        return
    mode = context.args[0].strip().upper().replace("+", "")
    if mode in ("OFF", "NONE", "HUY"):
        forced_next_outcome.pop(DEFAULT_CHAT_ID, None)
        await update.message.reply_text("🕵️ Đã tắt chỉnh cầu ẩn danh (về ngẫu nhiên).")
        return
    if mode not in valid:
        await update.message.reply_text("Chỉ hỗ trợ: <code>C</code>, <code>L</code>, <code>T</code>, <code>X</code>, <code>B</code>, <code>TC</code>, <code>TL</code>, <code>XC</code>, <code>XL</code>, <code>off</code>", parse_mode="HTML")
        return
    forced_next_outcome[DEFAULT_CHAT_ID] = mode
    await update.message.reply_text(f"🕵️ Đã đặt cầu ẩn danh phiên tới: <b>{mode}</b> (không thông báo lên nhóm).", parse_mode="HTML")


async def taocode_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id) or update.effective_chat.type != "private":
        return
    if not context.args:
        await update.message.reply_text("Dùng: <code>/taocode 50000</code> hoặc <code>/taocode 50000 ABGM-1234</code>", parse_mode="HTML")
        return
    amt = parse_amount(context.args[0])
    if not amt or amt <= 0:
        await update.message.reply_text("Số tiền không hợp lệ.")
        return
    code = context.args[1].upper() if len(context.args) >= 2 else f"ABGM-{uuid.uuid4().hex[:6].upper()}-{uuid.uuid4().hex[:6].upper()}"
    db.create_gift_code(code, amt)
    await update.message.reply_text(f"🎟️ Đã tạo mã code thành công!\n• Mã: <code>{code}</code>\n• Giá trị: <b>{fmt_num(amt)}</b>\n• Lệnh đổi: <code>/code {code}</code>", parse_mode="HTML")


async def code_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("🎁 <b>Đổi mã</b>\nGõ: <code>/code [mã đổi]</code>\n👉 VD: <code>/code ABGM-ABCD12-EF3456</code>", parse_mode="HTML")
        return
    u = update.effective_user
    uname = clean_name(u.username or u.first_name or str(u.id))
    status, amt = db.redeem_gift_code(context.args[0], u.id, uname)
    if status == "NOT_FOUND":
        await update.message.reply_text("⚠️ Mã code không tồn tại. Kiểm tra lại nhé.")
    elif status == "USED":
        await update.message.reply_text("🔥 Mã này người khác đổi rồi. Lấy mã khác.")
    else:
        bal = db.get_user(u.id)["balance"]
        await update.message.reply_text(f"✅ Đổi mã thành công! Nhận <b>+{fmt_num(amt)}</b>.\n💰 Số dư hiện tại: <b>{fmt_num(bal)}</b>", parse_mode="HTML")


async def settk_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    u = update.effective_user
    db.ensure_user(u.id, u.username or u.first_name or str(u.id))
    if len(context.args) < 2:
        await update.message.reply_text(
            "💳 <b>Cài đặt tài khoản nhận rút</b>\n• <code>/settk BANK MB Bank · 0353123418</code>\n• <code>/settk MOMO 0901234567</code>\n• <code>/settk ZALOPAY 0901234567</code>",
            parse_mode="HTML",
        )
        return
    method = context.args[0].strip().upper()
    if method not in ("BANK", "MOMO", "ZALOPAY"):
        await update.message.reply_text("Chỉ hỗ trợ <code>BANK</code>, <code>MOMO</code> hoặc <code>ZALOPAY</code>.", parse_mode="HTML")
        return
    acc = " ".join(context.args[1:]).strip()
    db.set_withdraw_account(u.id, method, acc)
    await update.message.reply_text(f"✅ Đã lưu tài khoản nhận rút:\n• Kênh: <b>{method_label(method)}</b>\n• Tài khoản: <code>{acc}</code>", parse_mode="HTML")


async def auto_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Chỉ admin mới bật/tắt auto room.")
        return
    chat_id = DEFAULT_CHAT_ID if update.effective_chat.type == "private" else update.effective_chat.id
    mode = context.args[0].lower() if context.args else "toggle"
    if mode in ("on", "1", "true") and is_bot_paused(chat_id):
        await update.message.reply_text("🔴 Bot phòng đang tắt. Vào chat riêng với bot ví gõ <code>/bot on</code> để bật lại.", parse_mode="HTML")
        return
    async with get_lock(chat_id):
        room = rooms.setdefault(chat_id, RoomState(chat_id=chat_id))
        room.auto_loop = True if mode == "on" else (False if mode == "off" else not room.auto_loop)
        enabled = room.auto_loop
        if enabled and room.phase == "IDLE":
            room.task = asyncio.create_task(run_round_lifecycle(context, chat_id))
    await safe_send(context, chat_id, f"⚙️ Auto Room: <b>{'BẬT' if enabled else 'TẮT'}</b>")


async def send_account_card(update: Update, user_id: int, username: str) -> None:
    row = db.ensure_user(user_id, username)
    lvl, lvl_name, pts, next_pts = calc_vip(row["total_bet"])
    acc_line = f"{method_label(row['withdraw_method'])} · <code>{mask_account(row['withdraw_account'])}</code>" if row["withdraw_account"] else "<i>Chưa cài đặt (/settk)</i>"
    await update.message.reply_text(
        f"🆔 ID: <code>{user_id}</code>\n"
        f"🎮 Ví AB: <b>{fmt_num(row['balance'])}</b>\n"
        f"💎 VIP: <b>VIP {lvl} · {lvl_name}</b> ({pts}/{next_pts} điểm)\n"
        f"💳 TK rút: {acc_line}\n\n"
        f"💰 <b>Thống kê</b>\n"
        f"🎲 Cược hôm nay: <b>{fmt_num(row['total_bet'])}</b>\n"
        f"🏆 Tổng thắng: <b>{fmt_num(row['total_won'])}</b>\n"
        f"💰 Tổng nạp: <b>{fmt_num(row['total_deposit'])}</b>\n"
        f"🪙 Tổng rút: <b>{fmt_num(row['total_withdraw'])}</b>\n\n"
        "🎁 <i>Nạp lần đầu tặng 5% · Hoàn thành vòng cược là rút được</i>",
        reply_markup=account_menu_kb(),
        parse_mode="HTML",
    )


async def send_ref_card(update: Update, context: ContextTypes.DEFAULT_TYPE, user_id: int, username: str) -> None:
    row = db.ensure_user(user_id, username)
    bot_uname = (context.bot.username or "").strip()
    ref_link = f"https://t.me/{bot_uname}?start=ref_{user_id}" if bot_uname else ROOM_LINK
    cnt = db.count_referrals(user_id)
    await update.message.reply_text(
        f"🌸 <b>Giới thiệu bạn bè</b>\n"
        f"🆔 ID: <code>{user_id}</code>\n"
        f"💰 Ví AB: <b>{fmt_num(row['balance'])}</b>\n\n"
        f"🔗 Link mời riêng của bạn:\n<code>{ref_link}</code>\n\n"
        f"📜 <b>Thể lệ thưởng</b>\n"
        f"• Bạn bè vào link của bạn, nạp đủ 100.000, cược đủ 500.000 → Mỗi người thưởng 20.000\n"
        f"• Thưởng cược bạn bè: 0,3% tiền cược\n"
        f"• Thưởng nạp bạn bè: thêm 0,03%\n\n"
        f"📊 <b>Số liệu của bạn</b>\n"
        f"• Số người mời: <b>{cnt}</b>",
        reply_markup=ref_menu_kb(),
        parse_mode="HTML",
    )


async def send_vip_card(update: Update, user_id: int, username: str) -> None:
    row = db.ensure_user(user_id, username)
    lvl, lvl_name, pts, next_pts = calc_vip(row["total_bet"])
    await update.message.reply_text(
        f"💎 <b>VIP</b>\n"
        f"🆔 ID: <code>{user_id}</code>\n"
        f"💰 Ví AB: <b>{fmt_num(row['balance'])}</b>\n\n"
        f"🌱 Hạng hiện tại: <b>VIP{lvl} · {lvl_name}</b>\n"
        f"🎲 Tiến độ lên hạng: <b>{pts} / {next_pts} điểm</b>\n"
        f"🎁 Thưởng lên hạng: VIP1 (10.000) · VIP2 (20.000) · VIP3 (50.000) · VIP4 (200.000) · VIP5 (500.000)",
        reply_markup=vip_menu_kb(),
        parse_mode="HTML",
    )


async def place_bet_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    chat_id = update.effective_chat.id
    user = update.effective_user
    uname = clean_name(user.username or user.first_name or str(user.id))

    if update.effective_chat.type != "private" and not is_admin(user.id):
        room_now = rooms.get(chat_id)
        if room_now and room_now.phase == "LOCKED":
            try:
                await update.message.delete()
            except Exception:
                pass
            return

    text = (update.message.text or "").strip()

    if update.effective_chat.type == "private":
        if text == "🎮 Game":
            await update.message.reply_text(
                "🎮 <b>Chọn game</b>\n🎁 Nạp đầu +5% · Nạp tiếp +2%\n👇 Chọn game bên dưới và vào chơi ngay!",
                reply_markup=game_menu_kb(),
                parse_mode="HTML",
            )
            return
        if text == "👤 Tài khoản":
            await send_account_card(update, user.id, uname)
            return
        if text == "💰 Nạp":
            await update.message.reply_text(
                f"💰 <b>Nạp tiền</b>\nDùng lệnh: <code>/nap 50000</code>\n(Tối thiểu {fmt_num(MIN_DEPOSIT)} • Tối đa {fmt_num(MAX_DEPOSIT)})",
                parse_mode="HTML",
            )
            return
        if text in ("🪙 Rút", "Rút"):
            await rut_cmd(update, context)
            return
        if text == "🌸 Giới thiệu bạn bè":
            await send_ref_card(update, context, user.id, uname)
            return
        if text == "🏆 BXH":
            await bxh_cmd(update, context)
            return
        if text == "💎 VIP":
            await send_vip_card(update, user.id, uname)
            return
        if text == "🔍 Lệnh":
            await help_cmd(update, context)
            return

    m = re.fullmatch(r"([A-Za-zÀ-ỹ]+\d{0,2})\s+(all|[\d.,kK]+)", text, flags=re.IGNORECASE)
    if not m:
        return

    side = normalize_side(m.group(1))
    if not side:
        return

    if update.effective_chat.type != "private" and is_bot_paused(chat_id):
        await update.message.reply_text("🔴 Bot phòng đang tạm tắt.")
        return

    row = db.ensure_user(user.id, uname)
    bal = row["balance"]
    amount = parse_amount(m.group(2), bal)
    if amount is None:
        return

    async with get_lock(chat_id):
        room = rooms.get(chat_id)
        if not room or room.phase != "OPEN":
            await update.message.reply_text("⏳ Phiên này đã chốt, đợi phiên sau.")
            return
        if amount < MIN_BET or amount > MAX_BET_PER_USER:
            await update.message.reply_text(f"Mức cược hợp lệ: {fmt_num(MIN_BET)} – {fmt_num(MAX_BET_PER_USER)}.")
            return
        if bal < amount:
            await update.message.reply_text(f"Số dư không đủ ({fmt_num(bal)}). Dùng /nap hoặc /sign.")
            return

        odds = get_odds(side)
        potential_win = int(amount * odds)
        tx_code = "BMY" + uuid.uuid4().hex[:10].upper()

        db.adjust_balance(user.id, -amount, bet_delta=amount, kind="BET", note=f"Cược {side} #{room.round_no}")
        room.bets.append(BetEntry(user.id, uname, side, amount, odds, tx_code))
        db.add_pending_bet(chat_id, user.id, uname, side, amount, tx_code)
        round_no = room.round_no

    odds_str = f"x{int(odds)}" if odds.is_integer() else f"x{odds}"
    emoji = "🔴" if side == "T" else ("🔵" if side == "X" else ("⚪" if side == "C" else ("⚫" if side == "L" else "🎯")))

    await update.message.reply_text(
        f"<b>ABGAME | Mở thưởng</b>\n"
        f"🎉 Đặt thành công — Phiên <b>#{round_no}</b>\n\n"
        f"🆔 ID: <code>{mask_id(user.id)}</code>\n"
        f"{emoji} <b>{SIDE_LABELS[side]} • {fmt_num(amount)}</b>\n"
        f"💲 Tỷ lệ <b>{odds_str}</b> • Thắng <b>{fmt_num(potential_win)}</b>\n\n"
        f"🧾 Mã: <code>{tx_code}</code>",
        parse_mode="HTML",
    )


async def sd_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    u = update.effective_user
    row = db.ensure_user(u.id, u.username or u.first_name or str(u.id))
    await update.message.reply_text(
        f"💰 <b>Số dư ({mask_id(u.id)}):</b> {fmt_num(row['balance'])}\n"
        f"📊 Tổng cược: {fmt_num(row['total_bet'])} | Tổng thắng: {fmt_num(row['total_won'])}",
        parse_mode="HTML",
    )


async def sign_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    u = update.effective_user
    row = db.ensure_user(u.id, u.username or u.first_name or str(u.id))
    now = int(time.time())
    if now - row["last_sign"] < 86400:
        await update.message.reply_text("Hôm nay bạn đã điểm danh rồi. Quay lại sau 24h nhé!")
        return
    bonus = 20_000
    with db.conn:
        db.conn.execute("UPDATE wallets SET balance = balance + ?, last_sign = ? WHERE user_id = ?", (bonus, now, u.id))
    bal = db.get_user(u.id)["balance"]
    db.add_ledger(u.id, "SIGN", bonus, bal, "Điểm danh ngày")
    await update.message.reply_text(f"🎁 Điểm danh thành công! Nhận <b>+{fmt_num(bonus)}</b>.\n💰 Số dư: <b>{fmt_num(bal)}</b>", parse_mode="HTML")


async def nap_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    u = update.effective_user
    uname = clean_name(u.username or u.first_name or str(u.id))
    amt = parse_amount(context.args[0]) if context.args else None
    if not amt or amt < MIN_DEPOSIT or amt > MAX_DEPOSIT:
        await update.message.reply_text(f"Dùng: <code>/nap 50000</code> (từ {fmt_num(MIN_DEPOSIT)} đến {fmt_num(MAX_DEPOSIT)})", parse_mode="HTML")
        return

    req_id = db.create_deposit_request(u.id, uname, amt)
    memo = random_memo()
    caption = (
        f"📲 <b>QUÉT MÃ QR ĐỂ NẠP TIỀN #{req_id}</b>\n"
        f"👤 Chủ TK: <b>{QR_ACCOUNT_NAME}</b>\n"
        f"💰 Số tiền: <b>{fmt_num(amt)}</b>\n"
        f"📝 Nội dung CK: <code>{memo}</code>\n\n"
        "Sau khi chuyển khoản xong, vui lòng chờ Admin duyệt!"
    )

    qr_path = find_qr_image()
    if qr_path:
        with open(qr_path, "rb") as photo:
            await update.message.reply_photo(photo=photo, caption=caption, parse_mode="HTML")
    else:
        await update.message.reply_text(caption + f"\n\n<i>(Chưa tìm thấy file ảnh QR <code>{QR_IMAGE_PATH}</code>)</i>", parse_mode="HTML")

    admin_kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Duyệt", callback_data=f"dep_ok:{req_id}"),
            InlineKeyboardButton("❌ Từ chối", callback_data=f"dep_no:{req_id}"),
        ]
    ])
    admin_msg = (
        f"📥 <b>YÊU CẦU NẠP TIỀN #{req_id}</b>\n"
        f"👤 Người chơi: <b>{uname}</b> (<code>{u.id}</code>)\n"
        f"💰 Số tiền: <b>{fmt_num(amt)}</b>\n"
        f"📝 Nội dung CK: <code>{memo}</code>"
    )
    sender_bot = Bot(token=APPROVE_BOT_TOKEN) if APPROVE_BOT_TOKEN else context.bot
    for admin_id in ADMIN_IDS:
        try:
            await sender_bot.send_message(chat_id=admin_id, text=admin_msg, reply_markup=admin_kb, parse_mode="HTML")
        except Exception as e:
            logger.error("Không gửi được yêu cầu nạp tới admin %s: %s", admin_id, e)


async def pending_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Chỉ Admin mới dùng được lệnh này.")
        return
    rows = db.list_pending_deposits(20)
    if not rows:
        await update.message.reply_text("✅ Hiện không có đơn nạp nào đang chờ duyệt.")
        return
    for r in rows:
        kb = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("✅ Duyệt", callback_data=f"dep_ok:{r['id']}"),
                InlineKeyboardButton("❌ Từ chối", callback_data=f"dep_no:{r['id']}"),
            ]
        ])
        await update.message.reply_text(
            f"📥 <b>ĐƠN CHỜ DUYỆT #{r['id']}</b>\n👤 <b>{r['username']}</b> (<code>{r['user_id']}</code>)\n💰 Số tiền: <b>{fmt_num(r['amount'])}</b>",
            reply_markup=kb,
            parse_mode="HTML",
        )


async def submit_withdraw(context: ContextTypes.DEFAULT_TYPE, user_id: int, username: str, amount: int) -> Tuple[bool, str]:
    row = db.ensure_user(user_id, username)
    acc = (row["withdraw_account"] or "").strip()
    method = (row["withdraw_method"] or "BANK").upper()
    if not acc:
        return False, (
            "⚠️ Bạn chưa cài tài khoản nhận rút!\n"
            "• <code>/settk BANK MB Bank · 0353123418</code>\n"
            "• <code>/settk MOMO 0901234567</code>\n"
            "• <code>/settk ZALOPAY 0901234567</code>"
        )
    if amount < MIN_WITHDRAW:
        return False, f"⚠️ Rút tối thiểu <b>{fmt_num(MIN_WITHDRAW)}</b>."
    if row["balance"] < amount:
        return False, f"⚠️ Số dư không đủ (hiện có <b>{fmt_num(row['balance'])}</b>)."

    req_id, status = db.create_withdraw_request(user_id, username, method, acc, amount)
    if status != "OK" or req_id is None:
        return False, "⚠️ Không thể tạo lệnh rút."

    req_row = db.get_withdraw_request(req_id)
    bal_after = db.get_user(user_id)["balance"]
    admin_kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Duyệt rút", callback_data=f"wd_ok:{req_id}"),
            InlineKeyboardButton("❌ Từ chối", callback_data=f"wd_no:{req_id}"),
        ]
    ])
    admin_msg = (
        f"📤 <b>YÊU CẦU RÚT TIỀN #{req_id}</b>\n"
        f"👤 Người chơi: <b>{clean_name(username)}</b> (<code>{user_id}</code>)\n"
        f"💳 Kênh: <b>{method_label(method)}</b>\n"
        f"🏦 Tài khoản nhận: <code>{acc}</code>\n"
        f"💰 Số tiền rút: <b>{fmt_num(amount)}</b>\n"
        f"📉 Phí 1%: <b>{fmt_num(req_row['fee'])}</b>\n"
        f"💵 Thực nhận: <b>{fmt_num(req_row['receive_amount'])}</b>"
    )
    sender_bot = Bot(token=APPROVE_BOT_TOKEN) if APPROVE_BOT_TOKEN else context.bot
    for admin_id in ADMIN_IDS:
        try:
            await sender_bot.send_message(chat_id=admin_id, text=admin_msg, reply_markup=admin_kb, parse_mode="HTML")
        except Exception as e:
            logger.error("Không gửi được yêu cầu rút tới admin %s: %s", admin_id, e)

    return True, (
        f"⏳ Đã gửi yêu cầu rút <b>#{req_id}</b> chờ Admin duyệt!\n"
        f"🏦 Nhận tại: {method_label(method)} · <code>{mask_account(acc)}</code>\n"
        f"💰 Rút: <b>{fmt_num(amount)}</b> (Thực nhận: <b>{fmt_num(req_row['receive_amount'])}</b>)\n"
        f"💳 Số dư tạm giữ: <b>{fmt_num(bal_after)}</b>"
    )


async def rut_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    u = update.effective_user
    uname = clean_name(u.username or u.first_name or str(u.id))
    row = db.ensure_user(u.id, uname)
    if not context.args:
        acc_text = f"{method_label(row['withdraw_method'])} · <code>{mask_account(row['withdraw_account'])}</code>" if row["withdraw_account"] else "<i>Chưa cài đặt — dùng /settk</i>"
        await update.message.reply_text(
            f"🪙 <b>Rút tiền</b>\n\n"
            f"🆔 ID: <code>{u.id}</code>\n"
            f"🎮 Ví AB: <b>{fmt_num(row['balance'])}</b>\n\n"
            f"Tài khoản nhận: {acc_text}\n\n"
            f"💡 <b>Cách rút tiền</b>\n"
            f"✍️ Gõ lệnh: <code>/rut số tiền</code> · Rút hết: <code>/rut all</code>\n"
            f"💳 Phí rút <b>1%</b> (Ngân hàng / MoMo / ZaloPay)",
            reply_markup=withdraw_menu_kb(),
            parse_mode="HTML",
        )
        return
    amt = parse_amount(context.args[0], row["balance"])
    if not amt or amt <= 0:
        await update.message.reply_text("Dùng: <code>/rut 100000</code> hoặc <code>/rut all</code>", parse_mode="HTML")
        return
    _, msg = await submit_withdraw(context, u.id, uname, amt)
    await update.message.reply_text(msg, parse_mode="HTML")


async def history_text(chat_id: int) -> str:
    rows = db.recent_rounds(chat_id, HISTORY_LIMIT)
    if not rows:
        return "Chưa có lịch sử phiên nào."
    chron = list(reversed(rows))
    tx_str = "".join("B" if r["is_bao"] else r["tx_outcome"] for r in chron)
    cl_str = "".join(r["cl_outcome"] for r in chron)
    return f"📊 <b>Bảng kết quả ({len(rows)} phiên gần nhất)</b>\nT/X/B: <code>{tx_str}</code>\nC/L  : <code>{cl_str}</code>"


async def history_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(await history_text(update.effective_chat.id), parse_mode="HTML")


def build_bxh_text(col: str, title: str) -> str:
    rows = db.top_wallets(col, 10)
    lines = [
        f"🏆 <b>Bảng xếp hạng</b>\n",
        "1️⃣ Chọn bảng xếp hạng",
        "• BXH cược · BXH nạp · BXH rút · Chat BXH\n",
        title,
    ] + [f"{i+1}. <code>{mask_id(r['user_id'])}</code> ({r['username']}) — <b>{fmt_num(r['val'])}</b>" for i, r in enumerate(rows)]
    return "\n".join(lines)


async def bxh_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    cmd = (update.message.text or "").split()[0].lower()
    if cmd.startswith("/bxhn"):
        col, title = "total_deposit", "💰 <b>BXH nạp</b>"
    elif cmd.startswith("/bxhr"):
        col, title = "total_withdraw", "🪙 <b>BXH rút</b>"
    else:
        col, title = "total_bet", "🎲 <b>BXH cược</b>"
    await update.message.reply_text(build_bxh_text(col, title), reply_markup=bxh_menu_kb(), parse_mode="HTML")


async def cb_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    data = q.data or ""

    if data.startswith("dep_ok:") or data.startswith("dep_no:"):
        if not is_admin(q.from_user.id):
            await safe_answer(q, "Chỉ Admin mới có quyền duyệt nạp!", show_alert=True)
            return
        approve = data.startswith("dep_ok:")
        req_id = int(data.split(":", 1)[1])
        resolved = db.resolve_deposit_request(req_id, approve, q.from_user.id)
        if not resolved:
            await safe_answer(q, "Yêu cầu này đã được xử lý trước đó.", show_alert=True)
            return
        await safe_answer(q, "Đã duyệt nạp!" if approve else "Đã từ chối nạp!")
        bal_after = db.get_user(resolved["user_id"])["balance"]
        bonus = int(resolved["amount"] * 0.02)
        status_text = "✅ <b>ĐÃ DUYỆT</b>" if approve else "❌ <b>ĐÃ TỪ CHỐI</b>"
        balance_line = f"\n💳 Số dư sau duyệt: <b>{fmt_num(bal_after)}</b>" if approve else ""
        try:
            await q.edit_message_text(
                f"📥 <b>YÊU CẦU NẠP TIỀN #{req_id}</b>\n👤 Người chơi: <b>{resolved['username']}</b> (<code>{resolved['user_id']}</code>)\n💰 Số tiền: <b>{fmt_num(resolved['amount'])}</b>\nTrạng thái: {status_text} (bởi <code>{q.from_user.id}</code>){balance_line}",
                parse_mode="HTML",
            )
        except BadRequest:
            pass
        if approve and DEFAULT_CHAT_ID:
            group_msg = (
                f"🎁 <b>Nạp thành công</b>\n\n"
                f"🆔 Player: <code>{mask_id(resolved['user_id'])}</code>\n"
                f"💰 Nạp: <b>{fmt_num(resolved['amount'])}</b>\n"
                f"🎁 Thưởng 2%: <b>+{fmt_num(bonus)}</b>\n"
                f"💎 Nạp đầu trong ngày từ 100.000, tặng 1 gói thẻ.\n\nChúc bạn may mắn!"
            )
            game_tok = clean_env("BOT_TOKEN", BOT_TOKEN_DEFAULT)
            try:
                await Bot(token=game_tok).send_message(chat_id=DEFAULT_CHAT_ID, text=group_msg, parse_mode="HTML")
            except Exception as e:
                logger.warning("Không gửi được thông báo nạp lên nhóm %s: %s", DEFAULT_CHAT_ID, e)
        notify_text = (
            f"✅ Yêu cầu nạp <b>#{req_id}</b> đã được duyệt!\n💰 Cộng: <b>+{fmt_num(resolved['amount'])}</b> (Thưởng 2%: +{fmt_num(bonus)})\n💳 Số dư hiện tại: <b>{fmt_num(bal_after)}</b>\n🎲 Vào phòng Tài Xỉu AB: {ROOM_LINK}"
            if approve else f"❌ Yêu cầu nạp <b>#{req_id}</b> ({fmt_num(resolved['amount'])}) đã bị từ chối.\n💳 Số dư hiện tại: <b>{fmt_num(bal_after)}</b>"
        )
        play_kb = InlineKeyboardMarkup([[InlineKeyboardButton("🎲 Vào phòng TX AB", url=ROOM_LINK)]]) if approve and ROOM_LINK else None
        for tok in [context.bot.token, APPROVE_BOT_TOKEN]:
            if not tok:
                continue
            try:
                await Bot(token=tok).send_message(chat_id=resolved["user_id"], text=notify_text, reply_markup=play_kb, parse_mode="HTML")
                break
            except Exception as e:
                logger.warning("Không gửi được thông báo cho %s: %s", resolved["user_id"], e)
        return

    if data.startswith("wd_ok:") or data.startswith("wd_no:"):
        if not is_admin(q.from_user.id):
            await safe_answer(q, "Chỉ Admin mới có quyền duyệt rút!", show_alert=True)
            return
        approve = data.startswith("wd_ok:")
        req_id = int(data.split(":", 1)[1])
        resolved = db.resolve_withdraw_request(req_id, approve, q.from_user.id)
        if not resolved:
            await safe_answer(q, "Đơn rút này đã được xử lý trước đó.", show_alert=True)
            return
        await safe_answer(q, "Đã duyệt rút!" if approve else "Đã từ chối & hoàn tiền!")
        bal_after = db.get_user(resolved["user_id"])["balance"]
        status_text = "✅ <b>ĐÃ DUYỆT RÚT</b>" if approve else "❌ <b>TỪ CHỐI (ĐÃ HOÀN TIỀN)</b>"
        try:
            await q.edit_message_text(
                f"📤 <b>YÊU CẦU RÚT TIỀN #{req_id}</b>\n👤 Người chơi: <b>{resolved['username']}</b> (<code>{resolved['user_id']}</code>)\n💳 Kênh: <b>{method_label(resolved['method'])}</b> · <code>{resolved['account']}</code>\n💰 Rút: <b>{fmt_num(resolved['amount'])}</b> (Thực nhận: <b>{fmt_num(resolved['receive_amount'])}</b>)\nTrạng thái: {status_text} (bởi <code>{q.from_user.id}</code>)",
                parse_mode="HTML",
            )
        except BadRequest:
            pass
        if approve and DEFAULT_CHAT_ID:
            group_wd_msg = (
                f"🪙 <b>Rút tiền thành công</b>\n\n"
                f"🆔 Player: <code>{mask_id(resolved['user_id'])}</code>\n"
                f"💳 Kênh: <b>{method_label(resolved['method'])}</b>\n"
                f"💰 Rút: <b>{fmt_num(resolved['amount'])}</b>\n"
                f"💵 Thực nhận: <b>{fmt_num(resolved['receive_amount'])}</b>\n\nChúc bạn may mắn!"
            )
            game_tok = clean_env("BOT_TOKEN", BOT_TOKEN_DEFAULT)
            try:
                await Bot(token=game_tok).send_message(chat_id=DEFAULT_CHAT_ID, text=group_wd_msg, parse_mode="HTML")
            except Exception as e:
                logger.warning("Không gửi được thông báo rút lên nhóm %s: %s", DEFAULT_CHAT_ID, e)
        notify_text = (
            f"✅ Yêu cầu rút <b>#{req_id}</b> đã được duyệt!\n💵 Thực nhận: <b>{fmt_num(resolved['receive_amount'])}</b> qua {method_label(resolved['method'])}\n💳 Số dư hiện tại: <b>{fmt_num(bal_after)}</b>"
            if approve else f"❌ Yêu cầu rút <b>#{req_id}</b> ({fmt_num(resolved['amount'])}) bị từ chối và đã hoàn tiền.\n💳 Số dư hiện tại: <b>{fmt_num(bal_after)}</b>"
        )
        for tok in [context.bot.token, APPROVE_BOT_TOKEN]:
            if not tok:
                continue
            try:
                await Bot(token=tok).send_message(chat_id=resolved["user_id"], text=notify_text, parse_mode="HTML")
                break
            except Exception as e:
                logger.warning("Không gửi được thông báo rút cho %s: %s", resolved["user_id"], e)
        return

    if data.startswith("wd_m:"):
        method = data.split(":", 1)[1]
        u = q.from_user
        db.ensure_user(u.id, u.username or u.first_name or str(u.id))
        cur_acc = db.get_user(u.id)["withdraw_account"] or ""
        db.set_withdraw_account(u.id, method, cur_acc)
        await safe_answer(q, f"Đã chọn {method_label(method)}")
        await q.message.reply_text(f"Đã chọn <b>{method_label(method)}</b>.\nGõ: <code>/settk {method} số_tài_khoản_hoặc_sđt</code>", parse_mode="HTML")
        return

    if data.startswith("wd_amt:"):
        raw = data.split(":", 1)[1]
        u = q.from_user
        uname = clean_name(u.username or u.first_name or str(u.id))
        row = db.ensure_user(u.id, uname)
        amt = row["balance"] if raw == "all" else int(raw)
        ok, msg = await submit_withdraw(context, u.id, uname, amt)
        await safe_answer(q, "Đã gửi yêu cầu rút!" if ok else "Không thể rút", show_alert=not ok)
        await q.message.reply_text(msg, parse_mode="HTML")
        return

    if data.startswith("bxh_tab:"):
        tab = data.split(":", 1)[1]
        await safe_answer(q)
        if tab == "dep":
            txt = build_bxh_text("total_deposit", "💰 <b>BXH nạp</b>")
        elif tab == "wd":
            txt = build_bxh_text("total_withdraw", "🪙 <b>BXH rút</b>")
        else:
            txt = build_bxh_text("total_bet", "🎲 <b>BXH cược</b>")
        await q.message.reply_text(txt, reply_markup=bxh_menu_kb(), parse_mode="HTML")
        return

    await safe_answer(q)
    u = q.from_user
    uname = clean_name(u.username or u.first_name or str(u.id))

    if data == "ui_history":
        await q.message.reply_text(await history_text(q.message.chat_id), parse_mode="HTML")
    elif data == "ui_deposit":
        await q.message.reply_text(f"💰 <b>Nạp tiền</b>\nDùng: <code>/nap 50000</code> (từ {fmt_num(MIN_DEPOSIT)} đến {fmt_num(MAX_DEPOSIT)})", parse_mode="HTML")
    elif data == "ui_withdraw":
        row = db.ensure_user(u.id, uname)
        acc_text = f"{method_label(row['withdraw_method'])} · <code>{mask_account(row['withdraw_account'])}</code>" if row["withdraw_account"] else "<i>Chưa cài đặt — dùng /settk</i>"
        await q.message.reply_text(
            f"🪙 <b>Rút tiền</b>\n🆔 ID: <code>{u.id}</code>\n🎮 Ví AB: <b>{fmt_num(row['balance'])}</b>\nTài khoản nhận: {acc_text}",
            reply_markup=withdraw_menu_kb(),
            parse_mode="HTML",
        )
    elif data == "ui_account":
        await send_account_card(update, u.id, uname)
    elif data == "ui_ledger":
        rows = db.recent_ledger(u.id, 10)
        if not rows:
            await q.message.reply_text("💹 Chưa có biến động số dư nào.")
            return
        lines = ["💹 <b>Biến động số dư (10 giao dịch gần nhất)</b>"] + [
            f"• {'+' if r['delta'] >= 0 else ''}<b>{fmt_num(r['delta'])}</b> ({r['note']}) → <code>{fmt_num(r['balance_after'])}</code>"
            for r in rows
        ]
        await q.message.reply_text("\n".join(lines), parse_mode="HTML")
    elif data == "ui_sign":
        await q.message.reply_text("🎁 Gõ <code>/sign</code> để điểm danh nhận thưởng mỗi ngày!", parse_mode="HTML")
    elif data == "ui_code":
        await q.message.reply_text("🎁 <b>Đổi mã</b>\nGõ: <code>/code [mã đổi]</code>\n👉 VD: <code>/code ABGM-ABCD12-EF3456</code>", parse_mode="HTML")
    elif data == "ui_bxh_rewards":
        await q.message.reply_text("🏆 <b>Thưởng BXH</b>\n• BXH cược · Top1 58.888\n• BXH nạp · Top1 88.888\n• BXH rút · Top1 38.888", parse_mode="HTML")
    elif data == "ui_vip":
        await send_vip_card(update, u.id, uname)
    elif data == "ui_help":
        await q.message.reply_text("📖 Điểm VIP tính theo tổng cược (10.000đ cược = 1 điểm). Đổi hết/nhận thưởng trực tiếp tại menu VIP.", parse_mode="HTML")
    elif data == "gm_soon":
        await q.message.reply_text("🚧 Sảnh này đang bảo trì/cập nhật. Vui lòng chơi Tài Xỉu AB trước nhé!")


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    if isinstance(context.error, BadRequest) and "query is too old" in str(context.error).lower():
        return
    logger.exception("Lỗi bot: %s", context.error)


def build_app(token: str, include_game: bool = True):
    app = (
        ApplicationBuilder()
        .token(token)
        .connect_timeout(15.0)
        .read_timeout(20.0)
        .write_timeout(20.0)
        .build()
    )
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("sd", sd_cmd))
    app.add_handler(CommandHandler("nap", nap_cmd))
    app.add_handler(CommandHandler("rut", rut_cmd))
    app.add_handler(CommandHandler("settk", settk_cmd))
    app.add_handler(CommandHandler("code", code_cmd))
    app.add_handler(CommandHandler("pending", pending_cmd))
    app.add_handler(CallbackQueryHandler(cb_handler))

    if not include_game:
        app.add_handler(CommandHandler("bot", bot_toggle_cmd))
        app.add_handler(CommandHandler("setcau", setcau_cmd))
        app.add_handler(CommandHandler("taocode", taocode_cmd))

    if include_game:
        for cmd, fn in [
            ("help", help_cmd),
            ("open", open_cmd),
            ("stop", stop_cmd),
            ("auto", auto_cmd),
            ("sign", sign_cmd),
            ("bxh", bxh_cmd),
            ("bxhn", bxh_cmd),
            ("bxhr", bxh_cmd),
            ("cau", history_cmd),
            ("lichsu", history_cmd),
        ]:
            app.add_handler(CommandHandler(cmd, fn))

    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, place_bet_handler))
    app.add_error_handler(on_error)
    return app


async def run_all() -> None:
    game_token = clean_env("BOT_TOKEN", BOT_TOKEN_DEFAULT)
    if not game_token:
        raise RuntimeError("Thiếu BOT_TOKEN.")

    refunded = db.refund_all_pending_bets()
    if refunded:
        logger.info("Đã hoàn %s vé treo từ phiên trước.", refunded)

    game_app = build_app(game_token, include_game=True)
    apps = [game_app]

    approve_app = None
    if APPROVE_BOT_TOKEN and APPROVE_BOT_TOKEN != game_token:
        approve_app = build_app(APPROVE_BOT_TOKEN, include_game=False)
        apps.append(approve_app)

    for a in apps:
        await a.initialize()
        await a.start()
        await a.updater.start_polling(drop_pending_updates=True)

    logger.info("ABGAME All-in-One đang chạy (QR=%s)...", find_qr_image() or "NOT_FOUND")
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        for a in apps:
            try:
                await a.updater.stop()
                await a.stop()
                await a.shutdown()
            except Exception:
                pass
        db.close()


def main() -> None:
    asyncio.run(run_all())


if __name__ == "__main__":
    main()
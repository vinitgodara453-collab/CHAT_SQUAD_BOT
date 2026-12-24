"""Thread-safe WAL SQLite persistence for Multi-ID AI Group Chat Bot."""
import copy
import json
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import config

_LOCK = threading.RLock()
_CONN: Optional[sqlite3.Connection] = None


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def utcnow_iso() -> str:
    return utcnow().isoformat()


def parse_dt(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _conn() -> sqlite3.Connection:
    global _CONN
    if _CONN is None:
        db_dir = os.path.dirname(os.path.abspath(config.SQLITE_PATH))
        if db_dir and not os.path.exists(db_dir):
            os.makedirs(db_dir, exist_ok=True)
        c = sqlite3.connect(config.SQLITE_PATH, check_same_thread=False, timeout=15)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        _CONN = c
    return _CONN


DEFAULT_SETTINGS: dict[str, Any] = {
    "bot_title": config.BOT_TITLE,
    "support_url": config.SUPPORT_URL,
    "upi_id": config.UPI_ID,
    "upi_name": config.UPI_NAME,
    "qr_file_id": "",
    "banner_file_id": "",
    "maintenance": False,
    "gemini_api_key": config.GEMINI_API_KEY,
    "gemini_model": config.GEMINI_MODEL,
    "plans": copy.deepcopy(config.DEFAULT_PLANS),
    "min_delay_floor": 8,
    "extra_admins": [],
}


def init_db() -> None:
    with _LOCK:
        c = _conn()
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL DEFAULT '',
                username TEXT NOT NULL DEFAULT '',
                is_approved INTEGER NOT NULL DEFAULT 0,
                plan_key TEXT NOT NULL DEFAULT 'none',
                plan_expires_at TEXT,
                msgs_today INTEGER NOT NULL DEFAULT 0,
                msgs_date TEXT NOT NULL DEFAULT '',
                is_banned INTEGER NOT NULL DEFAULT 0,
                joined_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                plan_key TEXT NOT NULL,
                duration_days INTEGER NOT NULL,
                amount REAL NOT NULL,
                utr TEXT NOT NULL DEFAULT '',
                screenshot_file_id TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                reviewed_by INTEGER,
                created_at TEXT NOT NULL,
                reviewed_at TEXT
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_pay_utr_unique
                ON payments(utr) WHERE utr != '';
            CREATE INDEX IF NOT EXISTS idx_pay_status ON payments(status);

            CREATE TABLE IF NOT EXISTS personas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_id INTEGER NOT NULL,
                label TEXT NOT NULL,
                phone TEXT NOT NULL DEFAULT '',
                session_string TEXT NOT NULL DEFAULT '',
                tg_user_id INTEGER,
                tg_username TEXT NOT NULL DEFAULT '',
                style_tag TEXT NOT NULL DEFAULT 'Chill Friend',
                persona_prompt TEXT NOT NULL DEFAULT '',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_personas_owner ON personas(owner_id);

            CREATE TABLE IF NOT EXISTS campaigns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_id INTEGER NOT NULL,
                group_ref TEXT NOT NULL,
                group_title TEXT NOT NULL DEFAULT '',
                topic TEXT NOT NULL,
                min_delay INTEGER NOT NULL DEFAULT 15,
                max_delay INTEGER NOT NULL DEFAULT 35,
                max_messages INTEGER NOT NULL DEFAULT 50,
                sent_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'stopped',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_campaigns_owner ON campaigns(owner_id);

            CREATE TABLE IF NOT EXISTS chat_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                campaign_id INTEGER NOT NULL,
                persona_id INTEGER,
                persona_label TEXT NOT NULL,
                tg_msg_id INTEGER,
                text TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_chat_hist_camp ON chat_history(campaign_id, id DESC);
            """
        )
        for k, v in DEFAULT_SETTINGS.items():
            c.execute(
                "INSERT OR IGNORE INTO settings (key, value_json) VALUES (?, ?)",
                (k, json.dumps(v)),
            )
        # Ensure owners/admins are auto-approved with VIP access
        for aid in config.ADMIN_IDS:
            c.execute(
                "INSERT INTO users (user_id, name, username, is_approved, plan_key, plan_expires_at, joined_at) "
                "VALUES (?, 'Owner', '', 1, 'vip', ?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET is_approved = 1, plan_key = 'vip'",
                (int(aid), (utcnow() + timedelta(days=36500)).isoformat(), utcnow_iso()),
            )
        c.commit()


# ==================== Settings ====================

def get_setting(key: str, default: Any = None) -> Any:
    with _LOCK:
        row = _conn().execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
        if not row:
            return default if default is not None else DEFAULT_SETTINGS.get(key)
        try:
            return json.loads(row["value_json"])
        except Exception:
            return default


def set_setting(key: str, value: Any) -> None:
    with _LOCK:
        c = _conn()
        c.execute(
            "INSERT INTO settings (key, value_json) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
            (key, json.dumps(value)),
        )
        c.commit()


def get_plans() -> dict[str, dict[str, Any]]:
    raw = get_setting("plans", None)
    if isinstance(raw, dict) and raw:
        return raw
    return copy.deepcopy(config.DEFAULT_PLANS)


def get_all_admin_ids() -> list[int]:
    extras = get_setting("extra_admins", []) or []
    out = list(config.ADMIN_IDS)
    for x in extras:
        try:
            xi = int(x)
            if xi not in out:
                out.append(xi)
        except Exception:
            continue
    return out


def is_admin(user_id: int) -> bool:
    return int(user_id) in get_all_admin_ids()


def is_owner(user_id: int) -> bool:
    return int(user_id) == int(config.OWNER_ID)


def get_gemini_config() -> tuple[str, str]:
    key = str(get_setting("gemini_api_key", "") or config.GEMINI_API_KEY or "").strip()
    model = str(get_setting("gemini_model", "") or config.GEMINI_MODEL or "gemini-2.5-flash").strip()
    return key, model


# ==================== Users, Approval & Plans ====================

def upsert_user(user_id: int, name: str, username: str = "") -> tuple[dict[str, Any], bool]:
    uid = int(user_id)
    uname = (username or "").lstrip("@")
    with _LOCK:
        c = _conn()
        row = c.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()
        if not row:
            approved = 1 if is_admin(uid) else 0
            pkey = "vip" if approved else "none"
            exp = (utcnow() + timedelta(days=36500)).isoformat() if approved else None
            c.execute(
                "INSERT INTO users (user_id, name, username, is_approved, plan_key, plan_expires_at, joined_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (uid, (name or "User").strip(), uname, approved, pkey, exp, utcnow_iso()),
            )
            c.commit()
            return dict(c.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()), True
        if row["name"] != (name or "User").strip() or row["username"] != uname:
            c.execute("UPDATE users SET name = ?, username = ? WHERE user_id = ?", ((name or "User").strip(), uname, uid))
            c.commit()
            row = c.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()
        return dict(row), False


def get_user(user_id: int) -> Optional[dict[str, Any]]:
    with _LOCK:
        row = _conn().execute("SELECT * FROM users WHERE user_id = ?", (int(user_id),)).fetchone()
        return dict(row) if row else None


def is_user_authorized(user_id: int) -> bool:
    """True only for admins OR approved users with a non-expired plan."""
    uid = int(user_id)
    if is_admin(uid):
        return True
    u = get_user(uid)
    if not u or u.get("is_banned") or not u.get("is_approved"):
        return False
    exp = parse_dt(u.get("plan_expires_at"))
    if exp is not None and exp < utcnow():
        return False
    return True


def get_user_limits(user_id: int) -> dict[str, Any]:
    if is_admin(user_id):
        return {"badge": "👑 OWNER", "max_ids": 10, "daily_msgs": 5000, "plan_key": "vip", "expires_at": None}
    u = get_user(user_id) or {}
    plans = get_plans()
    pkey = str(u.get("plan_key") or "none")
    exp = parse_dt(u.get("plan_expires_at"))
    if not u.get("is_approved") or (exp is not None and exp < utcnow()):
        return {"badge": "🔒 LOCKED", "max_ids": 0, "daily_msgs": 0, "plan_key": "none", "expires_at": None}
    plan = plans.get(pkey) or {"badge": "✅ APPROVED", "max_ids": 5, "daily_msgs": 500}
    return {
        "badge": plan.get("badge", pkey.upper()),
        "max_ids": int(plan.get("max_ids", 5)),
        "daily_msgs": int(plan.get("daily_msgs", 500)),
        "plan_key": pkey,
        "expires_at": u.get("plan_expires_at"),
    }


def grant_user_access(user_id: int, plan_key: str, duration_days: Optional[int] = None) -> Optional[str]:
    uid = int(user_id)
    plans = get_plans()
    plan = plans.get(plan_key)
    days = int(duration_days if duration_days is not None else (plan.get("days", 30) if plan else 30))
    now = utcnow()
    with _LOCK:
        c = _conn()
        row = c.execute("SELECT plan_expires_at, is_approved FROM users WHERE user_id = ?", (uid,)).fetchone()
        base = now
        if row and row["is_approved"] and plan_key != "vip":
            cur_exp = parse_dt(row["plan_expires_at"])
            if cur_exp and cur_exp > now and cur_exp.year < 2100:
                base = cur_exp
        new_exp = (now + timedelta(days=36500)) if plan_key == "vip" else (base + timedelta(days=max(1, days)))
        exp_iso = new_exp.isoformat()
        c.execute(
            "UPDATE users SET is_approved = 1, plan_key = ?, plan_expires_at = ? WHERE user_id = ?",
            (plan_key, exp_iso, uid),
        )
        c.commit()
        return exp_iso


def revoke_user_access(user_id: int) -> None:
    with _LOCK:
        c = _conn()
        c.execute(
            "UPDATE users SET is_approved = 0, plan_key = 'none', plan_expires_at = NULL WHERE user_id = ?",
            (int(user_id),),
        )
        c.commit()


def set_user_banned(user_id: int, banned: bool) -> None:
    with _LOCK:
        c = _conn()
        c.execute("UPDATE users SET is_banned = ? WHERE user_id = ?", (1 if banned else 0, int(user_id)))
        c.commit()


def consume_daily_msg_quota(user_id: int) -> bool:
    today = utcnow().strftime("%Y-%m-%d")
    lim = get_user_limits(user_id)["daily_msgs"]
    if lim <= 0:
        return False
    with _LOCK:
        c = _conn()
        row = c.execute("SELECT msgs_today, msgs_date FROM users WHERE user_id = ?", (int(user_id),)).fetchone()
        if not row:
            return False
        cnt = int(row["msgs_today"]) if row["msgs_date"] == today else 0
        if cnt >= lim:
            return False
        c.execute("UPDATE users SET msgs_today = ?, msgs_date = ? WHERE user_id = ?", (cnt + 1, today, int(user_id)))
        c.commit()
        return True


def search_users(query: str, limit: int = 12) -> list[dict[str, Any]]:
    q = (query or "").strip().lstrip("@")
    with _LOCK:
        c = _conn()
        if q.isdigit():
            rows = c.execute("SELECT * FROM users WHERE user_id = ? LIMIT ?", (int(q), limit)).fetchall()
        else:
            like = f"%{q}%"
            rows = c.execute(
                "SELECT * FROM users WHERE name LIKE ? OR username LIKE ? ORDER BY is_approved DESC, joined_at DESC LIMIT ?",
                (like, like, limit),
            ).fetchall()
        return [dict(r) for r in rows]


def get_all_user_ids() -> list[int]:
    with _LOCK:
        return [int(r["user_id"]) for r in _conn().execute("SELECT user_id FROM users").fetchall()]


# ==================== Payments ====================

def create_payment(
    user_id: int,
    plan_key: str,
    duration_days: int,
    amount: float,
    utr: str = "",
    screenshot_file_id: str = "",
) -> tuple[Optional[dict[str, Any]], str]:
    amt = round(float(amount), 2)
    if amt <= 0:
        return None, "bad_amount"
    utr_clean = (utr or "").strip().upper()
    with _LOCK:
        c = _conn()
        try:
            cur = c.execute(
                "INSERT INTO payments (user_id, plan_key, duration_days, amount, utr, screenshot_file_id, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)",
                (int(user_id), plan_key, int(duration_days), amt, utr_clean, screenshot_file_id or "", utcnow_iso()),
            )
            c.commit()
            return dict(c.execute("SELECT * FROM payments WHERE id = ?", (cur.lastrowid,)).fetchone()), "ok"
        except sqlite3.IntegrityError:
            c.rollback()
            return None, "dup_utr"


def list_pending_payments() -> list[dict[str, Any]]:
    with _LOCK:
        return [dict(r) for r in _conn().execute("SELECT * FROM payments WHERE status = 'pending' ORDER BY id ASC").fetchall()]


def review_payment_atomic(payment_id: int, approved: bool, admin_id: int) -> Optional[dict[str, Any]]:
    status = "approved" if approved else "rejected"
    with _LOCK:
        c = _conn()
        row = c.execute("SELECT * FROM payments WHERE id = ? AND status = 'pending'", (int(payment_id),)).fetchone()
        if not row:
            return None
        cur = c.execute(
            "UPDATE payments SET status = ?, reviewed_by = ?, reviewed_at = ? WHERE id = ? AND status = 'pending'",
            (status, int(admin_id), utcnow_iso(), int(payment_id)),
        )
        if cur.rowcount != 1:
            c.rollback()
            return None
        c.commit()
        res = dict(c.execute("SELECT * FROM payments WHERE id = ?", (int(payment_id),)).fetchone())
    if approved:
        grant_user_access(res["user_id"], res["plan_key"], res["duration_days"])
    return res


# ==================== Personas (Connected IDs) ====================

def add_persona(
    owner_id: int,
    label: str,
    phone: str = "",
    session_string: str = "",
    tg_user_id: Optional[int] = None,
    tg_username: str = "",
    style_tag: str = "Chill Friend",
    persona_prompt: str = "",
) -> dict[str, Any]:
    with _LOCK:
        c = _conn()
        cur = c.execute(
            "INSERT INTO personas (owner_id, label, phone, session_string, tg_user_id, tg_username, style_tag, persona_prompt, is_active, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (
                int(owner_id),
                label.strip()[:30],
                phone.strip(),
                session_string.strip(),
                int(tg_user_id) if tg_user_id else None,
                (tg_username or "").lstrip("@"),
                style_tag.strip()[:30],
                persona_prompt.strip()[:300],
                utcnow_iso(),
            ),
        )
        c.commit()
        return dict(c.execute("SELECT * FROM personas WHERE id = ?", (cur.lastrowid,)).fetchone())


def list_personas(owner_id: int, active_only: bool = False) -> list[dict[str, Any]]:
    with _LOCK:
        q = "SELECT * FROM personas WHERE owner_id = ?"
        if active_only:
            q += " AND is_active = 1 AND session_string != ''"
        q += " ORDER BY id ASC"
        return [dict(r) for r in _conn().execute(q, (int(owner_id),)).fetchall()]


def count_personas(owner_id: int) -> int:
    with _LOCK:
        return int(_conn().execute("SELECT COUNT(*) FROM personas WHERE owner_id = ?", (int(owner_id),)).fetchone()[0])


def get_persona(persona_id: int) -> Optional[dict[str, Any]]:
    with _LOCK:
        row = _conn().execute("SELECT * FROM personas WHERE id = ?", (int(persona_id),)).fetchone()
        return dict(row) if row else None


def update_persona(persona_id: int, **fields: Any) -> None:
    allowed = {"label", "style_tag", "persona_prompt", "is_active"}
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return
    cols = ", ".join(f"{k} = ?" for k in updates.keys())
    with _LOCK:
        c = _conn()
        c.execute(f"UPDATE personas SET {cols} WHERE id = ?", list(updates.values()) + [int(persona_id)])
        c.commit()


def delete_persona(owner_id: int, persona_id: int) -> bool:
    with _LOCK:
        c = _conn()
        cur = c.execute("DELETE FROM personas WHERE id = ? AND owner_id = ?", (int(persona_id), int(owner_id)))
        c.commit()
        return cur.rowcount == 1


# ==================== Group Chat Campaigns & History ====================

def create_campaign(
    owner_id: int,
    group_ref: str,
    group_title: str,
    topic: str,
    min_delay: int = 15,
    max_delay: int = 35,
    max_messages: int = 50,
) -> dict[str, Any]:
    floor = int(get_setting("min_delay_floor", 8) or 8)
    lo = max(floor, int(min_delay))
    hi = max(lo + 3, int(max_delay))
    now = utcnow_iso()
    with _LOCK:
        c = _conn()
        cur = c.execute(
            "INSERT INTO campaigns (owner_id, group_ref, group_title, topic, min_delay, max_delay, max_messages, sent_count, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'stopped', ?, ?)",
            (int(owner_id), group_ref.strip(), group_title.strip(), topic.strip(), lo, hi, max(5, int(max_messages)), now, now),
        )
        c.commit()
        return dict(c.execute("SELECT * FROM campaigns WHERE id = ?", (cur.lastrowid,)).fetchone())


def list_campaigns(owner_id: int) -> list[dict[str, Any]]:
    with _LOCK:
        return [dict(r) for r in _conn().execute("SELECT * FROM campaigns WHERE owner_id = ? ORDER BY id DESC", (int(owner_id),)).fetchall()]


def get_campaign(campaign_id: int) -> Optional[dict[str, Any]]:
    with _LOCK:
        row = _conn().execute("SELECT * FROM campaigns WHERE id = ?", (int(campaign_id),)).fetchone()
        return dict(row) if row else None


def update_campaign(campaign_id: int, **fields: Any) -> None:
    allowed = {"topic", "min_delay", "max_delay", "max_messages", "sent_count", "status", "group_title"}
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return
    updates["updated_at"] = utcnow_iso()
    cols = ", ".join(f"{k} = ?" for k in updates.keys())
    with _LOCK:
        c = _conn()
        c.execute(f"UPDATE campaigns SET {cols} WHERE id = ?", list(updates.values()) + [int(campaign_id)])
        c.commit()


def delete_campaign(owner_id: int, campaign_id: int) -> bool:
    with _LOCK:
        c = _conn()
        c.execute("DELETE FROM chat_history WHERE campaign_id = ?", (int(campaign_id),))
        cur = c.execute("DELETE FROM campaigns WHERE id = ? AND owner_id = ?", (int(campaign_id), int(owner_id)))
        c.commit()
        return cur.rowcount == 1


def add_chat_history(campaign_id: int, persona_id: int, persona_label: str, text: str, tg_msg_id: Optional[int] = None) -> None:
    with _LOCK:
        c = _conn()
        c.execute(
            "INSERT INTO chat_history (campaign_id, persona_id, persona_label, tg_msg_id, text, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (int(campaign_id), int(persona_id), persona_label, tg_msg_id, text, utcnow_iso()),
        )
        c.execute("UPDATE campaigns SET sent_count = sent_count + 1, updated_at = ? WHERE id = ?", (utcnow_iso(), int(campaign_id)))
        c.commit()


def get_recent_history(campaign_id: int, limit: int = 8) -> list[dict[str, Any]]:
    with _LOCK:
        rows = _conn().execute(
            "SELECT * FROM chat_history WHERE campaign_id = ? ORDER BY id DESC LIMIT ?",
            (int(campaign_id), int(limit)),
        ).fetchall()
        out = [dict(r) for r in rows]
        out.reverse()
        return out


def get_global_stats() -> dict[str, int]:
    with _LOCK:
        c = _conn()
        return {
            "total_users": int(c.execute("SELECT COUNT(*) FROM users").fetchone()[0]),
            "approved_users": int(c.execute("SELECT COUNT(*) FROM users WHERE is_approved = 1").fetchone()[0]),
            "pending_payments": int(c.execute("SELECT COUNT(*) FROM payments WHERE status = 'pending'").fetchone()[0]),
            "total_ids": int(c.execute("SELECT COUNT(*) FROM personas").fetchone()[0]),
            "total_campaigns": int(c.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]),
            "total_msgs": int(c.execute("SELECT COUNT(*) FROM chat_history").fetchone()[0]),
        }

"""Telethon StringSession login wizard and live Multi-ID group chat runner."""
import asyncio
import logging
import random
from typing import Any, Awaitable, Callable, Optional

import ai_engine
import config
import db

logger = logging.getLogger(__name__)

try:
    from telethon import TelegramClient
    from telethon.errors import (
        FloodWaitError,
        PasswordHashInvalidError,
        PhoneCodeExpiredError,
        PhoneCodeInvalidError,
        PhoneNumberInvalidError,
        SessionPasswordNeededError,
    )
    from telethon.sessions import StringSession
except Exception:  # pragma: no cover - allows syntax/smoke checks without telethon installed
    TelegramClient = None  # type: ignore
    StringSession = None  # type: ignore
    FloodWaitError = Exception  # type: ignore
    PasswordHashInvalidError = Exception  # type: ignore
    PhoneCodeExpiredError = Exception  # type: ignore
    PhoneCodeInvalidError = Exception  # type: ignore
    PhoneNumberInvalidError = Exception  # type: ignore
    SessionPasswordNeededError = Exception  # type: ignore

# Pending interactive logins keyed by owner Telegram ID
_PENDING_LOGINS: dict[int, dict[str, Any]] = {}

# Active campaign asyncio tasks & stop/pause flags
_TASKS: dict[int, asyncio.Task] = {}
_STOP_FLAGS: dict[int, asyncio.Event] = {}
_LAST_ERRORS: dict[int, str] = {}

NotifyFn = Callable[[int, str], Awaitable[None]]


def telethon_ready() -> tuple[bool, str]:
    if TelegramClient is None or StringSession is None:
        return False, "Telethon library install nahi hai (requirements.txt install karo)."
    if not config.API_ID or not config.API_HASH:
        return False, "API_ID / API_HASH missing hai! Railway Variables mein my.telegram.org se daalein."
    return True, ""


def _parse_group_ref(ref: str) -> Any:
    s = str(ref or "").strip()
    if s.startswith("https://t.me/") or s.startswith("http://t.me/"):
        tail = s.split("t.me/", 1)[1].strip("/")
        if not tail.startswith("+") and not tail.startswith("joinchat/"):
            return "@" + tail.split("/", 1)[0].lstrip("@")
    if s.lstrip("-").isdigit():
        return int(s)
    return s


# ==================== Interactive Login Wizard ====================

async def cancel_login(owner_id: int) -> None:
    item = _PENDING_LOGINS.pop(int(owner_id), None)
    if item:
        client = item.get("client")
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                pass


async def start_login(owner_id: int, phone: str) -> tuple[bool, str]:
    ok, err = telethon_ready()
    if not ok:
        return False, err

    clean_phone = "".join(ch for ch in str(phone or "") if ch.isdigit() or ch == "+")
    if not clean_phone.startswith("+") or len(clean_phone) < 8:
        return False, "Valid phone number bhejein country code ke saath (e.g. +919876543210)."

    await cancel_login(owner_id)
    client = TelegramClient(StringSession(), config.API_ID, config.API_HASH)
    try:
        await client.connect()
        sent = await client.send_code_request(clean_phone)
        _PENDING_LOGINS[int(owner_id)] = {
            "client": client,
            "phone": clean_phone,
            "phone_code_hash": sent.phone_code_hash,
        }
        return True, f"OTP code bhej diya gaya hai <code>{clean_phone}</code> par! Space ke saath ya direct code bhejein (e.g. <code>1 2 3 4 5</code>)."
    except PhoneNumberInvalidError:
        await _safe_disconnect(client)
        return False, "Phone number galat hai. Dubara check karke bhejein."
    except FloodWaitError as e:
        await _safe_disconnect(client)
        wait_s = int(getattr(e, "seconds", 60))
        return False, f"Telegram FloodWait: {wait_s}s wait karke dubara try karein."
    except Exception as e:
        await _safe_disconnect(client)
        logger.warning("start_login error: %s", e)
        return False, f"Login error: {str(e)[:140]}"


async def submit_code(owner_id: int, code: str) -> tuple[str, dict[str, Any]]:
    """Returns (status, payload) where status is 'ok', 'need_2fa', or 'error'."""
    item = _PENDING_LOGINS.get(int(owner_id))
    if not item:
        return "error", {"error": "Session expire ho gaya. Dubara 'Add ID' se start karein."}

    clean_code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(clean_code) < 4:
        return "error", {"error": "Valid OTP digits bhejein (e.g. 12345)."}

    client: TelegramClient = item["client"]
    try:
        me = await client.sign_in(
            phone=item["phone"],
            code=clean_code,
            phone_code_hash=item["phone_code_hash"],
        )
        session_str = client.session.save()
        await cancel_login(owner_id)
        return "ok", _extract_me(me, item["phone"], session_str)
    except SessionPasswordNeededError:
        return "need_2fa", {"phone": item["phone"]}
    except (PhoneCodeInvalidError, PhoneCodeExpiredError):
        return "error", {"error": "OTP galat ya expire ho gaya. Valid OTP dubara bhejein ya Cancel karein."}
    except Exception as e:
        await cancel_login(owner_id)
        logger.warning("submit_code error: %s", e)
        return "error", {"error": f"Verify error: {str(e)[:140]}"}


async def submit_2fa(owner_id: int, password: str) -> tuple[str, dict[str, Any]]:
    item = _PENDING_LOGINS.get(int(owner_id))
    if not item:
        return "error", {"error": "Session expire ho gaya. Dubara 'Add ID' se start karein."}

    client: TelegramClient = item["client"]
    try:
        me = await client.sign_in(password=str(password or ""))
        session_str = client.session.save()
        await cancel_login(owner_id)
        return "ok", _extract_me(me, item["phone"], session_str)
    except PasswordHashInvalidError:
        return "error", {"error": "2FA password galat hai. Dubara try karein ya Cancel karein."}
    except Exception as e:
        await cancel_login(owner_id)
        logger.warning("submit_2fa error: %s", e)
        return "error", {"error": f"2FA error: {str(e)[:140]}"}


def _extract_me(me: Any, phone: str, session_str: str) -> dict[str, Any]:
    first = str(getattr(me, "first_name", "") or "").strip()
    last = str(getattr(me, "last_name", "") or "").strip()
    full_name = f"{first} {last}".strip() or str(getattr(me, "username", "") or "Member")
    return {
        "phone": phone,
        "session_string": session_str,
        "tg_user_id": int(getattr(me, "id", 0) or 0) or None,
        "tg_username": str(getattr(me, "username", "") or ""),
        "default_label": full_name[:28],
    }


async def _safe_disconnect(client: Any) -> None:
    try:
        await client.disconnect()
    except Exception:
        pass


# ==================== Live Group Chat Campaign Runner ====================

def is_running(campaign_id: int) -> bool:
    t = _TASKS.get(int(campaign_id))
    return t is not None and not t.done()


def running_count() -> int:
    return sum(1 for t in _TASKS.values() if not t.done())


def get_last_error(campaign_id: int) -> str:
    return _LAST_ERRORS.get(int(campaign_id), "")


async def start_campaign(campaign_id: int, notify: Optional[NotifyFn] = None) -> tuple[bool, str]:
    cid = int(campaign_id)
    if is_running(cid):
        return False, "Ye campaign already chal raha hai!"

    ok, err = telethon_ready()
    if not ok:
        return False, err

    camp = db.get_campaign(cid)
    if not camp:
        return False, "Campaign nahi mila."

    owner_id = int(camp["owner_id"])
    if not db.is_user_authorized(owner_id):
        return False, "Aapka access locked/expire hai. Plan active hone ke baad hi start kar sakte hain."

    personas = db.list_personas(owner_id, active_only=True)
    if len(personas) < 2:
        return False, "Kam se kam 2 active Telegram IDs connected honi chahiye group chat ke liye."

    stop_event = asyncio.Event()
    _STOP_FLAGS[cid] = stop_event
    _LAST_ERRORS.pop(cid, None)
    db.update_campaign(cid, status="running")
    _TASKS[cid] = asyncio.create_task(_run_campaign_loop(cid, stop_event, notify))
    return True, f"Live group chat start ho gaya ({len(personas)} active IDs)."


async def pause_campaign(campaign_id: int) -> None:
    cid = int(campaign_id)
    ev = _STOP_FLAGS.get(cid)
    if ev:
        ev.set()
    db.update_campaign(cid, status="paused")


async def stop_campaign(campaign_id: int) -> None:
    cid = int(campaign_id)
    ev = _STOP_FLAGS.get(cid)
    if ev:
        ev.set()
    t = _TASKS.get(cid)
    if t and not t.done():
        try:
            await asyncio.wait_for(t, timeout=5.0)
        except Exception:
            t.cancel()
    _TASKS.pop(cid, None)
    _STOP_FLAGS.pop(cid, None)
    db.update_campaign(cid, status="stopped")


async def stop_all() -> None:
    for cid in list(_STOP_FLAGS.keys()):
        _STOP_FLAGS[cid].set()
    for cid, task in list(_TASKS.items()):
        if not task.done():
            task.cancel()
        db.update_campaign(cid, status="stopped")
    _TASKS.clear()
    _STOP_FLAGS.clear()
    for oid in list(_PENDING_LOGINS.keys()):
        await cancel_login(oid)


async def _sleep_or_stop(seconds: float, stop_event: asyncio.Event) -> bool:
    """Returns True if stop requested during sleep."""
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=max(0.5, float(seconds)))
        return True
    except asyncio.TimeoutError:
        return False


async def _run_campaign_loop(campaign_id: int, stop_event: asyncio.Event, notify: Optional[NotifyFn]) -> None:
    camp = db.get_campaign(campaign_id)
    if not camp:
        return
    owner_id = int(camp["owner_id"])
    personas = db.list_personas(owner_id, active_only=True)
    target_ref = _parse_group_ref(camp["group_ref"])

    clients: dict[int, TelegramClient] = {}
    entities: dict[int, Any] = {}
    connected_personas: list[dict[str, Any]] = []
    final_status = "stopped"

    async def _tell(text: str) -> None:
        if notify:
            try:
                await notify(owner_id, text)
            except Exception:
                pass

    try:
        # Connect each active persona session
        for p in personas:
            if stop_event.is_set():
                return
            try:
                cl = TelegramClient(StringSession(p["session_string"]), config.API_ID, config.API_HASH)
                await cl.connect()
                if not await cl.is_user_authorized():
                    await _safe_disconnect(cl)
                    continue
                ent = await cl.get_entity(target_ref)
                clients[int(p["id"])] = cl
                entities[int(p["id"])] = ent
                connected_personas.append(p)
                title = str(getattr(ent, "title", "") or getattr(ent, "username", "") or "")
                if title and not camp.get("group_title"):
                    db.update_campaign(campaign_id, group_title=title[:60])
                    camp["group_title"] = title[:60]
            except Exception as e:
                logger.warning("Persona %s failed to connect/access group: %s", p.get("id"), e)

        if len(connected_personas) < 2:
            msg = "Kam se kam 2 IDs group mein join aur authorized honi chahiye. Sabhi IDs ko group mein add karke dubara Start karein."
            _LAST_ERRORS[campaign_id] = msg
            final_status = "error"
            await _tell(f"⚠️ <b>Campaign #{campaign_id} Stopped</b>\n{msg}")
            return

        last_pid: Optional[int] = None
        last_tg_msg_id: Optional[int] = None

        while not stop_event.is_set():
            camp = db.get_campaign(campaign_id)
            if not camp:
                break
            if not db.is_user_authorized(owner_id):
                msg = "Aapka subscription expire ya revoke ho gaya."
                _LAST_ERRORS[campaign_id] = msg
                final_status = "paused"
                await _tell(f"🔒 <b>Campaign #{campaign_id} Paused</b>\n{msg}")
                break
            if int(camp["sent_count"]) >= int(camp["max_messages"]):
                final_status = "completed"
                await _tell(
                    f"✅ <b>Campaign #{campaign_id} Completed!</b>\n"
                    f"Target {camp['max_messages']} messages pure ho gaye."
                )
                break
            if not db.consume_daily_msg_quota(owner_id):
                msg = "Aaj ka daily message limit pura ho gaya. Kal dubara continue karein ya plan upgrade karein."
                _LAST_ERRORS[campaign_id] = msg
                final_status = "paused"
                await _tell(f"⏸ <b>Campaign #{campaign_id} Paused</b>\n{msg}")
                break

            # Choose next speaker (avoid same persona back-to-back)
            pool = [p for p in connected_personas if int(p["id"]) != last_pid] or connected_personas
            speaker = random.choice(pool)
            sp_id = int(speaker["id"])
            cl = clients[sp_id]
            ent = entities[sp_id]

            history = db.get_recent_history(campaign_id, limit=8)
            reply_text = await ai_engine.generate_reply(speaker, camp["topic"], history)

            # Natural human typing indicator
            typing_secs = min(7.0, max(2.2, len(reply_text) * 0.08 + random.uniform(0.5, 1.8)))
            try:
                async with cl.action(ent, "typing"):
                    if await _sleep_or_stop(typing_secs, stop_event):
                        break
            except Exception:
                if await _sleep_or_stop(min(3.0, typing_secs), stop_event):
                    break

            if stop_event.is_set():
                break

            reply_to_id = last_tg_msg_id if (last_tg_msg_id and random.random() < 0.58) else None
            try:
                sent_msg = await cl.send_message(ent, reply_text, reply_to=reply_to_id)
                last_tg_msg_id = int(getattr(sent_msg, "id", 0) or 0) or None
                last_pid = sp_id
                db.add_chat_history(campaign_id, sp_id, speaker["label"], reply_text, last_tg_msg_id)
            except FloodWaitError as e:
                wait_s = int(getattr(e, "seconds", 60))
                msg = f"Telegram FloodWait ({wait_s}s) on '{speaker['label']}'. Safety ke liye pause kar diya."
                _LAST_ERRORS[campaign_id] = msg
                final_status = "paused"
                await _tell(f"⏳ <b>Campaign #{campaign_id} Paused (FloodWait)</b>\n{msg}")
                break
            except Exception as e:
                logger.warning("Send failed for persona %s: %s", sp_id, e)
                _LAST_ERRORS[campaign_id] = str(e)[:140]
                if len(connected_personas) <= 2:
                    final_status = "error"
                    await _tell(f"⚠️ <b>Campaign #{campaign_id} Error</b>\n{str(e)[:140]}")
                    break

            # Respect global minimum delay floor
            floor = int(db.get_setting("min_delay_floor", 8) or 8)
            lo = max(floor, int(camp["min_delay"]))
            hi = max(lo + 2, int(camp["max_delay"]))
            if await _sleep_or_stop(random.uniform(lo, hi), stop_event):
                break
    except asyncio.CancelledError:
        final_status = "stopped"
    except Exception as e:
        logger.exception("Campaign %s crashed: %s", campaign_id, e)
        _LAST_ERRORS[campaign_id] = str(e)[:160]
        final_status = "error"
    finally:
        for cl in clients.values():
            await _safe_disconnect(cl)
        db.update_campaign(campaign_id, status=final_status)
        _TASKS.pop(campaign_id, None)
        _STOP_FLAGS.pop(campaign_id, None)

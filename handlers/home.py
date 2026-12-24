"""Premium /start dashboard (approved vs paywall), My Plan, and Live Monitor."""
from typing import Optional

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message, ReplyKeyboardRemove

import db
import session_manager
from utils import B, KB, SEP, esc, fmt_dt, fmt_inr, normalize_url, safe_edit

router = Router(name="home")


def _title() -> str:
    return esc(db.get_setting("bot_title", "CHAT SQUAD PRO"))


def _support_url() -> str:
    return normalize_url(str(db.get_setting("support_url", "") or ""))


def _home_content(user_id: int, first_name: str) -> tuple[str, InlineKeyboardMarkup]:
    title = _title()
    authorized = db.is_user_authorized(user_id)
    adm = db.is_admin(user_id)
    support = _support_url()

    if not authorized:
        plans = db.get_plans()
        lines = [
            f"<b>✨ {title}</b>",
            f"<i>{SEP}</i>",
            f"👋 Welcome, <b>{esc(first_name)}</b>!",
            "",
            "🤖 Apne <b>4–5+ Telegram IDs</b> ko connect karke kisi bhi group mein <b>real human-like Hinglish/English conversations</b> chalayein — live typing indicator & smart reply flow ke saath.",
            "",
            "🔒 <b>Access Locked</b>",
            "<i>Sirf admin-approved ya active paid members hi IDs connect aur group chat run kar sakte hain.</i>",
            "",
            "<b>💳 Available Plans:</b>",
        ]
        for key in ("starter", "pro", "vip"):
            p = plans.get(key)
            if not p:
                continue
            dur = "Lifetime" if int(p.get("days", 30)) >= 3650 else f"{p['days']} Days"
            lines.append(
                f"• <b>{esc(p['badge'])}</b> — {fmt_inr(p['price'])} "
                f"<i>({dur} • {p['max_ids']} IDs • {p['daily_msgs']}/day)</i>"
            )
        lines += ["", "👇 <b>Start karne ke liye plan choose karein:</b>"]

        rows = [
            [B("💎 Buy Plan & Unlock Access", data="plans", style="success")],
            [B("🔄 Check Approval Status", data="check_approval", style="primary")],
        ]
        if support:
            rows.append([B("🆘 Support", url=support, style="danger")])
        return "\n".join(lines), KB(*rows)

    lim = db.get_user_limits(user_id)
    ids_cnt = db.count_personas(user_id)
    camps = db.list_campaigns(user_id)
    live_cnt = sum(1 for c in camps if session_manager.is_running(int(c["id"])))
    u = db.get_user(user_id) or {}
    today = db.utcnow().strftime("%Y-%m-%d")
    used_today = int(u.get("msgs_today", 0)) if u.get("msgs_date") == today else 0
    exp_str = "Owner Access ♾" if adm else fmt_dt(lim.get("expires_at"))

    text = "\n".join([
        f"<b>👑 {title}</b>",
        f"<i>{SEP}</i>",
        f"👋 Welcome back, <b>{esc(first_name)}</b>!",
        "",
        f"🎖 <b>Plan:</b> {esc(lim['badge'])}  |  <b>Valid:</b> {esc(exp_str)}",
        f"👥 <b>Connected IDs:</b> <code>{ids_cnt}/{lim['max_ids']}</code>",
        f"💬 <b>Today's Msgs:</b> <code>{used_today}/{lim['daily_msgs']}</code>",
        f"🚀 <b>Active Chats:</b> <code>{live_cnt} live</code> / <code>{len(camps)} saved</code>",
        "",
        "<i>Neeche se option choose karein:</i>",
    ])

    rows = [
        [B("🚀 Start / Manage Group Chat", data="campaigns", style="primary")],
        [
            B("👥 My Connected IDs", data="personas", style="success"),
            B("📡 Live Monitor", data="monitor", style="primary"),
        ],
        [
            B("💎 My Plan / Upgrade", data="my_plan", style="success"),
            B("🆘 Support", url=support, style="danger") if support else B("ℹ️ Guide", data="guide", style="primary"),
        ],
    ]
    if adm:
        rows.append([B("⚙️ Admin Panel", data="adm", style="danger")])
    return text, KB(*rows)


async def show_home(target: Message | CallbackQuery, first_name: Optional[str] = None) -> None:
    uid = target.from_user.id if target.from_user else 0
    name = first_name or (target.from_user.first_name if target.from_user else "User")
    text, kb = _home_content(uid, name)
    if isinstance(target, Message):
        banner = str(db.get_setting("banner_file_id", "") or "").strip()
        if banner:
            try:
                await target.answer_photo(banner, caption=text, reply_markup=kb, parse_mode="HTML")
                return
            except Exception:
                pass
        await target.answer(text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)
    else:
        await safe_edit(target, text, kb)


@router.message(CommandStart())
async def cmd_start(msg: Message, state: FSMContext) -> None:
    await state.clear()
    # Quietly ensure no lingering reply keyboard stays attached
    try:
        rm = await msg.answer("✨", reply_markup=ReplyKeyboardRemove())
        await rm.delete()
    except Exception:
        pass
    await show_home(msg)


@router.callback_query(F.data == "home")
async def cb_home(cq: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    try:
        await cq.answer()
    except Exception:
        pass
    await show_home(cq)


@router.callback_query(F.data == "check_approval")
async def cb_check_approval(cq: CallbackQuery) -> None:
    if db.is_user_authorized(cq.from_user.id):
        await cq.answer("✅ Approved! Welcome!", show_alert=True)
    else:
        await cq.answer("⏳ Abhi pending hai. Payment submit karein ya Admin approval ka wait karein.", show_alert=True)
    await show_home(cq)


@router.callback_query(F.data == "my_plan")
async def cb_my_plan(cq: CallbackQuery) -> None:
    try:
        await cq.answer()
    except Exception:
        pass
    uid = cq.from_user.id
    lim = db.get_user_limits(uid)
    u = db.get_user(uid) or {}
    today = db.utcnow().strftime("%Y-%m-%d")
    used = int(u.get("msgs_today", 0)) if u.get("msgs_date") == today else 0
    exp_str = "Owner Access ♾" if db.is_admin(uid) else fmt_dt(lim.get("expires_at"))

    text = "\n".join([
        "<b>💎 My Subscription Plan</b>",
        f"<i>{SEP}</i>",
        f"🆔 <b>User ID:</b> <code>{uid}</code>",
        f"🎖 <b>Current Plan:</b> {esc(lim['badge'])}",
        f"📅 <b>Expiry:</b> {esc(exp_str)}",
        f"👥 <b>ID Slots:</b> <code>{db.count_personas(uid)}/{lim['max_ids']}</code>",
        f"💬 <b>Daily Messages:</b> <code>{used}/{lim['daily_msgs']}</code>",
        "",
        "<i>Upgrade ya extend karne ke liye Plans dekhein:</i>",
    ])
    kb = KB(
        [B("⚡ View / Upgrade Plans", data="plans", style="success")],
        [B("⬅️ Back to Home", data="home")],
    )
    await safe_edit(cq, text, kb)


@router.callback_query(F.data == "monitor")
async def cb_monitor(cq: CallbackQuery) -> None:
    try:
        await cq.answer()
    except Exception:
        pass
    uid = cq.from_user.id
    if not db.is_user_authorized(uid):
        await cq.answer("🔒 Pehle plan activate karein.", show_alert=True)
        return
    camps = db.list_campaigns(uid)
    lines = ["<b>📡 Live Chat Monitor</b>", f"<i>{SEP}</i>"]
    active = 0
    for c in camps:
        running = session_manager.is_running(int(c["id"]))
        if running:
            active += 1
        st = "🟢 LIVE" if running else f"⚪ {esc(str(c['status']).upper())}"
        gname = esc(c.get("group_title") or c["group_ref"])
        lines.append(f"• <b>#{c['id']}</b> {gname} — {st} (<code>{c['sent_count']}/{c['max_messages']}</code>)")
        err = session_manager.get_last_error(int(c["id"]))
        if err and not running:
            lines.append(f"   <i>⚠️ {esc(err[:90])}</i>")
    if not camps:
        lines.append("<i>Abhi koi group campaign nahi bana hai.</i>")
    else:
        lines.insert(2, f"<b>Running Now:</b> <code>{active}</code>\n")
    rows = [
        [B("🔄 Refresh", data="monitor", style="primary"), B("🚀 Campaigns", data="campaigns", style="success")],
        [B("⬅️ Back", data="home")],
    ]
    await safe_edit(cq, "\n".join(lines), KB(*rows))


@router.callback_query(F.data == "guide")
@router.message(Command("help"))
async def cb_guide(event: CallbackQuery | Message) -> None:
    text = "\n".join([
        f"<b>ℹ️ Quick Setup Guide — {_title()}</b>",
        f"<i>{SEP}</i>",
        "1️⃣ <b>My Connected IDs</b> mein jaake apne <b>4–5 Telegram IDs</b> login karein (Phone → OTP → 2FA).",
        "2️⃣ Har ID ko ek <b>natural style</b> dein (Chill Friend, Funny One, Tech & Smart, etc.).",
        "3️⃣ Un sabhi IDs ko apne Telegram group mein add karein.",
        "4️⃣ <b>Start / Manage Group Chat</b> mein group <code>@username</code> ya ID, topic aur delay set karke <b>▶️ Start</b> dabayein.",
        "",
        "<i>Safety tip: Delay kam se kam 12–30s rakhein taaki sab kuch 100% real aur safe rahe.</i>",
    ])
    kb = KB([B("⬅️ Back to Home", data="home")])
    if isinstance(event, CallbackQuery):
        try:
            await event.answer()
        except Exception:
            pass
        await safe_edit(event, text, kb)
    else:
        await event.answer(text, reply_markup=kb, parse_mode="HTML")

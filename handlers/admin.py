"""Full /admin control panel: approvals, user access management, AI key, plans, UPI, broadcast."""
import asyncio

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

import db
import session_manager
from utils import B, KB, SEP, esc, fmt_dt, fmt_inr, mask_secret, safe_edit

router = Router(name="admin")


class AdminStates(StatesGroup):
    search_user = State()
    setting_val = State()
    broadcast = State()
    plan_price = State()


def _is_adm(uid: int) -> bool:
    return db.is_admin(uid)


async def _render_admin(target: CallbackQuery | Message) -> None:
    st = db.get_global_stats()
    maint = bool(db.get_setting("maintenance", False))
    key, model = db.get_gemini_config()
    text = "\n".join([
        "<b>⚙️ Owner / Admin Control Panel</b>",
        f"<i>{SEP}</i>",
        f"👥 <b>Users:</b> <code>{st['total_users']}</code>  |  <b>Approved:</b> <code>{st['approved_users']}</code>",
        f"⏳ <b>Pending Payments:</b> <code>{st['pending_payments']}</code>",
        f"📱 <b>Connected IDs:</b> <code>{st['total_ids']}</code>  |  <b>Campaigns:</b> <code>{st['total_campaigns']}</code>",
        f"🟢 <b>Live Loops Now:</b> <code>{session_manager.running_count()}</code>  |  <b>Msgs Sent:</b> <code>{st['total_msgs']}</code>",
        f"🤖 <b>AI Engine:</b> <code>{esc(model)}</code> ({mask_secret(key)})",
        f"🛠 <b>Maintenance:</b> {'🔴 ON' if maint else '🟢 OFF'}",
    ])
    kb = KB(
        [
            B(f"⏳ Pending Pay ({st['pending_payments']})", data="adm_pay", style="success"),
            B("👥 Approve / Users", data="adm_users", style="primary"),
        ],
        [
            B("💳 Plan Prices", data="adm_plans", style="primary"),
            B("🤖 AI Key & Model", data="adm_ai", style="primary"),
        ],
        [
            B("⚙️ Bot & UPI Settings", data="adm_set", style="primary"),
            B("📢 Broadcast", data="adm_bc", style="danger"),
        ],
        [
            B("🛠 Toggle Maintenance", data="adm_maint", style="danger" if maint else "success"),
            B("🏠 Home", data="home"),
        ],
    )
    await safe_edit(target, text, kb)


@router.message(Command("admin"))
async def cmd_admin(msg: Message, state: FSMContext) -> None:
    if not _is_adm(msg.from_user.id):
        return
    await state.clear()
    await _render_admin(msg)


@router.callback_query(F.data == "adm")
async def cb_admin(cq: CallbackQuery, state: FSMContext) -> None:
    if not _is_adm(cq.from_user.id):
        await cq.answer("Admin only.", show_alert=True)
        return
    await state.clear()
    try:
        await cq.answer()
    except Exception:
        pass
    await _render_admin(cq)


@router.callback_query(F.data == "adm_maint")
async def cb_maint(cq: CallbackQuery) -> None:
    if not _is_adm(cq.from_user.id):
        await cq.answer("Admin only.", show_alert=True)
        return
    cur = bool(db.get_setting("maintenance", False))
    db.set_setting("maintenance", not cur)
    await cq.answer("Maintenance ON" if not cur else "Maintenance OFF", show_alert=True)
    await _render_admin(cq)


# ==================== Pending Payments ====================

@router.callback_query(F.data == "adm_pay")
async def cb_adm_pay(cq: CallbackQuery) -> None:
    if not _is_adm(cq.from_user.id):
        await cq.answer("Admin only.", show_alert=True)
        return
    try:
        await cq.answer()
    except Exception:
        pass
    pend = db.list_pending_payments()
    if not pend:
        await safe_edit(cq, f"<b>⏳ Pending Payments</b>\n<i>{SEP}</i>\nKoi pending payment nahi hai ✅", KB([B("⬅️ Back", data="adm")]))
        return
    lines = [f"<b>⏳ Pending Payments ({len(pend)})</b>", f"<i>{SEP}</i>"]
    rows = []
    for p in pend[:8]:
        lines.append(
            f"• <b>#{p['id']}</b> User <code>{p['user_id']}</code> — {esc(p['plan_key'].upper())} "
            f"<b>{fmt_inr(p['amount'])}</b>\n   UTR: <code>{esc(p['utr'] or 'Screenshot')}</code>"
        )
        rows.append([
            B(f"✅ Approve #{p['id']}", data=f"adm_p_ok:{p['id']}", style="success"),
            B(f"❌ Reject #{p['id']}", data=f"adm_p_no:{p['id']}", style="danger"),
        ])
    rows.append([B("⬅️ Back", data="adm")])
    await safe_edit(cq, "\n".join(lines), KB(*rows))


@router.callback_query(F.data.startswith("adm_p_ok:"))
async def cb_pay_ok(cq: CallbackQuery) -> None:
    if not _is_adm(cq.from_user.id):
        await cq.answer("Admin only.", show_alert=True)
        return
    pid = int(cq.data.split(":", 1)[1])
    res = db.review_payment_atomic(pid, True, cq.from_user.id)
    if not res:
        await cq.answer("Already processed!", show_alert=True)
        return
    await cq.answer(f"✅ #{pid} Approved & Unlocked!", show_alert=True)
    try:
        await cq.bot.send_message(
            res["user_id"],
            f"🎉 <b>Payment #{pid} Approved!</b>\n"
            f"Aapka <b>{esc(res['plan_key'].upper())}</b> plan active ho gaya hai.\n"
            f"Ab /start dabakar apne Telegram IDs connect karein!",
            parse_mode="HTML",
            reply_markup=KB([B("🚀 Open Dashboard", data="home", style="success")]),
        )
    except Exception:
        pass
    await cb_adm_pay(cq)


@router.callback_query(F.data.startswith("adm_p_no:"))
async def cb_pay_no(cq: CallbackQuery) -> None:
    if not _is_adm(cq.from_user.id):
        await cq.answer("Admin only.", show_alert=True)
        return
    pid = int(cq.data.split(":", 1)[1])
    res = db.review_payment_atomic(pid, False, cq.from_user.id)
    if not res:
        await cq.answer("Already processed!", show_alert=True)
        return
    await cq.answer(f"❌ #{pid} Rejected.", show_alert=True)
    try:
        await cq.bot.send_message(
            res["user_id"],
            f"❌ <b>Payment #{pid} Rejected.</b>\nAgar payment ho chuka hai to Support se contact karein.",
            parse_mode="HTML",
        )
    except Exception:
        pass
    await cb_adm_pay(cq)


# ==================== Users Approval / Revoke ====================

@router.callback_query(F.data == "adm_users")
async def cb_adm_users(cq: CallbackQuery, state: FSMContext) -> None:
    if not _is_adm(cq.from_user.id):
        await cq.answer("Admin only.", show_alert=True)
        return
    try:
        await cq.answer()
    except Exception:
        pass
    await state.set_state(AdminStates.search_user)
    await safe_edit(
        cq,
        f"<b>👥 Approve / Manage Users</b>\n<i>{SEP}</i>\nUser ka numeric <b>Telegram ID</b>, <b>@username</b> ya <b>naam</b> bhejein (ya list dekhne ke liye <code>all</code> bhejein):",
        KB([B("⬅️ Back", data="adm")]),
    )


@router.message(AdminStates.search_user)
async def msg_search_user(msg: Message, state: FSMContext) -> None:
    if not _is_adm(msg.from_user.id):
        return
    await state.clear()
    q = (msg.text or "").strip()
    if q.lower() == "all":
        q = ""
    rows_u = db.search_users(q, limit=10)
    if not rows_u:
        await msg.answer("Koi user nahi mila.", reply_markup=KB([B("🔁 Search Again", data="adm_users", style="primary"), B("⬅️ Admin", data="adm")]))
        return
    btns = []
    lines = ["<b>🔍 Matching Users</b>", f"<i>{SEP}</i>"]
    for u in rows_u:
        badge = "✅" if u["is_approved"] else "🔒"
        if u["is_banned"]:
            badge = "🚫"
        lines.append(f"{badge} <b>{esc(u['name'])}</b> (<code>{u['user_id']}</code>) — {esc(u['plan_key'])}")
        btns.append([B(f"{badge} {u['name'][:18]} ({u['user_id']})", data=f"adm_u:{u['user_id']}", style="primary")])
    btns.append([B("⬅️ Back", data="adm")])
    await msg.answer("\n".join(lines), reply_markup=KB(*btns), parse_mode="HTML")


@router.callback_query(F.data.startswith("adm_u:"))
async def cb_adm_user_detail(cq: CallbackQuery) -> None:
    if not _is_adm(cq.from_user.id):
        await cq.answer("Admin only.", show_alert=True)
        return
    uid = int(cq.data.split(":", 1)[1])
    u = db.get_user(uid)
    if not u:
        await cq.answer("User nahi mila.", show_alert=True)
        return
    try:
        await cq.answer()
    except Exception:
        pass
    lim = db.get_user_limits(uid)
    text = "\n".join([
        f"<b>👤 User {uid}</b>",
        f"<i>{SEP}</i>",
        f"• <b>Name:</b> {esc(u['name'])} (@{esc(u['username'] or '—')})",
        f"• <b>Approved:</b> {'✅ YES' if u['is_approved'] else '🔒 NO'}",
        f"• <b>Plan:</b> {esc(lim['badge'])}  |  <b>Expiry:</b> {esc(fmt_dt(u.get('plan_expires_at')))}",
        f"• <b>IDs Connected:</b> <code>{db.count_personas(uid)}</code>",
        f"• <b>Banned:</b> {'🚫 YES' if u['is_banned'] else 'No'}",
    ])
    ban_btn = B("✅ Unban", data=f"adm_uban:{uid}:0", style="success") if u["is_banned"] else B("🚫 Ban", data=f"adm_uban:{uid}:1", style="danger")
    kb = KB(
        [
            B("⚡ Grant Starter", data=f"adm_gr:{uid}:starter", style="success"),
            B("💎 Grant Pro", data=f"adm_gr:{uid}:pro", style="success"),
            B("👑 VIP", data=f"adm_gr:{uid}:vip", style="success"),
        ],
        [B("🔒 Revoke Access", data=f"adm_rev:{uid}", style="danger"), ban_btn],
        [B("⬅️ Back to Admin", data="adm")],
    )
    await safe_edit(cq, text, kb)


@router.callback_query(F.data.startswith("adm_gr:"))
async def cb_adm_grant(cq: CallbackQuery) -> None:
    if not _is_adm(cq.from_user.id):
        await cq.answer("Admin only.", show_alert=True)
        return
    _, uid_s, pkey = cq.data.split(":", 2)
    uid = int(uid_s)
    db.grant_user_access(uid, pkey)
    await cq.answer(f"✅ Granted {pkey.upper()}!", show_alert=True)
    try:
        await cq.bot.send_message(uid, f"🎉 Admin ne aapko <b>{esc(pkey.upper())}</b> access approve kar diya hai! /start dabayein.", parse_mode="HTML")
    except Exception:
        pass
    cq.data = f"adm_u:{uid}"
    await cb_adm_user_detail(cq)


@router.callback_query(F.data.startswith("adm_rev:"))
async def cb_adm_revoke(cq: CallbackQuery) -> None:
    if not _is_adm(cq.from_user.id):
        await cq.answer("Admin only.", show_alert=True)
        return
    uid = int(cq.data.split(":", 1)[1])
    db.revoke_user_access(uid)
    await cq.answer("🔒 Access revoked!", show_alert=True)
    cq.data = f"adm_u:{uid}"
    await cb_adm_user_detail(cq)


@router.callback_query(F.data.startswith("adm_uban:"))
async def cb_adm_ban(cq: CallbackQuery) -> None:
    if not _is_adm(cq.from_user.id):
        await cq.answer("Admin only.", show_alert=True)
        return
    _, uid_s, flag = cq.data.split(":", 2)
    uid = int(uid_s)
    db.set_user_banned(uid, flag == "1")
    await cq.answer("Updated!")
    cq.data = f"adm_u:{uid}"
    await cb_adm_user_detail(cq)


# ==================== Plan Prices, AI Key, Bot & UPI Settings ====================

@router.callback_query(F.data == "adm_plans")
async def cb_adm_plans(cq: CallbackQuery) -> None:
    if not _is_adm(cq.from_user.id):
        await cq.answer("Admin only.", show_alert=True)
        return
    try:
        await cq.answer()
    except Exception:
        pass
    plans = db.get_plans()
    rows = []
    for k in ("starter", "pro", "vip"):
        p = plans.get(k)
        if p:
            rows.append([B(f"{p['badge']} — {fmt_inr(p['price'])} (Edit)", data=f"adm_ep:{k}", style="primary")])
    rows.append([B("⬅️ Back", data="adm")])
    await safe_edit(cq, f"<b>💳 Edit Plan Prices</b>\n<i>{SEP}</i>\nTap any plan to change its INR price:", KB(*rows))


@router.callback_query(F.data.startswith("adm_ep:"))
async def cb_edit_plan(cq: CallbackQuery, state: FSMContext) -> None:
    if not _is_adm(cq.from_user.id):
        await cq.answer("Admin only.", show_alert=True)
        return
    pk = cq.data.split(":", 1)[1]
    try:
        await cq.answer()
    except Exception:
        pass
    await state.set_state(AdminStates.plan_price)
    await state.update_data(plan_key=pk)
    await safe_edit(cq, f"<b>Edit Price for {esc(pk.upper())}</b>\nNaya price INR mein bhejein (e.g. <code>299</code>):", KB([B("Cancel", data="adm_plans", style="danger")]))


@router.message(AdminStates.plan_price)
async def msg_plan_price(msg: Message, state: FSMContext) -> None:
    if not _is_adm(msg.from_user.id):
        return
    data = await state.get_data()
    pk = data.get("plan_key")
    await state.clear()
    try:
        val = float((msg.text or "").replace(",", "").strip())
        if val <= 0:
            raise ValueError
    except Exception:
        await msg.answer("Valid positive number bhejein.", reply_markup=KB([B("⬅️ Back", data="adm_plans")]))
        return
    plans = db.get_plans()
    if pk in plans:
        plans[pk]["price"] = val
        db.set_setting("plans", plans)
    await msg.answer(f"✅ {pk.upper()} price updated to {fmt_inr(val)}!", reply_markup=KB([B("⬅️ Back to Plans", data="adm_plans", style="primary")]))


@router.callback_query(F.data == "adm_ai")
async def cb_adm_ai(cq: CallbackQuery) -> None:
    if not _is_adm(cq.from_user.id):
        await cq.answer("Admin only.", show_alert=True)
        return
    try:
        await cq.answer()
    except Exception:
        pass
    key, model = db.get_gemini_config()
    text = "\n".join([
        "<b>🤖 AI Dialogue Engine Settings</b>",
        f"<i>{SEP}</i>",
        f"• <b>Gemini Key:</b> {mask_secret(key)}",
        f"• <b>Model:</b> <code>{esc(model)}</code>",
        "",
        "<i>Gemini key set hone par group chats ultra-real Hinglish mein generate hoti hain.</i>",
    ])
    kb = KB(
        [B("🔑 Set Gemini API Key", data="adm_s:gemini_api_key", style="success")],
        [B("🧠 Change Model", data="adm_s:gemini_model", style="primary")],
        [B("⬅️ Back", data="adm")],
    )
    await safe_edit(cq, text, kb)


@router.callback_query(F.data == "adm_set")
async def cb_adm_set(cq: CallbackQuery) -> None:
    if not _is_adm(cq.from_user.id):
        await cq.answer("Admin only.", show_alert=True)
        return
    try:
        await cq.answer()
    except Exception:
        pass
    text = "\n".join([
        "<b>⚙️ Bot & UPI Settings</b>",
        f"<i>{SEP}</i>",
        f"• <b>Title:</b> {esc(db.get_setting('bot_title', ''))}",
        f"• <b>UPI ID:</b> <code>{esc(db.get_setting('upi_id', '') or '—')}</code>",
        f"• <b>Support:</b> {esc(db.get_setting('support_url', '') or '—')}",
        f"• <b>Min Delay Floor:</b> <code>{db.get_setting('min_delay_floor', 8)}s</code>",
        f"• <b>Custom QR:</b> {'✅ uploaded' if db.get_setting('qr_file_id') else 'Auto-generated'}",
        f"• <b>Banner Photo:</b> {'✅ set' if db.get_setting('banner_file_id') else 'None'}",
    ])
    kb = KB(
        [B("🏷 Bot Title", data="adm_s:bot_title", style="primary"), B("🆘 Support URL", data="adm_s:support_url", style="primary")],
        [B("💳 UPI ID", data="adm_s:upi_id", style="success"), B("🧾 UPI Name", data="adm_s:upi_name", style="primary")],
        [B("📷 Upload QR", data="adm_s:qr_file_id", style="primary"), B("🖼 Banner Photo", data="adm_s:banner_file_id", style="primary")],
        [B("⏱ Min Delay Floor", data="adm_s:min_delay_floor", style="primary")],
        [B("⬅️ Back", data="adm")],
    )
    await safe_edit(cq, text, kb)


@router.callback_query(F.data.startswith("adm_s:"))
async def cb_adm_set_prompt(cq: CallbackQuery, state: FSMContext) -> None:
    if not _is_adm(cq.from_user.id):
        await cq.answer("Admin only.", show_alert=True)
        return
    key = cq.data.split(":", 1)[1]
    try:
        await cq.answer()
    except Exception:
        pass
    await state.set_state(AdminStates.setting_val)
    await state.update_data(setting_key=key)
    hint = "Photo bhejein (ya <code>clear</code> likhein)" if key in ("qr_file_id", "banner_file_id") else "Nayi value bhejein (message auto-delete for keys)"
    await safe_edit(cq, f"<b>Update:</b> <code>{esc(key)}</code>\n{hint}", KB([B("Cancel", data="adm", style="danger")]))


@router.message(AdminStates.setting_val)
async def msg_adm_set_val(msg: Message, state: FSMContext) -> None:
    if not _is_adm(msg.from_user.id):
        return
    data = await state.get_data()
    key = data.get("setting_key")
    await state.clear()
    if not key:
        await _render_admin(msg)
        return
    if key == "gemini_api_key":
        try:
            await msg.delete()
        except Exception:
            pass
    if key in ("qr_file_id", "banner_file_id"):
        if msg.photo:
            db.set_setting(key, msg.photo[-1].file_id)
        elif (msg.text or "").strip().lower() == "clear":
            db.set_setting(key, "")
        else:
            await msg.answer("Please ek photo bhejein ya 'clear' likhein.")
            return
    elif key == "min_delay_floor":
        try:
            v = max(5, int((msg.text or "").strip()))
            db.set_setting(key, v)
        except Exception:
            await msg.answer("Valid number (seconds) bhejein.")
            return
    else:
        db.set_setting(key, (msg.text or "").strip())
    await msg.answer(f"✅ <code>{esc(key)}</code> updated!", reply_markup=KB([B("⬅️ Back to Admin", data="adm", style="primary")]), parse_mode="HTML")


# ==================== Broadcast ====================

@router.callback_query(F.data == "adm_bc")
async def cb_adm_bc(cq: CallbackQuery, state: FSMContext) -> None:
    if not _is_adm(cq.from_user.id):
        await cq.answer("Admin only.", show_alert=True)
        return
    try:
        await cq.answer()
    except Exception:
        pass
    await state.set_state(AdminStates.broadcast)
    await safe_edit(cq, "<b>📢 Broadcast Message</b>\nJo text ya photo sabhi users ko bhejna hai wo send karein:", KB([B("Cancel", data="adm", style="danger")]))


@router.message(AdminStates.broadcast)
async def msg_adm_bc(msg: Message, state: FSMContext) -> None:
    if not _is_adm(msg.from_user.id):
        return
    await state.clear()
    uids = db.get_all_user_ids()
    sent = 0
    for uid in uids:
        try:
            await msg.copy_to(uid)
            sent += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)
    await msg.answer(f"✅ Broadcast sent to <b>{sent}/{len(uids)}</b> users.", reply_markup=KB([B("⬅️ Admin", data="adm", style="primary")]), parse_mode="HTML")

"""Manage 4–5+ connected Telegram IDs (Telethon Phone -> OTP -> 2FA + Personality Styles)."""
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

import ai_engine
import db
import session_manager
from utils import B, KB, SEP, chunk, esc, safe_edit

router = Router(name="personas")


class AddIDStates(StatesGroup):
    phone = State()
    otp = State()
    twofa = State()
    label = State()
    style = State()


class EditPersonaStates(StatesGroup):
    prompt = State()
    label = State()


def _require_auth(uid: int) -> bool:
    return db.is_user_authorized(uid)


async def _render_personas(target: CallbackQuery | Message, uid: int) -> None:
    lim = db.get_user_limits(uid)
    rows_db = db.list_personas(uid)
    lines = [
        "<b>👥 My Connected Telegram IDs</b>",
        f"<i>{SEP}</i>",
        f"📊 <b>Slots Used:</b> <code>{len(rows_db)}/{lim['max_ids']}</code>",
        "",
    ]
    btn_rows = []
    if not rows_db:
        lines.append("<i>Abhi koi ID connected nahi hai. Group chat chalane ke liye kam se kam 2–5 IDs add karein.</i>")
    else:
        for p in rows_db:
            dot = "🟢" if p["is_active"] else "⏸"
            uname = f"@{esc(p['tg_username'])}" if p.get("tg_username") else esc(p.get("phone") or "ID")
            lines.append(f"{dot} <b>{esc(p['label'])}</b> ({uname}) — <i>{esc(p['style_tag'])}</i>")
            btn_rows.append(B(f"{dot} {p['label'][:16]}", data=f"pid:{p['id']}", style="primary"))

    kb_rows = []
    if len(rows_db) < lim["max_ids"]:
        kb_rows.append([B("➕ Add New Telegram ID", data="pid_add", style="success")])
    for pair in chunk(btn_rows, 2):
        kb_rows.append(pair)
    kb_rows.append([B("🚀 Manage Group Chat", data="campaigns", style="primary")])
    kb_rows.append([B("⬅️ Back to Home", data="home")])
    await safe_edit(target, "\n".join(lines), KB(*kb_rows))


@router.callback_query(F.data == "personas")
async def cb_personas(cq: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await session_manager.cancel_login(cq.from_user.id)
    try:
        await cq.answer()
    except Exception:
        pass
    if not _require_auth(cq.from_user.id):
        await cq.answer("🔒 Pehle plan activate karein.", show_alert=True)
        return
    await _render_personas(cq, cq.from_user.id)


@router.callback_query(F.data == "pid_add")
async def cb_pid_add(cq: CallbackQuery, state: FSMContext) -> None:
    uid = cq.from_user.id
    if not _require_auth(uid):
        await cq.answer("🔒 Pehle plan activate karein.", show_alert=True)
        return
    lim = db.get_user_limits(uid)
    if db.count_personas(uid) >= lim["max_ids"]:
        await cq.answer(f"Limit full ({lim['max_ids']} IDs). Plan upgrade karein ya purani ID delete karein.", show_alert=True)
        return
    ok, err = session_manager.telethon_ready()
    if not ok:
        await cq.answer(err[:190], show_alert=True)
        return

    try:
        await cq.answer()
    except Exception:
        pass
    await state.set_state(AddIDStates.phone)
    text = "\n".join([
        "<b>➕ Connect Telegram ID — Step 1/3</b>",
        f"<i>{SEP}</i>",
        "📱 Apna Telegram phone number country code ke saath bhejein:",
        "Example: <code>+919876543210</code>",
        "",
        "<i>Aapka OTP aur 2FA turant message delete karke securely Telethon session mein save hota hai.</i>",
    ])
    await safe_edit(cq, text, KB([B("❌ Cancel", data="personas", style="danger")]))


@router.message(AddIDStates.phone)
async def msg_pid_phone(msg: Message, state: FSMContext) -> None:
    phone = (msg.text or "").strip()
    try:
        await msg.delete()
    except Exception:
        pass
    wait_msg = await msg.answer("⏳ Telegram OTP bhej rahe hain...")
    ok, info = await session_manager.start_login(msg.from_user.id, phone)
    if not ok:
        await wait_msg.edit_text(
            f"❌ {info}",
            reply_markup=KB([B("🔁 Retry", data="pid_add", style="primary"), B("❌ Cancel", data="personas", style="danger")]),
            parse_mode="HTML",
        )
        return
    await state.set_state(AddIDStates.otp)
    await wait_msg.edit_text(
        f"<b>📩 Step 2/3 — Enter OTP</b>\n<i>{SEP}</i>\n{info}",
        reply_markup=KB([B("❌ Cancel", data="personas", style="danger")]),
        parse_mode="HTML",
    )


@router.message(AddIDStates.otp)
async def msg_pid_otp(msg: Message, state: FSMContext) -> None:
    code = (msg.text or "").strip()
    try:
        await msg.delete()
    except Exception:
        pass
    status, data = await session_manager.submit_code(msg.from_user.id, code)
    if status == "need_2fa":
        await state.set_state(AddIDStates.twofa)
        await msg.answer(
            f"<b>🔐 Step 3/3 — 2FA Password</b>\n<i>{SEP}</i>\nIs account par Two-Step Verification ON hai.\nApna 2FA password bhejein (turant delete kar diya jayega):",
            reply_markup=KB([B("❌ Cancel", data="personas", style="danger")]),
            parse_mode="HTML",
        )
        return
    if status != "ok":
        await msg.answer(
            f"❌ {esc(data.get('error', 'OTP failed'))}",
            reply_markup=KB([B("❌ Cancel", data="personas", style="danger")]),
            parse_mode="HTML",
        )
        return
    await _proceed_label(msg, state, data)


@router.message(AddIDStates.twofa)
async def msg_pid_2fa(msg: Message, state: FSMContext) -> None:
    pwd = (msg.text or "").strip()
    try:
        await msg.delete()
    except Exception:
        pass
    status, data = await session_manager.submit_2fa(msg.from_user.id, pwd)
    if status != "ok":
        await msg.answer(
            f"❌ {esc(data.get('error', '2FA failed'))}",
            reply_markup=KB([B("❌ Cancel", data="personas", style="danger")]),
            parse_mode="HTML",
        )
        return
    await _proceed_label(msg, state, data)


async def _proceed_label(msg: Message, state: FSMContext, info: dict) -> None:
    await state.update_data(new_id=info)
    await state.set_state(AddIDStates.label)
    default_label = info.get("default_label", "Member")
    await msg.answer(
        "\n".join([
            "<b>✅ Account Connected!</b>",
            f"<i>{SEP}</i>",
            f"Ab is ID ko chat mein pehchanne ke liye ek short <b>display label</b> bhejein (e.g. <code>Rahul</code>, <code>Aarav</code>, <code>Neha</code>):",
            f"Default: <code>{esc(default_label)}</code>",
        ]),
        reply_markup=KB(
            [B(f"Use '{default_label[:16]}'", data="pid_use_default_label", style="success")],
            [B("❌ Cancel", data="personas", style="danger")],
        ),
        parse_mode="HTML",
    )


@router.callback_query(AddIDStates.label, F.data == "pid_use_default_label")
async def cb_default_label(cq: CallbackQuery, state: FSMContext) -> None:
    try:
        await cq.answer()
    except Exception:
        pass
    data = await state.get_data()
    info = data.get("new_id")
    if not info:
        await _render_personas(cq, cq.from_user.id)
        return
    await state.update_data(label=info.get("default_label", "Member"))
    await _ask_style(cq, state)


@router.message(AddIDStates.label)
async def msg_pid_label(msg: Message, state: FSMContext) -> None:
    lbl = (msg.text or "").strip()[:30]
    if not lbl:
        await msg.answer("Short naam bhejein (e.g. Rahul).")
        return
    await state.update_data(label=lbl)
    await _ask_style(msg, state)


async def _ask_style(target: CallbackQuery | Message, state: FSMContext) -> None:
    await state.set_state(AddIDStates.style)
    btns = [B(name, data=f"pid_style:{name}", style="primary") for name in ai_engine.STYLE_PRESETS.keys()]
    rows = chunk(btns, 2)
    rows.append([B("❌ Cancel", data="personas", style="danger")])
    await safe_edit(
        target,
        f"<b>🎭 Choose Personality Style</b>\n<i>{SEP}</i>\nYe ID group mein kis vibe mein baat karegi?",
        KB(*rows),
    )


@router.callback_query(AddIDStates.style, F.data.startswith("pid_style:"))
async def cb_pick_style(cq: CallbackQuery, state: FSMContext) -> None:
    style_name = cq.data.split(":", 1)[1]
    data = await state.get_data()
    info = data.get("new_id")
    label = data.get("label")
    await state.clear()
    if not info or not label:
        await cq.answer("Session expired, dubara add karein.", show_alert=True)
        await _render_personas(cq, cq.from_user.id)
        return

    db.add_persona(
        owner_id=cq.from_user.id,
        label=label,
        phone=info.get("phone", ""),
        session_string=info.get("session_string", ""),
        tg_user_id=info.get("tg_user_id"),
        tg_username=info.get("tg_username", ""),
        style_tag=style_name,
    )
    await cq.answer(f"✅ {label} added!", show_alert=True)
    await _render_personas(cq, cq.from_user.id)


async def _render_persona_detail(cq: CallbackQuery, pid: int) -> None:
    p = db.get_persona(pid)
    if not p or int(p["owner_id"]) != cq.from_user.id:
        await cq.answer("ID nahi mili.", show_alert=True)
        return
    st_text = "🟢 Active" if p["is_active"] else "⏸ Paused"
    uname = f"@{esc(p['tg_username'])}" if p.get("tg_username") else "—"
    custom = esc(p["persona_prompt"]) if p.get("persona_prompt") else "<i>Default preset style</i>"
    text = "\n".join([
        f"<b>👤 {esc(p['label'])}</b>",
        f"<i>{SEP}</i>",
        f"• <b>Status:</b> {st_text}",
        f"• <b>Username:</b> {uname}",
        f"• <b>Phone:</b> <code>{esc(p.get('phone') or '—')}</code>",
        f"• <b>Style:</b> {esc(p['style_tag'])}",
        f"• <b>Custom Vibe:</b> {custom}",
    ])
    tog_label = "⏸ Pause This ID" if p["is_active"] else "▶️ Activate This ID"
    tog_style = "danger" if p["is_active"] else "success"
    kb = KB(
        [B(tog_label, data=f"pid_tog:{pid}", style=tog_style)],
        [
            B("🎭 Change Style", data=f"pid_cs:{pid}", style="primary"),
            B("✏️ Custom Prompt", data=f"pid_pr:{pid}", style="primary"),
        ],
        [B("🗑 Remove ID", data=f"pid_del:{pid}", style="danger")],
        [B("⬅️ Back to IDs", data="personas")],
    )
    await safe_edit(cq, text, kb)


@router.callback_query(F.data.startswith("pid:"))
async def cb_persona_detail(cq: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    pid = int(cq.data.split(":", 1)[1])
    try:
        await cq.answer()
    except Exception:
        pass
    await _render_persona_detail(cq, pid)


@router.callback_query(F.data.startswith("pid_tog:"))
async def cb_persona_toggle(cq: CallbackQuery) -> None:
    pid = int(cq.data.split(":", 1)[1])
    p = db.get_persona(pid)
    if not p or int(p["owner_id"]) != cq.from_user.id:
        await cq.answer("Not found", show_alert=True)
        return
    db.update_persona(pid, is_active=0 if p["is_active"] else 1)
    await cq.answer("Updated!")
    await _render_persona_detail(cq, pid)


@router.callback_query(F.data.startswith("pid_cs:"))
async def cb_persona_styles(cq: CallbackQuery) -> None:
    pid = int(cq.data.split(":", 1)[1])
    p = db.get_persona(pid)
    if not p or int(p["owner_id"]) != cq.from_user.id:
        await cq.answer("Not found", show_alert=True)
        return
    try:
        await cq.answer()
    except Exception:
        pass
    btns = [B(name, data=f"pid_setstyle:{pid}:{name}", style="primary") for name in ai_engine.STYLE_PRESETS.keys()]
    rows = chunk(btns, 2)
    rows.append([B("⬅️ Back", data=f"pid:{pid}")])
    await safe_edit(cq, f"<b>🎭 Pick Style for {esc(p['label'])}</b>", KB(*rows))


@router.callback_query(F.data.startswith("pid_setstyle:"))
async def cb_persona_set_style(cq: CallbackQuery) -> None:
    _, pid_s, sname = cq.data.split(":", 2)
    pid = int(pid_s)
    p = db.get_persona(pid)
    if not p or int(p["owner_id"]) != cq.from_user.id:
        await cq.answer("Not found", show_alert=True)
        return
    db.update_persona(pid, style_tag=sname)
    await cq.answer(f"Style set: {sname}")
    await _render_personas(cq, cq.from_user.id)


@router.callback_query(F.data.startswith("pid_pr:"))
async def cb_persona_prompt(cq: CallbackQuery, state: FSMContext) -> None:
    pid = int(cq.data.split(":", 1)[1])
    p = db.get_persona(pid)
    if not p or int(p["owner_id"]) != cq.from_user.id:
        await cq.answer("Not found", show_alert=True)
        return
    try:
        await cq.answer()
    except Exception:
        pass
    await state.set_state(EditPersonaStates.prompt)
    await state.update_data(edit_pid=pid)
    await safe_edit(
        cq,
        f"<b>✏️ Custom Vibe for {esc(p['label'])}</b>\n<i>{SEP}</i>\nShort Hinglish instruction bhejein (e.g. <i>'Cricket fan hai, hamesha excited baat karta hai'</i>):",
        KB([B("⬅️ Cancel", data=f"pid:{pid}", style="danger")]),
    )


@router.message(EditPersonaStates.prompt)
async def msg_persona_prompt(msg: Message, state: FSMContext) -> None:
    data = await state.get_data()
    pid = data.get("edit_pid")
    await state.clear()
    if not pid:
        await _render_personas(msg, msg.from_user.id)
        return
    p = db.get_persona(int(pid))
    if not p or int(p["owner_id"]) != msg.from_user.id:
        return
    db.update_persona(int(pid), persona_prompt=(msg.text or "").strip()[:300])
    await msg.answer("✅ Custom vibe save ho gaya!", reply_markup=KB([B("⬅️ Back to ID", data=f"pid:{pid}", style="primary")]))


@router.callback_query(F.data.startswith("pid_del:"))
async def cb_persona_delete(cq: CallbackQuery) -> None:
    pid = int(cq.data.split(":", 1)[1])
    if db.delete_persona(cq.from_user.id, pid):
        await cq.answer("🗑 ID removed!", show_alert=True)
    else:
        await cq.answer("Not found", show_alert=True)
    await _render_personas(cq, cq.from_user.id)

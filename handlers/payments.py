"""UPI paid plan purchase, QR checkout, UTR/screenshot submission, and Admin alert."""
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message

import db
from utils import B, KB, SEP, build_upi_url, esc, fmt_inr, generate_qr_png, normalize_url, safe_edit

router = Router(name="payments")


class PayStates(StatesGroup):
    proof = State()


@router.callback_query(F.data == "plans")
async def cb_plans(cq: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    try:
        await cq.answer()
    except Exception:
        pass
    plans = db.get_plans()
    lines = [
        "<b>💳 Choose Subscription Plan</b>",
        f"<i>{SEP}</i>",
        "Pay karne ke baad Admin approval milte hi aapke ID slots turant unlock ho jayenge:",
        "",
    ]
    rows = []
    for key in ("starter", "pro", "vip"):
        p = plans.get(key)
        if not p:
            continue
        dur = "Lifetime" if int(p.get("days", 30)) >= 3650 else f"{p['days']} Days"
        lines.append(
            f"<b>{esc(p['badge'])}</b> — <b>{fmt_inr(p['price'])}</b>\n"
            f"   <i>{dur} • Up to {p['max_ids']} Telegram IDs • {p['daily_msgs']} msgs/day</i>"
        )
        style = "success" if key == "pro" else "primary"
        rows.append([B(f"{p['badge']} — {fmt_inr(p['price'])}", data=f"buy:{key}", style=style)])
    support = normalize_url(str(db.get_setting("support_url", "") or ""))
    if support:
        rows.append([B("🆘 Need Help?", url=support, style="danger")])
    rows.append([B("⬅️ Back to Home", data="home")])
    await safe_edit(cq, "\n".join(lines), KB(*rows))


@router.callback_query(F.data.startswith("buy:"))
async def cb_buy(cq: CallbackQuery, state: FSMContext) -> None:
    plan_key = cq.data.split(":", 1)[1]
    plans = db.get_plans()
    plan = plans.get(plan_key)
    if not plan:
        await cq.answer("Plan nahi mila.", show_alert=True)
        return
    try:
        await cq.answer()
    except Exception:
        pass

    upi_id = str(db.get_setting("upi_id", "") or "").strip()
    upi_name = str(db.get_setting("upi_name", "CHAT SQUAD PRO") or "CHAT SQUAD PRO").strip()
    qr_file_id = str(db.get_setting("qr_file_id", "") or "").strip()
    amount = float(plan["price"])
    dur = "Lifetime" if int(plan.get("days", 30)) >= 3650 else f"{plan['days']} Days"

    await state.set_state(PayStates.proof)
    await state.update_data(plan_key=plan_key, amount=amount, duration_days=int(plan.get("days", 30)))

    caption = "\n".join([
        f"<b>💳 Checkout — {esc(plan['badge'])}</b>",
        f"<i>{SEP}</i>",
        f"• <b>Amount:</b> <code>{fmt_inr(amount)}</code>",
        f"• <b>Validity:</b> {dur}",
        f"• <b>ID Slots:</b> Up to {plan['max_ids']} IDs",
        f"• <b>UPI ID:</b> <code>{esc(upi_id or 'Admin se contact karein')}</code>",
        "",
        "📩 <b>Payment complete karne ke baad:</b>",
        "12-digit <b>UTR number</b> text mein bhejein <i>ya</i> payment <b>screenshot</b> send karein.",
    ])
    kb = KB([B("❌ Cancel", data="plans", style="danger")])

    msg = cq.message
    if msg:
        try:
            await msg.delete()
        except Exception:
            pass
        if qr_file_id:
            await msg.answer_photo(qr_file_id, caption=caption, reply_markup=kb, parse_mode="HTML")
            return
        if upi_id:
            upi_url = build_upi_url(upi_id, upi_name, amount, f"Plan {plan_key}")
            png = generate_qr_png(upi_url)
            if png:
                await msg.answer_photo(
                    BufferedInputFile(png, filename="upi_qr.png"),
                    caption=caption,
                    reply_markup=kb,
                    parse_mode="HTML",
                )
                return
        await msg.answer(caption, reply_markup=kb, parse_mode="HTML")


@router.message(PayStates.proof)
async def msg_pay_proof(msg: Message, state: FSMContext) -> None:
    data = await state.get_data()
    plan_key = data.get("plan_key")
    if not plan_key:
        await state.clear()
        await msg.answer("Session expired. Dubara /start karein.")
        return

    utr = ""
    shot_id = ""
    if msg.photo:
        shot_id = msg.photo[-1].file_id
        if msg.caption:
            utr = msg.caption.strip()[:40]
    elif msg.text:
        utr = msg.text.strip()[:40]
    else:
        await msg.answer("Please UTR text ya payment screenshot bhejein.")
        return

    if not shot_id and len(utr) < 6:
        await msg.answer("Valid 12-digit UTR number ya payment screenshot bhejein.")
        return

    pay, reason = db.create_payment(
        user_id=msg.from_user.id,
        plan_key=plan_key,
        duration_days=int(data.get("duration_days", 30)),
        amount=float(data.get("amount", 0)),
        utr=utr,
        screenshot_file_id=shot_id,
    )
    if reason == "dup_utr":
        await msg.answer("⚠️ Ye UTR number pehle hi submit ho chuka hai. Valid UTR ya Support se contact karein.")
        return
    if not pay:
        await msg.answer("❌ Payment submit nahi ho paya. Dubara try karein.")
        return

    await state.clear()
    await msg.answer(
        "\n".join([
            f"<b>✅ Payment Proof Submitted (#{pay['id']})</b>",
            f"<i>{SEP}</i>",
            f"• <b>Plan:</b> {esc(plan_key.upper())}",
            f"• <b>Amount:</b> {fmt_inr(pay['amount'])}",
            f"• <b>UTR:</b> <code>{esc(utr or 'Screenshot attached')}</code>",
            "",
            "⏳ Admin verify karke turant aapka access unlock kar denge!",
        ]),
        reply_markup=KB([B("🏠 Back to Home", data="home", style="primary")]),
        parse_mode="HTML",
    )

    # Notify all admins with one-tap Approve / Reject
    admin_text = "\n".join([
        f"<b>🔔 New Payment Request #{pay['id']}</b>",
        f"<i>{SEP}</i>",
        f"👤 <b>User:</b> {esc(msg.from_user.full_name)} (<code>{msg.from_user.id}</code>)",
        f"📦 <b>Plan:</b> {esc(plan_key.upper())} ({pay['duration_days']}d)",
        f"💰 <b>Amount:</b> {fmt_inr(pay['amount'])}",
        f"🧾 <b>UTR:</b> <code>{esc(utr or 'Screenshot')}</code>",
    ])
    adm_kb = KB(
        [
            B("✅ Approve & Unlock", data=f"adm_p_ok:{pay['id']}", style="success"),
            B("❌ Reject", data=f"adm_p_no:{pay['id']}", style="danger"),
        ],
        [B("⚙️ Open Admin Panel", data="adm", style="primary")],
    )
    for aid in db.get_all_admin_ids():
        try:
            if shot_id:
                await msg.bot.send_photo(aid, shot_id, caption=admin_text, reply_markup=adm_kb, parse_mode="HTML")
            else:
                await msg.bot.send_message(aid, admin_text, reply_markup=adm_kb, parse_mode="HTML")
        except Exception:
            pass

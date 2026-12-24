"""Group chat campaign CRUD, Start/Pause/Stop controls, and live transcript preview."""
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

import db
import session_manager
from utils import B, KB, SEP, chunk, esc, safe_edit

router = Router(name="chat_ctrl")


class NewCampaignStates(StatesGroup):
    group_ref = State()
    topic = State()
    delay = State()
    max_msgs = State()


class EditCampaignStates(StatesGroup):
    topic = State()
    delay = State()
    max_msgs = State()


async def _render_campaigns(target: CallbackQuery | Message, uid: int) -> None:
    camps = db.list_campaigns(uid)
    active_ids = len(db.list_personas(uid, active_only=True))
    lines = [
        "<b>🚀 Group Chat Campaigns</b>",
        f"<i>{SEP}</i>",
        f"👥 <b>Ready Active IDs:</b> <code>{active_ids}</code>",
        "",
    ]
    btns = []
    if not camps:
        lines.append("<i>Abhi koi group chat campaign nahi hai. Naya campaign banayein!</i>")
    else:
        for c in camps:
            running = session_manager.is_running(int(c["id"]))
            dot = "🟢" if running else ("⏸" if c["status"] == "paused" else "⚪")
            gname = esc(c.get("group_title") or c["group_ref"])
            lines.append(
                f"{dot} <b>#{c['id']}</b> {gname} — <code>{c['sent_count']}/{c['max_messages']}</code> "
                f"<i>({c['min_delay']}-{c['max_delay']}s)</i>"
            )
            btns.append(B(f"{dot} #{c['id']} {gname[:14]}", data=f"camp:{c['id']}", style="primary"))

    rows = [[B("➕ New Group Campaign", data="camp_new", style="success")]]
    for pair in chunk(btns, 2):
        rows.append(pair)
    rows.append([B("👥 Connected IDs", data="personas", style="primary"), B("⬅️ Home", data="home")])
    await safe_edit(target, "\n".join(lines), KB(*rows))


@router.callback_query(F.data == "campaigns")
async def cb_campaigns(cq: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    try:
        await cq.answer()
    except Exception:
        pass
    if not db.is_user_authorized(cq.from_user.id):
        await cq.answer("🔒 Pehle plan activate karein.", show_alert=True)
        return
    await _render_campaigns(cq, cq.from_user.id)


@router.callback_query(F.data == "camp_new")
async def cb_camp_new(cq: CallbackQuery, state: FSMContext) -> None:
    if not db.is_user_authorized(cq.from_user.id):
        await cq.answer("🔒 Pehle plan activate karein.", show_alert=True)
        return
    try:
        await cq.answer()
    except Exception:
        pass
    await state.set_state(NewCampaignStates.group_ref)
    text = "\n".join([
        "<b>➕ New Campaign — Step 1/4</b>",
        f"<i>{SEP}</i>",
        "Telegram Group ka <b>@username</b>, <b>t.me link</b>, ya numeric <b>Group ID</b> bhejein:",
        "Examples: <code>@mygroupchat</code> ya <code>-1001234567890</code>",
        "",
        "<i>Yaad rakhein: sabhi connected IDs us group mein joined honi chahiye.</i>",
    ])
    await safe_edit(cq, text, KB([B("❌ Cancel", data="campaigns", style="danger")]))


@router.message(NewCampaignStates.group_ref)
async def msg_camp_group(msg: Message, state: FSMContext) -> None:
    gref = (msg.text or "").strip()
    if len(gref) < 3:
        await msg.answer("Valid group @username ya numeric ID bhejein.")
        return
    await state.update_data(group_ref=gref)
    await state.set_state(NewCampaignStates.topic)
    await msg.answer(
        f"<b>💬 Step 2/4 — Conversation Topic</b>\n<i>{SEP}</i>\nGroup mein kis topic par real baatein chalani hain?\nExample: <i>'Best budget smartphone under 20k aur gaming experience'</i>",
        reply_markup=KB([B("❌ Cancel", data="campaigns", style="danger")]),
        parse_mode="HTML",
    )


@router.message(NewCampaignStates.topic)
async def msg_camp_topic(msg: Message, state: FSMContext) -> None:
    topic = (msg.text or "").strip()[:220]
    if len(topic) < 3:
        await msg.answer("Kam se kam 3 letters ka topic bhejein.")
        return
    await state.update_data(topic=topic)
    await state.set_state(NewCampaignStates.delay)
    floor = int(db.get_setting("min_delay_floor", 8) or 8)
    await msg.answer(
        f"<b>⏱ Step 3/4 — Typing Delay Range</b>\n<i>{SEP}</i>\nMessages ke beech random delay (seconds) choose karein (safety floor: <code>{floor}s</code>):",
        reply_markup=KB(
            [
                B("10–20s (Fast)", data="cdelay:10:20", style="primary"),
                B("15–35s (Natural)", data="cdelay:15:35", style="success"),
            ],
            [
                B("25–55s (Chill)", data="cdelay:25:55", style="primary"),
                B("45–90s (Slow)", data="cdelay:45:90", style="primary"),
            ],
            [B("❌ Cancel", data="campaigns", style="danger")],
        ),
        parse_mode="HTML",
    )


@router.callback_query(NewCampaignStates.delay, F.data.startswith("cdelay:"))
async def cb_camp_delay(cq: CallbackQuery, state: FSMContext) -> None:
    _, lo_s, hi_s = cq.data.split(":", 2)
    try:
        await cq.answer()
    except Exception:
        pass
    await state.update_data(min_delay=int(lo_s), max_delay=int(hi_s))
    await state.set_state(NewCampaignStates.max_msgs)
    await safe_edit(
        cq,
        f"<b>🎯 Step 4/4 — Total Messages Target</b>\n<i>{SEP}</i>\nKitne messages ke baad auto-stop karein?",
        KB(
            [B("25 Msgs", data="cmax:25", style="primary"), B("50 Msgs", data="cmax:50", style="success")],
            [B("100 Msgs", data="cmax:100", style="primary"), B("250 Msgs", data="cmax:250", style="primary")],
            [B("❌ Cancel", data="campaigns", style="danger")],
        ),
    )


@router.callback_query(NewCampaignStates.max_msgs, F.data.startswith("cmax:"))
async def cb_camp_max(cq: CallbackQuery, state: FSMContext) -> None:
    max_m = int(cq.data.split(":", 1)[1])
    data = await state.get_data()
    await state.clear()
    gref = data.get("group_ref")
    topic = data.get("topic")
    if not gref or not topic:
        await cq.answer("Expired, dubara try karein.", show_alert=True)
        await _render_campaigns(cq, cq.from_user.id)
        return
    camp = db.create_campaign(
        owner_id=cq.from_user.id,
        group_ref=gref,
        group_title="",
        topic=topic,
        min_delay=int(data.get("min_delay", 15)),
        max_delay=int(data.get("max_delay", 35)),
        max_messages=max_m,
    )
    await cq.answer(f"✅ Campaign #{camp['id']} created!", show_alert=True)
    await _render_campaign_detail(cq, int(camp["id"]), cq.from_user.id)


async def _render_campaign_detail(target: CallbackQuery | Message, cid: int, uid: int) -> None:
    c = db.get_campaign(cid)
    if not c or int(c["owner_id"]) != uid:
        await safe_edit(target, "❌ Campaign nahi mila.", KB([B("⬅️ Back", data="campaigns")]))
        return
    running = session_manager.is_running(cid)
    st = "🟢 LIVE RUNNING" if running else f"⚪ {esc(str(c['status']).upper())}"
    gname = esc(c.get("group_title") or c["group_ref"])
    err = session_manager.get_last_error(cid)
    lines = [
        f"<b>🚀 Campaign #{cid}</b>",
        f"<i>{SEP}</i>",
        f"• <b>Group:</b> {gname} (<code>{esc(c['group_ref'])}</code>)",
        f"• <b>Status:</b> {st}",
        f"• <b>Topic:</b> <i>{esc(c['topic'])}</i>",
        f"• <b>Delay:</b> <code>{c['min_delay']}–{c['max_delay']}s</code>",
        f"• <b>Progress:</b> <code>{c['sent_count']}/{c['max_messages']}</code> msgs",
    ]
    if err and not running:
        lines.append(f"\n⚠️ <b>Last Note:</b> <i>{esc(err)}</i>")

    rows = []
    if running:
        rows.append([
            B("⏸ Pause", data=f"camp_pause:{cid}", style="primary"),
            B("⏹ Stop", data=f"camp_stop:{cid}", style="danger"),
        ])
    else:
        rows.append([B("▶️ Start Live Group Chat", data=f"camp_start:{cid}", style="success")])
    rows.append([
        B("📜 Transcript", data=f"camp_log:{cid}", style="primary"),
        B("✏️ Edit Topic", data=f"camp_topic:{cid}", style="primary"),
    ])
    rows.append([
        B("🔄 Refresh", data=f"camp:{cid}", style="primary"),
        B("🗑 Delete", data=f"camp_del:{cid}", style="danger"),
    ])
    rows.append([B("⬅️ All Campaigns", data="campaigns")])
    await safe_edit(target, "\n".join(lines), KB(*rows))


@router.callback_query(F.data.startswith("camp:"))
async def cb_camp_detail(cq: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    cid = int(cq.data.split(":", 1)[1])
    try:
        await cq.answer()
    except Exception:
        pass
    await _render_campaign_detail(cq, cid, cq.from_user.id)


@router.callback_query(F.data.startswith("camp_start:"))
async def cb_camp_start(cq: CallbackQuery) -> None:
    cid = int(cq.data.split(":", 1)[1])
    c = db.get_campaign(cid)
    if not c or int(c["owner_id"]) != cq.from_user.id:
        await cq.answer("Not found", show_alert=True)
        return
    bot = cq.bot

    async def _notify(target_uid: int, text: str) -> None:
        if bot:
            await bot.send_message(target_uid, text, parse_mode="HTML")

    ok, info = await session_manager.start_campaign(cid, notify=_notify)
    await cq.answer(info[:190], show_alert=True)
    await _render_campaign_detail(cq, cid, cq.from_user.id)


@router.callback_query(F.data.startswith("camp_pause:"))
async def cb_camp_pause(cq: CallbackQuery) -> None:
    cid = int(cq.data.split(":", 1)[1])
    c = db.get_campaign(cid)
    if not c or int(c["owner_id"]) != cq.from_user.id:
        await cq.answer("Not found", show_alert=True)
        return
    await session_manager.pause_campaign(cid)
    await cq.answer("⏸ Paused!")
    await _render_campaign_detail(cq, cid, cq.from_user.id)


@router.callback_query(F.data.startswith("camp_stop:"))
async def cb_camp_stop(cq: CallbackQuery) -> None:
    cid = int(cq.data.split(":", 1)[1])
    c = db.get_campaign(cid)
    if not c or int(c["owner_id"]) != cq.from_user.id:
        await cq.answer("Not found", show_alert=True)
        return
    await session_manager.stop_campaign(cid)
    await cq.answer("⏹ Stopped!")
    await _render_campaign_detail(cq, cid, cq.from_user.id)


@router.callback_query(F.data.startswith("camp_log:"))
async def cb_camp_log(cq: CallbackQuery) -> None:
    cid = int(cq.data.split(":", 1)[1])
    c = db.get_campaign(cid)
    if not c or int(c["owner_id"]) != cq.from_user.id:
        await cq.answer("Not found", show_alert=True)
        return
    try:
        await cq.answer()
    except Exception:
        pass
    hist = db.get_recent_history(cid, limit=12)
    lines = [f"<b>📜 Recent Chat — Campaign #{cid}</b>", f"<i>{SEP}</i>"]
    if not hist:
        lines.append("<i>Abhi koi messages sent nahi hue hain.</i>")
    else:
        for h in hist:
            lines.append(f"<b>{esc(h['persona_label'])}:</b> {esc(h['text'])}")
    await safe_edit(cq, "\n".join(lines), KB([B("🔄 Refresh", data=f"camp_log:{cid}", style="primary"), B("⬅️ Back", data=f"camp:{cid}")]))


@router.callback_query(F.data.startswith("camp_topic:"))
async def cb_camp_topic(cq: CallbackQuery, state: FSMContext) -> None:
    cid = int(cq.data.split(":", 1)[1])
    c = db.get_campaign(cid)
    if not c or int(c["owner_id"]) != cq.from_user.id:
        await cq.answer("Not found", show_alert=True)
        return
    try:
        await cq.answer()
    except Exception:
        pass
    await state.set_state(EditCampaignStates.topic)
    await state.update_data(edit_cid=cid)
    await safe_edit(
        cq,
        f"<b>✏️ Edit Topic — Campaign #{cid}</b>\n<i>{SEP}</i>\nCurrent: <i>{esc(c['topic'])}</i>\n\nNaya topic bhejein:",
        KB([B("❌ Cancel", data=f"camp:{cid}", style="danger")]),
    )


@router.message(EditCampaignStates.topic)
async def msg_camp_edit_topic(msg: Message, state: FSMContext) -> None:
    data = await state.get_data()
    cid = data.get("edit_cid")
    await state.clear()
    if not cid:
        await _render_campaigns(msg, msg.from_user.id)
        return
    c = db.get_campaign(int(cid))
    if not c or int(c["owner_id"]) != msg.from_user.id:
        return
    db.update_campaign(int(cid), topic=(msg.text or "").strip()[:220])
    await msg.answer("✅ Topic updated!", reply_markup=KB([B("⬅️ Back to Campaign", data=f"camp:{cid}", style="primary")]))


@router.callback_query(F.data.startswith("camp_del:"))
async def cb_camp_del(cq: CallbackQuery) -> None:
    cid = int(cq.data.split(":", 1)[1])
    c = db.get_campaign(cid)
    if not c or int(c["owner_id"]) != cq.from_user.id:
        await cq.answer("Not found", show_alert=True)
        return
    await session_manager.stop_campaign(cid)
    db.delete_campaign(cq.from_user.id, cid)
    await cq.answer("🗑 Campaign deleted!", show_alert=True)
    await _render_campaigns(cq, cq.from_user.id)

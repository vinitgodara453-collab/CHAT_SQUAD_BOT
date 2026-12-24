# CHAT SQUAD PRO — Multi-ID AI Group Chat Bot

Premium inline-UI Telegram bot where the owner or **admin-approved paid users** can connect **4–5+ Telegram IDs** (Telethon `StringSession`) that talk to each other naturally inside a Telegram group with realistic typing indicators, reply flow, and Hinglish/English dialogue.

## Features
- **Premium Colored Inline UI** (no cluttered bottom reply keyboard)
- **Strict Approval + UPI Paywall**: Only admin-approved or paid users can connect IDs or run group chats
- **Plans Included**: Starter (7d, 3 IDs), Pro (30d, 5 IDs), VIP Lifetime (10 IDs) — prices editable live in `/admin`
- **Telethon OTP & 2FA Wizard**: Safely connects Telegram accounts directly inside the bot (OTP/2FA messages auto-deleted)
- **Natural Multi-ID Group Chat**:
  - AI dialogue via Gemini API (`gemini-2.5-flash`) + smart built-in Hinglish fallback
  - Personality styles (`Chill Friend`, `Funny One`, `Tech & Smart`, `Hype Host`, `Curious Newbie`) + custom prompts
  - Random delays with configurable safety floor, human typing simulation, natural `reply_to`, and `FloodWaitError` auto-pause
- **Full `/admin` Panel**: Approve/reject UPI payments, search/approve/revoke/ban users, edit plan prices, set Gemini API key & model, upload QR/banner, broadcast, maintenance mode

## Railway Deployment
1. Add a persistent Volume mounted at `/data` (auto-used for SQLite DB).
2. Add Environment Variables:
   - `BOT_TOKEN` (from `@BotFather`)
   - `ADMIN_IDS` (your numeric Telegram ID)
   - `API_ID` & `API_HASH` (from `https://my.telegram.org`)
   - `GEMINI_API_KEY` (optional, or add live in `/admin`)
   - `UPI_ID` & `UPI_NAME`
   - `SUPPORT_URL` (optional)
3. Deploy — `railway.json` starts `python bot.py` with `/health` healthcheck.

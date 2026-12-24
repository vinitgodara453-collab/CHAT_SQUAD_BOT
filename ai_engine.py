"""Natural Hinglish/English group dialogue generator (Gemini API + smart built-in fallback)."""
import random
from typing import Any

import aiohttp

import db

STYLE_PRESETS: dict[str, str] = {
    "Chill Friend": "Casual, relaxed Hinglish friend. Uses short friendly replies like 'haan bhai', 'sahi bola', 'true yaar'.",
    "Funny One": "Witty and light-hearted friend who jokes naturally without overdoing emojis.",
    "Tech & Smart": "Thoughtful and sharp friend who shares quick practical thoughts in easy Hinglish.",
    "Hype Host": "Energetic group member who keeps the conversation moving by asking natural follow-up questions.",
    "Curious Newbie": "Friendly curious person who reacts warmly and asks short casual questions.",
}

_FALLBACK_OPENERS = [
    "Bhai log aaj {topic} ke baare mein kya scene hai?",
    "Yaar koi batao {topic} par tum sabka kya view hai?",
    "Abhi yaad aaya, {topic} kafi trending chal raha hai aajkal.",
    "Aaj sab free ho kya? {topic} par thodi baat karte hain.",
]

_FALLBACK_REPLIES = [
    "Haan bhai bilkul sahi point hai.",
    "Agreed yaar, mujhe bhi yahi lagta hai.",
    "Haha true hai, aur tumne try kiya kya?",
    "Sahi bola, waise {topic} mein consistent rehna sabse important hai.",
    "Nice yaar, thoda detail mein batao kaise start kiya?",
    "Hmm ye angle interesting laga mujhe.",
    "Bilkul bhai, time ke saath sab samajh aa jata hai.",
    "Oh acha! Mujhe laga sirf mujhe hi aisa feel hota hai 😄",
    "100% sahi baat hai bhai.",
    "Wait sach mein? Ye to kaafi badiya lag raha hai.",
]


def _clean_reply(raw: str) -> str:
    txt = str(raw or "").strip().strip('"').strip("'")
    # Keep short and natural like real Telegram group messages
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    out = " ".join(lines[:2])
    return out[:220]


async def generate_reply(
    persona: dict[str, Any],
    topic: str,
    history: list[dict[str, Any]],
) -> str:
    api_key, model = db.get_gemini_config()
    if api_key:
        transcript = "\n".join(
            f"{h.get('persona_label', 'Member')}: {h.get('text', '')}"
            for h in history[-8:]
        )
        style_desc = STYLE_PRESETS.get(persona.get("style_tag", ""), persona.get("style_tag", "Friendly"))
        extra = str(persona.get("persona_prompt") or "").strip()
        prompt = (
            f"You are '{persona.get('label', 'Member')}' chatting naturally inside a casual Telegram group.\n"
            f"Personality: {style_desc} {extra}\n"
            f"Topic: {topic}\n\n"
            "Rules:\n"
            "- Write ONLY the single chat message (no name prefix, no quotes).\n"
            "- Keep it short (4 to 18 words), realistic, casual Hinglish (matching the group vibe).\n"
            "- React directly to the latest message if there is history.\n"
            "- Never mention being an AI, bot, or language model.\n"
            "- No spam, no links, no promotional pitches.\n\n"
            + (f"Recent chat:\n{transcript}\n\nYour natural reply:" if transcript else "Start the conversation naturally:")
        )
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.9, "maxOutputTokens": 90},
        }
        try:
            async with aiohttp.ClientSession() as sess:
                async with sess.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=15)) as r:
                    if r.status == 200:
                        data = await r.json()
                        cands = data.get("candidates") or []
                        if cands:
                            parts = ((cands[0].get("content") or {}).get("parts")) or []
                            if parts and parts[0].get("text"):
                                cleaned = _clean_reply(parts[0]["text"])
                                if cleaned:
                                    return cleaned
        except Exception:
            pass

    # Fallback natural dialogue when GEMINI_API_KEY is not configured
    if not history:
        return random.choice(_FALLBACK_OPENERS).format(topic=topic)
    last_text = str(history[-1].get("text") or "")
    choices = [m for m in _FALLBACK_REPLIES if m != last_text]
    return random.choice(choices or _FALLBACK_REPLIES).format(topic=topic)

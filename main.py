import os
import re
import traceback
from datetime import datetime, timedelta, timezone

import requests
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from google import genai

app = FastAPI()

# Keys (yeh Render ke Environment Variables se aayengi) — kabhi hardcode nahi karein
VERIFY_TOKEN = os.getenv("VERIFY_TOKEN", "styleon_secret_123")
WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN")
PHONE_NUMBER_ID = os.getenv("PHONE_NUMBER_ID")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

MODEL = "gemini-3.5-flash-lite"
GRAPH_API_VERSION = "v21.0"
CONTACT_NUMBER = "8076890631"
OPEN_MINUTES = 8 * 60 + 30      # 8:30 AM
CLOSE_MINUTES = 21 * 60 + 30    # 9:30 PM
IST = timezone(timedelta(hours=5, minutes=30))
SESSION_TTL = timedelta(hours=24)

SERVICES = [
    "Haircut", "Keratin", "Nano Plastia", "Hair Spa", "Korean Facial",
    "Cleanup", "Threading", "Waxing", "Hand Polishing", "Manicure",
    "Pedicure", "Bridal Package", "Groom Package", "Mehndi",
]
SERVICE_LIST = ", ".join(SERVICES)

SERVICE_KEYWORDS = {
    "hair cut": "Haircut",
    "haircut": "Haircut",
    "cut": "Haircut",
    "keratin": "Keratin",
    "nano": "Nano Plastia",
    "plastic": "Nano Plastia",
    "hair spa": "Hair Spa",
    "spa": "Hair Spa",
    "facial": "Korean Facial",
    "korean": "Korean Facial",
    "cleanup": "Cleanup",
    "clean up": "Cleanup",
    "thread": "Threading",
    "wax": "Waxing",
    "hand": "Hand Polishing",
    "manicure": "Manicure",
    "pedicure": "Pedicure",
    "bridal": "Bridal Package",
    "groom": "Groom Package",
    "mehndi": "Mehndi",
    "henna": "Mehndi",
}

client = genai.Client(api_key=GEMINI_API_KEY)
sessions = {}  # sender -> {"step": ..., "data": ..., "updated": datetime}


SYSTEM_PROMPT = """
Aap StyleOn Unisex Salon (Palam, Delhi) ke friendly AI assistant hain.
Timing: 8:30 AM se 9:30 PM (7 din open). Contact: 8076890631.
Services: Haircut, Keratin, Nano Plastia, Hair Spa, Korean Facial, Cleanup, Threading, Waxing, Hand Polishing, Manicure, Pedicure, Bridal & Groom Packages, Mehndi.
Customers se Hinglish mein polite aur short baat karein.
Agar customer booking karna chahe to unhe 'hi' likhne ke liye kaho — booking alag se step-by-step handle ki jaati hai.
"""


def now_ist():
    return datetime.now(IST)


def normalize(text):
    return (text or "").strip().lower()


def ask_gemini(text):
    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=f"{SYSTEM_PROMPT}\nCustomer: {text}\nAssistant:",
        )
        return response.text
    except Exception as e:
        print(f"[Gemini] ERROR: {type(e).__name__}: {e}")
        traceback.print_exc()
        return (
            "Maaf kijiye, abhi jawab nahi de pa raha. "
            f"Kripya {CONTACT_NUMBER} par call karein ya thodi der baad try karein."
        )


def match_service(text):
    t = normalize(text)
    for service in SERVICES:
        if service.lower() in t:
            return service
    for keyword, service in SERVICE_KEYWORDS.items():
        if keyword in t:
            return service
    return None


TIME_RE = re.compile(r"\b(\d{1,2})(?::|\.| )?(\d{2})?\s*(am|pm)?\b", re.I)


def parse_time(text):
    m = TIME_RE.search(normalize(text))
    if not m:
        return None

    hour = int(m.group(1))
    minute = int(m.group(2) or 0)
    meridiem = (m.group(3) or "").lower()

    if meridiem:
        if not 1 <= hour <= 12:
            return None
        if meridiem == "pm" and hour != 12:
            hour += 12
        elif meridiem == "am" and hour == 12:
            hour = 0
    else:
        if hour > 23:
            return None
        # "5:30" ko 5:30 PM maana jayega kyunki salon 8:30 AM se khulta hai
        if 1 <= hour < 8:
            hour += 12

    if minute > 59:
        return None

    total = hour * 60 + minute
    return total if OPEN_MINUTES <= total <= CLOSE_MINUTES else None


def format_time(total_minutes):
    hour, minute = divmod(total_minutes, 60)
    meridiem = "AM" if hour < 12 else "PM"
    return f"{hour % 12 or 12}:{minute:02d} {meridiem}"


DATE_FORMATS = [
    "%d %b %Y", "%d %B %Y", "%d %b", "%d %B",
    "%d/%m/%Y", "%d-%m-%Y", "%d/%m", "%d-%m", "%Y-%m-%d",
]


def parse_date(text):
    t = normalize(text)
    today = now_ist().date()

    if t in ("today", "aaj"):
        return today
    if t in ("tomorrow", "kal", "tomorow"):
        return today + timedelta(days=1)

    for fmt in DATE_FORMATS:
        try:
            parsed = datetime.strptime(t, fmt).date()
        except ValueError:
            continue

        if "%Y" in fmt:
            return parsed if parsed >= today else None

        parsed = parsed.replace(year=today.year)
        if parsed < today:
            parsed = parsed.replace(year=today.year + 1)
        return parsed

    return None


def get_session(sender):
    session = sessions.get(sender)
    if session and now_ist() - session["updated"] > SESSION_TTL:
        sessions.pop(sender, None)
        return None
    return session


def touch(session):
    session["updated"] = now_ist()


def booking_summary(data):
    return (
        f"Naam: {data['name']}\n"
        f"Service: {data['service']}\n"
        f"Date: {data['date']}\n"
        f"Time: {data['time']}"
    )


def handle_message(sender, text):
    t = normalize(text)

    if t in ("cancel", "cancel booking", "reset", "restart"):
        sessions.pop(sender, None)
        return "Booking cancel ho gayi. Nayi booking shuru karne ke liye 'hi' likhein."

    if t in ("hi", "hello", "hey", "namaste", "start", "book", "booking"):
        sessions[sender] = {"step": "name", "data": {}, "updated": now_ist()}
        return "Namaste! Main StyleOn ka booking assistant hoon. Aapka naam kya hai?"

    session = get_session(sender)
    if not session:
        return ask_gemini(text)

    step = session["step"]
    data = session["data"]

    if step == "name":
        if len(t) < 2:
            return "Aapka naam kya hai? (e.g. Akram)"
        data["name"] = text.strip()
        session["step"] = "service"
        touch(session)
        return f"Theek hai {data['name']}! Kaunsa service chahiye?\n{SERVICE_LIST}"

    if step == "service":
        service = match_service(t)
        if not service:
            return f"Ye service samajh nahi aayi. Kripya inme se chunin:\n{SERVICE_LIST}"
        data["service"] = service
        session["step"] = "date"
        touch(session)
        return f"{service} ke liye kis date ko appointment chahiye? (e.g. 25 Dec ya tomorrow)"

    if step == "date":
        date = parse_date(text)
        if not date:
            return "Date samajh nahi aayi. Kripya likhein: 25 Dec, 25/12, ya tomorrow."
        data["date"] = date.strftime("%d %b %Y")
        session["step"] = "time"
        touch(session)
        return f"{data['date']} ke liye kya time suit karega? (Salon timing: 8:30 AM - 9:30 PM)"

    if step == "time":
        minutes = parse_time(text)
        if minutes is None:
            return (
                "Time 8:30 AM se 9:30 PM ke beech hona chahiye. "
                "Kripya dobara likhein (e.g. 5:30 PM)."
            )
        data["time"] = format_time(minutes)
        session["step"] = "confirm"
        touch(session)
        return (
            "Confirm karein?\n"
            f"{booking_summary(data)}\n"
            "Reply karein 'yes' ya 'no'."
        )

    if step == "confirm":
        if t in ("yes", "y", "ha", "haan", "confirm", "ok", "okay", "ji"):
            summary = booking_summary(data)
            sessions.pop(sender, None)
            return (
                "Booking note ho gayi!\n"
                f"{summary}\n"
                f"Confirm ke liye hum aapko {CONTACT_NUMBER} par call karenge. Dhanyavaad!"
            )
        if t in ("no", "n", "nahi", "cancel", "change"):
            sessions.pop(sender, None)
            if t == "change":
                sessions[sender] = {"step": "name", "data": {}, "updated": now_ist()}
                return "Theek hai, nayi booking shuru karte hain. Aapka naam kya hai?"
            return "Theek hai, booking cancel. Dobara shuru karne ke liye 'hi' likhein."
        return "Kripya confirm ke liye 'yes' ya 'no' likhein."

    sessions.pop(sender, None)
    return ask_gemini(text)


def send_whatsapp_text(sender, reply_text):
    url = f"https://graph.facebook.com/{GRAPH_API_VERSION}/{PHONE_NUMBER_ID}/messages"
    headers = {
        "Authorization": f"Bearer {WHATSAPP_TOKEN}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": sender,
        "type": "text",
        "text": {"body": reply_text},
    }
    wa_response = requests.post(url, headers=headers, json=payload, timeout=30)

    # WhatsApp API response status aur body clear print karein (debugging ke liye)
    print(f"[WhatsApp] Send status: {wa_response.status_code}")
    if wa_response.ok:
        print(f"[WhatsApp] Message sent successfully: {wa_response.text}")
    else:
        print(
            f"[WhatsApp] ERROR - message send failed | "
            f"status={wa_response.status_code} | response={wa_response.text}"
        )


@app.get("/")
def home():
    return {"status": "StyleOn Salon Bot is Live!"}


@app.get("/webhook")
def verify_webhook(request: Request):
    params = request.query_params
    mode = params.get("hub.mode")
    token = params.get("hub.verify_token")
    challenge = params.get("hub.challenge")

    if mode == "subscribe" and token == VERIFY_TOKEN:
        return PlainTextResponse(content=challenge, status_code=200)
    return PlainTextResponse(content="Verification failed", status_code=403)


@app.post("/webhook")
async def receive_message(request: Request):
    data = await request.json()
    try:
        entry = data["entry"][0]["changes"][0]["value"]
        if "messages" in entry:
            msg = entry["messages"][0]
            sender = msg["from"]

            text_obj = msg.get("text") or {}
            if msg.get("type") != "text" or "body" not in text_obj:
                reply_text = "Kripya text message bhejein. Booking ke liye 'hi' likhein."
            else:
                reply_text = handle_message(sender, text_obj["body"])

            send_whatsapp_text(sender, reply_text)
    except Exception as e:
        print(f"[ERROR] Exception in /webhook: {type(e).__name__}: {e}")
        traceback.print_exc()

    return {"status": "ok"}

import os
import traceback
import requests
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from google import genai

app = FastAPI()

# Keys (yeh Render ke Environment Variables se aayengi)
VERIFY_TOKEN = os.getenv("VERIFY_TOKEN", "styleon_secret_123")
WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN")
PHONE_NUMBER_ID = os.getenv("PHONE_NUMBER_ID")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

client = genai.Client(api_key=GEMINI_API_KEY)

SYSTEM_PROMPT = """
Aap StyleOn Unisex Salon (Palam, Delhi) ke friendly AI booking assistant hain.
Timing: 8:30 AM se 9:30 PM (7 days open).
Contact: 8076890631.
Services: Haircut, Keratin, Nano Plastia, Hair Spa, Korean Facial, Cleanup, Threading, Waxing, Hand Polishing, Manicure, Pedicure, Bridal & Groom Packages, Mehndi.
Customers se Hinglish mein polite aur short baat karein. Booking ke liye unka Naam, Service, Date aur Time poochhein.
"""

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
            text = msg["text"]["body"]

            # Gemini AI se reply banwana
            response = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=f"{SYSTEM_PROMPT}\nCustomer: {text}\nAssistant:"
            )
            reply_text = response.text

            # WhatsApp par reply bhejna
            url = f"https://graph.facebook.com/v21.0/{PHONE_NUMBER_ID}/messages"
            headers = {
                "Authorization": f"Bearer {WHATSAPP_TOKEN}",
                "Content-Type": "application/json"
            }
            payload = {
                "messaging_product": "whatsapp",
                "to": sender,
                "type": "text",
                "text": {"body": reply_text}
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
    except Exception as e:
        print(f"[ERROR] Exception in /webhook: {type(e).__name__}: {e}")
        traceback.print_exc()

    return {"status": "ok"}

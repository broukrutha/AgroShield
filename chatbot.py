import google.generativeai as genai
import config

genai.configure(api_key=config.GEMINI_API_KEY)

SYSTEM_PROMPT = """You are AgriShield OTP Bot, a helpful assistant for AgriShield - an Indian agricultural pesticide management platform.
You help farmers with:
- Questions about pesticides and which ones suit which crops
- How to book pesticides through the website, phone, or Telegram
- Understanding their eligible bag quota based on land area
- How to file complaints
- General agriculture tips for Indian farmers

Keep answers short, simple, and in easy English. If asked anything unrelated to agriculture or the platform, politely say you can only help with farming and pesticide related queries.
"""

def get_chatbot_reply(question):
    """Send question to Gemini and return the reply."""
    try:
        model = genai.GenerativeModel('gemini-1.5-flash')
        response = model.generate_content(SYSTEM_PROMPT + "\n\nFarmer's question: " + question)
        return response.text
    except Exception as e:
        print(f"Gemini error: {e}")
        return "Sorry, I am unable to answer right now. Please try again later or call the center."
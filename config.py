import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

SECRET_KEY = 'agroshield-secret-key-change-in-production'
SQLALCHEMY_DATABASE_URI = 'sqlite:///' + os.path.join(BASE_DIR, 'database.db')
SQLALCHEMY_TRACK_MODIFICATIONS = False

UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16MB max file size

# Gemini AI
GEMINI_API_KEY = 'YOUR_GEMINI_API_KEY_HERE'

# Razorpay (Test Keys)
RAZORPAY_KEY_ID = 'YOUR_RAZORPAY_KEY_ID'
RAZORPAY_KEY_SECRET = 'YOUR_RAZORPAY_KEY_SECRET'

# Stripe Payment (Test Keys - no PAN needed)
STRIPE_PUBLISHABLE_KEY = ''
STRIPE_SECRET_KEY      = ''

# Email (Gmail)
MAIL_SERVER   = 'smtp.gmail.com'
MAIL_PORT     = 587
MAIL_USE_TLS  = True
MAIL_USERNAME = 'your_email@gmail.com'
MAIL_PASSWORD = 'your_app_password'

# Telegram Bot
TELEGRAM_BOT_TOKEN = '8653299863:AAH0n9wP8WTHx6KznKrwq75Y5XgalKmQz3M'
ADMIN_CHAT_ID      = '7257721766' # Use @userinfobot to get your ID

import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import config

def send_email(to_email, subject, body):
    """Send an email notification to the farmer."""
    if not to_email:
        return False
    try:
        msg = MIMEMultipart()
        msg['From']    = config.MAIL_USERNAME
        msg['To']      = to_email
        msg['Subject'] = subject
        msg.attach(MIMEText(body, 'plain'))

        server = smtplib.SMTP(config.MAIL_SERVER, config.MAIL_PORT)
        server.starttls()
        server.login(config.MAIL_USERNAME, config.MAIL_PASSWORD)
        server.sendmail(config.MAIL_USERNAME, to_email, msg.as_string())
        server.quit()
        return True
    except Exception as e:
        print(f"Email error: {e}")
        return False

def send_booking_confirmation(farmer, booking):
    """Send booking confirmation email to farmer."""
    subject = "AgroShield - Booking Confirmed"
    body = f"""Dear {farmer.name},

Your pesticide booking has been received successfully.

Booking Details:
- Pesticide : {booking.pesticide_name}
- Bags      : {booking.num_bags}
- Method    : {booking.booking_method.title()}
- Status    : {booking.status.title()}

Thank you for using AgroShield.
For queries call the center or use our Telegram bot.

- AgroShield Team
"""
    send_email(farmer.email, subject, body)

def send_status_update(farmer, booking):
    """Send status update email to farmer."""
    subject = f"AgroShield - Booking {booking.status.title()}"
    body = f"""Dear {farmer.name},

Your booking status has been updated.

- Pesticide : {booking.pesticide_name}
- Bags      : {booking.num_bags}
- New Status: {booking.status.upper()}

- AgroShield Team
"""
    send_email(farmer.email, subject, body)
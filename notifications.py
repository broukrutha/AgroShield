import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import config
from security import EMAIL_RE

log = logging.getLogger(__name__)
SMTP_TIMEOUT_SECONDS = 10


def send_email(to_email, subject, body):
    """Send an email notification; never raises (a mail outage must not break a booking)."""
    if not to_email or not EMAIL_RE.match(to_email) or not config.MAIL_USERNAME or not config.MAIL_PASSWORD:
        return False
    try:
        msg = MIMEMultipart()
        msg['From'] = config.MAIL_USERNAME
        msg['To'] = to_email
        msg['Subject'] = subject
        msg.attach(MIMEText(body, 'plain'))
        with smtplib.SMTP(config.MAIL_SERVER, config.MAIL_PORT, timeout=SMTP_TIMEOUT_SECONDS) as server:
            server.starttls()
            server.login(config.MAIL_USERNAME, config.MAIL_PASSWORD)
            server.sendmail(config.MAIL_USERNAME, to_email, msg.as_string())
        return True
    except (smtplib.SMTPException, OSError):
        log.warning("Email notification failed")
        return False


def send_booking_confirmation(farmer, booking):
    """Send booking confirmation email to farmer."""
    body = f"""Dear {farmer.name},

Your fertilizer booking has been received successfully.

Booking Details:
- Item      : {booking.pesticide_name}
- Bags      : {booking.num_bags}
- Method    : {booking.booking_method.title()}
- Status    : {booking.status.title()}

Thank you for using AgroShield.

- AgroShield Team
"""
    send_email(farmer.email, "AgroShield - Booking Received", body)


def send_status_update(farmer, booking):
    """Send status update email to farmer."""
    body = f"""Dear {farmer.name},

Your booking has been updated.

- Item      : {booking.pesticide_name}
- Bags      : {booking.num_bags}
- Status    : {booking.status.upper()}
- Payment   : {booking.payment_status.upper()}

- AgroShield Team
"""
    send_email(farmer.email, f"AgroShield - Booking {booking.status.title()}", body)

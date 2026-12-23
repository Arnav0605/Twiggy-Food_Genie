"""Email one-time codes. On when SMTP is configured (or OTP_CONSOLE=true for local use)."""
import os
import smtplib
from email.message import EmailMessage

CODE_MINUTES, MAX_ATTEMPTS, RESEND_SECONDS = 10, 5, 60


def enabled() -> bool:
    return bool(os.getenv("SMTP_HOST")) or os.getenv("OTP_CONSOLE", "").lower() == "true"


def send(to: str, subject: str, body: str):
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, os.environ["SMTP_USER"], to
    msg.set_content(body)
    with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587")), timeout=15) as smtp:
        smtp.starttls()
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(msg)


def send_code(email: str, code: str):
    if not os.getenv("SMTP_HOST"):
        print(f"[local only] verification code for {email}: {code}")
        return
    send(email, "Your Twiggy code",
         f"Your Twiggy verification code is {code}. It expires in {CODE_MINUTES} minutes.")

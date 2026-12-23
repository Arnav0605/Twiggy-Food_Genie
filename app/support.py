"""Customer support handoff: always saves a ticket, emails it if SUPPORT_EMAIL and SMTP are set."""
import os
import secrets
from . import otp
from .auth import now
from .db import SessionLocal
from .models import Contact, SupportTicket, User


def open_ticket(user_id: int, message: str) -> str:
    """Saves and forwards the request. Returns the reply, which only claims what happened."""
    with SessionLocal() as db:
        user, contact = db.get(User, user_id), db.get(Contact, user_id)
        ticket = SupportTicket(id=f"T-{secrets.token_hex(4)}", user_id=user_id,
                               message=message, created_at=now())
        db.add(ticket)
        db.commit()  # saved first, so a mail failure cannot lose it
        to = os.getenv("SUPPORT_EMAIL")
        if to and os.getenv("SMTP_HOST") and user.email:
            details = (f"Ticket {ticket.id}\nCustomer: {contact.name if contact else ''}\nEmail: {user.email}\n"
                       f"Phone: {contact.phone if contact else ''}\n\n{message}")
            try:
                otp.send(to, f"Support request {ticket.id}", details)
                ticket.emailed = True
                db.commit()
            except (OSError, KeyError) as error:
                print("support email error:", repr(error))
        if ticket.emailed:
            return (f"Your request {ticket.id} has been emailed to customer support with your name and contact "
                    f"details. They can reply to you at {user.email}. This chat is not a live agent.")
        direct = f" You can also email {to}." if to else ""
        return (f"I saved your request as {ticket.id}, but it has not been sent to a support agent yet, "
                f"and there is no live chat.{direct}")

import json
import os
from email.utils import parseaddr
from urllib.request import Request, urlopen

from django.core.mail.backends.base import BaseEmailBackend


class HttpEmailBackend(BaseEmailBackend):
    user_agent = "SalonRecettes/2.2"

    def send_messages(self, email_messages):
        delivered = 0
        for message in email_messages:
            request = Request(
                self.endpoint,
                data=json.dumps(self.payload(message)).encode(),
                headers={**self.auth_headers(), "Content-Type": "application/json",
                         "User-Agent": self.user_agent},
                method="POST",
            )
            try:
                with urlopen(request, timeout=10):
                    delivered += 1
            except OSError:
                if not self.fail_silently:
                    raise
        return delivered


class ResendBackend(HttpEmailBackend):
    endpoint = "https://api.resend.com/emails"

    def auth_headers(self):
        return {"Authorization": "Bearer " + os.environ["SALON_RESEND_API_KEY"]}

    def payload(self, message):
        return {"from": message.from_email, "to": message.recipients(),
                "subject": message.subject, "text": message.body}


class BrevoBackend(HttpEmailBackend):
    endpoint = "https://api.brevo.com/v3/smtp/email"

    def auth_headers(self):
        return {"api-key": os.environ["SALON_BREVO_API_KEY"]}

    def payload(self, message):
        name, address = parseaddr(message.from_email)
        return {
            "sender": {"email": address, "name": name or "Salon Recettes"},
            "to": [{"email": recipient} for recipient in message.recipients()],
            "subject": message.subject,
            "textContent": message.body,
        }

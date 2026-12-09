import json
import os
from urllib.request import Request, urlopen

from django.core.mail.backends.base import BaseEmailBackend


class ResendBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        delivered = 0
        for message in email_messages:
            payload = {
                "from": message.from_email,
                "to": message.recipients(),
                "subject": message.subject,
                "text": message.body,
            }
            request = Request(
                "https://api.resend.com/emails",
                data=json.dumps(payload).encode(),
                headers={
                    "Authorization": "Bearer " + os.environ["SALON_RESEND_API_KEY"],
                    "Content-Type": "application/json",
                    "User-Agent": "SalonRecettes/2.0",
                },
                method="POST",
            )
            try:
                with urlopen(request, timeout=10):
                    delivered += 1
            except OSError:
                if not self.fail_silently:
                    raise
        return delivered

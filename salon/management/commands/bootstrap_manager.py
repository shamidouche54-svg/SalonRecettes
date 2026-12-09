import os

from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand
from django.core.validators import validate_email


class Command(BaseCommand):
    help = "Create the initial manager if bootstrap credentials are configured."

    def handle(self, *args, **options):
        email = os.getenv("SALON_ADMIN_EMAIL", "").strip().lower()
        password = os.getenv("SALON_ADMIN_PASSWORD")
        if not email or not password:
            return

        users = get_user_model().objects
        if users.filter(is_staff=True).exists():
            return

        try:
            validate_email(email)
            if len(email) > 150:
                raise ValidationError("Adresse trop longue.")
            password_validation.validate_password(password)
        except ValidationError:
            self.stderr.write(self.style.WARNING(
                "Compte gérant non créé : vérifiez l’adresse e-mail et le mot de passe "
                "dans les variables d’environnement Render."
            ))
            return
        users.create_superuser(username=email, email=email, password=password)

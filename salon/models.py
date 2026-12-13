from decimal import Decimal

from django.conf import settings
from django.db import models

class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    otp_secret = models.CharField(max_length=64, blank=True)
    last_step = models.BigIntegerField(default=-1)

class Customer(models.Model):
    first_name = models.CharField(max_length=80, blank=True)
    reminder_channel = models.CharField(max_length=5, choices=[("email", "E-mail"), ("sms", "SMS")], default="email")
    name = models.CharField(max_length=150, db_index=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=40, blank=True)
    notes = models.TextField(blank=True, max_length=2000)
    loyalty_email_opt_in = models.BooleanField(default=False)
    loyalty_inactivity_opt_in = models.BooleanField(default=False)

    def __str__(self):
        return self.name


class PaymentMethod(models.TextChoices):
    UNKNOWN = "unknown", "Non renseigné"
    CARD = "card", "Carte"
    CASH = "cash", "Espèces"
    OTHER = "other", "Autre"


class CatalogItem(models.Model):
    name = models.CharField(max_length=80, unique=True)
    cents = models.PositiveIntegerField()
    active = models.BooleanField(default=True)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "name"]

    @property
    def selection(self):
        return f"{self.pk}:{self.cents}"

    @property
    def amount_input(self):
        return f"{Decimal(self.cents) / 100:.2f}"


class Service(models.Model):
    catalog_item = models.ForeignKey(CatalogItem, null=True, blank=True, on_delete=models.PROTECT)
    catalog_name = models.CharField(max_length=80, blank=True)
    catalog_price_cents = models.PositiveIntegerField(null=True, blank=True)
    price_note = models.CharField(max_length=160, blank=True)
    payment_method = models.CharField(max_length=10, choices=PaymentMethod.choices,
                                      default=PaymentMethod.UNKNOWN)
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="services")
    stylist = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    cents = models.PositiveIntegerField()
    created = models.DateTimeField(auto_now_add=True, db_index=True)
    request_id = models.UUIDField(unique=True)

    @property
    def amount_input(self):
        return f"{Decimal(self.cents) / 100:.2f}"

class Correction(models.Model):
    service = models.ForeignKey(Service, related_name="corrections", on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    before = models.PositiveIntegerField()
    after = models.PositiveIntegerField()
    before_method = models.CharField(max_length=10, choices=PaymentMethod.choices, blank=True)
    after_method = models.CharField(max_length=10, choices=PaymentMethod.choices, blank=True)
    created = models.DateTimeField(auto_now_add=True)

class AccessLink(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    digest = models.CharField(max_length=64, unique=True)
    purpose = models.CharField(max_length=10)
    expires = models.DateTimeField()
    used = models.BooleanField(default=False)

class Attempt(models.Model):
    key = models.CharField(max_length=64, unique=True)
    window = models.DateTimeField()
    count = models.PositiveIntegerField(default=0)


class Subscription(models.Model):
    class Status(models.TextChoices):
        TRIALING = "trialing", "Essai gratuit"
        ACTIVE = "active", "Actif"
        PAST_DUE = "past_due", "Paiement en retard"
        INACTIVE = "inactive", "Inactif"

    manager = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                   related_name="salon_subscription")
    stripe_customer_id = models.CharField(max_length=255, blank=True)
    stripe_subscription_id = models.CharField(max_length=255, blank=True, unique=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.TRIALING)
    trial_ends_at = models.DateTimeField(null=True, blank=True)
    current_period_ends_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def has_access(self):
        from django.utils import timezone

        if self.status == self.Status.ACTIVE:
            return self.current_period_ends_at is None or self.current_period_ends_at > timezone.now()
        return (self.status == self.Status.TRIALING and self.trial_ends_at is not None
                and self.trial_ends_at > timezone.now())


class DailyReconciliation(models.Model):
    day = models.DateField(unique=True)
    card_cents = models.PositiveIntegerField()
    cash_cents = models.PositiveIntegerField()
    other_cents = models.PositiveIntegerField()
    notes = models.CharField(max_length=500, blank=True)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)


def loyalty_card_code():
    import secrets

    return secrets.token_hex(8).upper()


class LoyaltyCard(models.Model):
    customer = models.OneToOneField(Customer, on_delete=models.PROTECT, related_name="loyalty_card")
    code = models.CharField(max_length=16, default=loyalty_card_code, unique=True, editable=False)
    points = models.PositiveSmallIntegerField(default=0)
    rewards_used = models.PositiveIntegerField(default=0)
    last_scan_at = models.DateTimeField(null=True, blank=True)
    inactivity_reminded_for = models.DateTimeField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(points__lte=6), name="loyalty_card_at_most_six_points"),
        ]


class LoyaltyEvent(models.Model):
    class Kind(models.TextChoices):
        PAID = "paid", "Passage payé"
        REWARD = "reward", "Coupe offerte"

    card = models.ForeignKey(LoyaltyCard, on_delete=models.PROTECT, related_name="events")
    stylist = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    service = models.OneToOneField(Service, on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="loyalty_event")
    kind = models.CharField(max_length=6, choices=Kind.choices)
    created = models.DateTimeField(auto_now_add=True)


class LoyaltyReminder(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "En attente"
        SENT = "sent", "Transmis au service e-mail"
        FAILED = "failed", "Échec de l’envoi"

    card = models.ForeignKey(LoyaltyCard, on_delete=models.PROTECT, related_name="reminders")
    cycle = models.PositiveIntegerField()
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["card", "cycle"], name="one_loyalty_reminder_per_cycle"),
        ]

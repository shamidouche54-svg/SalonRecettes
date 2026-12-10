import base64
import logging
import json
import os
import secrets
from datetime import timedelta
import re
from io import BytesIO
from urllib.request import Request, urlopen

import qrcode
from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt
from qrcode.image.svg import SvgPathFillImage

from .models import Customer, LoyaltyCard, LoyaltyEvent, LoyaltyReminder, Service
from .views import euros, protected, screen

POINTS_PER_REWARD = 6
logger = logging.getLogger(__name__)


def card_qr(code):
    qr_image = qrcode.make(code, image_factory=SvgPathFillImage)
    svg = BytesIO()
    qr_image.save(svg)
    return "data:image/svg+xml;base64," + base64.b64encode(svg.getvalue()).decode("ascii")


@protected(admin=True)
def manager_cards(request):
    if request.method == "POST":
        sent = send_due_reminders()
        return redirect(f"/fidelite/cartes/?envoyes={sent}")
    cards = LoyaltyCard.objects.select_related("customer").order_by("customer__name", "pk")
    return screen(request, "loyalty_cards", cards=cards)


@protected(admin=True)
def manager_card(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    if request.method == "POST":
        card, _ = LoyaltyCard.objects.get_or_create(customer=customer)
        if request.POST.get("action") == "reminder":
            send_reward_reminder(card.pk, card.rewards_used)
        return redirect("loyalty_card", pk=pk)

    card = LoyaltyCard.objects.filter(customer=customer).first()
    events = card.events.select_related("stylist").order_by("-created", "-pk")[:50] if card else ()
    reminder = card.reminders.filter(cycle=card.rewards_used).first() if card else None
    return screen(request, "loyalty_card", customer=customer, card=card, events=events, reminder=reminder,
                  qr_code=card_qr(card.code) if card else "",
                  slots=[index < card.points for index in range(POINTS_PER_REWARD)] if card else ())


def normalized_code(value):
    return value.replace(" ", "").replace("-", "").strip().upper()


def eligible_services(user, card):
    return Service.objects.filter(
        stylist=user, created__date=timezone.localdate(), loyalty_event__isnull=True, cents__gt=0,
    ).filter(Q(customer__isnull=True) | Q(customer=card.customer_id))


@protected()
def scan(request):
    if request.user.is_staff:
        return HttpResponseForbidden()
    selection = request.GET.get("prestation", "")
    if selection and not re.fullmatch(r"[0-9]{1,15}", selection):
        return screen(request, "loyalty_scan", error="Prestation invalide.")
    if request.method != "POST":
        return screen(request, "loyalty_scan", selection=selection)
    code = normalized_code(request.POST.get("code", "")[:32])
    card = LoyaltyCard.objects.filter(code=code).first() if re.fullmatch(r"[A-F0-9]{16}", code) else None
    if not card:
        return screen(request, "loyalty_scan", selection=selection,
                      error="Carte inconnue. Vérifiez le QR code ou le code imprimé.")

    LoyaltyCard.objects.filter(pk=card.pk).update(last_scan_at=timezone.now())
    ready = card.points == POINTS_PER_REWARD
    services = ()
    selected = None
    if not ready:
        eligible = eligible_services(request.user, card)
        if selection:
            item = eligible.filter(pk=int(selection)).first()
            if item:
                selected = (item, euros(item.cents))
        else:
            services = [(item, euros(item.cents)) for item in eligible.order_by("-created", "-pk")[:50]]
    return screen(request, "loyalty_scan", scanned_code=code, services=services, selected=selected,
                  selection=selection, reward_available=ready, cycle=card.rewards_used,
                  points=card.points, slots=[index < card.points for index in range(POINTS_PER_REWARD)])


@require_POST
@protected()
def record_loyalty(request):
    if request.user.is_staff:
        return HttpResponseForbidden()
    code = normalized_code(request.POST.get("code", "")[:32])
    with transaction.atomic():
        card = LoyaltyCard.objects.select_for_update().filter(code=code).first()
        if not card:
            return screen(request, "loyalty_scan", error="Carte inconnue.")

        action = request.POST.get("action")
        cycle = request.POST.get("cycle", "")
        if cycle != str(card.rewards_used):
            return screen(request, "loyalty_scan", error="Cette opération a déjà été traitée. Scannez à nouveau la carte.")
        if action == "reward" and card.points == POINTS_PER_REWARD:
            LoyaltyEvent.objects.create(card=card, stylist=request.user, kind=LoyaltyEvent.Kind.REWARD)
            card.points = 0
            card.rewards_used += 1
            card.save(update_fields=["points", "rewards_used"])
            notice = "Coupe offerte validée. Nouveau solde : 0/6 points."
        elif action == "paid" and card.points < POINTS_PER_REWARD:
            identifier = request.POST.get("service", "")
            if not re.fullmatch(r"[0-9]{1,15}", identifier):
                return screen(request, "loyalty_scan", error="Sélectionnez une prestation.")
            service = eligible_services(request.user, card).select_for_update(of=("self",)).filter(
                pk=int(identifier)
            ).first()
            if not service:
                return screen(request, "loyalty_scan", error="Cette prestation ne peut plus être associée à la carte.")
            # Recheck after getting the row lock in case another card credited it while we waited.
            if LoyaltyEvent.objects.filter(service=service).exists():
                return screen(request, "loyalty_scan", error="Ce passage a déjà été enregistré.")
            if service.customer_id is None:
                service.customer_id = card.customer_id
                service.save(update_fields=["customer"])
            LoyaltyEvent.objects.create(card=card, stylist=request.user, service=service, kind=LoyaltyEvent.Kind.PAID)
            card.points += 1
            card.save(update_fields=["points"])
            notice = f"Passage enregistré. {card.points}/6 points."
            if card.points == POINTS_PER_REWARD:
                notice += " La prochaine coupe est offerte."
        else:
            return screen(request, "loyalty_scan", error="Cette opération n’est plus disponible. Scannez à nouveau la carte.")
    return screen(request, "loyalty_scan", notice=notice)


def send_reward_reminder(card_id, cycle):
    with transaction.atomic():
        card = LoyaltyCard.objects.select_for_update(of=("self",)).select_related("customer").get(pk=card_id)
        customer = card.customer
        reached = card.events.filter(kind=LoyaltyEvent.Kind.PAID).order_by("-created").values_list("created", flat=True).first()
        if (card.rewards_used != cycle or card.points != POINTS_PER_REWARD
                or not customer.loyalty_email_opt_in or not reminder_address(customer)
                or not reached or timezone.now() < reached + timedelta(days=21)):
            return False
        reminder, _ = LoyaltyReminder.objects.get_or_create(card=card, cycle=cycle)
        if reminder.status == LoyaltyReminder.Status.SENT:
            return False

        sent = send_customer_reminder(
            customer, "Votre prochaine coupe est offerte",
            "Salon Recettes : votre prochaine coupe est offerte. Presentez votre carte de fidelite au salon.",
            f"Bonjour {customer.first_name or customer.name},\n\nVotre prochaine coupe est toujours offerte. "
            "Présentez votre carte QR au salon lors de votre visite.\n\nÀ bientôt,\nL’équipe du salon",
        )
        reminder.status = LoyaltyReminder.Status.SENT if sent else LoyaltyReminder.Status.FAILED
        reminder.save(update_fields=["status", "updated_at"])
        return sent


def mobile_number(value):
    compact = re.sub(r"[ .()\-]", "", value)
    if re.fullmatch(r"0[67][0-9]{8}", compact):
        compact = "+33" + compact[1:]
    return compact if re.fullmatch(r"\+[1-9][0-9]{7,14}", compact) else ""


def reminder_address(customer):
    if customer.reminder_channel == "sms":
        return mobile_number(customer.phone)
    return customer.email


def send_customer_reminder(customer, subject, sms_text, email_text):
    if customer.reminder_channel == "email":
        return send_loyalty_email(customer.email, subject, email_text)
    sender = os.environ.get("SALON_BREVO_SMS_SENDER", "")
    token = os.environ.get("SALON_BREVO_API_KEY", "")
    recipient = mobile_number(customer.phone)
    if not sender or not token or not recipient:
        return False
    request = Request(
        "https://api.brevo.com/v3/transactionalSMS/send",
        data=json.dumps({"sender": sender, "recipient": recipient, "content": sms_text, "type": "transactional"}).encode(),
        headers={"api-key": token, "Content-Type": "application/json"}, method="POST",
    )
    try:
        with urlopen(request, timeout=10):
            return True
    except OSError as error:
        logger.warning("Échec du rappel SMS, type=%s", type(error).__name__)
        return False


def send_loyalty_email(email, subject, body):
    if settings.EMAIL_BACKEND == "django.core.mail.backends.smtp.EmailBackend" and not settings.EMAIL_HOST:
        return False
    try:
        return bool(send_mail(subject, body, None, [email]))
    except OSError as error:
        logger.warning("Échec du rappel fidélité, type=%s", type(error).__name__)
        return False


def send_inactivity_reminder(card_id):
    with transaction.atomic():
        card = LoyaltyCard.objects.select_for_update(of=("self",)).select_related("customer").get(pk=card_id)
        customer = card.customer
        if not customer.loyalty_inactivity_opt_in or not reminder_address(customer) or card.points == POINTS_PER_REWARD:
            return False
        last_visit = card.events.order_by("-created").values_list("created", flat=True).first()
        activity = max(value for value in (last_visit, card.last_scan_at, card.created) if value)
        if timezone.now() < activity + timedelta(days=28) or card.inactivity_reminded_for == activity:
            return False
        sent = send_customer_reminder(
            customer, "Un rappel de votre carte de fidélité",
            "Salon Recettes : pensez a presenter votre carte de fidelite lors de votre prochaine visite.",
            f"Bonjour {customer.first_name or customer.name},\n\nPensez à présenter votre carte de fidélité "
            "lors de votre prochaine visite au salon.\n\nÀ bientôt,\nL’équipe du salon",
        )
        if sent:
            card.inactivity_reminded_for = activity
            card.save(update_fields=["inactivity_reminded_for"])
        return sent


def send_due_reminders():
    cards = LoyaltyCard.objects.filter(
        Q(customer__loyalty_email_opt_in=True, points=POINTS_PER_REWARD)
        | Q(customer__loyalty_inactivity_opt_in=True, points__lt=POINTS_PER_REWARD)
    )
    sent = 0
    for card_id, points, cycle in cards.values_list("pk", "points", "rewards_used").iterator():
        if points == POINTS_PER_REWARD:
            sent += send_reward_reminder(card_id, cycle)
        else:
            sent += send_inactivity_reminder(card_id)
    return sent


@csrf_exempt
@require_POST
def scheduled_reminders(request):
    secret = os.environ.get("SALON_REMINDER_TOKEN", "")
    supplied = request.headers.get("Authorization", "")
    if not secret or not secrets.compare_digest(supplied.encode(), f"Bearer {secret}".encode()):
        return HttpResponseForbidden()
    return JsonResponse({"sent": send_due_reminders()})


@cache_control(public=True, max_age=86400)
def scanner_script(request):
    return FileResponse((settings.BASE_DIR / "salon/assets/jsQR.min.js").open("rb"),
                        content_type="application/javascript")

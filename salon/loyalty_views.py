import base64
import re
from io import BytesIO

import qrcode
from django.conf import settings
from django.db import transaction
from django.http import FileResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_POST
from qrcode.image.svg import SvgPathFillImage

from .models import Customer, LoyaltyCard, LoyaltyEvent, Service
from .views import euros, protected, screen

POINTS_PER_REWARD = 6


def card_qr(code):
    qr_image = qrcode.make(code, image_factory=SvgPathFillImage)
    svg = BytesIO()
    qr_image.save(svg)
    return "data:image/svg+xml;base64," + base64.b64encode(svg.getvalue()).decode("ascii")


@protected(admin=True)
def manager_cards(request):
    cards = LoyaltyCard.objects.select_related("customer").order_by("customer__name", "pk")
    return screen(request, "loyalty_cards", cards=cards)


@protected(admin=True)
def manager_card(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    if request.method == "POST":
        LoyaltyCard.objects.get_or_create(customer=customer)
        return redirect("loyalty_card", pk=pk)

    card = LoyaltyCard.objects.filter(customer=customer).first()
    events = card.events.select_related("stylist").order_by("-created", "-pk")[:50] if card else ()
    return screen(request, "loyalty_card", customer=customer, card=card, events=events,
                  qr_code=card_qr(card.code) if card else "",
                  slots=[index < card.points for index in range(POINTS_PER_REWARD)] if card else ())


def normalized_code(value):
    return value.replace(" ", "").replace("-", "").strip().upper()


def eligible_services(user, card):
    from django.db.models import Q

    return Service.objects.filter(
        stylist=user, created__date=timezone.localdate(), loyalty_event__isnull=True, cents__gt=0,
    ).filter(Q(customer__isnull=True) | Q(customer=card.customer_id))


@protected()
def scan(request):
    if request.user.is_staff:
        return HttpResponseForbidden()
    if request.method != "POST":
        return screen(request, "loyalty_scan")
    code = normalized_code(request.POST.get("code", "")[:32])
    card = LoyaltyCard.objects.filter(code=code).first() if re.fullmatch(r"[A-F0-9]{16}", code) else None
    if not card:
        return screen(request, "loyalty_scan", error="Carte inconnue. Vérifiez le QR code ou le code imprimé.")
    services = ()
    if card.points < POINTS_PER_REWARD:
        services = [(item, euros(item.cents)) for item in eligible_services(request.user, card)
                    .order_by("-created", "-pk")[:50]]
    return screen(request, "loyalty_scan", scanned_code=code, services=services,
                  reward_available=card.points == POINTS_PER_REWARD, cycle=card.rewards_used)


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
            notice = "Coupe offerte validée."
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
            notice = "Passage enregistré."
        else:
            return screen(request, "loyalty_scan", error="Cette opération n’est plus disponible. Scannez à nouveau la carte.")
    return screen(request, "loyalty_scan", notice=notice)


@cache_control(public=True, max_age=86400)
def scanner_script(request):
    return FileResponse((settings.BASE_DIR / "salon/assets/jsQR.min.js").open("rb"),
                        content_type="application/javascript")

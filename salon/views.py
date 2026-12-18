import base64
import hashlib
import re
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import wraps
from io import BytesIO

import pyotp
import qrcode
from qrcode.image.svg import SvgPathFillImage
from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login, logout, password_validation
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import F
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt

from .models import AccessLink, Attempt, CatalogItem, Correction, PaymentMethod, Profile, Service, Subscription

User = get_user_model()

def screen(request, page, **context):
    return render(request, "salon.html", {"page": page, "session_idle_seconds": settings.SESSION_COOKIE_AGE, **context})

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def allowed(request, action, identity=""):
    now = timezone.now()
    keys = [(request.META.get("REMOTE_ADDR", ""), 35)]
    if identity:
        keys.append((identity, 6))
    result = True
    for value, maximum in keys:
        key = digest(f"{action}:{maximum}:{value}")
        Attempt.objects.get_or_create(key=key, defaults={"window": now})
        Attempt.objects.filter(key=key, window__lte=now-timedelta(minutes=15)).update(window=now, count=0)
        if not Attempt.objects.filter(key=key, count__lt=maximum).update(count=F("count")+1):
            result = False
    return result

def protected(admin=False, subscription=True):
    def decorator(fn):
        @never_cache
        @wraps(fn)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect("/connexion/")
            if admin and not request.user.is_staff:
                return HttpResponseForbidden()
            if request.user.is_staff and not request.session.get("verified"):
                logout(request)
                return redirect("/connexion/")
            if request.user.is_staff:
                plan, _ = Subscription.objects.get_or_create(
                    manager=request.user,
                    defaults={"trial_ends_at": timezone.now() + timedelta(days=settings.SUBSCRIPTION_TRIAL_DAYS)},
                )
                if subscription and not plan.has_access:
                    return redirect("/abonnement/")
            if request.headers.get("X-Salon-Refresh") != "1":
                request.session.set_expiry(settings.SESSION_COOKIE_AGE)
            return fn(request, *args, **kwargs)
        return wrapper
    return decorator

@never_cache
def signin(request):
    if request.user.is_authenticated:
        return redirect("/")
    if request.method == "POST":
        email = request.POST.get("email", "").strip().lower()[:150]
        if allowed(request, "password", email):
            user = authenticate(request, username=email, password=request.POST.get("password", "")[:1024])
            if user:
                if user.is_staff:
                    Subscription.objects.get_or_create(
                        manager=user,
                        defaults={"trial_ends_at": timezone.now() + timedelta(days=settings.SUBSCRIPTION_TRIAL_DAYS)},
                    )
                    request.session.cycle_key()
                    request.session.pop("otp_setup", None)
                    request.session["pending"] = [user.pk, int(timezone.now().timestamp()), user.get_session_auth_hash()]
                    request.session.set_expiry(300)
                    return redirect("/verification/")
                login(request, user)
                request.session.set_expiry(settings.SESSION_COOKIE_AGE)
                return redirect("/")
        return screen(request, "login", error="Identifiants incorrects ou trop de tentatives. Réessayez dans quelques minutes.")
    return screen(request, "login")

@never_cache
def verify(request):
    pending = request.session.get("pending")
    now = timezone.now()
    if not pending or now.timestamp() - pending[1] > 300:
        return redirect("/connexion/")
    user = User.objects.filter(pk=pending[0], is_active=True, is_staff=True).first()
    if not user or not secrets.compare_digest(pending[2], user.get_session_auth_hash()):
        return redirect("/connexion/")
    profile, _ = Profile.objects.get_or_create(user=user)
    setup = not profile.otp_secret
    if setup and "otp_setup" not in request.session:
        request.session["otp_setup"] = pyotp.random_base32()
    secret = profile.otp_secret or request.session["otp_setup"]
    error = ""
    if request.method == "POST":
        code = request.POST.get("code", "")
        if allowed(request, "otp", str(user.pk)) and re.fullmatch(r"[0-9]{6}", code):
            totp = pyotp.TOTP(secret)
            step = int(now.timestamp()) // 30
            for candidate in (step, step-1, step+1):
                if secrets.compare_digest(totp.at(candidate*30), code):
                    updated = Profile.objects.filter(pk=profile.pk, otp_secret=profile.otp_secret,
                                                     last_step__lt=candidate).update(otp_secret=secret, last_step=candidate)
                    if updated:
                        login(request, user)
                        request.session.pop("pending", None)
                        request.session.pop("otp_setup", None)
                        request.session["verified"] = True
                        request.session.set_expiry(settings.SESSION_COOKIE_AGE)
                        return redirect("/")
                    break
        error = "Code incorrect, déjà utilisé ou trop de tentatives."
    qr_code = ""
    if setup:
        uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="Salon Recettes")
        qr_image = qrcode.make(uri, image_factory=SvgPathFillImage)
        svg = BytesIO()
        qr_image.save(svg)
        qr_code = "data:image/svg+xml;base64," + base64.b64encode(svg.getvalue()).decode("ascii")
    return screen(request, "otp", error=error, setup_key=secret if setup else "", qr_code=qr_code)

@require_POST
@protected()
def session_activity(request):
    return HttpResponse(status=204)


@protected(subscription=False)
def subscription_page(request):
    if not request.user.is_staff:
        return HttpResponseForbidden()
    plan, _ = Subscription.objects.get_or_create(
        manager=request.user,
        defaults={"trial_ends_at": timezone.now() + timedelta(days=settings.SUBSCRIPTION_TRIAL_DAYS)},
    )
    return screen(request, "subscription", plan=plan,
                  stripe_ready=bool(settings.STRIPE_SECRET_KEY and settings.STRIPE_PRICE_ID))


@require_POST
@protected(subscription=False)
def subscription_checkout(request):
    if not request.user.is_staff:
        return HttpResponseForbidden()
    if not settings.STRIPE_SECRET_KEY or not settings.STRIPE_PRICE_ID:
        return screen(request, "subscription", error="Le paiement en ligne n’est pas encore configuré.",
                      plan=Subscription.objects.get_or_create(manager=request.user)[0], stripe_ready=False)
    import stripe
    stripe.api_key = settings.STRIPE_SECRET_KEY
    plan, _ = Subscription.objects.get_or_create(manager=request.user)
    session = stripe.checkout.Session.create(
        mode="subscription",
        line_items=[{"price": settings.STRIPE_PRICE_ID, "quantity": 1}],
        customer=plan.stripe_customer_id or None,
        customer_email=None if plan.stripe_customer_id else request.user.email,
        client_reference_id=str(request.user.pk),
        metadata={"manager_id": str(request.user.pk)},
        subscription_data={"metadata": {"manager_id": str(request.user.pk)}},
        success_url=f"{settings.PUBLIC_URL}/abonnement/?paiement=retour",
        cancel_url=f"{settings.PUBLIC_URL}/abonnement/?paiement=annule",
    )
    return redirect(session.url)


@require_POST
@protected(subscription=False)
def subscription_portal(request):
    if not request.user.is_staff:
        return HttpResponseForbidden()
    plan = Subscription.objects.filter(manager=request.user).first()
    if not plan or not plan.stripe_customer_id or not settings.STRIPE_SECRET_KEY:
        return redirect("/abonnement/")
    import stripe
    stripe.api_key = settings.STRIPE_SECRET_KEY
    session = stripe.billing_portal.Session.create(
        customer=plan.stripe_customer_id,
        return_url=f"{settings.PUBLIC_URL}/abonnement/",
    )
    return redirect(session.url)


@csrf_exempt
@require_POST
def stripe_webhook(request):
    if not settings.STRIPE_WEBHOOK_SECRET:
        return HttpResponse(status=503)
    import stripe
    try:
        event = stripe.Webhook.construct_event(
            request.body, request.headers.get("Stripe-Signature", ""), settings.STRIPE_WEBHOOK_SECRET,
        )
    except (ValueError, stripe.error.SignatureVerificationError):
        return HttpResponse(status=400)
    kind = event["type"]
    obj = event["data"]["object"]
    if kind == "checkout.session.completed":
        manager_id = (obj.get("metadata") or {}).get("manager_id") or obj.get("client_reference_id")
        if manager_id and obj.get("mode") == "subscription":
            Subscription.objects.filter(manager_id=manager_id).update(
                stripe_customer_id=obj.get("customer") or "",
                stripe_subscription_id=obj.get("subscription") or "",
            )
    elif kind.startswith("customer.subscription."):
        manager_id = (obj.get("metadata") or {}).get("manager_id")
        plan = Subscription.objects.filter(manager_id=manager_id).first() if manager_id else None
        if plan:
            items = (obj.get("items") or {}).get("data", [])
            end = max((item.get("current_period_end", 0) for item in items), default=0)
            plan.stripe_customer_id = obj.get("customer") or plan.stripe_customer_id
            plan.stripe_subscription_id = obj.get("id") or plan.stripe_subscription_id
            status = obj.get("status", "inactive")
            plan.status = status if status in Subscription.Status.values else Subscription.Status.INACTIVE
            plan.current_period_ends_at = datetime.fromtimestamp(end, tz=UTC) if end else None
            plan.save(update_fields=["stripe_customer_id", "stripe_subscription_id", "status",
                                     "current_period_ends_at", "updated_at"])
    return HttpResponse(status=200)

@require_POST
def signout(request):
    logout(request)
    return redirect("/connexion/")

def deliver(user, purpose):
    token = secrets.token_urlsafe(32)
    link = AccessLink.objects.create(user=user, digest=digest(token), purpose=purpose,
                                      expires=timezone.now()+timedelta(hours=24 if purpose=="invite" else 1))
    url = f"{settings.PUBLIC_URL}/acces/{token}/"
    sent = False
    smtp_unconfigured = (
        settings.EMAIL_BACKEND == "django.core.mail.backends.smtp.EmailBackend"
        and not settings.EMAIL_HOST
    )
    if not smtp_unconfigured:
        try:
            sent = bool(send_mail(
                "Votre accès à Salon Recettes",
                f"Définissez votre mot de passe via ce lien à usage unique :\n{url}",
                None, [user.email],
            ))
        except OSError:
            pass
    if not sent and purpose != "invite":
        link.delete()
        return False, ""
    AccessLink.objects.filter(user=user, purpose=purpose, pk__lt=link.pk).update(used=True)
    return sent, "" if sent else url

@never_cache
def forgot(request):
    if request.method == "POST":
        email = request.POST.get("email", "").strip().lower()[:150]
        if allowed(request, "forgot", email):
            user = User.objects.filter(username=email, is_active=True).first()
            if user and user.has_usable_password():
                deliver(user, "reset")
        return screen(request, "forgot", notice="Si un compte est associé à cette adresse, un lien vous sera envoyé.")
    return screen(request, "forgot")

def revoke(user):
    for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        if session.get_decoded().get("_auth_user_id") == str(user.pk):
            session.delete()

@never_cache
def activate(request, token):
    link = AccessLink.objects.select_related("user").filter(digest=digest(token), used=False,
                                                              expires__gt=timezone.now()).first()
    if not link or (link.purpose == "reset" and not link.user.is_active):
        return screen(request, "invalid")
    if request.method == "POST":
        password = request.POST.get("password", "")
        if len(password) > 1024:
            return screen(request, "activate", error="Mot de passe trop long.")
        try:
            password_validation.validate_password(password, link.user)
        except ValidationError as error:
            return screen(request, "activate", error=" ".join(error.messages))
        with transaction.atomic():
            if not AccessLink.objects.filter(pk=link.pk, used=False, expires__gt=timezone.now()).update(used=True):
                return screen(request, "invalid")
            link.user.set_password(password)
            if link.purpose == "invite":
                link.user.is_active = True
            link.user.save()
            AccessLink.objects.filter(user=link.user).update(used=True)
            revoke(link.user)
        return redirect("/connexion/")
    return screen(request, "activate")

def euros(cents):
    return f"{Decimal(cents)/100:,.2f}".replace(",", " ").replace(".", ",") + " €"

def amount(request):
    value = request.POST.get("amount", "").strip().replace(",", ".")
    if not re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,2})?", value) or Decimal(value) <= 0:
        raise ValueError("Saisissez un montant positif avec deux décimales au maximum.")
    return int(Decimal(value)*100)

def ledger(request, error="", entry_data=None):
    today = timezone.localdate()
    selected = today
    if request.user.is_staff:
        try:
            selected = date.fromisoformat(request.GET.get("date", today.isoformat()))
        except ValueError:
            pass
    entries = Service.objects.filter(created__date=selected).select_related("stylist").prefetch_related(
        "corrections__actor").order_by("-created")
    if not request.user.is_staff:
        entries = entries.filter(stylist=request.user)
    totals = {user.pk: [user.first_name or user.username, 0, 0] for user in
              User.objects.filter(is_staff=False, is_active=True).order_by("first_name")} if request.user.is_staff else {}
    rows = []
    total = 0
    hourly = [0] * 12
    for entry in entries:
        name = entry.stylist.first_name or entry.stylist.username
        group = totals.setdefault(entry.stylist_id, [name, 0, 0])
        group[1] += entry.cents
        group[2] += 1
        total += entry.cents
        hourly[timezone.localtime(entry.created).hour // 2] += entry.cents
        rows.append((entry, euros(entry.cents), [(c, euros(c.before), euros(c.after)) for c in entry.corrections.all()]))
    peak = max(hourly) or 1
    hour_bars = [
        {"label": f"{index * 2:02d}h", "value": euros(value), "percent": round(value * 100 / peak)}
        for index, value in enumerate(hourly)
    ]
    team_breakdown = [
        {"name": name, "amount": euros(cents), "count": count, "percent": round(cents * 100 / total) if total else 0}
        for name, cents, count in sorted(totals.values(), key=lambda item: (-item[1], item[0])) if count
    ]
    return screen(request, "dashboard", date=selected.isoformat(), rows=rows, total=euros(total),
                  totals=[(name, euros(cents), count) for name, cents, count in totals.values()],
                  count=len(rows), average=euros(round(Decimal(total) / len(rows))) if rows else euros(0),
                  hour_bars=hour_bars, team_breakdown=team_breakdown,
                  request_id=uuid.uuid4(), error=error, payment_methods=PaymentMethod.choices,
                  catalog_items=CatalogItem.objects.filter(active=True) if not request.user.is_staff else (),
                  entry_data=entry_data or {})

@protected()
def dashboard(request):
    return ledger(request)

def after_record(request, service):
    if request.POST.get("next") == "loyalty":
        return redirect(f"/fidelite/?prestation={service.pk}")
    return redirect("/?saved=1")


@require_POST
@protected()
def record(request):
    if request.user.is_staff:
        return HttpResponseForbidden()
    try:
        request_id = uuid.UUID(request.POST.get("request_id", ""))
    except ValueError:
        return ledger(request, "Rechargez la page avant d’enregistrer la prestation.", request.POST)
    existing = Service.objects.filter(request_id=request_id, stylist=request.user).first()
    if existing:
        return after_record(request, existing)

    try:
        method = request.POST.get("payment_method", PaymentMethod.UNKNOWN)
        if method not in PaymentMethod.values:
            raise ValueError("Sélectionnez un mode de paiement proposé.")
        selection = request.POST.get("catalog_item", "")
        item = None
        note = request.POST.get("price_note", "").strip()
        if len(note) > 160:
            raise ValueError("Le motif est limité à 160 caractères.")
        if selection:
            identifier, separator, price = selection.partition(":")
            if not separator or not re.fullmatch(r"[0-9]{1,15}", identifier) or not re.fullmatch(r"[0-9]{1,8}", price):
                raise ValueError("Choisissez une prestation dans le catalogue.")
            item = CatalogItem.objects.filter(pk=int(identifier), active=True, cents=int(price)).first()
            if item is None:
                raise ValueError("Cette prestation a changé. Sélectionnez-la de nouveau.")

        cents = amount(request) if request.POST.get("amount", "").strip() or item is None else item.cents
        if item and cents != item.cents and not note:
            raise ValueError("Indiquez le motif de l’écart avec le prix du catalogue.")
    except ValueError as error:
        return ledger(request, str(error), request.POST)

    service, _ = Service.objects.get_or_create(request_id=request_id, defaults={
        "stylist": request.user, "cents": cents, "payment_method": method,
        "catalog_item": item, "catalog_name": item.name if item else "",
        "catalog_price_cents": item.cents if item else None, "price_note": note if item else "",
    })
    if service.stylist_id != request.user.pk:
        return HttpResponseForbidden()
    return after_record(request, service)

@require_POST
@protected(admin=True)
def correct(request, pk):
    entry = get_object_or_404(Service, pk=pk)
    try:
        cents = amount(request)
        previous = int(request.POST.get("previous", ""))
    except ValueError as error:
        return ledger(request, str(error))
    previous_method = request.POST.get("previous_method", entry.payment_method)
    method = request.POST.get("payment_method", entry.payment_method)
    if method not in PaymentMethod.values or previous_method not in PaymentMethod.values:
        return ledger(request, "Sélectionnez un mode de paiement proposé.")
    if cents != previous or method != previous_method:
        with transaction.atomic():
            if not Service.objects.filter(pk=pk, cents=previous, payment_method=previous_method).update(
                cents=cents, payment_method=method,
            ):
                return ledger(request, "La prestation a changé. Vérifiez la saisie avant de corriger.")
            Correction.objects.create(
                service=entry, actor=request.user, before=previous, after=cents,
                before_method=previous_method, after_method=method,
            )
    return redirect("/?date=" + timezone.localtime(entry.created).date().isoformat())

def account_screen(request, *, notice="", error="", invitation=""):
    return screen(request, "accounts", accounts=User.objects.filter(is_staff=False).order_by("first_name"),
                  notice=notice, error=error, invitation=invitation)


def invite_stylist(request, user):
    sent, invitation = deliver(user, "invite")
    notice = "Invitation envoyée." if sent else "Le lien d’activation est prêt à partager."
    return account_screen(request, notice=notice, invitation=invitation)


@protected(admin=True)
def accounts(request):
    error = ""
    if request.method == "POST":
        email = request.POST.get("email", "").strip().lower()
        name = request.POST.get("name", "").strip()
        try:
            validate_email(email)
            if not name or len(name)>150 or len(email)>150:
                raise ValidationError("Vérifiez le nom et l’adresse e-mail.")
            user = User.objects.create_user(username=email, email=email, first_name=name, is_active=False)
            return invite_stylist(request, user)
        except IntegrityError:
            error = "Un compte utilise déjà cette adresse."
        except ValidationError as exc:
            error = " ".join(exc.messages)
    return account_screen(request, error=error)

@require_POST
@protected(admin=True)
def account_action(request, pk):
    user = get_object_or_404(User, pk=pk, is_staff=False)
    if request.POST.get("action") == "disable":
        with transaction.atomic():
            User.objects.filter(pk=pk).update(is_active=False)
            AccessLink.objects.filter(user=user).update(used=True)
            revoke(user)
        return redirect("/comptes/")
    if request.POST.get("action") == "invite" and not user.is_active:
        return invite_stylist(request, user)
    return redirect("/comptes/")


@never_cache
def csrf_failure(request, reason=""):
    from django.middleware.csrf import rotate_token

    rotate_token(request)
    return render(request, "salon.html", {"page": "csrf_failure"}, status=403)

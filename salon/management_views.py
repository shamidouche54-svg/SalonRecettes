from datetime import date, timedelta
from decimal import Decimal

from django import forms
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.shortcuts import get_object_or_404, redirect
from django.utils import formats, timezone
from django.views.decorators.http import require_POST

from .models import CatalogItem, Customer, DailyReconciliation, LoyaltyCard, PaymentMethod, Service
from .views import euros, protected, screen


class CustomerForm(forms.ModelForm):
    reminder_channel = forms.ChoiceField(label="Canal des rappels", choices=[("email", "E-mail"), ("sms", "SMS")], required=False)

    def clean_reminder_channel(self):
        return self.cleaned_data["reminder_channel"] or self.instance.reminder_channel
    class Meta:
        model = Customer
        fields = ["name", "first_name", "email", "phone", "notes", "reminder_channel", "loyalty_email_opt_in", "loyalty_inactivity_opt_in"]
        labels = {
            "name": "Nom", "first_name": "Prénom", "reminder_channel": "Canal des rappels", "email": "Adresse e-mail", "phone": "Téléphone", "notes": "Notes",
            "loyalty_email_opt_in": "Le client souhaite recevoir le rappel de sa coupe offerte",
            "loyalty_inactivity_opt_in": "Le client souhaite recevoir un rappel après quatre semaines sans activité",
        }
        widgets = {
            "phone": forms.TextInput(attrs={"type": "tel"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def clean(self):
        data = super().clean()
        if data.get("loyalty_email_opt_in") or data.get("loyalty_inactivity_opt_in"):
            if data.get("reminder_channel") == "sms":
                from .loyalty_views import mobile_number
                if not mobile_number(data.get("phone", "")):
                    self.add_error("phone", "Indiquez un mobile français ou un numéro au format international (+...).")
            elif not data.get("email"):
                self.add_error("email", "Renseignez une adresse pour activer le rappel fidélité.")
        return data


def bar_rows(rows, metric):
    maximum = max((value for _, value, _ in rows), default=0) or 1
    return [
        (label, euros(value) if metric == "revenue" else str(value), round(value * 100 / maximum), label_short)
        for label, value, label_short in rows
    ]


@protected(admin=True)
def analytics(request):
    periods = {"7": 7, "30": 30, "90": 90}
    period = request.GET.get("period", "7")
    if period not in periods:
        period = "7"
    metric = request.GET.get("metric", "revenue")
    if metric not in ("revenue", "count"):
        metric = "revenue"

    end = timezone.localdate()
    start = end - timedelta(days=periods[period] - 1)
    team = get_user_model().objects.filter(is_staff=False).order_by("first_name", "pk")
    stylist = request.GET.get("stylist", "")
    stylist_ids = {str(person.pk) for person in team}
    if stylist not in stylist_ids:
        stylist = ""

    services = Service.objects.filter(created__date__range=(start, end))
    if stylist:
        services = services.filter(stylist_id=int(stylist))
    fields = {"revenue": Sum("cents", default=0), "count": Count("pk")}
    summary = services.aggregate(**fields)
    daily = {
        row["day"]: row[metric]
        for row in services.annotate(day=TruncDate("created")).values("day").annotate(**fields)
    }
    dates = (start + timedelta(days=index) for index in range(periods[period]))
    by_day = [
        (formats.date_format(day, "l j F"), daily.get(day, 0), day.strftime("%d/%m"))
        for day in dates
    ]
    by_stylist = [
        (row["stylist__first_name"] or row["stylist__username"], row[metric], "")
        for row in services.values("stylist_id", "stylist__first_name", "stylist__username")
        .annotate(**fields).order_by(f"-{metric}", "stylist__first_name")
    ]
    average = round(Decimal(summary["revenue"]) / summary["count"]) if summary["count"] else 0
    return screen(
        request, "analytics", period=period, metric=metric, stylist=stylist, team=team,
        total=euros(summary["revenue"]), count=summary["count"], average=euros(average),
        day_bars=bar_rows(by_day, metric), stylist_bars=bar_rows(by_stylist, metric),
        range_start=start, range_end=end,
    )


@protected(admin=True)
def customers(request):
    query = request.GET.get("q", "").strip()[:150]
    records = Customer.objects.all()
    if query:
        records = records.filter(Q(name__icontains=query) | Q(email__icontains=query) | Q(phone__icontains=query))
    records = records.annotate(visits=Count("services")).order_by("name", "pk")
    return screen(request, "customers", query=query,
                  customers=Paginator(records, 25).get_page(request.GET.get("page")),
                  customer_count=Customer.objects.count(),
                  loyalty_card_count=LoyaltyCard.objects.count(),
                  reward_count=LoyaltyCard.objects.filter(points=6).count())


@protected(admin=True)
def customer_form(request, pk=None):
    customer = get_object_or_404(Customer, pk=pk) if pk is not None else None
    data = request.POST if request.method == "POST" else None
    form = CustomerForm(data, instance=customer)
    if request.method == "POST" and form.is_valid():
        customer = form.save()
        return redirect("customer", pk=customer.pk)

    history = []
    pending = []
    total = euros(0)
    if customer:
        services = customer.services.select_related("stylist").order_by("-created")
        history = [(entry, euros(entry.cents)) for entry in services]
        total = euros(sum(entry.cents for entry, _ in history))
        pending = [
            (entry, euros(entry.cents)) for entry in
            Service.objects.filter(customer__isnull=True).select_related("stylist").order_by("-created")[:100]
        ]
    return screen(request, "customer", customer=customer, form=form, history=history, pending=pending, total=total)


@require_POST
@protected(admin=True)
def customer_service(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    try:
        service_id = int(request.POST.get("service", ""))
    except ValueError:
        return redirect("customer", pk=customer.pk)
    if request.POST.get("action") == "unlink":
        Service.objects.filter(pk=service_id, customer=customer).update(customer=None)
    else:
        if not Service.objects.filter(pk=service_id, customer__isnull=True).update(customer=customer):
            return redirect(f"/clients/{customer.pk}/?indisponible=1")
    return redirect("customer", pk=customer.pk)

class ReconciliationForm(forms.Form):
    card = forms.DecimalField(label="Carte (€)", min_value=0, max_digits=8, decimal_places=2, localize=True)
    cash = forms.DecimalField(label="Espèces (€)", min_value=0, max_digits=8, decimal_places=2, localize=True)
    other = forms.DecimalField(label="Autres (€)", min_value=0, max_digits=8, decimal_places=2, localize=True)
    notes = forms.CharField(label="Note de contrôle", max_length=500, required=False,
                            widget=forms.Textarea(attrs={"rows": 2}))


@protected(admin=True)
def reconciliation(request):
    today = timezone.localdate()
    raw_day = (request.POST if request.method == "POST" else request.GET).get("date", today.isoformat())
    try:
        selected = date.fromisoformat(raw_day)
        if selected > today or selected.year < 2000:
            raise ValueError
    except ValueError:
        if request.method == "POST":
            return screen(request, "reconciliation", error="La date saisie est invalide.",
                          selected=today.isoformat(), latest=today.isoformat())
        selected = today

    recorded = DailyReconciliation.objects.filter(day=selected).select_related("reviewer").first()
    initial = {"card": 0, "cash": 0, "other": 0}
    if recorded:
        initial = {field: Decimal(getattr(recorded, field + "_cents")) / 100 for field in initial}
        initial["notes"] = recorded.notes
    form = ReconciliationForm(request.POST if request.method == "POST" else None, initial=initial)
    if request.method == "POST" and form.is_valid():
        values = {field + "_cents": int(form.cleaned_data[field] * 100) for field in ("card", "cash", "other")}
        DailyReconciliation.objects.update_or_create(
            day=selected, defaults={**values, "notes": form.cleaned_data["notes"], "reviewer": request.user}
        )
        return redirect(f"/cloture/?date={selected.isoformat()}&enregistre=1")

    totals = {
        row["payment_method"]: row["cents"] for row in
        Service.objects.filter(created__date=selected).values("payment_method").annotate(cents=Sum("cents"))
    }
    methods = (PaymentMethod.CARD, PaymentMethod.CASH, PaymentMethod.OTHER)
    fields = dict(zip(methods, ("card_cents", "cash_cents", "other_cents")))
    rows = []
    balanced = bool(recorded)
    for method, field in fields.items():
        logged = totals.get(method, 0)
        reference = getattr(recorded, field) if recorded else None
        delta = logged - reference if reference is not None else None
        if delta:
            balanced = False
        rows.append((method.label, euros(logged), euros(reference) if recorded else "—",
                     euros(delta) if delta is not None else "—", bool(delta)))
    unknown = totals.get(PaymentMethod.UNKNOWN, 0)
    return screen(
        request, "reconciliation", selected=selected.isoformat(), latest=today.isoformat(),
        form=form, rows=rows, recorded=recorded, balanced=balanced and not unknown,
        unknown=euros(unknown) if unknown else "", total=euros(sum(totals.values())),
    )


class CatalogForm(forms.ModelForm):
    price = forms.DecimalField(label="Prix (€)", min_value=Decimal("0.01"), max_digits=8,
                               decimal_places=2, localize=True)

    class Meta:
        model = CatalogItem
        fields = ["name", "price", "position", "active"]
        labels = {"name": "Nom de la prestation", "position": "Ordre d’affichage", "active": "Visible par les coiffeurs"}

    def save(self, commit=True):
        self.instance.cents = int(self.cleaned_data["price"] * 100)
        return super().save(commit=commit)


@protected(admin=True)
def catalog(request, pk=None):
    item = get_object_or_404(CatalogItem, pk=pk) if pk is not None else None
    data = request.POST if request.method == "POST" else None
    initial = {"price": Decimal(item.cents) / 100} if item else {}
    form = CatalogForm(data, instance=item, initial=initial)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("catalog")
    entries = [(entry, euros(entry.cents)) for entry in CatalogItem.objects.all()]
    return screen(request, "catalog", items=entries, item=item, form=form)

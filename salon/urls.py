from django.urls import path
from . import loyalty_views as loyalty
from . import management_views as management
from . import views as v

urlpatterns = [
    path("fidelite/rappels/planifies/", loyalty.scheduled_reminders, name="loyalty_scheduled_reminders"),
    path("fidelite/", loyalty.scan, name="loyalty_scan"),
    path("fidelite/valider/", loyalty.record_loyalty, name="loyalty_record"),
    path("fidelite/cartes/", loyalty.manager_cards, name="loyalty_cards"),
    path("fidelite/cartes/<int:pk>/", loyalty.manager_card, name="loyalty_card"),
    path("assets/jsqr-1.4.0.min.js", loyalty.scanner_script, name="loyalty_scanner_script"),
    path("catalogue/", management.catalog, name="catalog"),
    path("catalogue/<int:pk>/", management.catalog, name="catalog_edit"),
    path("cloture/", management.reconciliation, name="reconciliation"),
    path("analyses/", management.analytics, name="analytics"),
    path("clients/", management.customers, name="customers"),
    path("clients/nouveau/", management.customer_form, name="customer_new"),
    path("clients/<int:pk>/", management.customer_form, name="customer"),
    path("clients/<int:pk>/prestations/", management.customer_service, name="customer_service"),
    path("", v.dashboard), path("connexion/", v.signin), path("verification/", v.verify),
    path("session/activite/", v.session_activity, name="session_activity"),
    path("abonnement/", v.subscription_page, name="subscription"),
    path("abonnement/payer/", v.subscription_checkout, name="subscription_checkout"),
    path("abonnement/portail/", v.subscription_portal, name="subscription_portal"),
    path("stripe/webhook/", v.stripe_webhook, name="stripe_webhook"),
    path("deconnexion/", v.signout), path("oubli/", v.forgot), path("acces/<str:token>/", v.activate),
    path("comptes/", v.accounts), path("comptes/<int:pk>/", v.account_action),
    path("prestations/", v.record), path("prestations/<int:pk>/correction/", v.correct),
]

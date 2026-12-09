from django.urls import path
from . import management_views as management
from . import views as v

urlpatterns = [
    path("catalogue/", management.catalog, name="catalog"),
    path("catalogue/<int:pk>/", management.catalog, name="catalog_edit"),
    path("cloture/", management.reconciliation, name="reconciliation"),
    path("analyses/", management.analytics, name="analytics"),
    path("clients/", management.customers, name="customers"),
    path("clients/nouveau/", management.customer_form, name="customer_new"),
    path("clients/<int:pk>/", management.customer_form, name="customer"),
    path("clients/<int:pk>/prestations/", management.customer_service, name="customer_service"),
    path("", v.dashboard), path("connexion/", v.signin), path("verification/", v.verify),
    path("deconnexion/", v.signout), path("oubli/", v.forgot), path("acces/<str:token>/", v.activate),
    path("comptes/", v.accounts), path("comptes/<int:pk>/", v.account_action),
    path("prestations/", v.record), path("prestations/<int:pk>/correction/", v.correct),
]

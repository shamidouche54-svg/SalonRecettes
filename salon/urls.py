from django.urls import path
from . import views as v

urlpatterns = [
    path("", v.dashboard), path("connexion/", v.signin), path("verification/", v.verify),
    path("deconnexion/", v.signout), path("oubli/", v.forgot), path("acces/<str:token>/", v.activate),
    path("comptes/", v.accounts), path("comptes/<int:pk>/", v.account_action),
    path("prestations/", v.record), path("prestations/<int:pk>/correction/", v.correct),
]

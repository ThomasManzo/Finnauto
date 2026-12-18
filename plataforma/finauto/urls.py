from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from datos.vistas import estado

urlpatterns = [
    path("estado/", estado, name="estado"),
    path("cuentas/entrar/", LoginView.as_view(), name="login"),
    path("cuentas/salir/", LogoutView.as_view(), name="logout"),
]

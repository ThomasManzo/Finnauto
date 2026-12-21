from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .acceso import para_usuario
from .estado_bajadas import contar_colores, panel_bajadas
from .models import Cliente


@never_cache
@login_required
@require_safe
def estado(request):
    clientes = para_usuario(request.user, request).consultar(Cliente)
    panel = panel_bajadas(clientes)
    colores = contar_colores(panel)
    return render(request, "datos/estado.html", {
        "panel": panel,
        "total_fuentes": sum(colores.values()),
        "verdes": colores["verde"],
        "amarillos": colores["amarillo"],
        "rojos": colores["rojo"],
    })

"""«Por mail», dentro de «Por pagar»: las facturas que llegaron y todavía nadie cargó, y la dirección a la que se mandan."""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.http import content_disposition_header

from . import correo, models as m
from .gestion import PAGOS
from .lectura import proponer
from .vistas import anotar, pantalla
from .vistas_pagos import avisar, base, pantalla_que_guarda, texto

A_LA_VISTA, DESCARTADAS = 50, 20


def resumir(recibida):
    """Cómo se ve en la lista: lo que dice la factura o, si no se pudo leer, cómo se llama el archivo."""
    datos, aviso, cobro = proponer(recibida.cliente, recibida.leido)
    if cobro:
        datos, aviso = proponer(recibida.cliente, recibida.leido, True)[0], ''
    chips = [('Ya está cargada', 'ambar')] * correo.ya_cargada(recibida) + [('Para cobrar', '')] * cobro + [(aviso, 'ambar')] * bool(aviso) + [('Sin leer', '')] * (recibida.leido_en is None) + [('Completar a mano', '')] * (recibida.leido_en is not None and not recibida.leido)
    return dict(pk=recibida.pk, llego=recibida.llego, de=recibida.de, asunto=recibida.asunto, quien=datos.get('quien') or recibida.nombre, concepto=datos.get('concepto') or recibida.asunto, vence=parse_date(datos.get('vence', '')),
                importe=texto(Decimal(datos['importe']), datos.get('moneda', 'ARS')) if 'importe' in datos else '', chips=chips, cargar='cargar_cobro' if cobro else 'cargar')


@pantalla_que_guarda('pagos')
def por_mail(request, cliente, acceso):
    if not settings.FINAUTO_MAIL_FACTURAS:
        raise Http404
    bandeja, error, puede_cambiar = correo.Bandeja(acceso, cliente), '', acceso.puede_guardar(m.Buzon, cliente)
    if request.method == 'POST':
        accion, pk = request.POST.get('accion'), request.POST.get('recibida')
        try:
            if accion in ('crear', 'apagar'):
                if not puede_cambiar:
                    raise PermissionDenied
                getattr(bandeja, accion)()
                avisar(request, 'La dirección está lista.' if accion == 'crear' else 'La dirección ya no recibe nada.')
            elif accion == 'descartar':
                avisar(request, f"Descartada: {resumir(bandeja.descartar(pk))['quien']}.")
            elif accion == 'recuperar':
                avisar(request, f"Recuperada: {resumir(bandeja.recuperar(pk))['quien']}.")
            else:
                raise ValidationError('No se entendió qué hacer.')
            return redirect('por_mail', codigo=cliente.codigo)
        except ValidationError as e:
            error = e.messages[0]
    llegadas, buzon = correo.en_espera(cliente), correo.buzon_de(cliente)
    total = llegadas.count()
    filas = [resumir(r) for r in llegadas.select_related('cliente')[:A_LA_VISTA]]
    descartadas = [resumir(r) for r in m.Recibida.objects.filter(cliente=cliente, estado=correo.DESCARTADA).defer('contenido').select_related('cliente').order_by('-resuelto_en')[:DESCARTADAS]]
    gmail = buzon.codigo_gmail if buzon and buzon.codigo_llego and buzon.codigo_llego > timezone.now() - timedelta(days=correo.DIAS_CODIGO) else ''
    anotar(acceso, cliente, m.Recibida, len(filas))
    return render(request, 'datos/por_mail.html', dict(base(request, cliente, acceso, PAGOS), mail_a_la_vista=True, error=error, filas=filas, faltan=total - len(filas), descartadas=descartadas, buzon=buzon,
        direccion=correo.direccion(buzon) if buzon else '', gmail=gmail, puede_cambiar=puede_cambiar, puede_cargar=acceso.puede_guardar(m.Comprobante, cliente)), status=400 if error else 200)


@pantalla('pagos')
def recibida(request, cliente, acceso, pk):
    """El archivo, para mirarlo antes de cargarlo."""
    archivo = m.Recibida.objects.filter(cliente=cliente, pk=pk).exclude(estado=correo.CARGADA).first()
    if archivo is None:
        raise Http404
    anotar(acceso, cliente, m.Recibida, 1, 'descarga')
    return HttpResponse(bytes(archivo.contenido), content_type=archivo.tipo, headers={'Content-Disposition': content_disposition_header(False, archivo.nombre)})

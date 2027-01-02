from django.contrib.auth.views import LogoutView
from django.urls import path

from datos.vistas_asistentes import conector, llave, permiso, preguntar, recurso, servidor
from datos.correo import recibir_mail
from datos.recepcion import recibir
from datos.seguridad import ElegirClave, Entrar
from datos.vistas_conexiones import computadoras, conexion, conexiones
from datos.vistas_cierre import cierre, fugas, presupuesto
from datos.vistas_compras import cargar_compra, compra, compras
from datos.vistas_descubiertos import descubiertos
from datos.vistas_contador import clasificar, contador
from datos.vistas_facturas import empresa, factura, factura_cargar, facturas
from datos.vistas_gastos import gastos
from datos.vistas_caja import contado, deuda, dolares, esperado
from datos.vistas_cobranza import deudor, reclamar
from datos.vistas_fechas import fechas_impuestos
from datos.vistas_impuestos import impuestos, ingresos_brutos
from datos.vistas_iva import archivo as archivo_arca
from datos.vistas_iva import iva
from datos.vistas_liquidaciones import liquidaciones
from datos.vistas_extractos import archivo, extracto, extractos
from datos.vistas_saldo import movimientos
from datos.vistas_pagos import adjunto, cargar, cargar_cobro, cobros, pago, pagos
from datos.vistas_propuestas import aprobar
from datos.vistas_correo import por_mail, recibida
from datos.vistas import estado, portada, inicio, caja, probar_caja, cuentas, cruce, stock, margenes, ventas, mes, buscador, nueva_busqueda, tablas, tabla, historial

urlpatterns = [
    path("", portada, name="portada"),
    path("c/<slug:codigo>/", inicio, name="inicio"),
    path("c/<slug:codigo>/caja/", caja, name="caja"),
    path("c/<slug:codigo>/caja/probar/", probar_caja, name="probar_caja"),
    path("c/<slug:codigo>/caja/esperado/", esperado, name="esperado"),
    path("c/<slug:codigo>/caja/deuda/", deuda, name="deuda"),
    path("c/<slug:codigo>/caja/dolares/", dolares, name="dolares"),
    path("c/<slug:codigo>/caja/contado-o-cheque/", contado, name="contado"),
    path("c/<slug:codigo>/descubiertos/", descubiertos, name="descubiertos"),
    path("c/<slug:codigo>/pagos/", pagos, name="pagos"),
    path("c/<slug:codigo>/pagos/aprobar/", aprobar, name="aprobar"),
    path("c/<slug:codigo>/pagos/cargar/", cargar, name="cargar"),
    path("c/<slug:codigo>/pagos/por-mail/", por_mail, name="por_mail"),
    path("c/<slug:codigo>/pagos/por-mail/<int:pk>/", recibida, name="recibida"),
    path("c/<slug:codigo>/pagos/corregir/<slug:clave>/", cargar, name="corregir"),
    path("c/<slug:codigo>/pagos/archivo/<int:pk>/", adjunto, name="adjunto"),
    path("c/<slug:codigo>/pagos/<slug:origen>/<slug:clave>/", pago, name="pago"),
    path("c/<slug:codigo>/cobros/", cobros, name="cobros"),
    path("c/<slug:codigo>/cobros/reclamar/", reclamar, name="reclamar"),
    path("c/<slug:codigo>/cobros/reclamar/<slug:codigo_deudor>/", deudor, name="deudor"),
    path("c/<slug:codigo>/cobros/cargar/", cargar_cobro, name="cargar_cobro"),
    path("c/<slug:codigo>/cobros/corregir/<slug:clave>/", cargar_cobro, name="corregir_cobro"),
    path("c/<slug:codigo>/mes/presupuesto/", presupuesto, name="presupuesto"),
    path("c/<slug:codigo>/mes/revisar/", fugas, name="fugas"),
    path("c/<slug:codigo>/mes/cierre/", cierre, name="cierre"),
    path("c/<slug:codigo>/mes/contador/", contador, name="contador"),
    path("c/<slug:codigo>/mes/clasificar/", clasificar, name="clasificar"),
    path("c/<slug:codigo>/facturas/", facturas, name="facturas"),
    path("c/<slug:codigo>/facturas/empresa/", empresa, name="factura_empresa"),
    path("c/<slug:codigo>/facturas/nueva/", factura_cargar, name="factura_cargar"),
    path("c/<slug:codigo>/facturas/<int:pk>/", factura, name="factura"),
    path("c/<slug:codigo>/facturas/<int:pk>/cambiar/", factura_cargar, name="factura_editar"),
    path("c/<slug:codigo>/gastos/", gastos, name="gastos"),
    path("c/<slug:codigo>/impuestos/fechas/", fechas_impuestos, name="fechas_impuestos"),
    path("c/<slug:codigo>/impuestos/", impuestos, name="impuestos"),
    path("c/<slug:codigo>/impuestos/ingresos-brutos/", ingresos_brutos, name="ingresos_brutos"),
    path("c/<slug:codigo>/iva/", iva, name="iva"),
    path("c/<slug:codigo>/iva/<int:pk>/archivo/", archivo_arca, name="iva_archivo"),
    path("c/<slug:codigo>/extractos/", extractos, name="extractos"),
    path("c/<slug:codigo>/extractos/<int:pk>/", extracto, name="extracto"),
    path("c/<slug:codigo>/extractos/<int:pk>/archivo/", archivo, name="extracto_archivo"),
    path("c/<slug:codigo>/conexiones/", conexiones, name="conexiones"),
    path("c/<slug:codigo>/conexiones/computadoras/", computadoras, name="computadoras"),
    path("c/<slug:codigo>/conexiones/preguntar/", preguntar, name="preguntar"),
    path("c/<slug:codigo>/conexiones/<slug:sistema>/", conexion, name="conexion"),
    path("c/<slug:codigo>/cuentas/", cuentas, name="cuentas"),
    path("c/<slug:codigo>/cruce/", cruce, name="cruce"),
    path("c/<slug:codigo>/stock/", stock, name="stock"),
    path("c/<slug:codigo>/stock/margenes/", margenes, name="margenes"),
    path("c/<slug:codigo>/compras/", compras, name="compras"),
    path("c/<slug:codigo>/compras/cargar/", cargar_compra, name="cargar_compra"),
    path("c/<slug:codigo>/compras/<int:pk>/", compra, name="compra"),
    path("c/<slug:codigo>/cuenta/<str:moneda>/<slug:clave>/", movimientos, name="movimientos"),
    path("c/<slug:codigo>/ventas/", ventas, name="ventas"),
    path("c/<slug:codigo>/ventas/mercado-libre/", liquidaciones, name="liquidaciones"),
    path("c/<slug:codigo>/mes/", mes, name="mes"),
    path("c/<slug:codigo>/buscar/", buscador, name="buscar"),
    path("c/<slug:codigo>/busqueda/", nueva_busqueda, name="nueva_busqueda"),
    path("c/<slug:codigo>/tablas/", tablas, name="tablas"),
    path("c/<slug:codigo>/tablas/<slug:tabla>/", tabla, name="tabla"),
    path("c/<slug:codigo>/tablas/<slug:tabla>/excel/", tabla, {"excel": True}, name="excel"),
    path("c/<slug:codigo>/historial/", historial, name="historial"),
    path(".well-known/oauth-protected-resource/conector/<slug:codigo>", recurso),
    path(".well-known/oauth-authorization-server/conector/<slug:codigo>", servidor),
    path("conector/<slug:codigo>", conector, name="conector"),
    path("conector/<slug:codigo>/permiso", permiso, name="permiso"),
    path("conector/<slug:codigo>/llave", llave, name="llave"),
    path("recibir-mail/", recibir_mail, name="recibir_mail"),
    path("recibir/<slug:codigo>/<slug:tipo>/", recibir, name="recibir"),
    path("estado/", estado, name="estado"),
    path("cuentas/entrar/", Entrar.as_view(), name="login"),
    path("cuentas/clave/", ElegirClave.as_view(), name="clave"),
    path("cuentas/salir/", LogoutView.as_view(), name="logout"),
]

# 155 — Plataforma: la lista de proveedores de la administración
Estado: en curso

## Contexto
Tango puede traer deuda con proveedores que ya no es real. En el Cash actual manda una lista que revisó la administración (tarea 83, `lector/tango.py`); la plataforma no la lee, y por eso «A pagar» da distinto.
Va encima de la 154. **Repo público: pruebas con datos inventados.**

## La lista
`lista_administracion.json`: `empresa`, `fecha`, `real` [código, nombre, ajuste] y `no_real` [código, nombre, saldo]. La toma `importar_tango` si está en la carpeta o un nivel adentro.
- Entra entera o no entra, con el motivo y sin mostrar datos. Si viene rota o falta, sigue valiendo la última buena (el Cash vuelve a las reglas de Tango; acá se prefiere lo ya revisado) y se avisa.
- Mismos frenos, historial y verificación que las demás listas. Sin tablas ni migraciones.

## Regla (la misma que el Cash)
Solo para las facturas de esa empresa emitidas **hasta** la fecha de la lista:
- Proveedor en `no_real`: sus comprobantes se reemplazan por el saldo que dio la administración, en «Para revisar». No suma.
- Proveedor que no está en la lista: va a «Para revisar». No suma.
- Proveedor en `real`: suma aunque sea vieja (no se aplica el corte). Ajuste negativo: descuenta de las que vencen primero, sin pasar de cero. Ajuste positivo: se suma a la que vence última.
- Lo que sobre de un ajuste, o no tenga factura donde aplicarse, no cambia el total, pero se dice en la pantalla.
Lo emitido después de esa fecha, o sin fecha de emisión, sigue las reglas de siempre. «Cuentas», Inicio y Caja muestran el mismo número.
La pantalla dice que se usa la lista y de qué día es.

## Archivos permitidos
`plataforma/datos/` (sin migraciones), `plataforma/LEEME.md` y esta consigna. Sin dependencias nuevas. No se toca `lector/` ni nada del cliente.

## Pruebas
Los tres casos; el mismo día de la lista y el siguiente; otra empresa; ajustes que alcanzan, sobran o no tienen factura; lista rota, repetida, con importes inválidos o más vieja; otro cliente; permisos; reconstrucción completa.
Con datos reales, en una copia descartable: igual a `lector/tango.py` de la 150 con la lista puesta, en varios días.

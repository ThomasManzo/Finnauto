# 155 — Plataforma: la lista de proveedores de la administración
Estado: en revisión (falta Astra)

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

## Qué hice
La programó Claude, porque Codex no tenía cupo.
- `adaptadores/proveedores_json.py`: lee la lista y la publica con los mismos frenos y la misma verificación que las demás. `importar_tango` la toma si está en la carpeta; si falla, Tango entra igual y Conexiones lo marca en rojo.
- `cuentas.py`: la regla, en `armar()`. De ahí salen «Cuentas», Inicio y Caja. La lista de Tango queda guardada como vino: los ajustes se aplican al mostrar.
- Diferencias a propósito con el Cash: si el archivo falta o viene roto, sigue la última lista buena; los importes negativos de los proveedores que no están en la lista se siguen mostrando como saldo a favor; y se dice qué ajustes quedaron sin aplicar.
- Comprobado con datos reales en una copia descartable: 44 días de listas, del 6/11 al 24/12, cargados uno por uno, más cuatro fechas hasta el 30/06/2027. Comprobante por comprobante igual a `lector/tango.py` de la 150 con la lista puesta: ninguna diferencia.
  Hoy el total también es igual al del código que usa el Cash. La reconstrucción completa coincide.
- Batería completa bien, con 7 pruebas nuevas. Un cliente sin la lista no ve nada distinto (hay prueba).

### Para más adelante
- La lista envejece: los ajustes se van quedando sin facturas. Conviene pedir una nueva cada tanto.

## Revisión

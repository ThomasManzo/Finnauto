# 171 · Plataforma: ventas por vendedor, con lo facturado en Tango

Rama `tarea/plataforma-ventas-tango`, apilada sobre la 170. Programada por Claude (Codex sin cupo). Espera a Astra.

## Por qué
La pantalla «Ventas» (170) sirve para quien vende online. Quien factura por Tango necesita lo mismo por vendedor, cliente y producto.

## Qué tiene que hacer
- Leer «`<empresa>` ventas detalle AAAA-MM-DD.xlsx»: un renglón por comprobante y artículo, con el vendedor **del comprobante** (no el que hoy tiene el cliente).
- Vendido = `Total` − `Total bonificado`, sin IVA ni percepciones. Las notas de crédito restan, en su mes y a su vendedor.
- Las notas de débito no son ventas (suelen ser cheques rechazados o recargos): van aparte y se dice cuánto suman.
- La pantalla ofrece solo los cruces que traen datos: vendedor, cliente, producto, provincia, empresa y mes.
- El total se controla contra una suma hecha en la base. Si no da igual, no se muestra.
- Si a una empresa le faltan sus ventas, se avisa. No lo ve el operativo.

## La bajada (aparte, no se hace en esta tarea)
Consulta personalizada nueva de Tango Live, una por empresa, sobre el proceso 17943 (Detalle de comprobantes). No se tocan las que existen.
Cambia `ingestas/tango_live.py`, el perfil del cliente y el total de bajadas del aviso diario: es de la notebook, y se instala con OK de Thomas.

## Aceptación
- Con exports reales: el total por mes coincide con el del archivo, y cada factura con su importe en «A cobrar» salvo IVA y percepciones.
- Reimportar lo mismo no cambia nada. Un tramo nuevo no borra lo anterior a su primera fecha.

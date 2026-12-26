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

## Qué hice
- Lista nueva `Tango_ventas`, leída por el mismo importador. No agrega tablas a la base ni toca `ingestas/`.
- `ventas.py` arma los cruces según lo que tenga el cliente. El control es una suma hecha por la base (`total_de_la_base`).
- Una factura en negativo o una nota de crédito en positivo no se adivina: va aparte y se avisa.
- Tango guarda seis decimales: se suma con todos y se redondea al mostrar.
- Ensayo con exports reales de una empresa: 14 meses y 123 combinaciones de mes y vendedor iguales al archivo. De enero a agosto, iguales también a otro informe
  de Tango (por renglón), por vendedor, cliente y mes.
- Falta: probar con artículo y provincia reales, y con la segunda empresa. Recién se puede cuando exista la consulta.
- 888 pruebas.

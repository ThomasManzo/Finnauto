# 212 · La plata que Mercado Pago retiene, y ensayar antes de recuperar un respaldo

**Pedido (Thomas, 02/01/2027):** «Avanza con todo lo demás también». Estaban pendientes las ventas de Mercado Libre «para consultar» y la mejora que
marcó Astra en la 206.

## Causa
Las ventas figuraban como «Entró de menos», pero la plata entró y Mercado Pago la volvió a apartar: por un reclamo (`reserve_for_dispute`) o por
una devolución en camino (`reserve_for_bpp_shipping_return`). No hay que consultarla: hay que resolver el reclamo.

## Qué se hace
- **Ventas, Mercado Libre:** «Retenido hoy», con todas las ventas apartadas de cualquier mes, por qué, desde cuándo y el total. En la cuenta del mes, un
  renglón aparte. «Para consultar» queda solo con lo que de verdad no cierra.
- **Inicio:** un aviso con el total y la fecha de la más vieja.
- Lo que se apartó y ya se devolvió da cero y no aparece. Los reembolsos no son retenciones.
- **Respaldos:** `restaurar` primero ensaya en una base que se tira. Si no sale igual, la definitiva no se toca.

## Qué hice (Claude, 02/01/2027)
- Pruebas nuevas con datos inventados para las dos cosas.
- Comprobado con datos reales contra una cuenta aparte hecha desde el archivo de Mercado Pago: mismo total y misma cantidad de ventas.

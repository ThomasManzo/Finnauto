# Tarea 178: gestionar los cobros desde la plataforma

Pedido de Thomas (27/12): «Dale, seguí con los cobros». Es la otra mitad de «Por pagar» (tarea 177) y usa el mismo motor.

## Qué hace
- Pantalla **Por cobrar**: facturas y cheques en cartera de Tango, lo cargado a mano y lo que Mercado Pago ya tiene con fecha.
- En cada uno: **Marcar cobrado** (todo o una parte, qué día y en qué cuenta), **Otra fecha** y **Adjuntar**. Todo se puede deshacer.
- **Con cheque**: la factura queda cobrada y aparece el cheque, con su fecha. Un cheque no es caja hasta que se acredita.
- **El resto es retención o descuento**: la factura queda saldada y a la caja va lo que entró de verdad. También sirve para los pagos.
- **Cargar comprobante** a cobrar, o un cheque suelto.

## Reglas
- Valen todas las de la 177: lo marcado se anota encima y no se escribe en Tango, en los bancos ni en las planillas.
- Un cobro marcado se suma a la caja, hoy, hasta que el saldo de esa cuenta sea de ese día o posterior. Si la cuenta ya no está, no se suma: ante la duda, menos plata.
- Lo vencido no se cuenta como ingreso, salvo que se le ponga una fecha nueva.
- Los cheques en cartera con fecha pasada van aparte y no suman, como en «Pagos y cobros».
- Una factura y un cheque del mismo importe son dos cosas: un cheque cargado acá solo puede ser un cheque de Tango.
- Sin marcas, todos los números tienen que ser iguales a los de antes.

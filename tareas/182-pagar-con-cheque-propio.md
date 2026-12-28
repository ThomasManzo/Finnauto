# Tarea 182: pagar con un cheque propio

Es lo que faltaba de «Por pagar» (tareas 177 y 178). «Por cobrar» ya acepta cheques de clientes.

## Qué hace
- En **Marcar pagado**, la opción **Con un cheque** y la fecha del cheque. La factura queda pagada y aparece el cheque en «Cheques propios», con su fecha.
- El cheque sale de la caja el día que se debita, no el día que se entrega. Cuando se debita, se marca como cualquier otro pago.
- **Cargar comprobante** acepta un cheque propio suelto.
- Deshacer el pago quita también el cheque.

## Reglas
- Valen todas las de la 177 y la 178: no se escribe en Tango, en los bancos ni en las planillas.
- Una factura y el cheque que la paga tienen el mismo nombre y el mismo importe, y son dos cosas. Un cheque cargado acá solo puede ser un cheque propio de Tango, y una factura pagada con cheque nunca es ese cheque.
- Si el cheque llega después por Tango, es uno solo y manda Tango.
- Si Tango ya tenía un cheque igual y sigue mostrando la factura pendiente, ese cheque pagó otra cosa: se carga uno nuevo. Ante la duda, menos plata.
- Lo que se estima de todos los meses descuenta la factura una sola vez, no la factura y también el cheque.
- Un cheque con fecha pasada y sin marcar se sigue restando, como cualquier pago cargado acá.
- Sin cheques nuevos, todos los números tienen que ser iguales a los de antes.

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

## Qué hice
- `gestion.py`: el motor de los pagos ahora sirve para los dos lados. `Comprobante.tipo` dice si es a pagar, a cobrar o un cheque (migración 0023, solo agrega esa columna).
- `vistas_pagos.py`: las dos pantallas y los dos formularios comparten el código. En el menú se suma «Por cobrar».
- Inicio avisa lo vencido de clientes y los cheques con fecha pasada. En «Pagos y cobros», cada nombre lleva a su lista ya filtrada.
- Mercado Pago va con un renglón por día.
- Pruebas nuevas en `test_cobros.py`. Con una copia de datos reales, los importes de 14 pantallas son los de antes: lo único nuevo son los dos avisos de Inicio.
- Usada como una persona en el navegador (computadora y teléfono): cargar, cobrar con cheque y retención, deshacer, otra fecha, corregir y quitar.

## Revisión de Astra
Dos vueltas (8 observaciones y 3 sobre las correcciones). Quedaron corregidas y con su prueba todas menos una:
- Un cheque que ya estaba, de Tango o cargado a mano, paga una sola factura (`Marca.cheque`). Uno rechazado o que cambió de importe no sirve.
- Un cobro no se suma si el saldo de la cuenta ya es de ese día, ni si entró por Mercado Pago (eso ya se cuenta con lo que libera).
- Lo cargado a mano se sigue reconociendo cuando Tango baja lo pendiente: usa los importes anteriores del historial. Vale también para los pagos.
- **Límite conocido:** si alguien confirma un cobro justo mientras se arma otra pantalla, esa pantalla puede mostrarlo dos veces hasta recargar.
- Las tres correcciones de la segunda vuelta no las volvió a mirar.

# Tarea 177: gestionar los pagos desde la plataforma

Pedido de Thomas (27/12): que la plataforma no sea solo información. Primero: cargar un comprobante y marcar un pago, y que Cash flow se corrija en el momento.

## Qué hace
- Pantalla **Por pagar**: en una sola lista, lo cargado a mano, las facturas y los cheques de Tango, los contenedores, las cuotas y los impuestos.
- En cada uno: **Marcar pagado** (todo o una parte, qué día y de qué cuenta), **Otra fecha** y **Adjuntar**. Todo se puede deshacer.
- **Cargar comprobante**: el archivo (PDF, JPG o PNG) y los datos. Si ya está en la lista, lo dice y ofrece adjuntarlo ahí.

## Reglas
- **Lo que se marca se anota encima; los datos que llegan no se tocan.** No se escribe en Tango, en las planillas ni en los bancos.
- Un pago marcado se sigue restando de la caja, hoy, hasta que el saldo de esa cuenta sea de ese día o posterior. Si no, la caja mostraría plata que ya salió. Con «Otra cuenta» no se resta: esa plata no está en la caja que se ve.
- Si después el pago entra en Tango y lo pendiente baja, no se descuenta dos veces.
- Lo estimado de todos los meses (sueldos, impuestos) no cambia por marcar algo: se sigue tomando como cubierto hasta que el banco lo muestre.
- Un comprobante cargado que después aparece en Tango es uno solo.
- Solo guarda quien tiene permiso (dueño del cliente o equipo con permiso de administrar). Queda registrado quién hizo cada cosa.
- Sin marcas, todos los números tienen que ser iguales a los de antes.

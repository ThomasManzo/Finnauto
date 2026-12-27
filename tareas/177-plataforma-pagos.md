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

## Qué hice (27/12)
- Programado por Claude. 36 pruebas nuevas; toda la batería bien (1.192).
- Con una copia de los datos reales: los importes de 14 pantallas son idénticos a los de antes, y vuelven a serlo después de marcar y deshacer todo.
- Uso real en el navegador, 58 pasos: cargar con y sin archivo, repetido, ya pagado, en dólares, parcial, doble toque, otra fecha, adjuntar, archivos falsos o pesados, corregir, quitar, filtros, buscador. También en el teléfono y sin JavaScript. Tres fallas encontradas así y corregidas: el archivo de un comprobante quitado seguía contando como cargado, adjuntar dos veces el mismo daba error y los totales en dólares se salían de su lugar.
- Para instalar: migración 0022 y darle el permiso `administrar_todos_los_clientes` a quien vaya a guardar.
- Queda para después: cobros, extractos, conectar sistemas y leer solos los datos del comprobante.
- Astra marcó ocho cosas, todas corregidas y con su prueba: una factura marcada antes de llegar de Tango se contaba dos veces; una factura vieja podía cerrar un comprobante nuevo; «Es otro» no se respetaba; la estimación descontaba pagos que el banco no mostraba; otra cuenta al día daba el pago por debitado; dos pedidos juntos cargaban dos; un borrador lo podía ver otro usuario del mismo cliente; y un archivo podía cambiar de comprobante.
- **Cómo se sabe que un comprobante y un renglón de Tango son lo mismo:** mismo nombre, mismo importe, hasta 3 días de diferencia y que el de Tango haya llegado después de cargarlo. Lo que ya estaba se pregunta en el momento.

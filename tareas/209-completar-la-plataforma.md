# 209 · Completar la plataforma

**Pedido (Thomas, 01/01/2027):** «avanza con TODO lo que tengamos pendiente una vez que termine mándale a astra y suma TODAS las ideas con el facturado e y todo».

## Qué se suma
- **Por cobrar → A quién reclamar:** quién debe, hace cuánto, el mensaje armado, qué prometió y cuándo volver a llamar.
- **Por pagar → Para aprobar:** uno propone, otro aprueba. Muestra con cuánta plata quedaría la caja.
- **Cash flow →** Esperado y real, Deuda (costo por mes y cuotas), Dólares que faltan, y Contado o cheque.
- **El mes →** Presupuesto por categoría, Para revisar (pagos repetidos, subas, cargos nuevos) y Cierre, con la carpeta para el contador.
- **Impuestos → Todos los meses:** qué día vence cada uno y los planes de pago con todas sus cuotas.
- **Facturas:** en dólares, de crédito MiPyME, y «Pasar a Por cobrar». Sigue todo en el ambiente de prueba de ARCA.
- **Ventas → Mercado Libre:** de lo vendido a lo que entró, y qué ventas conviene consultar.
- **Inicio:** el saldo de cada cuenta abre sus movimientos; avisos de impuestos, pagos por aprobar y cosas para revisar; y qué queda incompleto si falla una bajada.
- **Resumen de la mañana por mail,** sin importes. Apagado hasta poner a quién le llega.

## Qué no hace
- No mueve plata ni manda mensajes: todo lo que sale hacia afuera lo hace una persona.
- No emite facturas reales. Falta el certificado de ARCA y no se probó contra su servidor.
- La situación en el Banco Central queda programada y apagada: su aviso legal pide autorización para uso comercial.
- Afuera: conexión con Claude o ChatGPT del cliente y facturas que entran por mail (necesitan claves y cambios que tiene que autorizar Thomas).

## Qué hice (Claude, 01/01/2027)
- Migración 0036: solo agrega tablas y campos, no toca datos.
- En el teléfono y en la compu se miraron las 17 pantallas nuevas con una empresa inventada.
- La batería encontró y se corrigió: un cliente sin ventas para consultar rompía la pantalla de Mercado Libre, y pedir la carpeta de un mes vacío daba error en vez de avisar.

## Qué marcó Astra y qué se corrigió

Revisión de la tanda entera: 15 cosas para corregir antes de unir y 5 mejoras. Están todas hechas, cada una con su prueba.

- **Aprobar pagos:** se aprueba exactamente lo que se vio. Si cambió el importe, la moneda o a quién se le paga, hay que volver a decidir. El aviso y el número del menú cuentan solo lo que sigue esperando.
- **A quién reclamar:** los dólares se suman aparte, también los que faltan vencer.
- **Esperado y real:** cada cosa pendiente se sigue por su número. Otra factura igual del mismo cliente no se confunde con la que se esperaba, y los dólares cuentan.
- **Dólares:** sin un saldo informado no dice cuánto falta.
- **Impuestos:** lo vencido sin pagar no desaparece, un mes en cero no borra el que viene, el aviso dice si es aproximado, y las cuotas de un plan no se confunden con otra cosa del mismo nombre.
- **Mercado Libre:** un pago que cubre varias ventas se cuenta una vez.
- **Administración:** lista propia de lo que ve, sin Conexiones.
- **Facturas:** a «Por cobrar» se descuentan solo las notas autorizadas, y las que salen después ajustan lo que falta cobrar. El cambio del dólar lleva seis decimales y, si lo pone ARCA, no hay QR hasta saberlo. Una factura MiPyME rechazada se anula solo con nota de crédito.
- **Mail de la mañana:** lleva solo etiquetas y cantidades, nada escrito por una persona. Se anota antes de mandarlo: si se corta en el medio, no llega dos veces.
- **Mejoras:** presupuesto con más devoluciones que gastos, préstamos con una cuota incompleta, costo de los bancos sin datos, cajas juntas con saldos de días distintos, y el cierre del mes verifica los pasos ya bloqueado.

Revisión de cierre (corta): marcó tres cosas. Dos se corrigieron con su prueba: el saldo cuando se cobró de más y después llega una nota de débito, y un pago de Mercado Libre repartido entre dos meses. La tercera (fotos de la caja anteriores al cambio) no aplica: la tabla nace con esta tarea. Batería completa: 1.939 pruebas bien.

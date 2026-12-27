# 156 — Plataforma: comisiones, honorarios y gastos bancarios en «Lo que viene»
Estado: en revisión (falta Astra)

## Contexto
La 152 estima sueldos e impuestos de todos los meses. Faltan tres gastos que también se repiten y no están en ninguna lista: comisiones, gastos bancarios (intereses del descubierto, mantenimiento) y honorarios y dividendos.
Sin ellos, la caja que viene se ve mejor de lo que es. Va encima de la 155. **Repo público: pruebas con datos inventados.**

## Regla
- La misma estimación de la 152: el mes del medio de los últimos 3 a 6 completos, el día en que suele haber salido la mitad, menos lo que ya salió. Lo cargado a mano reemplaza a la estimación.
- **No restar dos veces.** Una comisión puede estar unos días como factura en «A pagar» antes de pagarse. Si los pagos anteriores a ese proveedor fueron sobre todo de una de estas categorías, su factura pendiente se resta
  en su fecha y se descuenta de lo estimado para el mes en que se emitió (desde 10 días antes de empezar), no para el que vence: suelen pagarse antes de vencer. El proveedor se reconoce por el nombre completo, igual al del movimiento (sin mirar comas ni acentos). Vale también para los sueldos.
- Un pago anulado el mismo día (mismo importe, cuenta y categoría, al revés) no cuenta como salida, en ninguna categoría.
- «Comisión bancaria» cargada a mano es gasto bancario, no comisión de ventas.
- Un cliente que nunca tuvo una de estas tres categorías no ve nada de ella. Si tiene, pero menos de tres meses completos, se dice que falta.
- Se ven como estimados, con el mes más bajo y el más alto, y por semana cada uno en su renglón.

## Archivos permitidos
`plataforma/datos/` (sin migraciones), `plataforma/LEEME.md` y esta consigna. Sin dependencias nuevas.

## Pruebas
Cada categoría contra una cuenta a mano; factura pendiente, vencida, del mes siguiente, de otro proveedor y de uno con pagos de dos categorías; lo cargado a mano; pocos meses; cliente sin estas categorías, igual a la 155.
Con datos reales, en una copia descartable: la estimación, parada en varios días, contra lo que salió después; y con las facturas de esos días, que no se reste dos veces.

## No entra
La categoría «Otros» (no se repite), y separar honorarios de dividendos.

## Qué hice
La programó Claude, porque Codex no tenía cupo.
- `compromisos.py`: tres categorías más en `ESTIMADOS`, con la regla de la 152, y `facturas_de_estimados()` para no restar dos veces. `cuentas.py` pasa también la fecha de emisión.
- Las facturas de comisiones vencen al mes siguiente pero se pagan a los pocos días: descontarlas por vencimiento dejaba parte repetida. Por eso cuentan para el mes en que se emitieron.
- Los pagos anulados el mismo día inflaban la estimación. Se corrigió para todas las categorías, también sueldos (152).
- Comprobado con datos reales en una copia descartable, parado en 7 días de septiembre a noviembre contra lo que salió en los 30 siguientes.
  Con las facturas de cada día, de octubre a diciembre: en los días en que había una factura de comisiones del mes abierto, ya no se resta dos veces.
- Los meses estimados son iguales a una cuenta aparte sobre los Excel. La reconstrucción completa coincide.
- Batería completa bien, con 4 pruebas nuevas.

### Para más adelante
- Un honorario cuyo pago se anota sin el nombre completo no se reconoce: mientras su factura está pendiente, se resta dos veces.
- Los gastos bancarios se reparten en el mes y acá salen en un solo día.
- Avisar cuando un vencimiento figura impago y el banco ya lo debitó.

## Revisión

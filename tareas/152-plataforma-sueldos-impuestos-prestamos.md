# 152 — Plataforma: sueldos, impuestos y préstamos en «Lo que viene»
Estado: en curso

## Contexto
Con la 151, «Lo que viene» de un cliente con Tango resta proveedores y cheques, pero no sueldos, impuestos ni cuotas de préstamos: la caja se ve mejor de lo que es.
El sistema actual ya deja dos Excel más: `para_pegar_deuda_<fecha>.xlsx` (solapa «Cronograma», una fila por cuota) y `para_pegar_impuestos_<fecha>.xlsx` (solapa «Deuda Impositiva», una fila por vencimiento).
De los sueldos no hay lista: solo lo que ya salió, con su categoría, en los movimientos de bancos y cajas. Va encima de la 151. **Repo público: pruebas con datos inventados.**

## Regla
- Las dos listas nuevas son fotos completas, como las de la 151: entran enteras o no entran, con los mismos frenos. Cambian poco y a mano: se avisa si la última tiene más de 35 días.
- **Cuotas e impuestos con fecha de hoy en adelante** y sin pagar: se restan ese día.
- **Los que ya vencieron no se restan:** pueden estar pagados y no anotados, o en negociación. Se dice cuánto suman, y un «¿Y si…?» los resta hoy.
- **Sueldos e impuestos de todos los meses, estimados:** el mes del medio de los últimos 3 a 6 meses completos, el día en que suele haber salido la mitad, menos lo que ya salió.
  - Sueldos: lo pagado desde 10 días antes de empezar el mes cuenta para ese mes (a veces se paga antes). En junio y diciembre, medio sueldo más de aguinaldo (30/6 y 18/12).
  - Impuestos: se descuenta también lo que ya está en la lista de ese mes, para no restar dos veces.
  - Si pasaron más de 5 días de la fecha habitual, ese mes se da por terminado.
  - Lo cargado a mano manda: un gasto fijo o una deuda de sueldos, aguinaldo o impuestos reemplaza a la estimación.
  - Con menos de 3 meses completos no se estima, y se dice.
- Todo lo estimado se ve como estimado, con el mes más bajo y el más alto.
- «¿Y si…?» nuevos: no se pagan las cuotas de los bancos; se paga hoy lo vencido con bancos e impuestos.

## Archivos permitidos
`plataforma/datos/` (sin migraciones), `plataforma/LEEME.md` y esta consigna. Sin dependencias nuevas.

## Pruebas
Alta, repetición, cambio de estado, baja y freno; cuota sin importe; hoy, ayer y después del plazo; cada parte de la estimación contra una cuenta a mano; pago adelantado; aguinaldo; lo cargado a mano; pocos meses;
no restar dos veces un impuesto; cada «¿Y si…?»; listas viejas o que faltan; Conexiones, Tablas, Historial y verificación; cliente sin estas listas idéntico a la 151.

## No entra
Comisiones, gastos bancarios y honorarios; el capital total de cada préstamo; refinanciaciones; cambiar los lectores actuales.

## Qué hice

## Revisión

# 158 — Plataforma: «El mes» por categorías
Estado: en revisión (falta Astra)

## Contexto
«El mes» está pensado para quien vende online. Un cliente que trae bancos y cajas ya clasificados la ve vacía, y encima se abre en el mes de la última cuota futura. Va encima de la 157. **Repo público: pruebas con datos inventados.**

## Qué se quiere
- Para el cliente que tiene movimientos de bancos o cajas: en qué entró y en qué se fue la plata, por categoría, con el mes elegido y los tres anteriores.
- Los pases entre cuentas propias no son ingresos ni gastos: van en un renglón aparte.
- Un movimiento anulado el mismo día (mismo importe, cuenta y categoría, al revés) no cuenta ni como entrada ni como salida.
- Arriba: entró, salió y resultado de caja del mes, y el resultado sin préstamos. El descuento de cheques sí cuenta como entrada: es plata de ventas, cobrada antes de tiempo.
- Una corrección resta de su propia categoría (un sueldo devuelto baja los sueldos, no es un ingreso). Solo préstamos, cheques y «Otros» muestran las dos puntas.
- Control: saldo al empezar + lo que se movió = saldo al terminar, cuenta por cuenta. Lo que no cierre se dice, con el importe.
- Del mes elegido, los movimientos más grandes de cada categoría.
- La lista de meses de ese cliente sale de sus movimientos, nunca de vencimientos futuros. Las secciones de ventas online y publicidad no aparecen si nunca tuvo.
- Un cliente sin estos movimientos ve «El mes» exactamente igual que antes.

## Archivos permitidos
`plataforma/datos/` (sin migraciones), `plataforma/LEEME.md` y esta consigna.

## Pruebas
Cuenta a mano de cada renglón, pases que no se compensan, anulados, saldo que no cierra, mes sin datos, mes en curso, y el cliente online sin cambios.

## Qué hice
La programó Claude, porque Codex no tenía cupo.
- `mes_categorias.py` (nuevo), `mes_categorias.html` (nuevo) y `vistas.py`, que decide qué partes van según lo que tenga el cliente. `resumen.py` no se tocó.
- Con datos reales, en una copia: el resultado de cuatro meses y las categorías controladas dan igual al centavo que una cuenta aparte sobre los Excel. En los bancos el saldo se explica entero casi todos los meses; donde no, la pantalla dice qué cuenta y cuánto.
- Batería completa bien, con 6 pruebas nuevas.

### Decisiones para mirar
- El descuento de cheques cuenta como entrada normal, no como préstamo.
- «Sin préstamos» saca lo que entra y lo que sale con esa categoría. Los intereses del descubierto siguen adentro, como gasto bancario.

## Revisión

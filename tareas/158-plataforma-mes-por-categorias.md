# 158 — Plataforma: «El mes» por categorías
Estado: en curso

## Contexto
«El mes» está pensado para quien vende online. Un cliente que trae bancos y cajas ya clasificados la ve vacía, y encima se abre en el mes de la última cuota futura. Va encima de la 157. **Repo público: pruebas con datos inventados.**

## Qué se quiere
- Para el cliente que tiene movimientos de bancos o cajas: en qué entró y en qué se fue la plata, por categoría, con el mes elegido y los tres anteriores.
- Los pases entre cuentas propias no son ingresos ni gastos: van en un renglón aparte.
- Un movimiento anulado el mismo día (mismo importe, cuenta y categoría, al revés) no cuenta ni como entrada ni como salida.
- Arriba: entró, salió y resultado de caja del mes, y el resultado sin préstamos ni descuento de cheques, que es plata prestada o adelantada.
- Control: saldo al empezar + lo que se movió = saldo al terminar, cuenta por cuenta. Lo que no cierre se dice, con el importe.
- Del mes elegido, los movimientos más grandes de cada categoría.
- La lista de meses de ese cliente sale de sus movimientos, nunca de vencimientos futuros. Las secciones de ventas online y publicidad no aparecen si nunca tuvo.
- Un cliente sin estos movimientos ve «El mes» exactamente igual que antes.

## Archivos permitidos
`plataforma/datos/` (sin migraciones), `plataforma/LEEME.md` y esta consigna.

## Pruebas
Cuenta a mano de cada renglón, pases que no se compensan, anulados, saldo que no cierra, mes sin datos, mes en curso, y el cliente online sin cambios.

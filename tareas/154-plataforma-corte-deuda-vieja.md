# 154 — Plataforma: la deuda vieja se corta en una fecha fija
Estado: en curso

## Contexto
La 149 deja afuera de «Cuentas» y de la caja que viene lo vencido hace más de 365 días, contando desde hoy: cada factura deja de sumar sola al cumplir un año, sin que nadie la haya pagado ni revisado.
Para el Cash actual, Thomas eligió una **fecha fija por cliente** (tarea 150, 23/12/2026). La plataforma tiene que usar la misma regla, o los dos muestran totales distintos.
Va encima de la 153. **Repo público: pruebas con datos inventados.**

## Regla
- Parámetro del cliente `deuda_vieja_antes_de` (AAAA-MM-DD): lo que venció **antes** de ese día no suma y queda en «Para revisar». Lo que venció ese mismo día, suma.
- La fecha no se corre sola: se cambia a mano, cuando alguien revisa lo viejo.
- Sin la fecha, 365 días para atrás, igual que la 150.
- Reemplaza a `dias_deuda_vieja`, que nunca se usó en un cliente: una sola forma de decirlo.
- No se acepta una fecha futura (escondería deuda sin vencer) ni una mal escrita.
- La pantalla dice cuál de las dos reglas está usando.

## Archivos permitidos
`plataforma/datos/` (sin migraciones), `plataforma/LEEME.md` y esta consigna. Sin dependencias nuevas. No se toca `lector/` ni nada del cliente.

## Pruebas
El día antes, el mismo día y el siguiente; el total no cambia al pasar de año con la fecha puesta; sin fecha, 365 días; fechas inválidas y futuras; los textos de la pantalla; «Cuentas», Inicio y Caja con el mismo número.
Con datos reales, en una copia descartable: igual a `lector/tango.py` de la 150 para hoy y para varios días de enero.

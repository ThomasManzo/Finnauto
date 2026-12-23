# 148 — Plataforma: estimar las ventas que vienen y medir cuánto se acierta
Estado: en curso (Claude; Codex y Astra sin cupo hasta el 26/12/2026)

## Contexto
«Caja» cuenta solo lo que ya tiene fecha e importe. Falta la otra mitad: si se sigue vendiendo, cuánto entra. Una estimación sin medir el error es una opinión, así que
se muestra junto con lo que habría acertado en el pasado. Va encima de la 147. No cambia nada de lo que ven los clientes. **Repo público: pruebas con datos inventados.**

## Regla
- **Ritmo** = el menor entre el promedio diario de las últimas 4 semanas completas y el de las últimas 8. Se eligió probando trece métodos contra un año de ventas de e-commerce:
  los más complicados no aciertan más, y este es el único que falla menos y promete de menos en promedio.
- **Entra en la caja** solo lo que se vendería desde mañana y además se liberaría dentro de los 30 días, con la demora real de cada cobro del período medido.
- **Prueba:** pararse en cada semana pasada, estimar solo con lo que se sabía ese día y comparar con lo que pasó. De ahí salen el error y el piso (la peor vez). Con menos de 12 pruebas no se estima.
- **Descuento mensual de Mercado Libre:** publicidad y cargos que Mercado Pago debita de un saque el mes siguiente. Se estima con la publicidad del mes × lo que vino pesando en los últimos meses.
  Si ya está cargado como deuda, o ya se debitó, no se estima. Sin 3 meses completos de publicidad no se estima.
- **Lo cierto y lo estimado no se mezclan:** los números de arriba de «Caja» y «El mes» no cambian. La estimación va en su propia sección, con dos columnas: al ritmo de ahora y como la peor vez.
- En «El mes», solo para el mes en curso: con cuánto cerraría.
- Decir que no resta la mercadería que habría que reponer.

## Archivos permitidos
`plataforma/datos/`: `estimacion.py` (nuevo), `caja_futura.py`, `resumen_mes.py` (solo separar una función), `vistas.py`, `templates/`, `static/datos/`, `pruebas/`;
`plataforma/LEEME.md` y esta consigna. Sin modelos, migraciones ni dependencias.

## Pruebas
La cuenta a mano con pocas ventas; la demora que deja plata afuera; que la prueba no use nada posterior al corte; el piso; poca historia, datos atrasados y ritmo cero;
descuento mensual previsto, ya debitado, ya cargado y con meses incompletos; casos «¿Y si…?» combinados; otro cliente; los números de arriba no cambian; cantidad de consultas.

## Qué hice

## Revisión

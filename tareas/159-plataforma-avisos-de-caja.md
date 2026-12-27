# 159 — Plataforma: avisos de la caja, juntos y a tiempo
Estado: en revisión (falta Astra)

## Contexto
En «Caja», cada dato viejo es un renglón rojo: con seis bancos hay cinco renglones antes del primer número. Y lo más importante, qué día falta plata, no aparece en Inicio. Va encima de la 158. **Repo público: pruebas con datos inventados.**

## Qué se quiere
1. En «Caja», los datos viejos o que faltan van en un solo recuadro. Con uno solo, se lee entero; con varios, dice cuántos y se abre.
2. En Inicio, si con lo que ya se sabe la caja queda en rojo en los próximos 30 días, un aviso con el peor día y el importe. Misma cuenta que «Caja», sin repetirla.
3. El vencimiento del acuerdo de descubierto: se lee de la planilla («Fecha Vto. Final» del renglón del descubierto) o se carga a mano. Avisa en Inicio desde 30 días antes; en los últimos 7, como urgente. Sin fecha, no dice nada.
4. «Stock» no aparece en el menú de un cliente con Tango que nunca cargó productos ni conteos. La dirección sigue andando.

## Archivos permitidos
`plataforma/datos/` (sin migraciones), `plataforma/LEEME.md` y esta consigna.

## Pruebas
Cero, uno y varios avisos; caja que alcanza y que no; descubierto sin fecha, lejos, cerca, vencido; planilla sin esa columna; menú con y sin stock.

## Qué hice
La programó Claude, porque Codex no tenía cupo.
- `caja_futura.py`: `reunir()` junta los datos y lo usan la pantalla y `peor_dia()`; `datos_a_mirar()` arma los avisos. `inicio.py`: `avisos_caja()`. `planilla_excel.py` y `cargas.py`: la fecha del acuerdo, opcional.
- Los descubiertos ya importados figuran una vez como actualizados: ganan la columna vacía.
- Batería completa bien, con 4 pruebas nuevas. Mirado con capturas.

## Revisión

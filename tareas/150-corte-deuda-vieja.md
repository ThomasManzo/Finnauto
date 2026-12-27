# Tarea 150 — La "deuda vieja" de Tango no se corre sola al cambiar el año
Estado: lista para revisión
Rama: tarea/corte-deuda-vieja

## Objetivo
Que el 1° de enero ninguna factura impaga deje de sumar en el Cash por el solo cambio de año.

## Contexto
`lector/tango.py` marcaba como REVISAR (no suma) todo lo vencido antes del 1° de enero del año en curso.
Al pasar de año, lo vencido en los doce meses anteriores salía de los números sin que nadie lo hubiera pagado.
Lo encontró el chat de la plataforma. Tiene que quedar instalado antes de la primera corrida de 2027.

Se compararon dos reglas:
- **365 días para atrás desde hoy**: evita el salto de enero, pero cada factura deja de sumar al cumplir un año de vencida.
- **Fecha fija en el catálogo del cliente (elegida por Thomas, 23/12/2026)**: nada cambia hasta que alguien revise lo viejo y mueva la fecha.
  Una deuda no desaparece por vieja. Si un cliente no tiene la fecha cargada, se usan los 365 días.

## Archivos permitidos
`lector/tango.py`, `clientes/navar/catalogo.json`, `lector/pruebas/test_tango_corte_deuda.py`,
`lector/pruebas/test_tango_lista_admin.py` y esta consigna.

## Resultado esperado
Las mismas listas leídas el 31/12 y el 04/01 dan el mismo total adeudado. Lo que hoy está marcado como deuda
vieja sigue marcado.

## Comprobaciones
`PYTHONPATH=. python lector/pruebas/test_tango_corte_deuda.py` y `test_tango_lista_admin.py`.

## Qué hice
(Claude; Codex sin cupo.) La fecha está en `tango.deuda_vieja_antes_de`. Una fecha mal escrita corta la corrida con
un error claro. La prueba nueva falla con el código anterior y pasa con este. En `test_tango_lista_admin.py` se cambió
la fecha de una factura inventada, que dependía de la regla anterior. Con las listas reales del día, el resultado es
idéntico al de producción, renglón por renglón. Las pruebas que fallan en `test_tango_live`, `test_bot_generico`,
`test_motor` y `test_tiendanube` fallan igual en `main`: no son de esta tarea.
No hay otro corte por año que saque plata. En la Sheet no hay que tocar nada: las fórmulas miran la marca REVISAR.
`principales20_pdf.py` sí usa el 1° de enero, pero solo para el texto "vencimiento anterior al año"; no descuenta nada.

## Revisión
Pendiente: Astra, y después el OK de Thomas para mergear, subir e instalar.

# 190 · Cargar cuándo vence un descubierto

**Qué falta.** La plataforma ya avisa 30 días antes de que venza un acuerdo de descubierto, pero la planilla del cliente no trae la fecha.

**Qué se hace.** Pantalla «Descubiertos» (Inicio → Dónde está la plata): lo acordado con cada banco y un campo para la fecha.

- Lo cargado va en una tabla propia (`Vencimiento`): no toca lo que llegó de la planilla ni la planilla.
- La próxima importación no lo pisa. Si la planilla pasa a traer otra fecha, manda la planilla.
- No se borra nada: corregir agrega un renglón y vale el último.
- Guarda solo el dueño o el equipo. El operativo no ve la pantalla.

**Pruebas.** `datos/pruebas/test_descubiertos.py`.

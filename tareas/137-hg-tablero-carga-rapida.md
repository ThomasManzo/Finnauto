# Tarea 137 — HG: el tablero abre al instante con la copia guardada y se actualiza solo

Estado: publicada como tablero v65 (22/12/2026 12:43). Astra la revisa cuando vuelva el cupo (decisión de Thomas: no se espera). La hizo Claude a pedido de Thomas. Entrega en Drive: `Scripts/correcciones_137/` (ahí están el detalle, las huellas y las pruebas).

## Por qué
Armar los datos del tablero tarda unos 45 s, repartidos en unas 20 partes de 1 a 5 s, casi todo en leer la planilla. La copia guardada dura 10 minutos, así que el primero que entra después espera ese armado.

## Qué se hizo
- Servidor:
  - además de la copia de 10 minutos, guarda una copia de reserva de 6 horas;
  - `webDatosRapido()` devuelve la copia fresca o, si venció, la de reserva marcada `desactualizado`.
- Página:
  - al abrir muestra la reserva al instante, con la hora de esos datos, y pide los de ahora por detrás;
  - si la persona está escribiendo, no le cambia la pantalla: ofrece un botón para verlos.
- No cambia ningún cálculo.

## Pruebas
- Servidor y pantalla, con datos inventados.
- Las dos fallan con el código anterior.
- Las 18 baterías del tablero dan bien con el cambio.

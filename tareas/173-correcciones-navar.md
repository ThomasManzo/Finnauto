# 173 — Correcciones de la segunda vuelta de Astra (165 y 166)
Estado: hecha y unida con el OK de Thomas (26/12/2026). Astra la mira en la próxima tanda grande.

Astra revisó las 165 y 166 cuando ya estaban en `main`. Lo que marcó y cómo quedó:
1. **Ventanas.** La de cobranza tomaba 91 días y la de proveedores uno de más → hoy es el día 1 en todas (`extras_tablero.py`, `simulador/proveedores.py`).
2. **Extractos.** El resumen del lector dice de qué banco es cada archivo y no se usaba → se usa. Sin la fecha de los extractos, el tablero avisa igual cada
   cuenta vieja, una por una.
3. **Memoria.** Si falla, el error trae rutas de la máquina → `memoria_tablero` nunca viaja en el tablero del cliente.
4. **Mail diario.** Si cambia el problema, los días se cuentan desde ese cambio también en los días siguientes. «Del … al …» en el nombre de un extracto llega
   hasta la última fecha.
5. **Mail del miércoles.** Dos cuotas o dos préstamos distintos no se anulan entre sí aunque compartan CUIT; las semanas ya guardadas usan la misma regla. Sin
   ninguna línea en Tango los gastos no figuran como cargados, ni siquiera si en el banco se compensan.
6. **Consignas 149 y 151.** Se sacaron las mediciones hechas sobre datos de un cliente. Siguen en el historial: se resuelve con la 164.

Pruebas inventadas de cada punto en `lector/pruebas/`.

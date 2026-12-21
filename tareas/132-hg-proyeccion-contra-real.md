# 132 · Proyección contra lo real

Pedido de Thomas (21/12/2026). La escribió Claude porque Codex estaba sin cupo; **falta el control cruzado de Codex/Astra**.

## Qué cambia en `planillas/plan/`
- `planMotivoCopia` (plan_calculo.gs) decide si hoy toca guardar una copia de la proyección: la primera vez, cuando cambia algo
  cargado a mano, el día 1 y los lunes. Que se muevan solos el sugerido o el precio promedio no cuenta como cambio.
- `_guardarProyeccion_` (plan_planilla.gs) agrega la copia en la solapa "Proyecciones guardadas". Nunca borra ni pisa; si falla,
  queda en Registro y el resto del Plan se calcula igual.
- El tablero del cliente (fuera del repo) compara lo vendido contra la copia vigente al empezar cada mes.

## Para revisar
- ¿Puede perderse un cambio o guardarse una copia de más? ¿Qué pasa si alguien ordena o borra filas de la solapa?
- Meses que se agregan solos al avanzar el plan, productos nuevos, filas repetidas, proyección borrada.
- Pruebas: `node planillas/plan/probar_plan.cjs` (101 comprobaciones, datos inventados).

# Tarea 125 — Plataforma: la publicidad de Mercado Libre la manda la API
Estado: aprobada (mergeada 18/12/2026, con el OK de Thomas)
Rama: tarea/plataforma-publicidad-api

## Objetivo
Thomas decidió el 18/12/2026 que, en la plataforma, **la publicidad de Mercado Libre del mes sale de la API** (Mercado
Ads, suma diaria) y no de la planilla manual. Hasta ahora el resumen mostraba las dos sin elegir (tarea 124). Ahora tiene
que haber un número único, "publicidad del mes", armado con esta regla:

- **Mercado Libre:**
  - Si la API cubre **todos los días del mes**, se usa la API.
  - Si no los cubre, se usa la planilla para Mercado Libre y el resumen avisa qué días faltan en la API.
  - Si tampoco hay planilla, queda sin dato con el aviso.
  - "Cubrir" quiere decir que hay al menos una fila de la API por cada día del mes. Para el mes en curso, cada día
    hasta ayer.
- **Las otras plataformas** (Meta, etc.): siguen saliendo de la planilla, porque no tienen API.
- **Publicidad del mes** = Mercado Libre, según la regla de arriba, + las otras plataformas de la planilla.

## Contexto
- El código está en `plataforma/datos/resumen_mes.py`, función `resumen_publicidad`, y en `plataforma/datos/MAPEO.md`
  (sección "Números del resumen", Publicidad). Leer también `plataforma/LEEME.md`.
- El resumen sigue mostrando la API, la planilla de Mercado Libre y la diferencia, como control. Lo nuevo es:
  - el número elegido;
  - de qué fuente salió;
  - el aviso de cobertura, si corresponde.
- El renglón `publicidad_fuente_margen_tablero` describe el tablero viejo del piloto y no la regla de la plataforma.
  Renombrarlo para que no se confunda, o sacarlo y dejar la aclaración en `MAPEO.md`.
- **No se toca nada de lo que usan los clientes hoy**: el tablero del piloto sigue como está. Solo `plataforma/`.
- **Repo público**: pruebas con datos inventados, sin montos reales.

## Archivos permitidos
Solo dentro de `plataforma/` y la sección "Qué hice" de esta consigna.

## Resultado esperado
- `resumen`, en texto y en `--formato json`, muestra:
  - `publicidad_mes`, con su criterio en una frase;
  - `publicidad_ml_elegida`, con su fuente (`api` o `planilla`);
  - los días que faltan en la API, si los hay.
- `MAPEO.md` explica la regla en criollo.
- Pruebas con datos inventados:
  1. la API completa manda aunque haya planilla;
  2. a la API le faltan días, así que se usa la planilla con aviso;
  3. no hay API ni planilla, así que queda sin dato;
  4. Meta en la planilla se suma igual;
  5. en el mes en curso, se cuenta solo hasta ayer.
- Las pruebas anteriores siguen pasando.

## Comprobaciones
(Con `FINAUTO_DEBUG=1`.)
1. Desde `plataforma/` corren sin errores `check`, `makemigrations --check` y `test` completo, sobre Postgres.
2. Con la base local que ya tiene el piloto cargado:
   - correr `resumen --cliente horizon-global --mes 2026-11`;
   - decir en "Qué hice", **sin montos**, si la API cubrió todo noviembre y qué fuente quedó elegida.
3. `git diff main --stat` muestra solo `plataforma/` y esta consigna. No queda Postgres corriendo.

## Qué hice
- En `plataforma/datos/resumen_mes.py` agregué la elección de fuente para Mercado Libre, el aviso con los días faltantes y el total con las demás plataformas de la planilla. Si falta el dato de Mercado Libre, el total muestra las otras plataformas cargadas. Conservé los importes de control y dejé en `plataforma/datos/MAPEO.md` la aclaración sobre el margen del tablero del piloto.
- En `plataforma/datos/management/commands/resumen.py` mostré la lista de fechas separada por comas en texto. En `plataforma/datos/pruebas/test_criterios_tablero.py` probé con datos inventados la cobertura completa, un día faltante, la falta de ambas fuentes, la suma de Meta y el corte hasta ayer en Buenos Aires. También verifiqué la salida en texto y JSON.
- Con `FINAUTO_DEBUG=1`, pasaron `check`, `makemigrations --check` y las 28 pruebas sobre Postgres.
- En la base local del piloto, `resumen` de noviembre de 2026 mostró cobertura completa de la API. Mercado Libre quedó con fuente `api`. `pg_ctl status` confirmó que Postgres quedó apagado.
- `git diff main --stat` mostró cambios solo en `plataforma/` y esta consigna. Sin dudas pendientes.

## Revisión
Claude, 18/12/2026. **Aprobable.**
- La regla quedó como la pidió Thomas:
  - si la API cubre el mes, manda la API;
  - si no lo cubre, la planilla, con la lista de días que faltan;
  - Meta y otras plataformas salen siempre de la planilla;
  - en el mes en curso se cuenta hasta ayer.
- En noviembre la API cubrió los 30 días, así que quedó elegida.
- Ajuste mío: si Mercado Libre queda sin dato, `publicidad_mes` sumaba solo las otras plataformas sin avisar. Ahora va
  marcado `incompleto: falta Mercado Libre`, con su prueba y la aclaración en `MAPEO.md`.
- Corren bien las 28 pruebas, `check` y `makemigrations --check`. El diff toca solo `plataforma/` y esta consigna.

## Control cruzado (Astra, 18/12/2026)
Se puede mergear. Revisó la regla, las pruebas y que no haya datos reales en el diff. Un detalle menor queda pendiente: la cobertura de días no separa monedas. Hoy no afecta porque el importador carga solo pesos. Hay que arreglarlo si entra publicidad en dólares.

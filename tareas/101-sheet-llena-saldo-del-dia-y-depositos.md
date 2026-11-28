# Tarea 101 — La Sheet crece sola, saldo de cierre del día correcto y depósitos en autoservicio
Estado: aprobada
Rama: tarea/sheet-y-saldo-del-dia

## Objetivo
Tres arreglos chicos e independientes:
1. Que el importador **agregue filas solo** cuando una lista de la Sheet se queda sin lugar, en vez de fallar.
2. Que el **saldo de cierre de cada día** de un banco sea el del último movimiento de verdad, aunque el extracto
   venga del más nuevo al más viejo y todos sus movimientos sean del mismo día, o el día se arme con varios archivos.
3. Que los **depósitos en efectivo en autoservicio** ("Dep.efvo.autoservicio Ticket: 123456", ingreso) se clasifiquen
   como `Cobranza Facturas`, medio `Efectivo`. Hoy caen en `Otros` ("sin regla").

## Contexto
- `clientes/navar/herramientas/importar_cashflow.gs`: `_volcar_` / `_volcarSinFiltro_` reciben `filaFin` y tiran
  "no hay lugar para N filas (hay hasta la fila X)". Pasó de verdad: la lista Movimientos llegó al tope físico de la
  solapa (`getMaxRows()`) y esa importación quedó trabada. Las fórmulas del cash usan columnas enteras, así que
  agregar filas al final no rompe nada.
  - Cuando `filaFin` es el final físico de la hoja (listas simples y el bloque B de Deuda Bancaria), hay que insertar
    al final las filas que faltan **más un margen de 2.000**, copiando del último renglón el formato y las validaciones,
    y las **fórmulas de las columnas de `s.formulas`** (ej. "Semana (lunes)"), ajustadas a cada fila nueva. Las demás
    columnas de las filas nuevas quedan vacías (no arrastrar valores ni validar de más). Después seguir la carga
    normal con el `filaFin` nuevo (incluida la verificación).
  - El bloque A de Deuda Bancaria termina antes del otro bloque (`filaFin < getMaxRows()`): **ahí sigue el error**,
    no se insertan filas en el medio.
- `lector/extractos.py`:
  - `_ordenar_cronologico` solo da vuelta la lista si las fechas lo delatan. Si **todas son del mismo día**, no sabe
    el orden. Además `procesar` junta varios archivos y toma como cierre el saldo del último movimiento agregado
    (`por_dia`). Resultado real: un banco publicó como cierre un saldo intermedio del día.
  - El saldo de cada movimiento (`m["saldo"]`) es el de **después** del movimiento. Con eso, el cierre del día es el
    saldo del que no es "punto de partida" de ningún otro: ningún movimiento de ese día y cuenta cumple
    `saldo - importe == ese saldo`. Usar la cadena cuando da **un único** candidato (al centavo); si no (faltan
    movimientos, importes que van y vuelven, movimientos sin saldo), dejar el comportamiento actual.
    Lo que venga en `saldos_por_dia` de la lectura sigue mandando como hoy.
  - Clasificación: `REGLAS_INGRESO` (se prueban en orden, la primera que matchea gana).

## Archivos permitidos
- `clientes/navar/herramientas/importar_cashflow.gs`
- `lector/extractos.py`
- `lector/pruebas/probar_importador_filas.cjs` (nuevo)
- `lector/pruebas/test_saldo_del_dia.py` (nuevo; también la clasificación del depósito)
- Pruebas `.cjs` existentes del importador, solo si su hoja falsa necesita un método nuevo.
- Esta consigna ("Qué hice" y `Estado:`).

## Resultado esperado
Los tres arreglos, con comentarios en criollo y datos **inventados** en las pruebas.

## Comprobaciones
- `.venv` no está en el worktree: usar `/Users/thomasmanzo/Documents/Finnauto/.venv/bin/python -m unittest discover -s lector/pruebas`
  y lo mismo con `-s tests`.
- Node: `/Applications/ChatGPT.app/Contents/Resources/cua_node/bin/node`; correr todas las `lector/pruebas/probar_importador_*.cjs`,
  `probar_volcado_fechas.cjs` y la nueva.
- Casos: lista sin lugar (crece y carga todo, fórmulas en las filas nuevas); lista con lugar (no inserta nada);
  bloque A de deuda sin lugar (sigue el error). Un día con todos los movimientos en orden inverso; un día armado con
  dos archivos; un día con un hueco (queda como hoy).

## Qué hice

- Trabajé en el worktree `finauto-tarea-101`, rama `tarea/sheet-y-saldo-del-dia`.
- `importar_cashflow.gs`: si la lista llega al final físico, agrega las filas faltantes
  más 2.000. Copia formato y validaciones del último renglón y únicamente las fórmulas
  configuradas, con referencias relativas; deja vacías las demás celdas nuevas.
  La carga y su verificación usan el nuevo límite. El bloque A conserva el error.
- `lector/extractos.py`: reúne los movimientos por cuenta y día después de juntar y
  deduplicar archivos. Usa el cierre único de la cadena comparando centavos; ante falta
  de saldo o candidatos ambiguos conserva el resultado anterior. Los saldos explícitos
  de la lectura mantienen prioridad. Agregué la regla de ingreso por depósito en
  autoservicio como Cobranza Facturas / Efectivo.
- Agregué `probar_importador_filas.cjs` y `test_saldo_del_dia.py`, con datos inventados:
  crecimiento de lista y bloque B, margen y fórmulas hasta el final, formato,
  validaciones, conservación de manuales, repetición sin duplicar, espacio suficiente,
  bloqueo del bloque A; orden inverso, dos archivos, cierre cero, huecos, saldos
  ausentes, ida y vuelta, centavos, cuentas separadas, saldo explícito y depósito.
- Verificación con el Python del entorno indicado: 193 pruebas de `lector/pruebas`
  y 97 de `tests`, todas OK. Con el Node indicado: los 6 scripts
  `probar_importador_*.cjs` (incluido el nuevo) y `probar_volcado_fechas.cjs`, todos OK.
  `git diff --check` sin errores.
- Sin dependencias nuevas ni cambios fuera de los archivos permitidos. No se usaron
  datos reales en pruebas ni se modificó la Sheet, Drive o la notebook. Falta validar
  en Google Sheets la copia de formato, validaciones y fórmulas; localmente se probó
  con una hoja falsa. No quedan dudas sobre la consigna.

- No pude hacer el commit: el sandbox impide crear `index.lock` en
  `/Users/thomasmanzo/Documents/Finnauto/.git/worktrees/finauto-tarea-101/`.
  Los cambios quedan en el worktree, sin stage; Claude debe commitearlos al revisar,
  según la alternativa prevista en `tareas/LEEME.md`.

## Revisión
Revisé el diff y corrí las pruebas (lector/pruebas 193, tests 97, 7 scripts de Node: OK). Comparé el lector viejo y el
nuevo sobre los extractos de la Mac: solo cambian cierres de días que no cerraban y la categoría de los depósitos en
autoservicio; no aparece ningún día nuevo que no cierre. El crecimiento de filas se prueba en la Sheet al instalarlo.

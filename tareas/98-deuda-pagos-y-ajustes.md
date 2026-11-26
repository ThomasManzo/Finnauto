# Tarea 98 — Deuda bancaria: marcar bien las cuotas pagadas y respetar un ajuste de débito automático
Estado: aprobada
Rama: tarea/deuda-pagos-y-ajustes

## Objetivo
1. Que una cuota que el extracto muestra pagada quede `Pagado` aunque se haya pagado tarde (con punitorios) o en
   varios débitos del mismo día.
2. Que eso se actualice solo cuando entra un débito de préstamo nuevo, sin esperar a que cambie el mapa de deuda.
3. Que se pueda indicar, con un archivo en la carpeta del mapa (Drive, no el repo), que ninguna cuota se trate como
   débito automático, y que esa marca no se pierda al rearmar la deuda.

## Contexto
- Leer `AGENTS.md`, `CLAUDE.md`, `tareas/LEEME.md`, `lector/deuda_bancaria.py` (`_cruzar_con_pagos`,
  `leer_pagos_reales`, `_debito_automatico`, `armar`, `main`) y `clientes/navar/herramientas/vigilante.py`
  (`firma`, la fuente `deuda` y el bucle principal).
- Hoy `_cruzar_con_pagos` exige UN débito dentro de ±3% del importe de la cuota. Falla en dos casos (ejemplos
  inventados): cuota de $1.000.000 pagada 24 días tarde con un débito de $1.036.000; cuota de $800.000 pagada con
  dos débitos del mismo día, $650.000 + $148.000.
- El vigilante solo vuelve a correr la deuda si cambian el mapa o la tabla de cuotas.
- El cash separa la deuda en dos bloques según la columna `Debito Automatico` ("Si" / "No").
- **El repo es público**: ejemplos y pruebas con números inventados.

## Archivos permitidos
- `lector/deuda_bancaria.py`
- `clientes/navar/herramientas/vigilante.py`
- `lector/pruebas/test_deuda_pagos.py` (nuevo)
- esta consigna (sección "Qué hice" y `Estado:`)

## Resultado esperado
### Cruce de pagos
- Las cuotas pendientes se miran de la más vieja a la más nueva. Un débito se usa una sola vez.
- Se conservan las reglas actuales: mismo banco, solo pagos posteriores a la fecha del mapa, no antes de 5 días del
  vencimiento, y solo cuotas vencidas o que vencen en la próxima semana.
- Tolerancia: pago en fecha o adelantado, ±3%. Pago después del vencimiento: desde -3% hasta
  +3% más 0,15% por día de atraso, con tope de +12%.
- Primero se busca un débito solo (en todas las cuotas). Después, para las que sigan pendientes, la suma de dos o más
  débitos **de préstamo** (no tarjeta) del mismo banco y el mismo día, todavía sin usar. Si hay varias combinaciones
  posibles, la de diferencia más chica.
- La observación dice la fecha y cada débito usado.
### Ajuste de débito automático
- Archivo opcional `ajustes.json` en la misma carpeta que `--archivo`:
  `{"sin_debito_automatico": true}`. Con `true`, toda línea y cuota que iba a salir "Si" sale "No" (las vacías quedan
  vacías). Sin el archivo, o con `false`, todo igual que hoy.
- Si el archivo existe y no se puede leer o no es JSON válido, el lector termina con error claro y no publica nada
  (ignorarlo en silencio daría vuelta el cash).
- El resumen `.md` avisa cuando el ajuste está activo.
### Vigilante
- La fuente `deuda` vuelve a correr cuando cambian los débitos de préstamo/tarjeta del último `para_pegar_bancos_`
  (los mismos que devuelve `leer_pagos_reales`: banco, fecha, importe) o el contenido de `ajustes.json`, además de lo
  que ya mira. NO tiene que correr por el solo hecho de que haya un `para_pegar_bancos_` nuevo sin débitos distintos.
- Si el `para_pegar_bancos_` todavía no se puede leer (Drive sin terminar de bajar), no se rompe la pasada ni las
  otras fuentes: la deuda se deja para la próxima.
- Las demás fuentes no cambian de comportamiento ni de firma (no tienen que volver a correr por esta actualización).

## Comprobaciones
Pruebas sin red, con datos inventados:
- Los dos casos del Contexto quedan `Pagado`.
- Un débito tardío por encima del tope, o uno adelantado 5% más grande, no matchea.
- Dos cuotas iguales y un solo débito: se paga la más vieja.
- Una suma que incluye un débito de tarjeta o de otro día no matchea.
- `ajustes.json` en true, en false, ausente e inválido.
- La firma del vigilante para `deuda` cambia con un débito de préstamo nuevo o al cambiar `ajustes.json`, y no cambia
  si el `para_pegar_bancos_` nuevo trae los mismos débitos con otros movimientos.
Comandos: `PYTHONPATH=. /Users/thomasmanzo/Documents/Finnauto/.venv/bin/python3 -m unittest lector/pruebas/test_deuda_pagos.py`
y las pruebas que ya existen en `lector/pruebas/` y `tests/` (si alguna ya fallaba en `main`, anotarlo).
No se puede probar acá: la corrida con datos reales, la hace Claude.

## Qué hice
Codex escribió el cambio y las 10 pruebas nuevas; se cortó por límite de uso antes de completar esta sección.
- `lector/deuda_bancaria.py`: cruce de pagos (tardíos y partidos), `leer_ajuste`, tipo de pago (préstamo / tarjeta).
- `clientes/navar/herramientas/vigilante.py`: `firma_deuda` (débitos de préstamo/tarjeta + `ajustes.json`).
- `lector/pruebas/test_deuda_pagos.py`.

## Revisión
Claude, 26/11/2026. Saqué una duplicación del comando de la deuda en el vigilante (queda `f["cmd"]()` como las demás).
Pruebas: 10 nuevas, `lector/pruebas` (185) y `tests` (96), todas bien. Corrida de prueba con los datos reales fuera
del repo, comparada contra la lista cargada: solo cambia lo esperado. Merge con el OK de Thomas.

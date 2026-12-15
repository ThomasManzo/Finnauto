# 115 — Tablero HG: Caja, Cashflow e Importaciones en secciones separadas
Estado: terminada (instalada y publicada, versión 55, 15/12/2026)
Rama: tarea/caja-cashflow-importaciones

## Contexto
Tablero web del cliente Horizon (Apps Script). La versión publicada (54) es la entrega de
`correcciones_120/` en Drive (`Clientes/Horizon Global/04 Sistema/Scripts/`). Trabajar sobre una
copia en `correcciones_121/` (mismos archivos: hg_tablero.gs, hg_tablero_datos.gs, pagina2.html,
proformas_web.gs y las pruebas). Leer `correcciones_120/INSTALAR.md` primero. No tocar el proyecto de
Apps Script: lo instala Claude. Nada de datos reales en este archivo ni en commits.

## Qué pide Thomas (tras revisarlo con el cliente)
1. **Caja** vuelve a ser como antes de la 114: saldos de hoy con **líquido (disponible) y a liberar
   bien separados**, y sin el cuadro "Caja hoy" que suma los dos (al cliente le confunde: no tiene esa
   plata hoy). Nada del cashflow en Caja.
2. **Cashflow**: sección nueva en el menú, con todo lo del cashflow de la 114 (cuadros, tabla
   semanal/mensual, escenarios, aportes, parámetros, proyección de ventas).
3. **Escenario pesimista** pasa a significar: **ventas cobradas al X % de lo proyectado** (parámetro
   nuevo `pesimista_pct_ventas` en Cashflow_parametros, valor inicial 0,8) **y** nacionalización con
   `factor_pesimista`. El texto en pantalla tiene que explicarlo en criollo ("vendemos 80 % de lo
   proyectado y la importación sale más cara"). Base queda igual.
4. **Importaciones**: sección nueva con todo lo de contenedores: stock en tránsito, contenedores
   editables (tarea 112), calculadora de precosteo (113), nacionalización estimada por contenedor
   (base y pesimista) y pagos pendientes a proveedores. Sacar esos bloques de donde estén hoy
   (no duplicar).

## Cómo
- Reutilizar las funciones existentes; mover bloques, no reescribirlos.
- El control "cero" del cashflow (sin nacionalización adicional ni IVA = HG Plan) sigue intacto y en
  base; agregar una prueba de que el pesimista con `pesimista_pct_ventas = 1` y factor = base da igual
  que base.
- Pasar `prueba_backend.cjs` y `prueba_pantalla.py` (actualizar las combinaciones de secciones).
- Al final, en `correcciones_121/INSTALAR.md`: qué archivos cambiaron, huellas SHA-256 (16 primeros) y
  pasos de instalación. Sección "Qué hice" en esta consigna.


## Qué hice

- Entrega en Drive, `Scripts/correcciones_121/`, partiendo de las copias vigentes de la 120.
  Verifiqué sus cuatro huellas contra el último cierre de `INSTALAR.md`; la 120 quedó intacta.
- Cambié `pagina2.html` y `hg_tablero_datos.gs`. Incluí copias sin cambios de `hg_tablero.gs`
  y `proformas_web.gs`, las pruebas actualizadas, datos inventados y capturas.
- Caja muestra líquido disponible y a liberar por separado, saldos por cuenta, calendario de
  liberaciones y comprobantes/proformas. Quité el cuadro combinado y el total de la nota de
  “A liberar”. No queda cashflow en Caja.
- Cashflow tiene su entrada en el menú, los tres cuadros de necesidad de fondos, gráfico y tabla
  mensual/semanal, escenarios, gastos futuros, parámetros y explicación de la proyección.
- Agregué `pesimista_pct_ventas`, inicial 0,8, con validación entre 0 y 1. El pesimista reduce
  solamente los cobros de ventas proyectadas y conserva el factor pesimista de nacionalización.
  Mercado Pago pendiente y los gastos mantienen sus importes. La pantalla explica ambos supuestos.
  La preparación existente agrega el parámetro sin pisar valores; base y control cero se conservan.
- Importaciones reúne tránsito/aduana, editor de contenedores, pagos previstos a proveedores,
  nacionalización por contenedor en ambos escenarios y calculadora de precosteo. Retiré los
  bloques de Stock y la entrada separada Precosteo; sus preferencias y callbacks apuntan ahora
  a Importaciones. Las preventas siguen en Stock. La nacionalización muestra explícitamente
  el horizonte del Plan y concilia con los escenarios; los pagos muestran moneda y quién paga.
- Conservé IVA inicial en cero, gastos fijos del último mes cerrado, exclusión de llegadas reales,
  reglas de precosteos, pagos de socios/manuales y cadena de aportes de la versión instalada.
- Pruebas con datos inventados: `prueba_backend.cjs`, **383 comprobaciones OK**, incluida igualdad
  exacta de base con la 120 y de pesimista con base al usar ventas al 100 % y el mismo factor;
  `prueba_pantalla.py`, **70 combinaciones OK** (cinco anchos, Normal/Grande, secciones y escenarios);
  `prueba_dispositivos_116.py`, **55 vistas, cero problemas**. Se probaron navegación real,
  desplegables, columna fija, edición/cancelación, guardado local de precosteo, proformas y falta
  de Plan, sin errores JS ni desbordes. Revisé capturas de celular y escritorio.
- `INSTALAR.md` documenta archivos, huellas SHA-256 de 16 caracteres, preparación, instalación
  y controles pendientes en la planilla real. No instalé dependencias ni instalé/publiqué Apps Script.
- Observación para revisión: la impresión A4 del cashflow completo sigue sin entrar en el armado
  de páginas. Reproduje la misma limitación en la 120 original; no rediseñé la paginación. Caja e
  Importaciones sí armaron sus páginas con la muestra. Queda documentado también en Drive.
- En git sólo se modifica esta consigna. Pendiente de Claude: revisar, conciliar con la planilla
  real e instalar/publicar con el OK de Thomas.

## Revisión

Claude (15/12/2026): conserva los cambios de la 114 (fijos del último mes cerrado, IVA 0, contenedores llegados); backend 383 OK. Instalado y publicado como versión 55.

# Tarea 114 — Tablero web: cashflow dentro de Caja
Estado: pendiente
Rama: tarea/cashflow-en-caja

## Objetivo
Que la sección **Caja** del tablero web responda de un vistazo "¿nos alcanza la plata?" con un **cashflow** claro:
lo que entra y lo que sale, **por mes o por semana**, hasta el horizonte del plan, **sumando la nacionalización de los
contenedores en camino** (hoy no está) y el IVA de la importación que vuelve. Además se limpian tres cosas que sobran.

La maqueta aprobada por Thomas está en la carpeta de Drive que te pasa Claude: `Web/maqueta_caja_cashflow.html`
(números inventados). **La pantalla tiene que quedar como la maqueta**: mismo orden, mismos nombres, mismos botones.

## Contexto
- Base: los archivos **instalados hoy** están en `Scripts/correcciones_119/` (página `pagina2.html`, backend
  `hg_tablero_datos.gs`, `hg_tablero.gs`, `contenedores_web.gs`, `precosteo_web.gs`). **Partí de esos, no de copias más
  viejas** (en la 112 y 113 se partió de una base vieja y hubo que combinar a mano). Verificá las huellas SHA-256 contra
  `correcciones_119/INSTALAR.md` antes de empezar. Entregá todo en `Scripts/correcciones_120/`, sin tocar `correcciones_119`.
- Hoy Caja (`dibujarCaja()` en la página) = `dibujarCajaBase()` (tarjetas, saldos por cuenta, calendario de Mercado Pago,
  gráfico "¿Hasta dónde llega la caja?", tabla "Semana por semana", "Cómo se calcula") + comprobantes + proformas +
  gastos futuros (con "Efecto en la caja, semana por semana") + `cortesCaja()`.
- Los datos de caja vienen de HG Plan (proyecto aparte, código genérico en `planillas/plan/plan_calculo.gs` de este repo)
  por la solapa oculta `_plan` de HG Tablero; el backend (`_wdCaja_`) arma `caja.semanas` con: desde, hasta, caja_inicio,
  cobros_mp_a_liberar, cobros_ventas_proyectadas, pagos_contenedores, fijos, deudas, publicidad, flex, caja_final,
  aporte_necesario. `_wdCajaConGastos_` suma los gastos futuros y **rehace la cadena** (caja final y aporte). Respetá esa
  misma lógica de cadena: si la caja baja del mínimo, el aporte es lo que falta para volver al mínimo y la semana
  siguiente arranca desde ahí.
- En el plan, `pagos_contenedores` = pagos de `Contenedor_pagos` con estado `previsto` que paga la empresa (los de
  `pagado_por = socios` no salen de la caja). Pueden ser `anticipo`/`saldo` (contra el FOB, al proveedor) **o de otro
  concepto** (por ejemplo una nacionalización ya cargada a mano).
- La nacionalización (aduana + despachante) es la salida más grande y hoy **no está** en la caja. Decisión de Thomas:
  - Si el contenedor tiene un **precosteo guardado atado** a él (solapa `Precosteos` de HG Tablero, tarea 113), se usa
    lo que ese precosteo dice que se paga (VEP a la Aduana + gastos al despachante, en pesos), en las fechas de pago
    que tenga cargadas; si no tiene fechas, en la **semana de la llegada estimada** del contenedor.
  - Si no tiene precosteo: **FOB × factor** (en USD, pasado a pesos con el último dólar conocido, igual que el resto
    de la caja), en la semana de la llegada estimada. Factor base **0,97**; pesimista **1,11**.
  - **No duplicar:** si el contenedor ya tiene en `Contenedor_pagos` pagos previstos que no son `anticipo`/`saldo`, se
    toma que la nacionalización ya está cargada y no se estima nada (se muestra lo cargado). Anotalo en "Cómo se calcula".
  - Contenedores con llegada estimada vencida: a la primera semana (igual que hace el plan con lo vencido).
- IVA que vuelve: una parte de lo que se paga en la nacionalización vuelve como crédito fiscal. Se muestra como entrada
  "IVA que vuelve de la importación": **% sobre la nacionalización** y **días después del pago**. Si el contenedor
  tiene precosteo, el importe sale de los renglones de IVA/percepciones del precosteo; si no, del %. Los dos son
  supuestos **a confirmar con el cliente**: van como parámetros con la marca "supuesto" visible al lado del renglón.
- Parámetros nuevos en una solapa de HG Tablero `Cashflow_parametros` (se crea sin pisar si ya existe; mismo estilo que
  `Precosteo_parametros`): factor base 0,97; factor pesimista 1,11; % de IVA que vuelve (proponé uno a partir del Excel
  de precosteo de `correcciones_118`, sin poner valores reales en el repo); días hasta que vuelve el IVA (60).
- El tablero tiene `@OnlyCurrentDoc`: **no se abre otra planilla ni se piden permisos nuevos.** Todo lo que haga falta de
  HG Datos tiene que salir de los espejos que ya existen en HG Tablero (contenedores, pagos, productos). Si falta un
  espejo, anotalo en "Qué hice" y frená esa parte: no lo inventes.

## Archivos permitidos
- En Drive, solo dentro de `Scripts/correcciones_120/` (nuevos): `pagina2.html`, `hg_tablero_datos.gs` y, si hace
  falta, `hg_tablero.gs` (para crear `Cashflow_parametros`) y `proformas_web.gs`; pruebas, capturas e `INSTALAR.md`.
- En el repo: **solo esta consigna** (sección "Qué hice"). Nada de datos reales en el repo.

## Resultado esperado
1. **Caja nueva, en este orden** (como la maqueta):
   - Título "¿Nos alcanza la plata?" y **4 cuadros**: Caja hoy (líquido + a liberar, lo que hoy sale en las tarjetas);
     Punto más bajo (la caja más baja **sin aportes** y su semana; rojo si queda bajo el mínimo, verde si no); Aportes
     que hacen falta (suma de aportes y cuántas semanas bajo el mínimo); Mayor aporte de una vez.
   - Bloque **"Cashflow: lo que entra y lo que sale"** con dos grupos de botones: **Por mes / Por semana** (arranca en
     mes) y **Nacionalización base / Pesimista** (arranca en base). Gráfico de barras de la caja al final de cada
     período (roja bajo el mínimo, verde arriba) con la línea punteada del mínimo. Debajo, la tabla con **conceptos en
     filas y períodos en columnas**: Caja al empezar; ENTRA: Mercado Pago a liberar, Cobro de ventas proyectadas, IVA
     que vuelve de la importación, Total entra; SALE: Proveedores afuera (desplegable por contenedor), Nacionalización
     (desplegable por contenedor, con chip "base"/"pesimista" y marca "estimada" en los que no tienen precosteo),
     Gastos fijos, Deudas, Publicidad, Flex, Gastos futuros (a mano), Total sale; Aporte que hace falta (rojo);
     Caja al final (fondo rojo donde hubo aporte).
   - **Mes**: una semana va al mes de su jueves; entradas y salidas se suman; caja al empezar = la de la primera semana
     del mes; caja al final = la de la última; aporte = suma.
   - La tabla se desliza de costado en teléfono con la primera columna fija; letra Grande sin desbordes.
   - Debajo, **cerrados** (`<details>`): Cuándo libera Mercado Pago; Gastos futuros (cargar y ver, igual que hoy, sin
     su tabla "Efecto en la caja" porque ahora está en el cashflow); Saldos por cuenta; Cargar comprobantes y proformas.
   - "Cómo se calcula" al final, en criollo, con las reglas de nacionalización, IVA y aportes.
2. **Se van**: "¿Hasta dónde llega la caja?", "Semana por semana" y "Efecto en la caja" (reemplazados por el
   cashflow); **"Caja en los cortes de su Excel"** (`cortesCaja()` fuera de Caja; no borres la función si otra sección la
   usa); el recuadro **"Información"** de Caja (los avisos `nivel: "info"` de `solapa: "caja"` del backend, ~línea 805 de
   `hg_tablero_datos.gs`: dejan de generarse).
3. **Proformas**: el renglón "No pude leer: N" con la lista de motivos sale **solo si hay archivos sin leer de los
   últimos 7 días**. Los más viejos no se muestran (quedan en la carpeta de Drive como hoy).
4. El backend manda los dos escenarios ya calculados (base y pesimista), con el detalle por contenedor, para que la
   página no recalcule la cadena; el control `probarDatos` suma uno nuevo: **con nacionalización e IVA en cero, la
   caja da igual que hoy** (HG Plan + gastos futuros), semana por semana; y cada mes cierra y empalma con el siguiente.
5. `INSTALAR.md` con el orden de instalación, huellas antes/después de cada archivo, qué correr (crear
   `Cashflow_parametros`) y qué mirar en pantalla después.

## Comprobaciones
- Prueba de backend con planilla simulada y **datos inventados** (como en la 112/113): contenedor con precosteo y
  fechas; con precosteo sin fechas; sin precosteo; con nacionalización cargada a mano (no duplica); llegada vencida;
  pagado por socios (no resta); base vs pesimista; agrupado por mes (semana que cruza de mes); cadena de aportes.
- Control "nacionalización en cero = caja de hoy" pasa.
- Prueba de pantalla (Playwright) en 390, 768, 1024, 1180 y 1456 px, letra Normal y Grande, botones mes/semana y
  base/pesimista, desplegables por contenedor: sin errores de JavaScript ni desbordes. Repetir la prueba de
  dispositivos de la 116 sobre la página nueva.
- Que la Caja nueva sin HG Plan conectado siga diciendo "se está conectando" sin romperse.
- No se instala ni publica nada: eso lo hace Claude con el OK de Thomas.

## Qué hice

## Revisión

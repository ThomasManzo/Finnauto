# Tarea 114 — Tablero web: cashflow dentro de Caja
Estado: terminada (instalada y publicada, versión 54, 14/12/2026)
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

- Entrega completa en la carpeta de Scripts del cliente, `correcciones_120/`. Verifiqué las cinco huellas de la base
  instalada contra `correcciones_119/INSTALAR.md` antes de empezar y al terminar; la 119 quedó intacta.
- Archivos de entrega: `pagina2.html`, `hg_tablero_datos.gs`, `hg_tablero.gs` y `proformas_web.gs`. Este último salió
  de la copia vigente de Scripts (coincide con las otras dos copias más recientes); su huella previa está documentada
  para compararla también con el instalado antes de reemplazarlo.
- Caja sigue el orden de la maqueta: cuatro cuadros, cashflow mensual/semanal y base/pesimista, detalle por contenedor,
  tabla horizontal con conceptos fijos, cuatro bloques cerrados y explicación final. Se retiraron de Caja los bloques
  reemplazados, los cortes y los avisos informativos propios de esa sección. Proformas muestra sólo errores recientes.
- El servidor entrega ambos escenarios, sus meses y sus resúmenes. Respeta pagos de socios y nacionalización manual,
  usa precosteos con sus fechas, reprograma vencidos y calcula el recupero por cada pago. El punto más bajo lleva una
  cuenta acumulada sin aportes; el cierre normal incluye el aporte y abre la semana siguiente.
- Agregué `prepararCashflowParametros`, repetible sin pisar valores. El porcentaje propuesto y su conciliación contra
  el Excel están documentados únicamente en Drive. La pantalla marca porcentaje/plazo como supuestos y explica qué
  impuestos se agrupan, incluyendo que es crédito fiscal esperado y no una devolución bancaria garantizada.
- Encontré que el espejo existente del Plan cortaba en 60 filas, aunque el Plan admite 24 meses. La preparación amplía
  solamente ese rango a 120 filas, conservando la conexión y N:P. No se abre otra planilla ni se agrega un espejo.
- Si faltan espejos/columnas, fechas o importes, hay precosteos ambiguos, los pagos no concilian con el Plan o el control
  de caja sin estimaciones falla, se frena la vista con un motivo concreto. La caja anterior conserva sus controles.
- Pruebas en Drive: `prueba_backend.cjs` (148 comprobaciones con planilla simulada y datos inventados),
  `prueba_excel_referencia.py` (lectura y conciliación de la referencia), `prueba_pantalla.py` (40 combinaciones de los
  cinco anchos pedidos, Normal/Grande, ambos períodos y escenarios, con importes largos), y
  `prueba_dispositivos_116.py` (las diez secciones en los cinco dispositivos originales: cero problemas).
  Se comprobaron desplegables, columna fija, bloques, proformas y falta de Plan; sin errores JS ni desbordes.
  Capturas revisadas en `capturas/` y `capturas_regresion/`; datos de prueba y resultados también quedan en Drive.
- `INSTALAR.md` incluye orden, preparación, huellas completas antes/después, controles y revisión en `/dev`.
  No instalé dependencias, no instalé ni publiqué en Apps Script y no hice cambios fuera de la carpeta autorizada y esta
  consigna. Pendiente de Claude: revisión, conciliación productiva, confirmación de supuestos e instalación con el OK de Thomas.

Huellas SHA-256 de la entrega (para identificar exactamente los archivos revisables en Drive):

| Archivo | SHA-256 |
| --- | --- |
| `pagina2.html` | `0cc0b663c5db476cc6da2df2754453d2b32fda8eb64db546b76d545fb3931f17` |
| `hg_tablero_datos.gs` | `f02b01f86c0e2a32f60b4ea2aca2b5b966717637b877d38b69f4aebc32a6a5b1` |
| `hg_tablero.gs` | `8e92b4f6f573afd8c39561f716692aecac508f9aeb5584cf354a8a1f5798622e` |
| `proformas_web.gs` | `afedfa4ee2ad525a2d040097f1e183dbbfd5608fdeff046950a307ade290f9b8` |

## Revisión
- 14/12/2026 (Claude): pruebas de backend y pantalla corridas de nuevo: pasan. Cambios antes de instalar: el IVA que vuelve
  queda en 0 por defecto (decisión de Thomas: el 46 % propuesto sumaba anticipos de Ganancias e Ingresos Brutos, y el
  cashflow no resta el IVA de las ventas, así que inflaba la caja); con 0 se apaga también el de los precosteos; ceros como
  "—". Con datos reales apareció un error: un contenedor que ya llegó pero sigue "en aduana" recibía nacionalización
  estimada; ahora se saltean los que tienen llegada real. Instalado en /dev (control ok), sin publicar.


## Cierre (14/12/2026, Claude)
- Cambios de Claude sobre la entrega de Codex (detalle en INSTALAR.md de la carpeta de entrega, en Drive):
  IVA que vuelve en 0 por decisión de Thomas; no se estima nacionalización de contenedores que ya llegaron;
  ceros como "—" en la tabla; gastos fijos = último mes cerrado (parámetro `fijos_meses`, decisión de Thomas).
- Instalado y publicado como versión 54 del tablero.

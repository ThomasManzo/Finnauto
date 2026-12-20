# 121 — Tablero HG: un solo resultado del mes en todo el tablero
Estado: lista para revisión (17/12/2026)
Rama: tarea/tablero-hg-resultado-unico

## Contexto
Tablero web de Horizon (Apps Script). Desde la tarea 116, **Rentabilidad** calcula el resultado del mes
sin IVA y restando impuestos (el criterio bueno). Pero **Inicio** ("Último mes cerrado"), **Cierre**
(resumen y resultado del período) y **Simulador** (venta, margen y resultado del mes; "resultado mensual
por volumen") siguen con el cálculo viejo, con IVA y sin impuestos. Por eso, para el mismo mes, el tablero
muestra dos resultados muy distintos, y el cliente no sabe cuál creer.

Trabajar sobre **`correcciones_125/`** en Drive (`Clientes/Horizon Global/04 Sistema/Scripts/`), que es
copia exacta de lo publicado (versión 57; base = huellas de `correcciones_124/INSTALAR.md`).
No tocar `hg_datos.instalado.gs` ni ningún proyecto de Apps Script ni planillas (lo instala Claude).
Nada de datos reales en este archivo ni en commits. Ningún permiso nuevo de Google.

## Qué hacer
1. **Una sola fuente del resultado mensual**: el que arma Rentabilidad (backend, sin IVA y con
   impuestos). Inicio, Cierre y Simulador lo toman de ahí, sin recalcularlo por su lado. Si hace falta,
   exponer desde el backend el resultado por mes ya calculado y reusarlo.
2. **Inicio → "Último mes cerrado"**: mismo número y mismo % que Rentabilidad para ese mes, con la marca
   de provisorio o definitivo.
3. **Cierre**: el resultado del período y sus porcentajes salen sin IVA y con impuestos, igual que en
   Rentabilidad. Si el período no es un mes entero (rango), usar el mismo criterio de Rentabilidad
   aplicado al rango. Lo de caja (cuánto se cobró, saldos, aportes) **no cambia**: no es resultado. Que
   cada bloque diga en una línea si está "sin IVA" (resultado) o si es "plata que entró" (caja).
   "Cuánto facturamos" puede seguir con IVA, pero tiene que decirlo.
4. **Simulador → Precio y Ventas proyectadas**: venta, margen y resultado del mes base sin IVA y con
   impuestos (iguales a Rentabilidad para el último mes cerrado). Con 0 % la diferencia sigue siendo 0.
   El saldo de caja del plan no cambia (es caja).
5. **Presentación y PDF del Cierre**: los mismos números que el tablero.
6. Revisar si queda algún otro lugar con "resultado del mes" calculado aparte (buscar en `pagina2.html`
   y en los `.gs`) y alinearlo, o listarlo en "Qué hice" si no corresponde.

## Cómo
- Prueba nueva `prueba_resultado_121.py` (o `.cjs`) con datos inventados: para cada mes cerrado, Inicio
  = Cierre (mes entero) = Simulador base = Rentabilidad, al centavo, en $ y en USD; un mes provisorio y
  uno definitivo; un rango que no es mes entero; Simulador con 0 % → diferencia 0.
- Pasar las pruebas existentes: `prueba_backend.cjs`, `prueba_pantalla.py`, `prueba_dispositivos_116.py`,
  `prueba_menu_123.py`, `prueba_rentabilidad_pantalla.py`, `prueba_revision_124.py`. Capturas en
  `correcciones_125/capturas` (escritorio y 390 px) de Inicio, Cierre, Simulador y Rentabilidad.
- `correcciones_125/INSTALAR.md`: tabla de archivos cambiados con huellas SHA-256 (16 primeros),
  base 124 → entrega 125. Completar "Qué hice" en esta consigna, punto por punto.

## Qué hice

Completada el 17/12/2026 en el worktree `/Users/thomasmanzo/Documents/finauto-tarea-121`,
rama `tarea/tablero-hg-resultado-unico`. Los archivos de entrega están en la carpeta
`correcciones_125` de Drive indicada por Thomas. Sin commits ni push; `main` intacto.

1. **Una fuente mensual:** `pagina2.html` toma los meses fiscales de `datos.rentabilidad`
   para Inicio, Rentabilidad y Simulador. En `hg_tablero_datos.gs`, el nuevo RPC
   `webCierreResultado121` conserva el Cierre existente para caja, stock y fotos y reemplaza
   el resultado por las filas fiscales de Rentabilidad. Mes entero: mismo número al centavo.
2. **Inicio:** muestra el mismo resultado y porcentaje, y la marca definitivo/provisorio.
   Si faltan impuestos, no muestra el cálculo bruto anterior como sustituto.
3. **Cierre:** resumen y desglose sin IVA y con impuestos; facturación rotulada con IVA;
   caja rotulada como plata que entró/salió. El resultado fiscal ocupa el lugar destacado
   del resumen; la valuación patrimonial conserva su bloque «La foto». Los rangos pasan
   por el mismo `_riCalcular_`: ventas, mercadería y Flex de las fechas elegidas;
   publicidad/fijos prorrateados por días; Ley 25.413 real del rango e IIBB sobre venta neta.
   El detalle fiscal por meses y gastos sin IVA reemplaza el detalle bruto anterior de
   resultado (proveedores/pagos/costos por producto) para no mezclar bases.
4. **Simulador:** venta, margen y resultado base fiscales; suma variaciones sobre el resultado
   recibido para que 0 % sea exacto. IIBB acompaña la venta; los demás impuestos quedan
   constantes. La fórmula de saldos de caja no cambió, incluidos sus aportes.
5. **Presentación/PDF:** usan el mismo objeto de Cierre. USD fiscal usa el mismo dólar global
   de Rentabilidad por mes/tramo; el TC manual de caja/foto sigue separado y explicado.
   Corregido el espacio del resumen A4 y el ajuste de etiquetas fiscales a 390 px.
6. **Auditoría de otras cuentas:** el cambio patrimonial sin aportes dejó de llamarse resultado
   del mes. Permanecen las fórmulas brutas de armado de planillas en `hg_tablero.gs` y
   `_wdResultado_` como fuente/control del cálculo fiscal; no se modificaron planillas.
   La muestra local usa resultado fiscal cuando existe y muestra faltante en los otros casos.
   Márgenes por producto y valuación de la empresa no son el resultado mensual integral:
   mantienen su criterio original. Retirado el bloque viejo de resultado de la pantalla.
7. **Entrega:** tabla SHA-256 de 16 caracteres base 124 → entrega 125 completa en `INSTALAR.md`,
   cotejada con 124 y con la copia previa a editar. Sólo cambian los dos archivos de aplicación
   anteriores; se agregan `prueba_resultado_121.cjs` y `prueba_resultado_121.py`, más documentación
   y evidencia de pruebas. Los dos archivos de aplicación deben instalarse juntos.

**Comprobaciones ejecutadas:**

- Node del PATH: `prueba_backend.cjs` (383 + 58 comprobaciones) y `prueba_resultado_121.cjs`
  (52 comprobaciones nuevas, cuentas independientes con datos inventados).
- Python `/Users/thomasmanzo/Documents/Finnauto/.venv/bin/python`:
  `prueba_resultado_121.py`, `prueba_pantalla.py`, `prueba_dispositivos_116.py`,
  `prueba_menu_123.py`, `prueba_rentabilidad_pantalla.py` y `prueba_revision_124.py`.
- Prueba nueva: dos meses cerrados, provisorio/definitivo, igualdad entre cuatro vistas en
  pesos/USD, porcentajes, conservación de un centavo, rangos parciales y entre meses,
  dólar fijo/por fecha, escenarios 0 % y ±20 %, faltantes y caja/foto/aportes intactos.
- Capturas de Inicio, Cierre, Simulador y Rentabilidad a 1456 y 390 px en
  `correcciones_125/capturas/125_*.png`. Logs y resumen `resultado_121.json` en esa carpeta.
  Cierre A4: `125_cierre.pdf`, 19 páginas sin desbordes, renderizadas y revisadas visualmente.
  Sin dependencias nuevas; PDF renderizado con PyMuPDF ya disponible.

**Límites respetados y revisión pendiente:**

- `hg_datos.instalado.gs`, `hg_datos.gs`, `hg_tablero.gs` y `proformas_web.gs` intactos,
  comprobados por huella. No se tocó ningún proyecto de Apps Script ni planilla.
- El nuevo RPC se probó contra el contrato de Cierre simulado; producción no se abrió.
  Queda para Claude revisar/instalar los dos archivos y verificar `/dev` y `/exec`.
- Esta consigna se completó sólo en el worktree; no se copiaron datos reales al repo.
  No quedaron dudas ni tareas de implementación pendientes dentro del alcance.

## Revisión
17/12/2026 (Claude): revisado el diff (nuevo RPC de Cierre que reusa el cálculo de Rentabilidad; caja intacta) y
las capturas. Instalado por reemplazos exactos, con las huellas verificadas después de recargar. En /dev, el mes de
prueba da el mismo resultado en Inicio, Cierre, Simulador y Rentabilidad. Publicado como versión 58 con el OK de
Thomas, y /exec verificado. El Cierre ahora tarda más en armarse (~2 min).

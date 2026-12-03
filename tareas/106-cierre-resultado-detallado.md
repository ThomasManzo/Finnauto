# Tarea 106 — Cierre: el resultado detallado por concepto
Estado: hecha (publicada 03/12/2026)
Rama: tarea/cierre-resultado-detallado

Pedido de Thomas (03/12/2026): en el Cierre, el resultado del período (cobrado − mercadería − Flex − publicidad − gastos
fijos) hoy se ve solo en totales. Quiere ver **qué compone cada renglón**: concepto, monto, fecha (de factura y de pago)
"y demás", como ya se ven los movimientos de caja desplegables (tarea 103).

Partir de la versión instalada (Tablero Final v43): Drive `Clientes/<cliente>/04 Sistema/Scripts/correcciones_106/`
(`cierre_web.gs`, `cierre_pagina/cierre.js`, `cierre.css`, `armar_pagina_cierre.py`, `pagina2.html` = página instalada).
Leer su `INSTALAR.md` y, para las planillas, `Scripts/hg_tablero.gs` (espejos `_gastos_fijos`, `_flex`, `_publicidad`,
`_deudas`, `_margen`, "Margen mes a mes") y `Scripts/hg_datos.gs` (columnas de Gastos_fijos, Logistica_flex, Publicidad, Deudas).

## Qué mostrar (vista Tablero: cada renglón de la lámina "Resultado" se despliega con `<details>`)
1. **Cobrado de las ventas**: por canal (Mercado Libre, Tiendanube, mostrador): venta, comisiones/cargos/envíos
   descontados y neto. Debajo, por producto (los 20 más grandes + "resto").
2. **Mercadería vendida (a costo)**: por producto: unidades, costo unitario USD, dólar usado y total en $.
3. **Envíos Flex**: las facturas del período (Logistica_flex): proveedor, envíos, importe, fecha de factura, y si está
   en Deudas, si se pagó y cuándo. Marcar las estimadas ("estimado" en notas).
4. **Publicidad**: los renglones del mes (Publicidad: plataforma, importe, fuente, notas). Si el tablero usa otra
   fuente para ese mes (por ejemplo la API de ML), decirlo.
5. **Gastos fijos**: cada gasto vigente en el período (Gastos_fijos: concepto, proveedor, categoría, moneda, importe
   del mes y la parte que cae en el período si es prorrateado). **Fecha de pago**: si está en Deudas (mismo acreedor/
   proveedor y concepto, mes), usar `pagada` y `fecha_pago`; si no, buscar un movimiento de caja del período con el
   mismo importe (±1 peso) y proveedor parecido y mostrarlo como "posible pago: dd/mm, cuenta" (claramente marcado
   como sugerencia). Si no hay nada, "sin fecha de pago".
- Cada desplegable muestra "N renglones · total $X" y un control: si el detalle no suma igual que el renglón de la
  lámina (que sale de "Margen mes a mes"), mostrar la diferencia en rojo con un texto claro. No forzar que cierre.
- Respetar el selector $ / USD y el tipo de cambio (tarea 104).
- Presentación: una lámina "Gastos del mes" con el detalle de gastos fijos (si son muchos, repartir parejo como
  provincias, hasta 12 por lámina) y una con mercadería por producto (los 10 más grandes). Sin listas eternas.

## Servidor
- `webCierre` devuelve el detalle ya armado, solo para el período pedido y con los campos necesarios (cuidar el tamaño:
  ~600 ventas al mes → agrupar por canal/producto en el servidor, no mandar venta por venta).
- Mismos bordes de fecha (zona Buenos Aires) y misma regla de prorrateo que ya usa `_ciResultado_` para meses parciales.

## Reglas
- Carpeta nueva `04 Sistema/Scripts/correcciones_107/` (copia de la 106); no pisar la 106.
- Regenerar ahí `pagina2.html` completa con `armar_pagina_cierre.py` (comprobar que fuera de los bloques del Cierre
  es idéntica a la 106) e `INSTALAR.md` con huellas SHA-256 (16).
- Pruebas con datos inventados (node + Playwright ya instalado): sumas por concepto, control de diferencias, gasto
  prorrateado, pago encontrado en Deudas, sugerencia por importe, sin pago, USD/TC, impresión A4 sin desbordes.
  Las pruebas 102-105 tienen que seguir pasando.
- No instalar ni publicar nada en Google. Nada de datos reales en el repo (es público). Comentarios en criollo.
- Al terminar, "Qué hice" al final de esta consigna, commiteada en tu rama (sin merge ni push).


## Qué hice

- Creé el worktree `Finnauto-cierre-resultado-detallado`, rama `tarea/cierre-resultado-detallado`, y copié aquí la consigna que estaba sin commitear en main.
- La implementación y las pruebas están en Drive, `04 Sistema/Scripts/correcciones_107/`, copia de la 106. No modifiqué la 106 ni agregué scripts al repo.
- Cambié `cierre_web.gs`, `cierre_pagina/cierre.js` y `cierre_pagina/cierre.css`; regeneré `pagina2.html` con el armador original. Agregué pruebas 106 de Node y Playwright y un fixture inventado. Reescribí `INSTALAR.md` con pasos y huellas SHA-256 de 16 caracteres.
- Implementé los cinco detalles, agrupación por canal/producto, top 20 más resto, costos/dólares, facturas Flex, fuente de publicidad, gastos vigentes y pagos confirmados o posibles. Los controles muestran diferencias sin modificar los totales. Presentación: gastos repartidos hasta 12 por lámina y mercadería top 10.
- Los espejos existentes no contienen todos los campos pedidos. El servidor lee las cuatro hojas originales de HG Datos mediante `ID_DATOS`, sin modificar planillas ni espejos. Si falta acceso, columnas o TC, informa detalle incompleto. Se requiere verificar ese acceso en la implementación de prueba antes de publicar.
- Pasaron Node 102, 103, 104, 106 y subida de comprobantes; Playwright visual 104, 105 y 106. Datos únicamente inventados: sumas, diferencias, prorrateo, deuda pagada/sin pagar, sugerencia por importe y proveedor, sin pago, fuente API, fechas Buenos Aires, conversión USD/TC y tamaño de respuesta con ventas agregadas.
- Playwright verificó escritorio, iPad y celular simulados, y A4 apaisado sin desbordes, incluyendo repartos 9/8/8 y 12/12. Inspeccioné capturas. No se probó en dispositivos físicos ni contra Google.
- Ajusté dos pruebas heredadas: el doble de webCierre en 104 contempla la nueva lectura; la prueba visual de provincias espera dos láminas de doce, comportamiento que ya trae la base 106. No cambié ese comportamiento.
- Comprobé igualdad exacta fuera de los bloques `cierre-script` y `css-cierre`. `hg_datos.gs`, `hg_tablero.gs` y el armador conservan los bytes de la base.
- Sin dependencias nuevas, instalación, publicación, merge ni push. En esta rama se commitea solamente esta consigna. El original sin commitear en main queda intacto.

## Revisión

Claude, 03/12/2026: el servidor abría HG Datos con openById, que no funciona en un proyecto @OnlyCurrentDoc. Cambiado a 4 hojas ocultas `_ci_det_*` en HG Tablero (A1 = IMPORTRANGE; la fórmula puesta por script quedó en #ERROR! y se reescribió a mano, ver INSTALAR.md de correcciones_107). Probado con el mes real: cada detalle suma igual que su renglón de la lámina. Publicado con OK de Thomas (cierre_web.gs 525ae3d9d3df6e63, pagina2.html a2f6dcbc0d9ea332). Antes, provincias en una sola lámina (correcciones_106, Claude).

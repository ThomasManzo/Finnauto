# Tarea 111 — Ventas: tocar un día (o semana/mes) y ver el margen de cada producto

Estado: lista para revisión
Rama: tarea/margen-por-producto

## Objetivo
En el bloque **"Margen de cada día"** de Ventas (tarea 110), cada fila de la tabla se puede tocar y se abre debajo el
detalle de ese día/semana/mes: **qué productos se vendieron y cuánto dejó cada uno**. Lo lee un socio de casi 80 años:
letra grande, poca información, margen negativo en rojo.

## Contexto
- Publicado: Tablero Final v50. Base en Drive `04 Sistema/Scripts/correcciones_114/pagina2.html` (huella
  `1139c7847fc35e4f`), armada con `aplicar_114.py`. Leer la consigna 110 y su "Qué hice".
- Cada fila de `tablas.ventas` trae producto (sku/nombre), unidades, venta y margen ya calculados por el servidor.
  Usar `medir(p, sku)` o las mismas filas que usa la tabla de la 110; **no recalcular el margen de otra forma**.
- Las filas "provisorio" (mes sin factura Flex) siguen con su marca; el detalle hereda la misma nota.

## Resultado esperado
1. Cada fila de la tabla de la 110 es un desplegable (`<details>` o botón accesible con teclado). Al abrirla, una lista de
   productos de ese intervalo: **Producto · Unidades · Venta · Margen · Margen %**, ordenada por margen de mayor a menor;
   los de margen negativo al final y en rojo. Si hay más de 10 productos, mostrar 10 y un renglón "Resto (N productos)".
2. La suma del detalle coincide con la fila (venta y margen) al peso; si hay ventas sin producto identificado, un
   renglón "Sin producto identificado" para que cierre.
3. Respeta moneda, conversión y período, igual que la 110. Montos sin centavos.
4. Impresión / Imprimir todo / Descargar PDF: los detalles van cerrados (no se imprimen), salvo que estén abiertos en
   pantalla; en ese caso se imprimen sin desbordes, con continuación si hace falta.

## Archivos permitidos
- Drive: carpeta nueva `04 Sistema/Scripts/correcciones_115/`: `aplicar_115.py` (parte de `correcciones_114/pagina2.html`),
  pruebas, capturas e `INSTALAR.md` con huellas SHA-256 (16). No pisar 114.
- Repo: solo esta consigna ("Qué hice").

## Comprobaciones
- Playwright con datos inventados: el detalle de cada fila suma igual que la fila (venta y margen); orden y "Resto";
  negativo en rojo; pesos/USD; día, semana y mes; teclado (Enter abre/cierra).
- Sin desbordes ni superposiciones a 1920/1440/1280/1100/768/390 px, letra normal y grande (detalle abierto); A4 y PDF.
- `verificar_114.py` sigue pasando contra la página nueva.
- Capturas del detalle abierto a 1280 y 390. Nada de datos reales en el repo. No instalar ni publicar. Comentarios en
  criollo. Al terminar, "Qué hice" al final de esta consigna, commiteado en tu rama (sin merge ni push).

## Qué hice

- Creé `correcciones_115/` en la carpeta de Scripts indicada, con `aplicar_115.py`, la página completa,
  pruebas, capturas, PDF de muestra e `INSTALAR.md`. La base 114 quedó intacta; el generador comprueba
  su huella antes de aplicar los cambios. Las huellas SHA-256 (16) están en `INSTALAR.md`.
  Página entregada: `e8534963bd0b7dae`. Resultado final: **24/24 pruebas OK** (10/12/2026),
  incluidas las 23 heredadas de `verificar_114.py` y la batería nueva.
- Cada fila abre y cierra los productos con clic en cualquier celda o con Enter/Espacio sobre la fecha.
  El botón informa su estado y conserva el foco. Cambiar período o agrupación cierra los detalles;
  cambiar moneda o imprimir conserva los intervalos abiertos.
- El detalle agrupa las mismas ventas y usa la misma conversión y tratamiento de faltantes que
  `medir()`, sin recalcular costos ni Flex. Muestra diez productos de mayor margen y Resto; mantiene
  una fila explícita para ventas sin producto identificado. Un código sin catálogo se muestra por
  su código, y una venta con nombre pero sin código conserva ese nombre.
- Las filas visibles, incluidos Resto y Sin producto identificado, se ordenan por margen descendente;
  las pérdidas quedan al final y en rojo. Los negativos fuera de los diez están incluidos en Resto.
  Se repite el aviso provisorio. El porcentaje usa los importes exactos; se reparte solo el redondeo
  visual, con ajuste menor a una unidad por renglón, para que los enteros sumen el total de la fila.
- Imprimir, Imprimir todo, Descargar PDF y Ctrl+P conservan solo los detalles abiertos. Cada detalle
  puede continuar en otra hoja sin cortar productos ni aplicar nuevamente el recorte de diez filas.
  El paginador repite título y columnas; Ctrl+P repite columnas con los saltos del navegador.
  Se conserva el calendario completo y el estado al volver.
- Pruebas nuevas con datos inventados: 60 combinaciones y 996 intervalos de cuentas, 96 combinaciones
  de pantalla y 64 de impresión. Incluyen pesos/USD, conversión por fecha/fija, día/semana/mes,
  límites 31/32 días, orden, Resto, filas sin identificación, margen negativo, datos faltantes,
  cargos sin venta, período vacío, teclado y nombres con caracteres especiales.
- Dejé capturas del detalle abierto a 1280 y 390 px y PDF A4, descarga y Ctrl+P. Revisé las páginas
  renderizadas y la continuación con nombres largos. La regresión `verificar_114.py` se ejecuta
  contra la página nueva; solo se adapta su prueba de integridad para regenerar con `aplicar_115.py`.
- En el repo modifiqué únicamente esta consigna. No agregué datos reales ni dependencias, no cambié
  servidores ni instalé o publiqué. Sin merge ni push. Límite: pruebas locales, sin implementación
  real de Google ni impresora física.

## Revisión
Claude, 10/12/2026: en la captura, "Resto" quedaba arriba de todo (se reordenaba con los demás por su margen). Cambié
`aplicar_115.py` para que queden los diez ordenados por margen, después "Resto" y al final "Sin producto identificado", y
ajusté la prueba de orden. Regenerada (huella `a6d992f3d6cfff6f`), `verificar_115.py` OK, revisada en /dev con datos
reales (el detalle de un día suma igual que la fila) y publicada en Tablero Final v51 con OK de Thomas.

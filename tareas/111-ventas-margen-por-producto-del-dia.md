# Tarea 111 — Ventas: tocar un día (o semana/mes) y ver el margen de cada producto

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

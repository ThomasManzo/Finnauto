# Tarea 108 — "Imprimir todo" resumido, "Guardar PDF en Drive" y Stock con lo valorizado primero
Estado: aprobada (publicada 04/12/2026)
Rama: tarea/imprimir-resumido-pdf-stock

## Objetivo
Tres pedidos del cliente (04/12/2026, vía Thomas), sobre el tablero web instalado (Tablero Final v45):

1. **El impreso de "Imprimir todo" tiene que ser corto y legible.** El socio lo descarga para imprimirlo: hoy salen
   listas larguísimas de productos (sobre todo en Stock, donde cada producto sale desplegado con todos sus datos) y se
   gastan hojas al pedo. No se borra información de la pantalla: **solo en el papel** se resume.
2. **Botón "Guardar PDF en Drive"**: el mismo impreso de "Imprimir todo", guardado como PDF en una carpeta de Drive, con
   el link a la vista y la opción de descargarlo. Sirve para dejar archivado cada cierre.
3. **Solapa Stock (pedido del encargado):** lo primero que se ve es el **stock valorizado**; después los **días de stock
   según la venta de los últimos 30 días, de menor a mayor**.

## Contexto
- Partir de la versión instalada: Drive `Clientes/<cliente>/04 Sistema/Scripts/correcciones_108/` (es la de la tarea 107:
  la carpeta lleva un número más que la tarea). Leer su `INSTALAR.md` y la consigna `tareas/107-...md`.
  La ruta exacta de la carpeta del cliente está en `docs/mapa_de_chats.md` (no va al repo).
- "Imprimir todo" vive en `cierre_pagina/imprimir_todo.js`: dibuja cada solapa, la clona, abre los `.print-open`
  (por eso cada producto del stock sale desplegado), arma un iframe y llama a `print()`.
- La solapa Stock la dibuja `dibujarStockBase()` / `bloqueStockInteractivo()` / `tablaStock()` en el script principal de
  `pagina2.html`. Hoy: tarjetas Unidades, A reponer, Parados, En camino; después la lista "Días de stock" con orden por
  defecto `stockVista={orden:'dias',dir:-1}` (de mayor a menor) y ventana de 30 días por defecto.
- La página ya carga Chart.js de cdnjs. El servidor es Apps Script (`hg_tablero.gs` + `cierre_web.gs`), publicado como
  aplicación web que corre con la cuenta del dueño.
- No correr `armarDetalleCierre` ni ningún armador de hojas.

## Resultado esperado

### 1. Impreso resumido (solo papel, aplica a "Imprimir todo" y también al "Imprimir A4" de cada solapa)
Criterio general: **ningún listado de productos o movimientos pasa de 10 renglones en papel**. Se muestran los 10 más
relevantes para esa lista y un renglón final "Resto (N productos): total" cuando corresponde. Concretamente:
- **Stock**: en papel, en vez de las fichas desplegadas, una **tabla compacta de un renglón por producto** (Producto,
  Disponibles, Valor a costo USD, Venta por día, Días de stock, Estado). Solo productos con stock. Dos cortes: "Los 10 con
  menos días de stock" y "Los 10 de más valor" (si un producto está en los dos, aparece en los dos; está bien). Debajo, un
  renglón con el total de productos y de valor. Las fichas desplegables NO se abren en papel.
- **Movimientos de caja uno por uno** (desplegables del Cierre) y **detalle desplegable del resultado**: en papel quedan
  cerrados; se imprime solo el total por concepto (lo que ya se ve sin desplegar).
- **Rankings y tablas por producto** de Ventas, Rentabilidad, Mermas y Cierre (ranking, rotación, mercadería por producto,
  "para revisar", etc.): máximo 10 renglones + "Resto".
- Fuera del papel: los bloques "Cómo se calcula…", los avisos técnicos, los controles y buscadores.
- Gráficos: se mantienen, pero que ninguno ocupe una hoja sola si puede ir con su tabla.
- **Medir**: con los datos inventados de prueba (armar uno realista: unos 50 productos, 3 meses de ventas, unos 150
  movimientos de caja), contar las hojas A4 del impreso antes y después y anotarlo en "Qué hice". Objetivo orientativo:
  menos de la mitad de hojas, sin perder ningún total.
- La pantalla no cambia (salvo el punto 3).

### 2. "Guardar PDF en Drive"
- Botón en la barra lateral, debajo de "Imprimir todo": **"Guardar PDF en Drive"**.
- Arma exactamente el mismo contenido resumido de "Imprimir todo" (reusar el armado; no duplicar código), lo convierte a
  PDF A4 apaisado **en el navegador** (por ejemplo html2canvas + jsPDF de cdnjs, versión exacta fijada; anotarlo como
  dependencia nueva) y lo manda al servidor con `google.script.run`.
- Servidor (`cierre_web.gs`): función nueva `guardarPdfCierre(base64, nombre)` que guarda el archivo en la carpeta cuyo id
  está en la Propiedad del script `CARPETA_PDF_CIERRES`; si no existe la propiedad, crea una carpeta "Cierres en PDF" junto
  a la planilla del tablero y guarda su id en esa propiedad. Devuelve el link del archivo. Si ya hay uno con el mismo
  nombre, no lo pisa: agrega " (2)", " (3)".
- Nombre del archivo: `Cierre <período> - generado <aaaa-mm-dd hh.mm>.pdf` (período como lo muestra el Cierre, ej.
  "noviembre 2026"; sin nombre de la empresa en el código, se toma de `nombreEmpresa()` al armar si hace falta).
- Mientras arma: botón deshabilitado con "Guardando…". Al terminar: aviso con **"Abrir en Drive"** y **"Descargar"**
  (descarga el mismo PDF desde el navegador, sin volver a armarlo). Si falla: mensaje claro y volver a la vista original.
- Que el PDF se lea bien: texto nítido (escala suficiente), sin cortar tablas ni láminas por la mitad (un salto por
  sección/lámina como en la impresión). Controlar el tamaño (orientativo: menos de 15 MB).

### 3. Solapa Stock en pantalla
- **Arriba de todo, "Stock valorizado"**: tarjeta grande con el valor a costo total (en la moneda elegida en el tablero;
  si es pesos, también el equivalente en USD chico debajo), fecha de la foto y unidades. A continuación, "Dónde está la
  plata del stock": barras con los 10 productos de más valor + "Resto".
- Después, la lista **"Días de stock"**, por defecto con la ventana de **30 días** y ordenada **de menor a mayor días**.
  Los productos sin dato (sin conteo, sin ventas, sin stock) van **al final**, no al principio. El usuario puede seguir
  cambiando orden y ventana como hoy.
- Las tarjetas actuales (A reponer, Parados, En camino) siguen, después del valorizado.

## Archivos permitidos
- Drive: carpeta nueva `04 Sistema/Scripts/correcciones_109/` (copia de la 108; no pisar la 108): `pagina2.html`
  regenerada completa, `cierre_pagina/*`, `cierre_web.gs`, pruebas y capturas nuevas, `INSTALAR.md`.
- Repo: solo esta consigna ("Qué hice").
- Si hace falta tocar el script principal de `pagina2.html` fuera de los bloques del Cierre (Stock e impresión por
  solapa sí lo necesitan), decirlo y dejar el diff completo en `pagina_fuera_cierre.diff`.

## Comprobaciones
- Pruebas con datos inventados (node + Playwright ya instalados): hojas antes/después, ningún listado de más de 10
  renglones en papel, totales iguales a la pantalla, Stock con valorizado primero y orden de menor a mayor con los sin
  dato al final, PDF generado (abrirlo y contar páginas; captura de 2 páginas), función del servidor probada con un
  doble de `DriveApp`/`PropertiesService` (nombre repetido → " (2)").
- Las pruebas 102-107 siguen pasando (actualizar solo lo que cambie por pedido de esta consigna, y decirlo).
- `INSTALAR.md` con huellas SHA-256 (16) de todo lo que hay que reemplazar y qué archivo va en qué lugar del editor.
- No instalar ni publicar nada en Google. Nada de datos reales en el repo (es público): ni montos ni nombres del cliente.
- Comentarios en criollo. Al terminar, "Qué hice" al final de esta consigna, commiteada en tu rama (sin merge ni push).

## Qué hice

- Trabajé en este worktree, rama `tarea/imprimir-resumido-pdf-stock`. Leí `AGENTS.md`, `CLAUDE.md`,
  el circuito de tareas, la consigna 107 y el `INSTALAR.md` de la versión instalada.
- Copié la base a Drive `04 Sistema/Scripts/correcciones_109/`, conservando intacta la 108.
  Regeneré `pagina2.html` completa. En el repo solo cambia esta consigna; los scripts, muestras y PDF
  quedan en la carpeta autorizada de Drive.
- Rehice `cierre_pagina/imprimir_todo.js` con un armado común para Imprimir todo, impresión individual
  y Guardar PDF. Agregué `impresion.css` y `aplicar_stock_108.py` para reconstruir la entrega desde la base.
  El impreso resume tablas/rankings a diez + Resto, conserva totales, cierra movimientos y detalles,
  quita controles/explicaciones técnicas y acomoda bloques completos en A4 apaisado con gráficos.
  Stock sale en dos tablas compactas: menor duración y mayor valor, solo existencias positivas.
- Stock en pantalla: valorizado primero, moneda elegida, equivalente USD, fecha y unidades; barras de
  diez productos + Resto; luego las tarjetas existentes y Días de stock. Ventana inicial 30 días,
  orden ascendente y casos sin duración comparable al final, también al invertir el orden.
- Sí modifiqué el script principal: esos bloques de Stock, metadatos de importes e impresión por solapa
  y nativa. El diff completo está en `pagina_fuera_cierre.diff`. `cierre.js` solo agrega metadatos de
  importes de barras y deriva el botón al armado común. Los otros dos servidores quedaron idénticos.
- Agregué `guardarPdfCierre(base64, nombre)` al final de `cierre_web.gs`: carpeta configurable o creación
  junto a la planilla, validación, candado y nombres repetidos con (2)/(3). El navegador conserva el
  mismo Blob para descargarlo después de guardar; se probaron fallas y recuperación de la vista/botones.
- Dependencias nuevas de navegador: html2canvas 1.4.1 y jsPDF 3.0.3, versiones fijadas en cdnjs, cargadas
  al guardar. Sin paquetes nuevos en la Mac. PDF rasterizado a escala 2; límite de 15 MiB.
- Muestra inventada reproducible: 50 productos, 90 días / 4.500 filas de ventas, 150 movimientos de caja
  y 25 gastos. Mismos datos/filtros antes y después: **77 → 35 páginas A4 (54,5 % menos)**.
  PDF real del navegador: **35 páginas, 7.598.761 bytes (7,60 MB)**. Se abrió y se inspeccionaron dos
  páginas renderizadas. Se comprobó que los bytes enviados al doble del servidor son los de Descargar.
- Pasaron Node 102, 103, 104, 106 y 107, comprobantes; Playwright 104, 105, 106 y 107; y las nuevas pruebas
  de servidor PDF, integridad/regeneración, medición y funcionamiento 108. Se verificaron diez + Resto,
  totales de origen, moneda/TC manual, orden/faltantes, tres tamaños de pantalla, ocho solapas,
  impresión individual, cierre pendiente, errores y ausencia de desbordes en pantalla/papel.
- Única prueba heredada adaptada: `prueba_cierre_107.js`, porque su igualdad exacta de página/servidor
  ya no corresponde a este pedido. Mantiene etiquetas/ranking y servidores ajenos; la prueba 108
  controla ahora la regeneración byte por byte, bloques únicos, sintaxis y extensión del servidor.
- Reescribí `INSTALAR.md`: reemplazar página y `cierre_web`, huellas SHA-256 (16), reconstrucción,
  dependencias, pruebas y alcance. El nuevo guardado requiere autorización de Drive de la cuenta
  propietaria al instalar; está explicado. No ejecutar armadores de hojas.
- Sin instalación, publicación, mensajes, merge ni push. El servidor de Google se probó con dobles;
  el guardado real en Apps Script y la impresora física quedan para la revisión/instalación.
  No quedan dudas de alcance abiertas. La entrega está lista para revisión.

## Revisión
Claude, 04/12/2026: revisado. Impreso de prueba 77 → 35 hojas, sin listas largas (página por página: cada solapa con
sus bloques, Stock en 4 hojas). Servidor: `guardarPdfCierre` valida PDF, nombre y tamaño, usa candado, no pisa
repetidos; `hg_tablero.gs` idéntico. Script principal: cambios solo en Stock (orden ascendente, ventana 30 fija al
abrir, valorizado primero) e impresión. Ojo al instalar: pide permiso de Drive (lo autoriza Thomas). Falta OK de Thomas
para instalar y publicar.
Claude, 04/12/2026 (agregado): pedido del encargado, el tablero abría con el dólar guardado en el navegador. Una línea
en `aplicar_stock_108.py`: no se recuerdan serie ni valor del dólar; al abrir, oficial comprador del último dato.
Integridad y funcional 108 OK; huellas actualizadas en `INSTALAR.md`.
Claude, 04/12/2026 (cierre): por decisión de Thomas el botón quedó como "Descargar PDF" (el tablero corre con la
cuenta de cada persona que entra; guardar en Drive le pedía permiso de Drive a cada uno). Servidor sin cambios.
Instalada solo la página (pagina2.html 639ff96ddfaa766d, huella verificada antes, después y al recargar), probada
con la implementación de prueba y publicada con OK de Thomas en la misma implementación. Verificado en vivo:
Stock valorizado primero, días de menor a mayor, dólar al abrir = oficial comprador del último dato.

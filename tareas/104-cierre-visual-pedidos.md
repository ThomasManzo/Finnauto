# Tarea 104 — Cierre: pesos o dólares, resultado del mes, provincias, stock por ubicación y Logística
Estado: hecha (instalada 03/12/2026)
Rama: tarea/cierre-visual-pedidos

Pedidos de Thomas y del cliente (02/12/2026), después de cerrar los números de noviembre. Partir de la versión
**instalada (v40)**: Drive `Clientes/<cliente>/04 Sistema/Scripts/correcciones_103/` (`cierre_web.gs`,
`cierre_pagina/cierre.js`, `cierre_pagina/cierre.css`, `pagina2.html` = página completa instalada). Leer su `INSTALAR.md`
y el `00 LEEME.md` del cliente (entradas del 02/12). Para entender la planilla: `Scripts/hg_tablero.gs` y `Scripts/hg_datos.gs`.

## 1. Pesos o dólares, con tipo de cambio a elección
- Arriba del Cierre, un selector **$ / USD**. En USD, todos los importes del Cierre (caja, margen, resumen, movimientos)
  se muestran divididos por el tipo de cambio elegido.
- Tipo de cambio: por defecto el dólar de la Foto al cierre (el mismo que usa la Foto: oficial comprador del día de cierre,
  hoja `Dolar` / `dolar_foto`). Se puede escribir otro a mano (campo numérico) y el Cierre se recalcula en el navegador,
  sin volver a pedir al servidor. Que se vea siempre qué TC se está usando ("USD a $1.575 · oficial 30/11").
- Las cosas que ya están en USD (capital, Foto en USD) no se convierten dos veces: si el TC elegido difiere del de la Foto,
  la Foto en USD se recalcula desde los pesos de la Foto con el TC elegido, y se aclara.
- La Presentación respeta la elección.

## 2. Resultado del mes contra lo aportado
Ya está el % contra lo aportado y su cambio en puntos (tarea 103). Sumar, en el resumen y en la lámina de la Foto:
- **Resultado del mes (USD)** = valor de la empresa al cierre − valor al cierre anterior − aportes netos de los socios
  del período (aportes − retiros de `Capital` con fecha dentro del período).
- Frase: "Arrancaron el período perdiendo X% contra lo aportado; hoy Y%. El mes dio +/− USD Z sin contar aportes."
- Si falta la foto del cierre anterior, no inventar: mostrar "sin foto anterior".

## 3. Ventas por provincia
- En el Cierre (Tablero y Presentación): ventas del período por provincia, en $ (o USD según el selector) y **% del total**,
  ordenadas de mayor a menor, como barras horizontales simples. Las provincias chicas (< 2%) se agrupan en "Otras".
- Dato: la columna `provincia` de `_margen` (viene de Mercado Libre; ver el corte "Por provincia" de la hoja de margen,
  `hg_tablero.gs` ~línea 1176). Mismo criterio de venta que el Cierre (sin canceladas ni devueltas). Mostrador y lo que no
  traiga provincia van como "Sin dato (mostrador / otros)", visible, no se pierde.
- Cuidar los bordes de fecha (zona Buenos Aires), igual que el resto del Cierre.

## 4. Stock por ubicación
El cliente quiere ver dónde está el stock: depósito, taller, oficina, usados (y depósito fiscal si aplica).
- `hg_datos.gs` → `Stock_conteo`: agregar columna **`ubicacion`** al final (lista: depósito, depósito fiscal, taller,
  oficina, usados, otros). Vacía = "depósito". No romper filas existentes ni las fórmulas que leen la hoja.
- **OJO, hoy el Cierre toma una sola fila por SKU y fecha** para el stock al cierre, mientras que la hoja Stock del tablero
  suma todas las filas del mismo SKU y fecha. Con ubicaciones va a haber varias filas por SKU y fecha: el Cierre tiene que
  **sumarlas** (corregirlo y probarlo), y el total tiene que seguir dando igual que hoy cuando hay una fila por SKU.
- En el Cierre: tabla de stock al cierre por ubicación (unidades y valor a costo), con total que coincide con el stock total.
- Dar en "Qué hice" los pasos para instalar el cambio de `hg_datos.gs` (es otro proyecto: el de HG Datos).

## 5. Logística como concepto
En la clasificación de movimientos del Cierre (lista `CI_SALIDAS` y el selector de "a confirmar"), agregar **"Logística"**
(envíos, flete local, depósito). Dejar "Importación y fletes" para lo de importación. Revisar las reglas por defecto
(`cierre_web.gs` ~línea 46) por si alguna de logística local debería ir a Logística; si hay dudas, no mover reglas y anotarlas.

## 6. Leyenda de mostrador
El texto "No incluye mostrador" (cierre.js ~línea 96) ya no es cierto: las ventas de mostrador entran desde `_ventas`.
Cambiarlo por lo que realmente suma (ML, Tiendanube y mostrador), y comprobar en el código del servidor que sea así.

## Reglas
- Copiar a una carpeta nueva `04 Sistema/Scripts/correcciones_104/` y trabajar ahí; no pisar `correcciones_103`.
- Regenerar ahí `pagina2.html` completa (v40 + cambios) y un `INSTALAR.md` con huellas SHA-256 (16), incluido `hg_datos.gs` si cambia.
- Pruebas con datos inventados (node), como `prueba_cierre_103.js`; las existentes tienen que seguir pasando. Probar sobre todo:
  conversión USD sin doble conversión, suma de stock con varias ubicaciones, provincias que suman 100%, resultado del mes.
- Estilo finauto existente (no inventar colores nuevos). Celular y iPad tienen que verse bien.
- No instalar ni publicar nada en Google. Nada de datos reales en el repo (es público).
- Comentarios en criollo. Al terminar, "Qué hice" al final de esta consigna.


## Qué hice

- Trabajé en el worktree `../finauto-tarea-104`, rama `tarea/cierre-visual-pedidos`.
  Copié la base instalada v40 a Drive `04 Sistema/Scripts/correcciones_104/`.
  No modifiqué correcciones_103, no instalé/publiqué en Google y no hice merge ni push.
- Cambié `cierre_web.gs`, `cierre_pagina/cierre.js`, `cierre_pagina/cierre.css` y
  regeneré `pagina2.html` completa. Sumé selector $/USD y TC local, resultado del
  mes descontando aportes netos, provincias, ubicaciones de stock, Logística y la
  leyenda correcta de ML/Tiendanube/mostrador. Capital conserva sus USD; con TC
  manual las fotos se recalculan desde pesos y lo aclaran.
- Modifiqué las copias de `hg_datos.gs` y `hg_tablero.gs` en Drive. El segundo es
  necesario porque el espejo actual del conteo solo trae fecha/SKU/unidades:
  ahora también trae ubicación al final, sin desplazar las tres columnas usadas.
  No cambié otros cálculos del Tablero.
- **Instalación de HG Datos (proyecto separado):** reemplazar su hg_datos.gs,
  guardar y ejecutar `agregarUbicacionStock`. Agrega ubicación al final y la lista
  de opciones; repetir no duplica la columna ni cambia datos existentes.
  Luego, en HG Tablero, reemplazar hg_tablero.gs y ejecutar
  `agregarUbicacionCierre` para refrescar solo el espejo del conteo. Reemplazar
  cierre_web.gs y pagina2.html según el `INSTALAR.md` de correcciones_104.
  No correr los armados completos ni armarCierre.
- Pruebas inventadas: pasan `prueba_cierre_102.js`, `prueba_cierre_103.js`, la nueva
  `prueba_cierre_104.js` y `subida_comprobantes/prueba_subida.js` desde su carpeta.
  Cubren conversión sin duplicar, fotos y capital, aportes/retiros y resultado,
  bordes de fecha Buenos Aires, mostrador, provincias al 100 %, stock de varias
  ubicaciones, fila única, movimientos posteriores y migración repetida.
- Agregué `prueba_visual_104.py` y capturas inventadas en Drive. Probé con el
  Playwright/Chromium ya instalado: escritorio, iPad y celular, ambas vistas,
  selector y TC sin errores JS ni desbordes horizontales. La impresión incluye
  24 provincias en tres láminas; ajusté Foto para evitar que se corte el resultado.
  No se instalaron dependencias. `INSTALAR.md` incluye pasos y SHA-256 de 16 caracteres.
- Criterios para revisión: provincia está en _ventas, alineada con venta_valida
  de _margen. El conteo suma todas las ubicaciones del SKU en la última fecha;
  cada nuevo conteo debe estar completo. Si los movimientos posteriores no traen
  ubicación, el ajuste se muestra separado y puede ser negativo, sin inventar
  dónde ocurrió. Se conserva la advertencia de costos o stock incompletos.
- No moví reglas de transporte a Logística: sus patrones no distinguen con
  certeza flete local de importación. Queda señalado en INSTALAR.md para revisar
  con el responsable. Con TC manual las dos fotos usan el TC elegido y los
  aportes mantienen los USD de Capital; sin TC manual conservan su valuación original.
- Pendiente de la revisión: instalación y contraste contra fuentes en Google.
  Esta entrega no valida saldos reales. En git queda únicamente esta consigna;
  scripts, pruebas y capturas quedan en Drive.

## Revisión

Claude, 03/12/2026: revisado e instalado con OK de Thomas (Tablero Final v41). Archivos instalados enteros: las bases coincidían exactas con lo instalado. Cambio de Claude en `_ciProvincias_`: lo que no trae provincia se separa por motivo (mostrador / "acordar con el vendedor" de ML / sin dato), porque ML no informa provincia en las entregas acordadas y el 52 % salía como "Sin dato". Pruebas 102-104 pasan.

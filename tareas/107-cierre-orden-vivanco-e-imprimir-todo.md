# Tarea 107 — Cierre ordenado como lo pide el socio, e "Imprimir todo" el tablero
Estado: hecha (publicada 04/12/2026)
Rama: tarea/cierre-orden-e-imprimir-todo

Pedidos del cliente (03/12/2026, vía Thomas), después de ver el cierre de noviembre. Partir de la versión instalada
(Tablero Final v44): Drive `Clientes/<cliente>/04 Sistema/Scripts/correcciones_107/` (leer su `INSTALAR.md`, sobre
todo la parte "Cambio de Claude antes de instalar": el detalle del resultado lee hojas ocultas `_ci_det_*`, no `openById`).

## 1. Resumen de arriba: responder las preguntas fáciles del socio
El bloque "Noviembre en cuatro números" pasa a responder, en tarjetas grandes y claras:
- **Cuánto facturamos** (venta del período, como hoy "Venta del período").
- **Cuánto vendimos** en unidades (unidades vendidas del período).
- **Si cerramos hoy, cuánto perdemos**: valor de la empresa − capital aportado, en USD y %. Debajo, chico:
  "arrancaron el período perdiendo X %, hoy Y %".
- **Capital aportado por los socios**: tarjeta **más grande** que las demás, con el reparto por socio debajo.
- **Aportes del mes** (aportes netos del período en USD) en su propia tarjeta.
- **Caja** (Galicia + MP al cierre) sigue arriba: es importante para ellos.
- **Sacar** el bloque de texto "Resultado del mes (USD) ... El mes dio ... sin contar aportes" (no les sirve).
  El título puede pasar a "Noviembre en números".

## 2. Orden de las láminas (Tablero y Presentación)
Arriba, en este orden: Resumen → Caja (control de saldos y dónde está la plata) → **Stock al cierre** y Stock por
ubicación → **Importaciones** (mercadería en camino) → Ventas (mes a mes, provincias, producto estrella, ranking) →
La foto.
Abajo de todo, en este orden: Resultado (con su detalle) → Gastos del mes → Para revisar (productos que pierden plata)
→ Rotación (los que más y menos rotaron) → **Para decidir** (última).
Los movimientos de caja desplegables siguen con la caja.

## 3. Textos
- La lámina/lista que dice "Los 10 mayores" (mercadería por producto en la Presentación) → **"Los 10 más vendidos"**.
- Ubicaciones del stock: mostrar `devoluciones` / `Devoluciones` como **"Devoluciones en tránsito"** y `usados` /
  `usado` como **"Usado"** (comparar sin mayúsculas ni tildes). Claude actualiza la lista de opciones en HG Datos.

## 4. Imprimir todo el tablero de una vez
Hoy cada solapa se imprime por separado. Agregar en la barra lateral un botón **"Imprimir todo"** que arme, con los
filtros actuales, todas las solapas una detrás de otra (Inicio, Empresa, Ventas, Caja, Cierre en vista Presentación,
Stock, Rentabilidad, Mermas; el Simulador no) con un salto de página entre solapas y un encabezado con el nombre de cada
una, y abra la impresión del navegador (A4 apaisado, se puede guardar como PDF). Reusar las funciones que ya dibujan
cada solapa; esperar a que el Cierre esté cargado (si no está, pedirlo y avisar "armando…"). Al terminar, volver a la
solapa en la que estaba el usuario.

## Reglas
- Carpeta nueva `04 Sistema/Scripts/correcciones_108/` (copia de la 107); no pisar la 107.
- Regenerar `pagina2.html` completa (comprobar que fuera de lo que tocás es idéntica a la 107) e `INSTALAR.md` con huellas
  SHA-256 (16). Si tocás el script principal de la página (fuera de los bloques del Cierre) para "Imprimir todo", decilo
  y mostrá el diff.
- Pruebas con datos inventados (node + Playwright ya instalado): orden de láminas, tarjetas, textos, etiquetas de
  ubicación, impresión de todo (cantidad de secciones, saltos de página, sin desbordes A4). Las pruebas 102-106 siguen pasando.
- No instalar ni publicar nada en Google. Nada de datos reales en el repo (es público): ni montos ni nombres del cliente.
- Comentarios en criollo. Al terminar, "Qué hice" al final de esta consigna, commiteada en tu rama (sin merge ni push).


## Qué hice

- Trabajé en el worktree `Finnauto-cierre-orden`, rama `tarea/cierre-orden-e-imprimir-todo`.
- Copié la base instalada a Drive `04 Sistema/Scripts/correcciones_108/`; no modifiqué la 107.
- Cambié `cierre_pagina/cierre.js` y `cierre.css`: seis tarjetas, capital destacado con reparto,
  diferencia contra el capital y comparación inicial/final, orden solicitado en ambas vistas,
  etiquetas de ubicaciones y «Los 10 más vendidos» ordenado por unidades. Gastos completos en Tablero.
- Agregué `cierre_pagina/imprimir_todo.js` y actualicé el armador. Imprime las ocho solapas,
  Cierre en Presentación, con filtros vigentes, encabezados, saltos A4 apaisados y gráficos.
  Espera la carga del cierre; ante error avisa y permite reintentar. Restituye la vista original.
- Regeneré `pagina2.html` completa. El script principal no cambió: fuera de los bloques del Cierre
  solo se agregan el botón lateral y el bloque independiente de impresión. Diff completo en Drive:
  `pagina_fuera_cierre.diff`. La prueba verifica igualdad exacta del resto con la base.
- Los tres scripts `.gs` quedaron idénticos a la base instalada, incluida la lectura de `_ci_det_*`.
- Reescribí `INSTALAR.md`: reemplazar únicamente la página después de revisión, instrucciones,
  límites de la prueba y huellas SHA-256 de 16 caracteres. No ejecutar armadores de hojas.
- Agregué `prueba_cierre_107.js` y `prueba_visual_107.py`; actualicé únicamente el selector del
  título renombrado en `prueba_visual_106.py`. Pruebas, datos inventados y capturas quedan en Drive.
- Pasaron Node 102, 103, 104, 106 y 107, comprobantes, y Playwright 104, 105, 106 y 107.
  Verificado: tarjetas, orden, ubicaciones, ranking, gráficos, ocho secciones, saltos,
  espera de carga, falla del servidor, restauración, escritorio/tablet/celular y A4 sin desbordes.
  Inspeccioné visualmente la captura del resumen A4. Sin dependencias nuevas.
- No instalé ni publiqué nada en Google. El diálogo nativo se interceptó en la prueba automática;
  quedan para revisión la prueba manual en Google y la impresión física. Las opciones de ubicación
  en Datos las actualiza Claude, según la consigna.
- En el repo solo se incorpora esta consigna; anonimicé el nombre comercial de la ruta de Drive.
  Sin merge ni push. La copia sin commitear de main se conserva intacta.

## Revisión

Claude, 04/12/2026: revisado el diff fuera del Cierre (solo botón e imprimir_todo). Instalada solo la página (pagina2.html 34c1fe4781ce2261) y publicada con OK de Thomas. Probado en vivo: tarjetas, orden y botón. El diálogo de impresión no se pudo probar desde el navegador automatizado: lo prueba Thomas. Claude agregó en HG Datos las ubicaciones "usado" y "devoluciones en tránsito".

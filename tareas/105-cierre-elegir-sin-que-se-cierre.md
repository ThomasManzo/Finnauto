# Tarea 105 — Cierre: elegir la categoría sin que se cierre ni se guarde sola
Estado: hecha (publicada v42, 03/12/2026)
Rama: tarea/cierre-elegir-confirmar

Problema real (03/12/2026, lo contó el cliente): en Cierre → "A confirmar", mientras elige la categoría de un
movimiento la pantalla se cierra o se actualiza sola, y a veces queda guardada una categoría que no eligió.

Causa (Claude, mirando `cierre_pagina/cierre.js` de la versión instalada v41):
- El `select[data-ci-id]` guarda en el evento `change` (`clasificarCierre`). En Chrome/Windows, moverse con las flechas
  por un select cerrado dispara `change` en cada paso: se guarda la primera opción por la que pasa.
- Al terminar de guardar, `invalidarCierre(); dibujar();` borra el caché y vuelve a pedir el cierre completo (tarda
  30-60 s) y redibuja todo `#contenido`. Si en ese momento el usuario está con otro select abierto, se le cierra y
  pierde lo que estaba eligiendo.

## Qué hacer
Partir de la versión instalada: Drive `Clientes/<cliente>/04 Sistema/Scripts/correcciones_104/` (`cierre_pagina/cierre.js`,
`cierre.css`, `armar_pagina_cierre.py`, `pagina2.html` = página instalada v41). Leer su `INSTALAR.md`.
1. **Elegir no guarda.** Cambiar el select solo marca la fila como pendiente. Cada fila tiene un botón **Guardar**
   (deshabilitado hasta que haya una categoría elegida). Recién al tocar Guardar se llama a `webClasificar`.
2. **Guardar no redibuja todo.** Al guardar bien, esa fila queda marcada "Guardado: <categoría> ✓" (sin select) y no se
   toca el resto de la pantalla. No borrar el caché ni recalcular automáticamente mientras haya filas pendientes o un
   select con foco. Mostrar arriba de la lista un aviso fijo: "N cambios guardados. **Recalcular el cierre**" (botón)
   que hace `invalidarCierre(); dibujar();`. Cambiar de período o de vista también recalcula (como hoy).
3. Si falla el guardado, la fila vuelve a quedar editable con el mensaje de error (como hoy).
4. "Y usarla para los próximos con este concepto" (casilla de Galicia) sigue igual, se manda al tocar Guardar.
5. Celular/iPad: botón grande, fácil de tocar; que no se mueva la lista mientras se elige.
6. No cambiar el servidor (`cierre_web.gs`) salvo que sea imprescindible; si lo tocás, explicá por qué.

## Reglas
- Trabajar en una carpeta nueva `04 Sistema/Scripts/correcciones_105/` (copia de la 104); no pisar la 104.
- Regenerar ahí `pagina2.html` completa (v41 + cambios) con `armar_pagina_cierre.py`, comprobar que fuera del bloque
  del Cierre es idéntica, y un `INSTALAR.md` con huellas SHA-256 (16).
- Pruebas con datos inventados (node + Playwright ya instalado, como `prueba_visual_104.py`): elegir con flechas no
  guarda; Guardar guarda una sola vez; abrir otro select después de guardar no se cierra; el aviso cuenta bien;
  Recalcular vuelve a pedir el cierre. Las pruebas 102-104 tienen que seguir pasando.
- No instalar ni publicar nada en Google. Nada de datos reales en el repo (es público). Comentarios en criollo.
- Al terminar, "Qué hice" al final de esta consigna, commiteada en tu rama (sin merge ni push).

## Qué hice

- Trabajé en el worktree `Finnauto-tarea-105`, rama `tarea/cierre-elegir-confirmar`.
- Copié la carpeta 104 de Drive a `04 Sistema/Scripts/correcciones_105/`. Modifiqué
  `cierre_pagina/cierre.js` y `cierre.css`, regeneré `pagina2.html` y escribí `INSTALAR.md`
  con instrucciones y huellas SHA-256 de 16 caracteres. Agregué `prueba_visual_105.py`.
- Elegir solo deja pendiente; Guardar envía una vez y actualiza únicamente esa fila.
  El aviso cuenta los guardados y ofrece recálculo explícito. Errores permiten reintentar;
  la casilla de Galicia se envía al guardar. Se conservan elecciones ante cambios de moneda.
- Reservé espacio en filas y aviso para evitar saltos; botones de al menos 44 px.
- Pasaron Node 102, 103, 104 y subida, Playwright visual 104 y 105. Con datos inventados:
  flechas sin guardar, envío único, respuesta demorada sin perder foco ni mover otra fila,
  contador, casilla, error/reintento, recálculo y tamaños escritorio/iPad/celular.
  Sin errores JS, desbordes horizontales ni desbordes de impresión de la prueba 104.
- Verifiqué igualdad exacta de la página fuera de los dos bloques del Cierre respecto de v41.
  No cambié el servidor ni el armador ni instalé dependencias.
- Límite: Chromium local con tamaños simulados; no se probó Windows ni iOS físico ni Google.
  En demo no se escribe al servidor y recalcular regenera los datos inventados.
- Scripts, instrucciones y capturas quedaron en Drive. En git solo esta consigna.
  Sin instalación, publicación, merge ni push. No quedan dudas que impidan revisar.

## Revisión

Claude, 03/12/2026: revisado el diff de cierre.js; pruebas 102-104 pasan. Instalado (pagina2.html 9f582bab868c8085) y publicado con OK de Thomas como Tablero Final v42. Nota: cambiar de mes o tipo de período ahora recalcula siempre (borra el caché); es más lento pero evita mostrar totales viejos.

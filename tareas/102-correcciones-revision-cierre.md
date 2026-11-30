# Tarea 102 — Correcciones de la revisión cruzada (botón de comprobantes y solapa Cierre)

Pedido de Thomas (30/11/2026): "que corrija todo YA". Sale de la revisión que hizo Codex de las tareas 99 y 100
(informe completo, con casos inventados: `side-session-notes/local_e3c67f19-.../revision_codex_99_100.md`).

## Dónde está el código
- Apps Script de <cliente> (NO está en el repo; vive en Drive, carpeta
  `Clientes/<cliente>/04 Sistema/Scripts/`): `cierre_web.gs`, `cierre_pagina/cierre.js`, `cierre_pagina/cierre.css`,
  `cierre_pagina/armar_pagina_cierre.py`, `subida_comprobantes/subida.gs`, `subida_comprobantes/subida.html`,
  `subida_comprobantes/subida_web.gs`, `subida_comprobantes/pagina2_con_cierre.html` (página instalada hoy, v38).
- Repo: `ingestas/mp_saldo.py` (+ `tests/test_mp_saldo.py`).

## Qué corregir (numeración del informe)
1. **Link de carga de un solo uso.** Registrar el número del vale al usarlo (con candado) y rechazar un segundo uso.
   Sin sumar permisos al tablero. Mensaje claro si ya se usó: "volvé al tablero y tocá Cargar comprobante".
   Si con un solo uso queda incómodo subir varios archivos seguidos, permitir varios archivos en la misma subida.
2. **Pases MP → banco:** emparejar una sola vez sobre todo el historial, de forma determinista, y recién después filtrar
   el período. Ambiguos → "a confirmar". Si se clasifica a mano una punta, tratar también la otra.
3. **Stock:** incluir SKU que solo tienen llegadas o mermas. Apertura cero solo si es producto nuevo (sin conteo previo y
   primera llegada dentro del período); si no, "sin dato" y el total marcado como parcial con cuántos productos faltan.
   Lo mismo si falta costo.
4. **Caché de la página:** al guardar una clasificación, invalidar todos los períodos guardados y descartar respuestas
   de consultas iniciadas antes.
5. **Valuación:** rotular "valuado al costo actual (fecha X)" en tablero y presentación. No cambiar el cálculo.
6. **Tránsito en fechas pasadas:** fuera de la foto validada y de hoy, "sin foto de tránsito a esta fecha". `_hoy_cont`
   solo para el día de hoy, no según la última venta.
7. **mp_saldo.armar_liberaciones:** validar columnas y que cada saldo encadene, también entre un reporte y el
   siguiente (usar las aperturas). Si algo no cierra: no pisar el CSV anterior y devolver error claro. Pruebas nuevas
   (salto entre meses, reporte inválido, saltos internos que se compensan).

## Cómo
- **No pisar los originales de Drive.** Copiar los archivos de Apps Script a una carpeta nueva
  `04 Sistema/Scripts/correcciones_102/` y corregir ahí. Regenerar ahí la página completa (`pagina2.html` lista para
  pegar = v38 + correcciones) y dejar un `INSTALAR.md` con qué archivo va en qué proyecto y huellas SHA-256 (16 primeros).
- Repo: worktree y rama propios `tarea/102-correcciones-revision`, commit ahí, sin mergear ni subir.
- Pruebas: las existentes (`prueba_subida.js`, `tests/test_mp_saldo.py`) tienen que seguir pasando; sumar pruebas para
  1, 2, 3, 4 y 7 con datos inventados.
- **Octubre no puede cambiar** salvo por el arreglo 2: si el total de entradas/salidas de octubre o los saldos cambian,
  explicarlo con el detalle de qué movimiento cambió de lugar.
- No instalar ni publicar nada en Google. Repo público: nada de datos reales en el repo ni en commits.
- Comentarios en criollo (Thomas no programa). Al terminar, sección "Qué hice" al final de esta consigna.

## Qué hice (30/11/2026)
Lo escribió Codex; se quedó sin cupo antes de cerrar y lo terminó Claude (revisión, un ajuste y el commit).
1. **Link de un solo uso:** el vale se marca como usado (con candado) al subir; un segundo uso responde "este link ya se
   usó". Se pueden subir hasta 10 archivos juntos (10 MB en total). Sin permisos nuevos en el tablero.
2. **Pases MP → banco:** se emparejan una vez sobre todo el historial y solo si cada punta tiene una única candidata;
   los ambiguos quedan "a confirmar". Si se clasifica a mano una punta, la otra la acompaña.
3. **Stock:** entran también los productos que solo tienen llegadas o mermas; apertura cero solo para productos nuevos.
   Si falta stock o costo, el total se marca "(parcial)" y dice cuántos productos faltan.
4. **Caché:** al guardar una clasificación se descartan todos los períodos guardados y las respuestas viejas.
5. **Valuación:** dice "valuado al costo actual (fecha …)".
6. **Tránsito:** un día pasado que no es la foto validada dice "sin foto de tránsito a esta fecha". Si el período llega
   hasta hoy o después (mes en curso), muestra el de hoy (ajuste de Claude: Codex solo lo mostraba si terminaba hoy justo).
7. **mp_saldo.armar_liberaciones:** valida columnas, importes, orden y que cada saldo encadene, también entre reportes;
   si algo no cierra, no pisa el CSV anterior y avisa. Probado con los reportes reales: mismos 12.358 movimientos con los
   mismos importes que la versión anterior (solo cambia el formato de los ceros: "0" → "0.00").
Pruebas: tests/test_mp_saldo.py 13 OK; prueba_subida.js y prueba_cierre_102.js (en Drive) OK.
Archivos de Apps Script en Drive: `04 Sistema/Scripts/correcciones_102/` (ver su INSTALAR.md).

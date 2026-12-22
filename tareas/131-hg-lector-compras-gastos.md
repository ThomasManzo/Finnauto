# Tarea 131 — HG: leer solas las facturas de compra y gasto, y confirmarlas en Caja

Va DESPUÉS de la 130 (toca los mismos archivos). Carpeta de entrega: `correcciones_129/`, con base en `correcciones_128/`.

## Por qué
El botón guarda las facturas de compra y gasto, pero nadie las lee. A diferencia de una venta de mostrador, el papel no dice
a qué contenedor pertenece ni si ya se pagó: el sistema lee los datos y una persona confirma el destino con un toque.

## Qué hacer
1. **Lector** de facturas de proveedores en PDF, sin permisos nuevos (reusar el lector de PDF de 127/128). Por etiquetas, no
   por posición fija. Sacar: proveedor y CUIT del emisor (nunca confundirlo con el del cliente), letra, número, fecha,
   vencimiento de pago, renglones, neto gravado por alícuota, no gravado, IVA, percepciones, otros tributos, total, CAE,
   moneda / tipo de cambio si figura, y referencias útiles (contenedor, operación, B/L).
   Formatos a cubrir: factura de ARCA (original, duplicado y triplicado en un mismo PDF: es UNA factura), sistema propio del
   proveedor con títulos e importes separados, factura de despachante o freight con renglones no gravados y gravados mezclados.
   Las filas de subtotal no son renglones. El vencimiento del CAE NO es el vencimiento del pago.
   Control: gravado + no gravado + IVA + percepciones + otros = total (tolerancia $1), e IVA = neto × alícuota.
   Si algo no cierra o falta → `revisar` con el motivo. El receptor tiene que ser la empresa (por CUIT, en un parámetro).
2. **Por confirmar**: cada factura leída queda en una solapa nueva de HG Tablero, `Compras_por_confirmar`, y en Caja aparece una
   tarjeta como las de proformas: datos leídos, link al PDF y destino sugerido, editable:
   - **Costo de un contenedor** → `Contenedor_pagos` (elegir contenedor y concepto: flete, despacho, seguro, impuestos, otros);
   - **Gasto del mes** → `Deudas` (acreedor, concepto, vencimiento, pagada sí/no y fecha);
   - **Mercadería o repuestos comprados acá** → `Deudas`, con aviso de que las unidades se suman aparte al stock;
   - **Descartar**, con confirmación.
   La sugerencia sale de una lista editable `Proveedores_destino` (CUIT → destino y concepto) que aprende de lo confirmado.
   El contenedor lo elige siempre la persona, salvo que la referencia ya se haya confirmado antes para ese contenedor.
   Preguntar "¿ya está pagada?": sí (con fecha) o no (con vencimiento). Nada se carga sin confirmar.
3. **No duplicar**: misma factura (CUIT + letra + número) → `revisar`, aunque el PDF sea otro. Antes de confirmar, avisar si en el
   destino o en `galicia_movimientos` ya hay un pago al mismo CUIT o proveedor en fechas cercanas, o un previsto/estimado del mismo
   contenedor que esta factura reemplaza: mostrarlo y que la persona decida. No borrar ni bajar estimados solo.
4. **Importe**: se guarda el total con IVA (es la plata que sale) y el IVA discriminado en la nota. NO tocar `Saldos_a_favor`,
   `costo_nacionalizado_unitario_usd` ni la cuenta de Rentabilidad: eso se define aparte con los socios.
5. `Comprobantes` y el control del tablero: Subido ✓ → "Por confirmar en Caja" → Cargado ✓ (con destino, fila y total) o
   Para revisar. El cruce verifica que lo cargado exista en el destino con el mismo total.
6. El tablero solo escribe en HG Tablero; a HG Datos escribe el importador (igual que proformas), con candado e idempotente.
   En `Contenedor_pagos` la última columna es una fórmula que llena toda la columna: no escribir ahí. Respetar `id`.

## Pruebas
PDF INVENTADOS generados en la prueba, uno por formato, más: triplicado, total que no cierra, duplicada, receptor equivocado,
foto. Reales solo en local, con la carpeta por parámetro. Pantalla a 390/768/1456. Todo lo anterior (97, 127, 129, 130) sigue pasando.
Pruebas en paralelo, cada una de menos de un minuto. `INSTALAR.md` con huellas y pasos por proyecto.

## Reglas
Repo público: ningún dato real en ningún archivo versionado. No instalar, no tocar planillas, sin permisos ni servicios nuevos.
La consigna no trae el resultado de las muestras reales: el revisor lo compara aparte.

## Qué hice
21/12/2026, Claude (Codex sin cupo). Entrega junto con la 130, en `correcciones_128/`.
- `compras.gs` (importador): lee por títulos, controla neto + no gravado + IVA + otros = total e IVA contra neto, y deja la factura por confirmar.
- `compras_web.gs` y la tarjeta «Facturas por confirmar» en Caja: destino, contenedor, concepto, pagada sí/no. Los importes no se editan.
  Se sumó el destino «Ya estaba cargada a mano», para no duplicar pagos viejos.
- Carga idempotente en Contenedor_pagos o Deudas, sin tocar la columna de fórmulas. Aprende el destino de cada proveedor.
- El control del tablero comprueba que lo cargado exista con el mismo importe.
- Corre con el activador de proformas: no hay activador nuevo.
- Pruebas: `prueba_compras_131.cjs` y `prueba_pantalla_131.py`; las muestras reales se compararon aparte y coinciden.
- 21/12, después de la revisión 1 de Astra (rechazada): solo pesos, número de factura sin confundir remitos, CAE y renglones obligatorios,
  receptor controlado, copias comparadas, confirmación atada a la versión de los datos, reserva «cargando» contra cortes, aviso nuevo = se
  vuelve a pedir, marca obligatoria cuando la caja estima la nacionalización, repetidas aparte y control por id, moneda e importe.

## Revisión

### Control cruzado (Astra 6.3)
- Revisión 1 (21/12): RECHAZADO, 23 puntos. Arreglados; quedan tres abiertos a propósito (ver `respuesta_astra_1.md` en la carpeta de entrega, en Drive).
- Revisión 2 (22/12): RECHAZADO (~30 puntos: decisiones que se podían cambiar después de confirmar, cargas trabadas sin salida,
  monedas, porcentajes, renglones, texto fuera de la hoja, control). Arreglados; respuesta en `respuesta_astra_2.md` (carpeta de entrega).
- Revisión 3 (22/12): RECHAZADO (`revision_astra_3.md`). Astra comparte el supuesto de riesgo (editores de buena fe) pero reprodujo
  duplicados, un anticipo invertido y PDF invisibles sin falsificar nada. Espera decisión de Thomas sobre cómo seguir.

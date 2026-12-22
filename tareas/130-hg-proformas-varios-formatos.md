# Tarea 130 — HG: proformas de distintos proveedores, PDF y tablero que no se corte al minuto

## Por qué
El lector de proformas (tarea 97) entiende un solo formato de Excel. Cada proveedor manda el suyo, y algunas llegan
en PDF: quedaron sin leer. Además el tablero corta a los 60 s y, sin caché, los datos tardan entre 30 y 95 s.

## Qué hacer (en la carpeta de Drive `correcciones_128/`, nada se instala)
1. `proformas.gs`: leer por etiquetas también estas variantes, sin romper el formato actual:
   - título "PROFORMA" a secas o "PROFORMA INVOICE"; fecha en "DATE:" (celda fecha, o texto tipo 28th-Oct-2026);
   - encabezado de tabla en una o dos filas, con precio en "USD" / "Unit Price(USD)" e importe en "AMOUNT" / "Total Amount(USD)";
     modelo en "MODEL" / "Item No."; unidades en "QTY" / "QTY/pcs"; fila "TOTAL:" o "TOTAL";
   - FOB y puerto en el encabezado de precios ("FOB <puerto>") o en "DESPATCH";
   - condiciones de pago en texto ("30% DEPOSIT, 70% AGAINST B/L"): calcular anticipo y saldo si no vienen los importes,
     y si vienen, controlar que coincidan;
   - entrega como fecha ("DELIVERY TIME": celda fecha) o plazo ("Within 25 days"): usarla para la fecha de listo;
   - renglones sin cargo (precio 0 e importe 0): se conservan como unidades sin cargo y se muestran como tales. Nunca
     aceptar precio 0 con importe distinto de 0.
   Los controles siguen: unidades × precio, suma de renglones y anticipo + saldo contra el total (tolerancia USD 1).
   Ante cualquier duda, `no_leido` con el motivo. NUNCA leer ni guardar datos bancarios.
2. Proformas en **PDF**: leerlas directo en JavaScript, sin permisos nuevos (el importador no usa UrlFetch ni DocumentApp,
   y `Drive.Files.export` no anda en Apps Script). Reusar el lector de `correcciones_127/subida.gs`, ampliado a lo que traigan estos
   PDF (fuentes con ToUnicode, varias codificaciones, ObjStm si hace falta). Si un PDF no se puede leer con seguridad, `no_leido`.
   Si la muestra real no se puede leer sin un permiso nuevo, decirlo y no forzarlo.
   Incluir la carpeta "Proformas a mano" para los PDF; las fotos siguen a mano.
3. Los archivos de "No pude leer" se tienen que poder volver a leer con el lector nuevo: una función para correr una vez,
   que actualice el mismo renglón de `Proformas` (no agregue otro). Idempotente. No tocar las confirmadas o cargadas.
4. La confirmación sigue siendo de una persona: una proforma leída queda `por_confirmar`, nunca se carga sola.
5. `Comprobantes` (HG Tablero): cuando la proforma cambia de estado, reflejarlo en su renglón (se cruza por md5 = huella):
   leída y por confirmar / cargada / para revisar con motivo. El control del tablero (tarea 129) lo tiene que mostrar igual
   que las ventas: Subido ✓ y después "Por confirmar en Caja" / Cargado ✓ / Para revisar.
6. Subida: que el mensaje de una proforma en PDF diga que la lee el lector, ya no "a mano".
7. Tablero: subir el corte de espera de 60 s a 3 minutos, con un mensaje que explique la demora pasado el primer minuto, y
   buscar qué hace lento `webDatos()` (lecturas repetidas, solapas leídas enteras más de una vez). Si hay una mejora segura
   que no cambie ningún número, hacerla y probar que el resultado sea idéntico; si no, solo informar.

## Pruebas
Las existentes de 97 (`pruebas_proformas/`), 127 y 129 siguen pasando. Pruebas nuevas con proformas INVENTADAS de cada formato.
Las reales se leen solo en local, pasando la carpeta por parámetro. Que las pruebas se puedan correr en paralelo y cada una
termine en menos de un minuto. `INSTALAR.md` con huellas base y entrega, y pasos por proyecto (importador, subida, tablero).

## Reglas
El repo es público: ningún dato real en consigna, pruebas, comentarios ni commits. No instalar ni tocar planillas.
No agregar permisos ni servicios nuevos. Comentarios en criollo.

## Qué hice
21/12/2026, Claude (Codex sin cupo). Entrega en `correcciones_128/`.
- `lector_pdf.gs`: lector de PDF general en JavaScript, sin permisos nuevos (letras con código propio, índice viejo y comprimido, varias páginas,
  posición de cada palabra). Si no entiende algo, corta con un motivo.
- `proformas.gs`: acepta las variantes de títulos, encabezado en uno o dos renglones, pagos en porcentaje, entrega como fecha o en días, unidades
  sin cargo. Los PDF pasan por el mismo control que el Excel. Avisa si ya hay un contenedor con el mismo total.
- `releerProformasNoLeidas` reintenta lo no leído sobre el mismo renglón. El estado se refleja en Comprobantes.
- Página: espera hasta 3 minutos y avisa al minuto. No se cambió la velocidad del armado de datos: queda como mejora.
- Pruebas: `prueba_parser_130.cjs` y `prueba_flujo_130.cjs`; las muestras reales se compararon aparte y coinciden.
- 21/12, después de la revisión 1 de Astra (rechazada): porcentajes atados a su palabra y controlados uno por uno, precio 0 con importe 0 exacto,
  datos bancarios fuera de todos los campos, un pedido por archivo, control de repetidos también al reintentar, pagos con id fijo, escritura solo
  en columnas propias y de una vez, un solo presupuesto de tiempo con las decisiones primero, texto invisible rechazado y topes al lector.

## Revisión

### Control cruzado (Astra 6.3)
- Revisión 1 (21/12): RECHAZADO, 23 puntos. Arreglados; quedan tres abiertos a propósito (ver `respuesta_astra_1.md` en la carpeta de entrega, en Drive).
- Revisión 2 (22/12): RECHAZADO (~30 puntos: decisiones que se podían cambiar después de confirmar, cargas trabadas sin salida,
  monedas, porcentajes, renglones, texto fuera de la hoja, control). Arreglados; respuesta en `respuesta_astra_2.md` (carpeta de entrega).
- Revisión 3 (22/12): RECHAZADO (`revision_astra_3.md`). Astra comparte el supuesto de riesgo (editores de buena fe) pero reprodujo
  duplicados, un anticipo invertido y PDF invisibles sin falsificar nada. Espera decisión de Thomas sobre cómo seguir.

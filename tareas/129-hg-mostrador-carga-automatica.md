# 129 — HG: las facturas de mostrador subidas desde el tablero se cargan solas
Estado: lista para revisión (21/12/2026)

## Contexto
Horizon carga sus ventas de mostrador con el botón "Cargar comprobante" del tablero (proyecto de Apps Script
aparte, "subida de comprobantes", tarea 99; corre como el dueño). Hoy ese botón solo guarda el PDF en la
carpeta `Bandeja/Ventas mostrador` y anota un renglón en la solapa `Comprobantes` de HG Tablero con estado
`recibido`. Después alguien tiene que pasar la factura a mano a HG Datos → `Ventas_mostrador`. Si nadie lo
hace, la venta no aparece en el tablero (pasó dos veces). Lo que se pidió desde el principio: **subir la
factura = la venta queda cargada**.

Las facturas salen todas del mismo sistema de facturación (PDF con texto, no escaneado), con este formato
(ejemplo INVENTADO):

```
FACTURA  Nº 00003 - 00000999   Fecha: 05-01-2027        (letra A o B arriba)
SR/ES: CLIENTE DE PRUEBA SA  C.U.I.T.: 30-00000000-0 - Responsable inscripto
Condición de venta: Transferencia ...
Cant. Codigo Detalle Descuento Pcio. Unit. Precio Neto
2 HG9001 PRODUCTO DE PRUEBA 0,00% 100.000,00 200.000,00
1 hg9002 OTRO PRODUCTO 0,00% 50.000,00 50.000,00
Sub Total: 250.000,00  Descuento: 0,00  Neto gravado al 21%: 250.000,00  Iva 21%: 52.500,00  No Gravado: 0,00  Total: 302.500,00
```
(Los códigos pueden venir en minúscula. En factura B los precios ya incluyen IVA y puede no haber
renglón de IVA.)

Cómo se cargan hoy a mano (copiar exactamente este criterio), un renglón por producto en `Ventas_mostrador`:
`fecha` (fecha de la factura) · `estado` "registrada" · `sku` (en mayúscula, tiene que existir en
`Productos`) · `unidades` · `canal` "Mostrador" · `sku_conocido` "sí" · `mes` texto "aaaa-mm" ·
`id_venta` "MOST-aaaamm-n" (n = siguiente libre de ese mes) · `id_grupo` vacío ·
`ingresos_productos` = `total_neto` = **total de la factura con IVA**, repartido entre los renglones en
proporción a su precio neto, redondeado a centavos de modo que la suma dé exacto el total ·
`cargos`, `ingresos_envio`, `costos_envio`, `descuentos`, `reembolsos`, `otros_cargos` en 0 ·
`forma_entrega` "mostrador" · `provincia` vacío · `tiene_cuotas` "no" · `publicidad` vacío · `parte` 1 ·
`descuadrada` "no" · `neto_confirmado` "no" · `comprobante` "FC A 00003-00000999" ·
`cliente` "responsable inscripto" o "consumidor final" · `nota` con la condición de venta, el neto y el IVA,
y "Cargada sola desde Comprobantes". Mirar los renglones de ejemplo que deja la prueba.

Trabajar sobre una carpeta nueva **`correcciones_127/`** en Drive
(`Clientes/Horizon Global/04 Sistema/Scripts/`), copia de `correcciones_115/subida_comprobantes/` (Claude
confirma antes de instalar que es lo instalado). No tocar ningún proyecto de Apps Script ni planillas (lo
instala Claude). Nada de datos reales en este archivo ni en commits: pruebas con facturas inventadas.

## Qué hacer
1. **Leer el PDF** en el proyecto de subida. Si hace falta el servicio avanzado de Drive para pasar el PDF
   a texto (convertir a Documento de Google y leerlo, borrando la copia), usarlo, pero **sin permisos
   nuevos**: el proyecto ya tiene Drive y Sheets. Si la única forma necesita otro permiso, frenar y
   escribirlo en "Qué hice" sin implementarlo.
2. **Cargar la venta** con el criterio de arriba, apenas se sube una factura de tipo "Venta mostrador".
   En `Comprobantes`: estado `cargado` y detalle "Cargada en HG Datos > Ventas_mostrador (MOST-…)".
3. **No cargar nada dudoso**. Estado `revisar` con el motivo en `detalle` (en criollo, una línea) si:
   no se pudo leer el texto; falta número, fecha o total; un código no está en `Productos`; la suma de los
   renglones no da el neto (o el total en factura B) con tolerancia de 1 peso; ese comprobante ya está en
   `Ventas_mostrador` (no duplicar nunca); no es PDF (foto). Quien subió ve en la pantalla de subida que
   quedó "para revisar".
4. **Pendientes**: una función `cargarMostradorPendientes` que recorre los renglones `recibido` de tipo
   venta_mostrador y los procesa igual (para lo que quedó atrás o falló). Dejarla lista para un activador
   cada 30 min y decir en INSTALAR.md cómo crearlo.
5. Todo con candado (`LockService`) para que dos subidas juntas no tomen el mismo número MOST.

## Cómo
- Prueba nueva `prueba_mostrador_129.js` (Node, sin Google, con simulaciones de hojas y del texto del PDF):
  factura A de 1 y de 3 productos (reparto que suma exacto), factura B, código en minúscula, código
  inexistente → revisar, duplicada → revisar sin cargar, suma que no cierra → revisar, numeración MOST
  siguiente en el mes y al cambiar de mes, pendientes procesados una sola vez.
- Pasar la prueba existente `prueba_subida.js`.
- `correcciones_127/INSTALAR.md`: archivos cambiados con huellas SHA-256 (16 primeros), base → entrega,
  pasos de instalación (servicio avanzado si se usa, activador). Completar "Qué hice" acá, punto por punto.

## Agregado (pedido de Thomas, 21/12): control de cada comprobante subido
Para cada comprobante que se sube desde afuera tiene que quedar a la vista que **se subió** y que **se cargó**:
6. **Pantalla de subida**: después de subir, dos confirmaciones separadas, una debajo de la otra:
   "Subido ✓ (nombre del archivo)" y "Cargado ✓ en Ventas: MOST-… · $ total · n productos", o
   "Para revisar: motivo" en lugar de la segunda. Para proformas y compras, la segunda dice a dónde va
   (lector de proformas / carga a mano) en vez de "Cargado".
7. **Control cruzado en el tablero** (sección Caja, donde está "Cargar comprobante", lista "Recibidos"): una
   columna de estado por comprobante con tres marcas: subido / cargado / para revisar. Y un control que
   compruebe solo, cada vez que se arman los datos: (a) cada comprobante `cargado` de mostrador existe en
   `Ventas_mostrador` con el mismo comprobante y la misma suma; (b) ninguna fila de `Ventas_mostrador` cargada
   sola falta en `Comprobantes`; (c) ningún comprobante de mostrador sigue `recibido` más de 1 hora. Si algo
   falla, aviso rojo arriba del tablero con qué comprobante y qué pasó (como los otros avisos de control).
   Estos cambios del tablero van en `correcciones_127/` como copia de `correcciones_126/hg_tablero_datos.gs`
   y `pagina2.html` (lo publicado, versión 59).
8. Sin mails por ahora (mandar mail sería un permiso nuevo; lo decide Thomas aparte).

## Corrección del lector (21/12, después de probar en Google)
La conversión PDF → Documento funciona, pero `Drive.Files.export` da error en Apps Script (respuesta 200 que el
servicio no sabe devolver) en todos los formatos, y el texto convertido sale con los importes del pie separados
de sus títulos. Leer el documento de otra forma pediría un permiso nuevo. Las facturas son PDF 1.4 simples de
iText (Flate, sin cifrar, sin ObjStm, letras WinAnsi), así que:
9. **Leer el PDF directo en JavaScript** dentro de `subida.gs`, sin servicio avanzado de Drive, sin copias
   temporales y sin permisos: descomprimir Flate, sacar los textos con su posición (x, y) y armar renglones por
   posición, para que cada importe quede con su título. Si el PDF no es de este tipo → `revisar`.
   Sacar todo uso de `Drive.Files` y el paso del servicio avanzado de `INSTALAR.md`.
10. Probar el lector con facturas reales SOLO en local, sin copiar sus datos a pruebas, consigna ni commits.

## Qué hice

Las dos primeras partes quedan como historial. La conversión de Drive que describen fue
sustituida por el lector directo de la tercera parte; ver sus pruebas y huellas al final de esta sección.

1. **Lectura del PDF, sin permisos nuevos:** agregué en `correcciones_127/subida.gs` la conversión
   con Drive avanzado v3 a un documento temporal, exportación como texto y borrado de esa copia en
   `finally`. No usa Docs ni conexiones externas; conserva los permisos de Drive y Sheets existentes.
   La instalación del servicio queda documentada, no ejecutada.
2. **Carga automática:** al subir una venta de mostrador, valida toda la factura antes de escribir.
   Genera una fila por producto con los campos de la consigna, SKU en mayúsculas, fecha de factura,
   mes como texto y un mismo MOST para los productos de esa factura. Reparte el total con IVA en
   centavos, proporcional al importe de cada producto, sin volver a agregar IVA en B. Reconoce
   encabezados en fila 1 o 2 y columnas reordenadas. Actualiza Comprobantes a `cargado` con el MOST.
3. **Casos para revisar:** texto ilegible, datos faltantes o ambiguos, código desconocido, factura
   duplicada, diferencias mayores a $1, filas incompletas y archivos que no son PDF quedan `revisar`
   con motivo en una línea. También rechaza descuentos generales o importes no gravados distintos
   de cero y formatos fuera del especificado. En `subida.html` actualicé la ayuda y el aviso bordó
   «para revisar». Repetir el mismo archivo muestra su estado real y no vuelve a cargarlo.
4. **Pendientes:** dejé `cargarMostradorPendientes`, que toma solo `recibido` de `venta_mostrador`
   y usa el mismo procesamiento. Omite los ya cargados o para revisar. Procesa hasta 10 por corrida
   y deja de iniciar lecturas después de 4 minutos; el resto queda para la próxima corrida. Los
   lotes de subida demorados también dejan los archivos restantes recibidos con un aviso claro.
5. **Candado y duplicados:** subida y pendientes usan el mismo candado del proyecto. El número es
   el mayor MOST del mes más uno; cambia de secuencia al cambiar el mes. Todos los controles van
   antes de una única escritura de la factura. Si la venta se escribió pero falló el registro,
   el reintento detecta el comprobante y lo deja para revisión sin duplicarlo. El candado no abarca
   cargas manuales ni otros proyectos, limitación documentada.
6. **Pruebas:** creé `prueba_mostrador_129.js`; pasaron sus 17 grupos de casos con datos inventados
   y servicios simulados. Incluye todos los casos pedidos, centavos, columnas reordenadas, tolerancia
   de $1, fallas de lectura/borrado/escritura, candado ocupado, lote mixto y lote demorado. Imprime
   una fila de ejemplo inventada. Pasó también `node prueba_subida.js`, manteniendo sus controles
   originales y ampliando los simuladores para MIME, escritura de rangos parciales y `flush`.
   Sintaxis de ambos `.gs` y del JavaScript de `subida.html`: OK con Node v26.13.0. Sin dependencias nuevas.
7. **Entrega:** creé `correcciones_127/INSTALAR.md` con huellas SHA-256 (16 caracteres), base → entrega,
   pasos para Drive v3, actualización de la implementación existente y activador cada 30 minutos.
   Su huella es `3327af6cd262d658`. La base de los tres archivos de código/prueba coincide con
   `correcciones_115/subida_comprobantes/`; la del HTML coincide con `correcciones_108/subida_comprobantes/`.
   `subida_web.gs` quedó intacto. Los únicos archivos cambiados en Drive son `subida.gs`, `subida.html`,
   `prueba_subida.js`, más los nuevos `prueba_mostrador_129.js` e `INSTALAR.md`.
8. **Pendiente de revisión e instalación:** no instalé nada en Apps Script, no creé activadores ni
   abrí/modifiqué planillas. No usé facturas reales. Falta comprobar la conversión real de PDF a texto
   en Google, comparar la base con lo instalado y validar el despliegue. Los formatos no reconocidos
   quedan para revisar; no se adivinan datos. Todo el código de entrega permanece en Drive; al repo
   público va únicamente esta consigna, sin datos reales agregados.
9. **Git:** trabajo realizado en la rama `tarea/hg-mostrador-carga-automatica`, sin tocar `main`.
   Quedó sin commit: `git add` no pudo crear `index.lock` en el directorio Git del worktree por
   restricción del sandbox (`Operation not permitted`). No se intentó eludirla. La consigna queda
   como archivo nuevo sin seguimiento para que Claude la agregue y commitee al revisar.


### Segunda parte — agregado 6, 7 y 8 (21/12/2026)

10. **Punto 6, confirmaciones separadas:** `subida.html` muestra dos renglones por archivo,
    incluso en lotes: «Subido ✓ (archivo)» y «Cargado ✓ en Ventas: MOST-… · $ total · n productos»,
    o «Para revisar: motivo». Proformas y compras muestran su destino, sin afirmar que ya están
    cargadas. Los repetidos muestran el estado y tipo originales y aclaran que no se guardó otra copia.
    El nombre y el motivo se insertan como texto. `subida.gs` devuelve resultados individuales y
    conserva en el detalle de Comprobantes la factura, total y cantidad de renglones del PDF procesado.
    No cambié columnas ni rehice el lector, reparto, validaciones o candado de los puntos 1–5.
11. **Punto 7, control cruzado:** `hg_tablero_datos.gs` verifica en cada armado de datos que cada
    mostrador cargado tenga la misma factura, MOST y suma exacta en centavos; compara tanto
    `total_neto` como `ingresos_productos` y cantidad de renglones. Revisa también filas cargadas solas
    sin registro y recibidos de más de una hora, con fechas de Buenos Aires. El control recorre toda
    la historia antes de limitar la lista visible a 30 días/50 archivos. Detecta fuentes faltantes,
    errores de planilla, importes inválidos, registros duplicados y referencias antiguas incompletas.
    No corrige ni escribe ventas. Los registros antiguos que no conservan factura/total se señalan
    para conciliar contra el PDF, sin completar su referencia copiando los valores que se controlan.
12. **Punto 7, pantalla:** `pagina2.html` agrega en Recibidos la columna Estado con las marcas
    Subido / Cargado / Para revisar. En mostrador, Cargado sólo se marca si pasa el cruce. Los avisos
    rojos identifican comprobante y problema arriba de todas las secciones. Actualizar en Recibidos
    vuelve a cruzar y renueva sus avisos, conservando los avisos de otros controles. Se corrigieron
    los textos de Caja/Ventas que todavía indicaban carga manual del mostrador. La base de ambos
    archivos coincide byte por byte con `correcciones_126/`, la versión publicada 59 indicada.
13. **Punto 8 y preparación posterior:** sin mails, servicios de correo ni permisos OAuth nuevos.
    El espejo actual de ventas no trae factura/nota: dejé en `INSTALAR.md` cómo preparar
    `_mostrador_control`, espejo de sólo lectura de Ventas_mostrador que reutiliza `ID_DATOS` y la
    conexión IMPORTRANGE existente. El tablero no abre otra planilla mediante Apps Script.
    Si el espejo falta/falla, avisa en rojo; su demora de actualización también puede producir
    un aviso transitorio. **No creé ese espejo, no instalé nada, no abrí ni modifiqué planillas.**
14. **Pruebas con datos inventados:** pasaron `node prueba_backend.cjs` (383 comprobaciones de
    backend, 59 de impuestos y 19 grupos nuevos de `prueba_control_129.cjs`),
    `node prueba_mostrador_129.js` (18 grupos; se agregó una carga simulada completa que después
    pasa por el cruce y detecta un centavo alterado), `node prueba_subida.js` y
    `node prueba_confirmaciones_129.cjs`. Esta última comprueba los dos renglones, destinos,
    repetidos, lotes y nombres/motivos como texto. Sintaxis de los GS y JavaScript de ambas
    pantallas: OK. Sin dependencias nuevas. La copia recibida no tenía algunos apoyos de las
    pruebas: el backend los lee de 126 sin modificarlos, y se agregó la copia local de
    `prueba_impuestos.cjs` ajustando sólo su ruta a `hg_datos.gs`. Los JSON de caja y rentabilidad
    se regeneraron idénticos. La revisión 124 tiene el ajuste de ruta del apoyo faltante.
15. **Pantallas y entrega:** nueva `prueba_pantalla_129.py`, con los datos inventados generados en
    `control_prueba_129.json` y `confirmaciones_prueba_129.json`. Prepara pruebas a 390/768/1456 px,
    Normal/Grande, avisos globales, actualización y dos confirmaciones por archivo. Las tres pruebas
    Python (`prueba_pantalla.py`, `prueba_revision_124.py`, `prueba_pantalla_129.py`) tienen sintaxis
    validada, pero **Chromium no se ejecutó: las corre Claude**, según el pedido de Thomas.
    `INSTALAR.md` conserva los pasos de la primera parte y agrega la instalación posterior del
    tablero, limitaciones y huellas base → entrega final; su huella actual es `e607a36ff32bd5b2`
    (la huella anotada en el punto 7 de la primera parte es histórica).
    `subida_web.gs` permanece intacto. Falta la revisión visual y la validación del espejo/conversión
    real en Google antes de instalar. La consigna queda lista para revisión, en la misma rama
    `tarea/hg-mostrador-carga-automatica`. Sigue sin commit: el índice Git vive fuera de las raíces
    de escritura permitidas, con la misma restricción documentada en la primera parte.

### Tercera parte — corrección del lector, puntos 9 y 10 (21/12/2026)

16. **Punto 9, lectura directa:** reemplacé sólo `subMostTextoPdf_` y agregué sus apoyos en
    `correcciones_127/subida.gs`. Lee `getBlob().getBytes()`, normaliza los bytes con signo y
    descomprime Flate en JavaScript V8. Admite bloques almacenados, fijos y dinámicos; comprueba
    integridad y limita el tamaño descomprimido. No usa `Buffer`, `require` ni bibliotecas de Node
    en el archivo instalable. Eliminé todo uso del servicio avanzado de Drive: sin conversión,
    copias temporales, permisos ni servicios nuevos.
17. **Posiciones y alcance:** lee objetos desde el índice clásico y respeta el largo de los
    streams, las fuentes WinAnsi, cadenas escapadas/octales/hexadecimales y posiciones de texto.
    Reconstruye los renglones por altura y posición horizontal; separa los bloques del receptor,
    condición de venta, tabla y pie. Tolera pequeñas diferencias de altura entre título e importe
    y conserva la categoría del cliente cuando ocupa más de una línea. Se admite una página
    PDF 1.4 simple; cifrado, revisiones, objetos comprimidos, fuentes/operaciones no admitidas,
    ambigüedades o archivos dañados quedan `revisar` con motivo, antes de escribir ventas.
18. **Alcance respetado:** el resto de `subida.gs` quedó idéntico a la segunda parte, salvo el
    mensaje de fallo de lectura para conservar el motivo del lector y quitar la referencia al
    servicio de Drive. No rehice reparto, controles de negocio, candado, pendientes, confirmaciones
    ni tablero. `subida.html`, `subida_web.gs`, `hg_tablero_datos.gs`, `pagina2.html` y las otras
    pruebas previas conservan sus huellas.
19. **Pruebas guardadas inventadas:** actualicé `prueba_mostrador_129.js`, retirando la simulación
    de la conversión y agregando un recorrido completo PDF → carga → cruce, con duplicado,
    desconocido y archivos rechazados sin escrituras parciales. Nueva `prueba_pdf_129.cjs`:
    genera sus PDF en memoria; prueba A de uno/tres productos, B, pie fuera de orden, bytes con
    signo, cliente envuelto, escapes y formatos no admitidos. Compara la descompresión contra
    Node con varios tipos y bloques, y prueba cortes, corrupción y límite de expansión. El lector
    corre en un contexto sin APIs de Node ni Google. Rendericé e inspeccioné un PDF inventado con
    PDFKit del sistema, sin instalar programas.
20. **Punto 10, comprobación local autorizada:** nueva `prueba_pdf_local_129.cjs`, que recibe la
    carpeta por parámetro, abre sólo los PDF en lectura e imprime sólo identificación, fecha y
    productos/importes. No contiene rutas de clientes ni resultados esperados; no copia los PDF,
    no guarda salidas y no llama a Google. Los cinco archivos autorizados coincidieron con lo
    pedido, incluidas fechas impresas, cantidades, SKU y reparto exacto de centavos. No hubo
    diferencias que forzar. Ningún dato real se agregó a pruebas, documentación ni archivos del repo.
    No se comprobó la existencia de SKU en la planilla: ese control de carga sigue intacto.
21. **Comprobaciones y entrega:** pasaron `node prueba_mostrador_129.js` (19 grupos más 7 grupos
    del lector), `node prueba_subida.js`, `node prueba_confirmaciones_129.cjs` y
    `node prueba_backend.cjs` (383 comprobaciones, 59 de impuestos y 19 grupos de control).
    Sintaxis de `subida.gs` y las pruebas modificadas/nuevas: OK. Los JSON regenerados conservaron
    sus huellas. `INSTALAR.md` tiene pasos vigentes sin servicio avanzado, alcance, comando local
    por parámetro y huellas base → entrega. No instalé nada en Google ni localmente, no creé
    activadores y no abrí ni modifiqué planillas. Falta únicamente la revisión e instalación
    posterior autorizada, con validación de la ejecución desplegada en Apps Script.
22. **Estado y Git:** lista para revisión, en el mismo worktree y rama
    `tarea/hg-mostrador-carga-automatica`. Sin commit: el índice Git del worktree sigue fuera de
    las raíces de escritura permitidas; no se intentó eludir esa restricción. Los archivos de
    código/prueba siguen en la carpeta de entrega de Drive. Al repo sólo va esta consigna.

Huellas SHA-256 (16 primeros) de esta tercera parte:

| Archivo | Entrega |
| --- | --- |
| `subida.gs` | `ded972c945363c0f` |
| `prueba_mostrador_129.js` | `0fc9a8b08809e652` |
| `prueba_pdf_129.cjs` | `a9181ea0ffa7d34b` |
| `prueba_pdf_local_129.cjs` | `5f51406e169891da` |
| `INSTALAR.md` | `7bc00f184800b86d` |

## Revisión
Claude, 21/12/2026: aprobada, instalada y publicada (subida versión 3, tablero versión 60). Pruebas locales y de pantalla OK.
La primera entrega (convertir el PDF con Drive) no andaba dentro de Google; se reemplazó por la lectura directa.
Probado en Google con facturas reales: lectura igual al papel y una carga completa de punta a punta.
Pendiente, pasa a la tarea 130: el corte de espera de 60 s del tablero.

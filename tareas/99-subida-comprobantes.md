# Tarea 99 — Botón "Cargar comprobante" en el tablero web, sin pedir permisos nuevos a nadie

Cliente: importador que vende por ML/Tiendanube (tablero web en Apps Script). Carpeta de trabajo con copias (en Drive, NO se commitea;
datos reales permitidos para leer, nunca en pruebas ni comentarios): `hg_tablero_datos.gs` (backend del tablero), `proformas.gs`
(lector de proformas del importador; mirá cómo arma `Bandeja/Proformas|Leidos|No pude leer`), `proformas_web.gs`, `pagina2_instalada.html`
(la página, v36), `control_comentarios.py`.

## El problema
El tablero corre COMO QUIEN ENTRA con `@OnlyCurrentDoc` (solo toca su planilla, HG Tablero). Si la página sube archivos a Drive, Google
pide permiso de Drive y TODOS (también los que solo miran) ven de nuevo el cartel de autorizar. No se puede agregar ningún permiso nuevo al
proyecto del tablero.

## La solución (hacela así)
1. **Proyecto nuevo e independiente "Subida de comprobantes"** (`subida.gs` + `subida.html`), publicado como web app que se EJECUTA COMO EL
   DUEÑO, acceso "cualquier persona con cuenta de Google". El que sube no autoriza nada.
2. **Vale firmado:** en el tablero, función nueva `webValeSubida()` (archivo nuevo `subida_web.gs` para el proyecto del tablero): primero
   `_wdVerificarAcceso_()` (si no tiene acceso, error con el mismo texto de `GF_SIN_PERMISO`); arma `{q: mail de quien entra
   (Session.getActiveUser), exp: ahora+15 min, n: nonce}`, lo firma con HMAC-SHA256 (`Utilities.computeHmacSha256Signature`) usando el
   secreto de la Propiedad de script `SUBIDA_SECRETO` y devuelve `url_subida + '?vale=' + base64url(payload) + '.' + base64url(firma)`.
   `url_subida` sale de la Propiedad `SUBIDA_URL`. Sin secreto o sin URL: mensaje claro "falta configurar la subida".
3. **La app de subida** verifica el vale (firma en tiempo constante, vencimiento, formato) en `doGet` y en cada llamada; si no sirve, página
   "El link venció: volvé al tablero y tocá Cargar comprobante". Formulario simple, apto iPad y celular (letra ≥18 px peso 600, botones ≥44 px,
   estilo finauto: fondo hueso #F4F1EA, texto #1a1a1a, acento bordó #7A1F2B), con:
   - tipo (obligatorio, botones grandes): **Proforma de compra** / **Factura de venta (mostrador)** / **Factura o gasto de la empresa**;
   - archivo (pdf, xls, xlsx, jpg, jpeg, png, heic; máx. 10 MB; se puede sacar foto con la cámara en celular: `accept` + `capture`);
   - nota opcional (máx. 200 caracteres).
   Sube con `google.script.run` (base64). El servidor revalida todo (extensión Y tipo MIME, tamaño, tipo permitido), calcula MD5: si el mismo
   archivo ya se subió, avisa "ya estaba cargado el DD/MM" y no lo guarda de nuevo.
4. **Dónde queda:** en la carpeta `Bandeja` al lado de HG Datos (igual que `proformas.gs`; crear si faltan): Proforma → `Bandeja/Proformas`
   (la toma el lector que ya existe, cada 10 min, sin tocar `proformas.gs`); Venta mostrador → `Bandeja/Ventas mostrador`; Compra/gasto →
   `Bandeja/Compras y gastos`. Nombre: `AAAA-MM-DD HHMM <tipo> <nombre original saneado>`. El mail de quien subió va en la descripción del
   archivo y en el registro, nunca en el nombre.
5. **Registro:** solapa `Comprobantes` en HG Tablero (crear con encabezados): fecha_subida, tipo, archivo, link, md5, quien, nota, estado
   (`recibido`; para proforma `a_lector`), detalle. Escribir con candado, sin pisar; texto que empiece con = + - @ se guarda con apóstrofo.
6. **En la página (`pagina2_instalada.html`):** botón grande "Cargar comprobante" en Caja (arriba del bloque de proformas) y en Ventas.
   Al tocar: `google.script.run.webValeSubida()` y abre el link en pestaña nueva (`window.open` dentro del gesto del usuario: abrí la pestaña
   en blanco antes de la llamada y después le ponés la URL, para que Safari de iPad no la bloquee). En Caja, bloque "Comprobantes recibidos"
   (`webComprobantes()` en `subida_web.gs`, lee la solapa `Comprobantes`, últimos 30 días): ventas de mostrador y compras quedan como
   "Recibido, se carga a mano por ahora", con link; proformas remiten a "Proformas por confirmar". Escapar todo con `esc`. En datos de
   prueba (`esDemo`) mostrar ejemplos inventados. Respetar las dos hojas de estilo (Normal/Grande) y el selector de letra. No romper nada.
7. `instalarSubida()` en `subida.gs`: genera `SUBIDA_SECRETO` aleatorio si falta y lo muestra UNA vez en el registro de ejecución, para
   copiarlo a mano en las Propiedades del tablero (documentá los pasos en `INSTALAR.md`, en criollo y cortos).

## Pruebas (obligatorias, en la carpeta)
`prueba_subida.js` (node, servicios de Google simulados): vale bueno, vencido, firma alterada, sin secreto; archivo repetido; extensión o MIME
no permitidos; >10 MB; nota con `=`; cada tipo cae en su carpeta y en el registro. `control_comentarios.py pagina2_instalada.html` limpio.
Comentarios en criollo explicando qué y por qué (el dueño no programa). Al terminar: resumen de 10 líneas, permisos que pide el proyecto nuevo
y qué hay que hacer a mano para instalar.

## Qué hice (Claude, 27/11/2026; Codex sin cupo)
Archivos en la carpeta de trabajo del cliente (no van al repo): `subida.gs` + `subida.html` (app nueva, corre como el dueño), `subida_web.gs`
(tablero: `webValeSubida`, `webComprobantes`) y la página con el bloque "Comprobantes" en Caja y el botón en Ventas. Cambio respecto de la
consigna: el vale NO lleva el mail de quien entra (`Session.getActiveUser` sumaría un permiso para todos); quien sube escribe su nombre.
Además de la extensión y el tipo MIME, se controla cómo empieza el archivo por dentro. La proforma en PDF o en foto va a "Proformas a mano".
`prueba_subida.js` OK; `control_comentarios` limpio; la página probada con datos de prueba (sin scroll lateral). Falta: instalar con Thomas.

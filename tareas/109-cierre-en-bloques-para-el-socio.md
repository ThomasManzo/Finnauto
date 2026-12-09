# Tarea 109 — Cierre en bloques para el socio: orden nuevo, foto y stock arriba, gastos mensuales, control claro
Estado: lista para revisión
Rama: tarea/cierre-en-bloques

## Objetivo
El socio que lee el cierre es un señor grande, muy exigente, que no lee letra chica. Le encantó la lámina "Resumen
ejecutivo" (números separados en bloques, grandes y claros). Dijo que la información y el formato están muy bien, y pidió
estos ajustes. **Todas las láminas del Cierre tienen que leerse como el resumen ejecutivo**: pocos cuadros, números
grandes, texto corto, color solo en lo importante. **Nada se pisa con nada y nada se desborda**, en pantalla, en tablet,
en celular y en el impreso/PDF.

Hay una maqueta aprobada en espíritu (números inventados) en Drive:
`Clientes/<cliente>/04 Sistema/Web/maqueta_cierre_vivanco.html`. Mirarla primero: es la referencia de estilo
(cuadros con borde, número grande que se achica según el ancho del cuadro con `cqi`, rojo/verde/bordó, chips).
La ruta exacta de la carpeta del cliente está en `docs/mapa_de_chats.md` (no va al repo).

## Contexto
- Versión publicada: Tablero Final v47. Base en Drive `04 Sistema/Scripts/correcciones_110/` (su `pagina2.html` =
  la de `correcciones_109` + el bloque de estilo `css-tarjetas-110`, que agrega `aplicar_110.py`). Las fuentes del Cierre
  (`cierre_pagina/cierre.js`, `cierre.css`, `imprimir_todo.js`, `impresion.css`, armadores `armar_pagina_cierre.py`,
  `aplicar_stock_108.py`) están en `correcciones_109/`. Leer los `INSTALAR.md` de 109 y 110 y las consignas 106-108.
- Las láminas se arman en `ciLaminas(d)` / `ciLaminasDetalle` y el orden está en `tableroCierre` y `presentacionCierre`
  (lista `orden`). Ambas vistas (Tablero y Presentación) usan el orden nuevo. "Imprimir todo" y "Descargar PDF" usan la
  Presentación y el resumen de papel de la tarea 108: tienen que seguir funcionando y sin desbordes.
- No correr `armarDetalleCierre` ni ningún armador de hojas. No tocar datos.

## Resultado esperado

### 1. Orden nuevo de las láminas (las dos vistas)
1. Resumen ejecutivo (igual que hoy).
2. **La foto: si cerramos hoy** (sube; hoy está en el medio).
3. **Stock** (cuadro por producto, ver punto 3) y después Stock por ubicación.
4. Importaciones (mercadería en camino).
5. Ventas: mes a mes, provincias, producto estrella, ranking.
6. Caja: cuánto entró y dónde está la plata.
7. **Gastos mensuales** (reemplaza a "En qué se fue la plata", ver punto 4). Los movimientos uno por uno desplegables
   siguen disponibles en la vista Tablero.
8. Resultado (cascada, mercadería, gastos del mes).
9. Para revisar y Rotación.
10. **Control de saldos** (baja; ver punto 5).
11. Para decidir.
12. **Para cerrar del todo** (lo "a confirmar"), última.

### 2. La foto
Tres cuadros grandes: "Lo que vale la empresa", "Lo que pusieron los socios" y **"Si cerramos hoy"** (diferencia en USD y
%; rojo si es pérdida, verde si es ganancia; es el número destacado con borde bordó). Debajo, dos cuadros: "Contra el
mes pasado" (de X % a Y %; verde si mejoró, rojo si empeoró, con los puntos de diferencia) y "Dónde está el valor"
(mercadería, en camino, caja, créditos a favor, deudas: en una o dos líneas). Título = la frase con el número
("Si cerramos hoy, perdemos USD …" / "…, ganamos USD …").

### 3. Stock (Cierre y también la solapa Stock)
- Arriba, tres cuadros: **Stock a costo** (total + unidades, destacado), **Para reponer** (cantidad de productos; rojo si
  hay) y **Parados** (cantidad).
- Debajo, **un cuadro/tabla por producto ordenado de mayor a menor stock en plata**: Producto, Stock a costo, Unidades,
  Días de stock, y un chip (reponer = rojo, parado = gris, bien = verde). Máximo 10 renglones + "Resto (N productos)" con
  su total; **los productos sin stock van al final** en un renglón gris "Sin stock (N productos)".
- Días de stock en el Cierre: unidades al cierre ÷ venta diaria del período (vendidas del período ÷ días del período).
  Si no se vendió nada: "no se vende" (cuenta como parado si tiene stock). Reponer = menos de 45 días; parado = más de
  365 días o sin ventas. Dejar esos dos umbrales como constantes con comentario.
- En la solapa Stock: el bloque "Dónde está la plata del stock" (barras) se reemplaza por esta misma tabla (con los días
  de la ventana elegida, 30 por defecto). La lista "Días de stock" de abajo **queda como está** (de menor a mayor: lo
  pidió el encargado y no se cambia).

### 4. Gastos mensuales (reemplaza "En qué se fue la plata")
Lo que cuesta mantener la empresa en el mes, a partir de las **salidas de caja por categoría** que ya calcula el Cierre
(sin los pases entre cuentas). Agrupar categorías en bloques con una tabla de correspondencia **en el código, comentada y
fácil de editar** (una categoría que no esté en la tabla va a "Otros gastos"):
- **Gastos fijos**: Personal y honorarios, Contadora, Suscripciones, Alquiler, Servicios, Sueldos, Honorarios.
- **Publicidad**: Publicidad.
- **Mercado Libre y envíos**: Comisiones, Factura de Mercado Libre, Reintegros de envíos, Reclamos y devoluciones ML,
  Logística, Flex, Envíos.
- **Impuestos**: Impuestos.
- **Otros gastos**: lo que no esté en ninguna lista (Tarjeta empresa, Compras con MP, etc.). Solo se muestra si hay.
- **Aparte, cuadro gris punteado**: "Compras de mercadería e importación" = Importación y fletes + Proveedores, con la
  bajada "No es gasto del mes: se convierte en stock". Y si hay salidas a Socios, otro cuadro gris "Retiros de socios".
Arriba, el título "El mes costó $ X" (suma de los bloques de gasto, sin los cuadros aparte). Cada bloque: número grande
y la lista corta de qué incluye. El de mayor importe va destacado. Si el Cierre ya tiene los datos del período anterior,
agregar un cuadro "Contra el mes anterior" (+/− %; rojo si subió, verde si bajó, y qué bloque se movió más); si no los
tiene, **no inventarlo**: omitir el cuadro y anotarlo en "Qué hice".

### 5. Control de saldos, más claro
Una fila por cuenta (Galicia, Mercado Pago) y una de total: **Saldo inicial + Entró − Salió = Saldo final** y
"¿Coincide con el banco?" (chip verde "Sí, al centavo" o rojo con la diferencia). Título: "Los saldos cierran al centavo"
o "Revisar: los saldos no cierran por $ X". Pases entre cuentas aclarados en una línea al pie. Usar los datos que ya
trae el control; si falta alguno, mostrar "sin dato", nunca un número inventado.

### 6. Formato de todas las láminas (vista Presentación, impreso y PDF)
- Estilo del resumen ejecutivo y de la maqueta: cuadros con borde, número grande que **se ajusta al ancho de su cuadro**
  (como `css-tarjetas-110`: `container-type:inline-size` + `font-size:min(Npx, Mcqi)`), títulos cortos.
- Letra mínima en Presentación: 18 px en pantalla y 12 pt en papel. Las notas largas (`ci-nota` y similares) no se ven en
  Presentación ni en papel: quedan en la vista Tablero.
- Color solo en lo importante: verde = bien, rojo = pérdida o alerta, borde bordó = el número que hay que leer sí o sí
  (uno por lámina). Todo lo demás en negro/gris.
- El resto de las láminas (Importaciones, Ventas, Caja, Resultado, Rotación, Para decidir, Para cerrar del todo) se pasan
  al mismo estilo de cuadros sin cambiar su contenido.

## Archivos permitidos
- Drive: carpeta nueva `04 Sistema/Scripts/correcciones_111/` (copia de lo necesario de 109 y 110; no pisar esas
  carpetas). Fuentes del Cierre, armadores, `pagina2.html` regenerada completa, pruebas, capturas e `INSTALAR.md`.
  `cierre_web.gs` solo si hace falta un dato que no llega a la página (decirlo y mostrar el diff; no tocar la lectura de
  las hojas `_ci_det_*`).
- Repo: solo esta consigna ("Qué hice").
- Si tocás el script principal de `pagina2.html` fuera del Cierre (solapa Stock), dejar el diff en `pagina_fuera_cierre.diff`.

## Comprobaciones
- Pruebas con datos inventados (node + Playwright): orden de las 12 láminas en las dos vistas; foto/stock/gastos/control
  con los cuadros y colores pedidos; stock ordenado por plata con sin stock al final; gastos agrupados según la tabla
  (y "Otros" para una categoría desconocida); control con una cuenta que no cierra.
- **Ningún desborde ni superposición**: en todas las láminas, a 1920, 1440, 1280, 1100, 768 y 390 px, con letra normal y
  grande, en pesos y dólares, comprobar por código que ningún texto se sale de su cuadro ni se pisa con otro (rectángulos
  que se cruzan) y que no hay scroll horizontal. Lo mismo en el impreso A4 apaisado y en el PDF de "Descargar PDF".
  Probar el peor caso con montos largos (ej. "−USD 1.444.418", "$ 9.581.234.567").
- Las pruebas 102-108 y 110 siguen pasando (actualizar solo lo que cambie por esta consigna, y decirlo).
- Capturas: Presentación completa a 1280 y A4 (foto, stock, gastos, control) para que las revise Claude.
- `INSTALAR.md` con huellas SHA-256 (16). No instalar ni publicar nada en Google. Nada de datos reales en el repo
  (es público): ni montos ni nombres del cliente. Comentarios en criollo. Al terminar, "Qué hice" al final de esta
  consigna, commiteada en tu rama (sin merge ni push).

## Qué hice

- Trabajé en este worktree, rama `tarea/cierre-en-bloques`. Leí AGENTS, CLAUDE, el circuito de tareas,
  las consignas 106–108, los INSTALAR de las bases y la maqueta de referencia.
- Entrega en Drive: `04 Sistema/Scripts/correcciones_111/`. Las carpetas 109 y 110 quedaron intactas.
  En el repo solo cambia esta consigna; código, datos inventados, capturas y PDF quedan en la carpeta autorizada.
- Regeneré `pagina2.html` completa desde la publicada 110. Cambié `cierre_pagina/cierre.js` e `imprimir_todo.js`;
  agregué `bloques_111.js`, `bloques_111.css`, `stock_111.js` y el armador `armar_111.py`.
  Las fuentes originales de estilos/armadores se conservan como referencia; el armador vigente está indicado en INSTALAR.
- Implementé un orden común para las dos vistas, foto con diferencia USD/% y evolución, Stock con diez + Resto,
  faltantes separados y Sin stock al final, gastos agrupados con correspondencia editable y control por cuenta/total.
  Los umbrales de Stock son constantes comentadas: reponer menos de 45 días, parado más de 365 o sin ventas.
- Stock usa la ventana elegida (30 por defecto). Conservé la lista operativa Días de stock, su orden y sus controles.
  Retiré las tarjetas antiguas que duplicaban unidades/reposición/parados; En camino sigue disponible.
  Los movimientos de caja y el detalle del resultado siguen desplegables en Tablero.
- No hay desglose anterior de salidas por categoría en el contrato actual: omití la comparación de Gastos mensuales
  contra el mes anterior. No comparé contra un total que incluye compras y retiros. Quedó explicado en INSTALAR.
- El control reconstruye entradas/salidas por cuenta solo cuando cantidad y suma del detalle coinciden con la fuente;
  si falta información, muestra «sin dato». Incluye pases por cuenta para cerrar la ecuación y aclara su compensación.
  No cambié ningún servidor: `cierre_web.gs`, `hg_tablero.gs` y `hg_datos.gs` son idénticos a la base instalada.
- Las láminas usan cuadros y números adaptados al ancho, con piso de 18 px en Presentación y 12 pt en papel.
  Las notas largas quedan en Tablero. En A4, las tablas que no entran continúan con título y columnas repetidos,
  sin cortar filas ni achicar la letra. Se conserva el armado común de impresión/descarga y la recuperación de la vista.
- Sí hay cambios fuera del Cierre: Stock, impresión nativa del Cierre, estilos de papel y paginador.
  Diff completo contra la 110 en `pagina_fuera_cierre.diff`. INSTALAR incluye reconstrucción y huellas SHA-256 (16).
- Pasaron 19 pruebas: Node 102, 103, 104, 106, 107 y 111; comprobantes; servidor PDF histórico con dobles;
  Playwright 104–108 y 110; integridad; y las nuevas verificaciones de bloques, papel extremo y descarga real.
  La muestra ampliada revisa 600 láminas a 1920/1440/1280/1100/768/390 px, pesos/USD y letra normal/grande,
  midiendo rectángulos de texto, cruces, contención, scroll horizontal y tamaño mínimo, también con montos largos.
  La prueba 110 revisa otras 504 tarjetas. Sin desbordes ni superposiciones detectados en esos casos.
- A4 verificado en ambas monedas y tamaños de letra. Descargas reales de la muestra ampliada: 44 páginas cada una,
  10,05 MB en pesos y 10,06 MB en USD, abiertas y revisadas con sus páginas renderizadas.
  Se verificaron bytes idénticos al enlace de descarga, límite de tamaño, errores y recuperación.
- La muestra heredada conserva sus 50 productos y 150 movimientos: 77 páginas sin resumir → 40 en esta entrega
  (la 109 tenía 35). El aumento responde al piso nuevo de 12 pt y a continuaciones legibles; está documentado.
  Capturas de Presentación completa a 1280 y A4 de foto/stock/gastos/control, pruebas y resultados quedan en Drive.
- Adapté pruebas anteriores solo por los cambios pedidos: orden/final de 107; armador de integridad;
  cantidad de hojas calculada y renglones Sin stock/Sin dato de 108; reducción sin exigir la mitad por el piso tipográfico.
  La prueba del guardado en Drive lee su copia histórica, retirada de la instalación antes de esta tarea.
  El detalle de cada adaptación está en INSTALAR.
- Sin dependencias nuevas, datos reales en el repo, armadores de hojas, instalación, publicación, merge ni push.
  Falta la revisión humana en una implementación de prueba y la impresora física; no se probaron dispositivos físicos.
  Entrega lista para revisión, sin dudas de alcance abiertas.

### Tercera pasada

- Completada el 09/12/2026 en esta misma rama, `tarea/cierre-en-bloques`. Trabajé en Drive,
  `04 Sistema/Scripts/correcciones_113/`, copia de la 111. Las carpetas 111 y 112 quedaron intactas.
- Unifiqué el plazo de reposición de Stock y Para decidir: toma el ajuste elegido en Stock o, sin ajuste,
  `datos.config.plazo_reposicion_dias` (respaldo de 150 días). Eliminé el umbral fijo de 45 días.
  Los cuadros de Stock se actualizan también al cambiar ese plazo; se conserva el orden operativo por días.
- Parado ahora significa stock positivo sin ventas en la ventana elegida. Más de 365 días con ventas es
  «mucho stock», amarillo. Apliqué la regla en el Cierre, las fichas, el filtro y el papel de Stock;
  también corregí el importe llamado «stock parado» en Rotación/Para decidir, que antes incluía productos vendidos.
- Unifiqué Publicidad y el anterior grupo de Mercado Libre/envíos en «Mercado Libre: publicidad y cargos».
  Se ocultan los bloques de importe cero, incluidos compras y retiros; los faltantes siguen informándose.
  No agregué comparación mensual sin el desglose anterior, que sigue ausente en el contrato del servidor.
- El aviso «saldo informado … difiere del extracto» queda solo en Tablero. La Presentación, el impreso y el PDF
  conservan el control del extracto y las diferencias reales, sin ese aviso contradictorio.
- Presentación sin centavos, con el formato corto solicitado, también en provincias, A confirmar y referencia
  de cambio. Mercadería y Gastos del mes usan cuadros de seis por lámina; los detalles de Tablero se conservan.
  En papel quedan diez más Resto y los totales de origen, con continuación por filas completas de cuadros.
- Incorporé la condición de continuación de la 112 en `imprimir_todo.js` y sus dos columnas de Empresa en
  `impresion.css`. Todo se incorpora desde las fuentes al regenerar `css-resumen-print`, sin retoques manuales.
- Fuentes modificadas: `cierre.js`, `bloques_111.js`, `bloques_111.css`, `stock_111.js`, `imprimir_todo.js`
  e `impresion.css`. Agregué `detalle_113.js` y `armar_113.py`; regeneré `pagina2.html` y el diff completo
  `pagina_fuera_cierre.diff`. Las órdenes antiguas de armado y verificación delegan a las nuevas.
  Los tres servidores `.gs` siguen idénticos a la 111; no se tocó la lectura de `_ci_det_*`.
- **22 de 22 pruebas OK** con `verificar_113.py`: Node, comprobantes, integridad, visuales heredadas,
  regresión de impresión 112, casos nuevos 113, papel extremo y descargas reales. La geometría revisó
  672 láminas en los seis anchos pedidos, ambas monedas y tamaños de letra, más las 504 tarjetas de la 110.
  Sin desbordes ni cruces detectados; piso de 18 px en pantalla y 12 pt en A4, también con montos largos.
- Pruebas nuevas: plazos configurados y ajustados, límites de estados, cero ventas y falta de datos,
  amarillo y cambio de ventana, agrupación ML/publicidad, bloques en cero, aviso solo en Tablero y cuadros
  sin centavos. Empresa pasó 32 combinaciones con 6/20/40/80 renglones, sin perder filas.
- Adapté las expectativas de Node 111 por las reglas nuevas; visual 106 cuenta cuadros en vez de filas;
  funcional 108 comprueba por separado la suma original de Resto y su monto abreviado, con tolerancia
  mínima de coma flotante. Integridad usa el armador nuevo; bloques y PDF amplían la evidencia.
  Las restantes adaptaciones heredadas y sus motivos están detallados en `INSTALAR.md`.
- Muestra heredada: 77 → 42 hojas (111: 40); el aumento corresponde a los nuevos cuadros y continuaciones.
  Muestra ampliada: 47 hojas; con 40 renglones en Empresa, los PDF reales tienen 49 páginas cada uno,
  11.311.110 bytes en pesos y 11.437.715 en USD. Se verificaron A4, descarga idéntica al enlace,
  límite de tamaño, errores y recuperación. Revisé capturas y páginas renderizadas.
- Capturas a 1280 de todas las partes de Stock, Gastos mensuales, Control, Mercadería y Gastos del mes,
  además de Foto y Presentación completa; A4, PDF y contactos en la carpeta 113. `INSTALAR.md` incluye
  reconstrucción, alcance, resultados y huellas SHA-256 (16); manifest completo en `huellas_113.sha256`.
  Huella de `pagina2.html`: `b84ef5ee21bf962a`.
- Sin dependencias nuevas, datos reales en el repo, armadores de hojas, instalación ni publicación.
  Solo se modifica esta consigna en git. Quedan para la revisión posterior Google y la impresora física;
  no quedan dudas de alcance abiertas. Commit en esta rama, sin merge ni push.

## Revisión
Claude, 07/12/2026 — primera revisión: la estructura, el orden, los colores y las pruebas están bien. Corregir (segunda
pasada, misma carpeta `correcciones_111`, mismas comprobaciones y huellas):
1. **Números de los cuadros más grandes**, como la maqueta: el número principal de cada cuadro tiene que ser lo más
   grande de la lámina después del título (referencia: `min(60px, 12.5cqi)` en cuadros de 3 columnas y `min(44px, 13cqi)`
   en los de 4). Hoy salen de ~26 px en Foto, Stock y Gastos: se ven como texto, no como bloque.
2. **Montos cortos en los cuadros**, sin centavos: en pesos usar el formato corto del Cierre (ej. "$ 70,7 M", "$ 560 mil"
   si es menos de un millón, el mismo criterio que usa el resumen ejecutivo); en dólares "USD 557.736" sin decimales.
   Vale para títulos ("El mes costó $ 3,1 M") y cuadros. En tablas (stock, control) también sin centavos.
3. **Gastos mensuales**: en cada bloque, debajo del número, listar **solo las categorías que tuvieron movimientos**, con su
   monto corto (ej. "Personal y honorarios $ 9,2 M · Contadora $ 0,8 M"), no la lista de todas las posibles.
4. Singular/plural: "1 producto", "1 día".
5. Control de saldos: la nota del pie en una sola idea corta: "Los pases entre Galicia y Mercado Pago no son ingreso ni gasto."
6. Volver a mandar capturas a 1280 y A4 de foto, stock, gastos y control. Ningún desborde (las pruebas siguen igual).

Claude, 07/12/2026 — segunda pasada: Codex aplicó los puntos 1-5 y se quedó sin cupo antes de cerrar. Claude completó
`ciDiferenciaControl` (declarada como función para que la prueba la vea), regeneró con `armar_111.py` y corrió
`verificar_111.py`: 19 de 19 OK. Capturas revisadas (foto, stock, gastos, control en pantalla y A4). Para instalar en
la implementación de prueba y que la revise Thomas; publicar solo con su OK.

Claude, 09/12/2026 — tercera pasada (OK de Thomas). Revisado en la implementación de prueba con datos reales: hay
contradicciones entre láminas. Trabajar en carpeta nueva `04 Sistema/Scripts/correcciones_113/` (copia de
`correcciones_111`; no pisar 111 ni 112). **Incluir el arreglo de impresión de `correcciones_112`** (ya publicado en v48):
en `imprimir_todo.js` la condición `if(!n.matches('.lamina')&&!n.querySelector(':scope>.ledger-row'))throw` y la regla de
dos columnas que `aplicar_112.py` agrega al `<style id="css-resumen-print">`; que el armador lo deje en las fuentes, no a mano.
1. **Un solo criterio para "reponer"**: la tabla de Stock y la decisión "Reponer …" de "Para decidir" usan el mismo umbral:
   el plazo de reposición que ya usa el tablero para esa decisión (buscar de dónde sale; hoy da 150 días). Sacar
   `CI_REPONER_DIAS=45`. Un producto con menos días de stock que ese plazo es "reponer" en los dos lados.
2. **"Parado" solo si no se vendió nada** en la ventana elegida (y tiene stock). Lo que tiene stock para más de 365 días
   pero sí se vendió pasa a **"mucho stock"**, en amarillo (no rojo). Mismo criterio en la solapa Stock.
3. **Gastos mensuales: publicidad y Mercado Libre juntos.** La publicidad de ML se paga dentro de la "Factura de Mercado
   Libre", así que el cuadro "Publicidad" sale $0 y choca con el Resultado. Un solo bloque **"Mercado Libre: publicidad y
   cargos"** con la Factura de ML y la publicidad. Además, **no mostrar ningún bloque que dé $0**.
4. **Control de saldos**: en la vista Presentación (y en el impreso/PDF) no mostrar la línea roja "saldo informado … difiere
   del extracto" debajo de una tabla que dice "Sí, al centavo". Esa línea queda solo en la vista Tablero.
5. **Sin centavos en ninguna lámina** de la Presentación: provincias, mercadería (los más vendidos) y gastos del mes con el
   formato corto de la segunda pasada. Y **mercadería y gastos del mes en formato bloque** (cuadros con número grande y
   pocas líneas debajo, como Foto/Stock/Gastos), no tablas densas. En la vista Tablero pueden seguir las tablas.
Mismas comprobaciones de la consigna (desbordes, superposición, A4, PDF, montos largos), `verificar_*` actualizado con
pruebas nuevas para 1-5 (incluida una foto con 40 renglones en Empresa que se imprime), capturas a 1280 y A4 de stock,
gastos, control, mercadería y gastos del mes, e `INSTALAR.md` con huellas. No instalar ni publicar.

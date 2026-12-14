# Tarea 112 — Stock: fechas y pagos de los contenedores en camino, editables desde el tablero web
Estado: terminada (instalada y publicada, versión 53, 14/12/2026)
Rama: tarea/contenedores-editables

## Objetivo
En el tablero web del cliente importador, en **Stock → contenedores en camino**, los socios tienen que poder
**cargar y cambiar** sin entrar a ninguna planilla:
1. **Fecha de salida** del contenedor (dato nuevo: hoy no existe).
2. **Llegada estimada.**
3. **Los pagos que faltan** de cada contenedor: fecha prevista, importe, moneda, quién paga (empresa/socios) y nota.
   Poder **agregar** un pago, **cambiarlo**, **borrarlo** y **marcarlo como pagado** (con la fecha real).

Es la base del cashflow que viene después (tarea aparte): con esto se proyecta cuándo sale la plata.
Lo lee un socio de casi 80 años, en iPad y teléfono: letra grande, pocos campos por pantalla, botones grandes,
lenguaje simple ("¿Cuándo sale?", "¿Cuándo llega?", "Falta pagar").

## Contexto
- Hay dos planillas de Google: **Datos** (la fuente; sus "cargas" tienen ayuda en fila 1, encabezados en fila 2,
  datos desde la fila 3) y **Tablero** (espejos de Datos con IMPORTRANGE + el backend del tablero web).
- El tablero web es un Apps Script **ligado a Tablero**, con `@OnlyCurrentDoc` y "ejecutar como el usuario que
  accede". **No se puede quitar `@OnlyCurrentDoc` ni cambiar ese modo** (pediría un permiso nuevo y más amplio a
  cada usuario). Por eso la web **no puede escribir en Datos**: ya pasó con los gastos futuros, que se guardan en la
  solapa `Gastos_futuros` de Tablero (ver `hg_tablero_datos.gs`, funciones de gastos futuros: lock, verificación de
  acceso, validación, refresco de la caché). **Copiar ese patrón.**
- El **importador** de Datos (`hg_datos.gs`, otro proyecto, corre como el dueño cada 30 min con `importarLoNuevo`)
  ya abre Tablero con `SpreadsheetApp.openById(ID_HG_TABLERO)`: tiene permiso para leer y escribir las dos.
- Diseño decidido (Claude, 14/12/2026):
  - La web guarda cada cambio en una solapa **nueva de Tablero**, `Cambios_contenedores` (una fila por cambio:
    id, cuándo, quién, contenedor, tipo de cambio, valores, estado `pendiente`/`aplicado`/`rechazado`, motivo).
  - La web **muestra el cambio al instante** (superpone los cambios pendientes sobre lo que viene de Datos), para que
    la persona vea que quedó guardado, con una marca chica "se pasa a la planilla en unos minutos".
  - El importador, en cada corrida, **aplica los pendientes a Datos** y los marca `aplicado` (o `rechazado` con
    motivo, por ej. el contenedor ya no existe). Datos sigue siendo la única fuente.
- Solapas de Datos que se tocan (buscar columnas **siempre por nombre**, nunca por posición):
  - `Contenedores`: contenedor, proveedor, fecha_pedido, llegada_estimada, llegada_real, estado, fob_usd, notas.
    **Agregar la columna `fecha_salida`** (después de `fecha_pedido`). Hoy el tablero lee `Contenedores` por posición
    en `hg_tablero_datos.gs` (≈ línea 280, `getRange(2,1,nc,10)` sobre el espejo de Tablero): revisar que una columna
    nueva en Datos no corra nada (el espejo trae columnas elegidas por nombre: ver `_espejos_` y la lista de espejos
    en `hg_tablero.gs`). Si hace falta sumar `fecha_salida` al espejo, anotarlo: **los armadores de solapas los corre
    Claude, no la tarea**.
  - `Contenedor_pagos`: fecha, contenedor, concepto, moneda, importe, dolar, pagado_por, notas, estado
    (`pagado`/`previsto`; vacío = pagado) y al final una columna calculada "en pesos". **Agregar una columna `id`**
    (antes de la calculada) para poder editar un pago sin ambigüedad. Ver `agregarEstadoPagos`: hacer una función
    parecida, de una sola vez, que agregue las dos columnas y ponga id a las filas existentes.
- En "en camino" entran los contenedores que no están `nacionalizado` ni `planeado` y no tienen llegada real.
  Se editan solo esos. Los pagos editables son los `previsto` (los `pagado` se ven, no se tocan).
- Los socios que pueden cargar son los **editores de Tablero** (como con gastos futuros). Si quien entra no es editor,
  ver todo igual y mostrar un aviso claro en vez de los botones.

## Archivos permitidos
Todo en la carpeta de Drive que te pasa Claude al lanzarte (Scripts del cliente). **Carpeta nueva `correcciones_117/`**:
- `aplicar_117.py`: arma `pagina2.html` a partir de `correcciones_116/pagina2.html` (exigir su huella SHA-256 16
  `5fe8bc23bee0525b`). **Inserciones por ancla** (no reescribir la página entera): otra tarea en paralelo (113,
  calculadora de precosteo) también parte de la 116 y después se combinan las dos.
- `contenedores_web.gs` (archivo nuevo del proyecto del Tablero) y, si hace falta, cambios en copias de
  `hg_tablero_datos.gs` y `hg_tablero.gs` (copiarlas a la carpeta 117 y editar ahí; nunca las de Scripts/).
- Copia de `hg_datos.gs` con: columnas nuevas (función de una vez), y aplicar cambios pendientes dentro de
  `importarLoNuevo` (que no la frene si falla: registrar y seguir).
- Pruebas, capturas e `INSTALAR.md` (qué archivo va en qué lugar, huellas antes/después, qué función corre Claude una
  vez y en qué orden, y si aparece algún permiso nuevo de Google: **no debería**; si aparece, frenar y anotarlo).
- Repo: solo esta consigna ("Qué hice").

## Resultado esperado
1. En Stock, cada contenedor en camino muestra: nombre, proveedor, sale, llega, unidades, **falta pagar** (suma de
   previstos, por moneda) y un botón **"Cambiar fechas y pagos"** que abre un panel (no una ventana chica) con:
   - Fechas de salida y llegada (selector de fecha nativo, formato dd/mm/aaaa en pantalla).
   - Lista de pagos previstos: fecha · importe · moneda · quién paga · nota, con **Cambiar**, **Ya se pagó** (pide la
     fecha real, por defecto hoy) y **Borrar** (con confirmación). Botón **Agregar pago**.
   - Guardar / Cancelar. Mensajes de error en criollo ("Falta la fecha", "El importe tiene que ser un número").
2. Al guardar: escribe en `Cambios_contenedores`, refresca la caché del tablero y la vista muestra el valor nuevo.
3. El importador aplica a Datos: fechas en `Contenedores`; pagos nuevos/cambiados/borrados (borrar = quitar la fila;
   anotarlo en el registro del importador) y "ya se pagó" = estado `pagado` + fecha real en `Contenedor_pagos`.
   Idempotente: correrlo dos veces no duplica nada.
4. La "foto" y el stock **no cambian de lógica**: los previstos se siguen ignorando en la foto; un pago marcado
   pagado pasa a contar como pagado, igual que si se hubiera cargado a mano.
5. Datos para el futuro cashflow: `webDatos` devuelve, por contenedor en camino, `fecha_salida`, `llegada_estimada` y
   la lista de pagos previstos (con los cambios pendientes ya superpuestos).

## Comprobaciones
- Pruebas con **datos inventados** (contenedores "2026-12 bicis prueba", proveedor "Proveedor X", importes redondos):
  - Backend en node (podés usar el node de `/Applications/ChatGPT.app/Contents/Resources/cua_node/bin/node`) con
    planillas simuladas: alta/cambio/borrado/pagado → fila en `Cambios_contenedores` → el importador lo aplica a Datos
    → segunda corrida no hace nada. Contenedor inexistente → `rechazado` con motivo. Columnas en otro orden → igual anda.
  - Página con Playwright (`/Users/thomasmanzo/Documents/Finnauto/.venv/bin/python`): abrir panel, agregar, cambiar,
    marcar pagado, borrar, cancelar; usuario sin permiso de edición ve el aviso. Sin desbordes ni superposiciones a
    390, 768, 1024, 1180, 1456 px, letra Grande y Normal, pantalla táctil; capturas a 390 y 1024.
  - Lo que ya pasaba sigue pasando: `correcciones_116/prueba_dispositivos_116.py` (adaptada a la 117 si hace falta).
- No instalar ni publicar nada. No correr nada contra las planillas reales. Comentarios en criollo.
- Nada de datos reales en el repo. Al terminar, "Qué hice" al final de esta consigna, commiteado en tu rama.

## Qué hice
(Codex se quedó sin cupo antes de escribir esta sección; el detalle completo está en `INSTALAR.md` de la carpeta
`correcciones_117` en Drive. Lo resume Claude.) Entregó página armada por anclas desde la 116, `contenedores_web.gs`
nuevo, cambios chicos en el backend del tablero (lectura de Contenedores por encabezado, cambios pendientes superpuestos)
y en el importador (columnas `fecha_salida` e `id`, aplicar la cola en cada corrida). 16 pruebas de backend y 10
combinaciones de pantalla pasan; regresión de dispositivos sin problemas.

## Revisión
- 14/12/2026 (Claude): pruebas corridas de nuevo, todas pasan. Encabezados que usa el backend verificados contra el
  armador de la solapa Contenedores de Tablero. Ojo: en `INSTALAR.md` la huella de `hg_datos.gs` quedó vieja
  (vale la de `resultado_armado.txt`). Combinada con la 113 en `correcciones_119` (`combinar_119.py`), pruebas de las dos
  tareas y regresión de dispositivos pasan sobre la página combinada. Falta: OK de Thomas para instalar y publicar.

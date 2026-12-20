# 122 — Tablero HG: Rentabilidad vuelve al resultado de siempre (con llave para cambiar de criterio)
Estado: aprobada y publicada (17/12/2026)

## Contexto
Tablero web de Horizon (Apps Script). Publicado hoy: versión 57. Inicio, Cierre y Simulador muestran el
resultado del mes con la cuenta de siempre (ventas como vienen, sin restar impuestos). La pestaña
**Rentabilidad** (tarea 116) muestra otro número: sin IVA y restando impuestos. Los socios todavía no
decidieron qué criterio quieren ver, así que por ahora **Rentabilidad tiene que mostrar el mismo
resultado que el resto del tablero** (la cuenta de siempre). El cálculo nuevo no se borra: queda detrás
de una llave para volver a prenderlo sin tocar código cuando decidan.

Trabajar sobre una carpeta nueva **`correcciones_126/`** en Drive
(`Clientes/Horizon Global/04 Sistema/Scripts/`), copia exacta de **`correcciones_124/`** (lo publicado,
versión 57; NO partir de la 125, que es la tarea 121 y no se publica). No tocar `hg_datos.instalado.gs`,
ningún proyecto de Apps Script ni planillas (lo instala Claude). Nada de datos reales en este archivo ni
en commits. Ningún permiso nuevo de Google.

## Qué hacer
1. **Llave** en la lista de parámetros de impuestos (`_impuestos_parametros`, la que lee `_riTasas_`):
   un renglón nuevo `rentabilidad_sin_iva` con valor 0 o 1 (es número entre 0 y 1, así que pasa la
   validación actual). Si **falta o vale 0** → criterio de siempre. Si vale **1** → lo de la 116 tal cual
   está hoy. No agregarla a la lista de tasas obligatorias.
2. **Criterio de siempre (llave en 0)**: `d.rentabilidad` sale de `_riCalcular_` con todas las tasas en
   0 y sin movimientos bancarios (es exactamente la cuenta del "control cero", que ya coincide con la
   cuenta anterior). Resultado y % de cada mes = los de Inicio/Cierre para ese mes, al peso.
   El control cero se sigue corriendo igual.
3. **Pantalla de Rentabilidad con llave en 0**: que no diga "sin IVA" en ningún lado (títulos de
   columnas, tarjeta de arriba, cascada, gastos fijos). Sin la leyenda/marcas de provisorio-definitivo
   (D/P/S) ni el bloque "Impuestos del mes". Textos en criollo, por ejemplo "Venta", "Cargos", "Neto",
   "Fijos". Con llave en 1, la pantalla queda exactamente como hoy.
4. El panel "IVA a favor de la empresa" (donde esté) no cambia con la llave.
5. Nada más del tablero cambia (Inicio, Cierre, Simulador, Caja, etc. ya usan la cuenta de siempre).

## Cómo
- Prueba nueva `prueba_rentabilidad_122.cjs` (o `.py`) con datos inventados: llave ausente y en 0 →
  resultado de Rentabilidad = cuenta anterior al peso, en todos los meses; llave en 1 → igual que hoy
  (mismo resultado que la versión 124 al peso); llave con valor raro (2, texto) → error claro.
- Pasar las pruebas existentes: `prueba_backend.cjs`, `prueba_impuestos.cjs`, `prueba_pantalla.py`,
  `prueba_dispositivos_116.py`, `prueba_menu_123.py`, `prueba_rentabilidad_pantalla.py`,
  `prueba_revision_124.py` (ajustar solo lo que dependa de la llave, y decirlo). Capturas en
  `correcciones_126/capturas` (escritorio y 390 px) de Rentabilidad con llave en 0 y en 1.
- `correcciones_126/INSTALAR.md`: tabla de archivos cambiados con huellas SHA-256 (16 primeros),
  base 124 → entrega 126, y el renglón a agregar en la planilla. Completar "Qué hice" en esta consigna,
  punto por punto.

## Qué hice

Trabajé en la copia `correcciones_126/` de Drive, comparada contra `correcciones_124/`,
en la rama `tarea/tablero-hg-rentabilidad-criterio-viejo`. El código y la evidencia quedan en Drive;
para versionar dejé únicamente esta consigna, sin datos reales.

1. **Llave:** `_riTasas_` admite `rentabilidad_sin_iva` como parámetro opcional. Ausente/0 usa
   la cuenta de siempre; 1 activa la cuenta fiscal. Rechaza otros valores y duplicados con un
   error claro. `hg_datos.gs` agrega la fila en 0 en la lista del preparador y conserva un valor
   elegido previamente. No la sumé a las tasas obligatorias ni ejecuté el preparador en Google.
2. **Cálculo:** en `hg_tablero_datos.gs`, Rentabilidad usa `_riCalcular_` con tasas cero y sin
   bancos al estar apagada la llave. Los históricos conservan el resultado anterior ya cargado:
   no se les inventa un desglose ni se los deja sin resultado por no poder quitar IVA.
   El control cero conserva su cálculo y comparaciones. En 1, salida fiscal idéntica a 124.
3. **Pantalla:** `pagina2.html` adapta tarjeta, columnas, cascada y detalle de fijos. Con llave
   ausente/0 no muestra “sin IVA”, leyenda/marcas D/P/S ni el bloque de impuestos; también se
   retiran su columna y escalón. Con llave 1, el HTML generado coincide con 124.
4. **IVA a favor:** cálculo y panel sin cambios; comparados entre criterios y contra la base.
5. **Resto del tablero:** no modifiqué las fuentes de Inicio/Cierre ni las otras secciones.
   El HTML fuera de Rentabilidad coincide con 124. `hg_tablero.gs`, `proformas_web.gs` y
   `hg_datos.instalado.gs` quedaron idénticos a la base, verificados por contenido y SHA-256.
6. **Pruebas de cálculo:** `node prueba_backend.cjs` aprobó 383 comprobaciones de backend y
   59 de impuestos; `node prueba_impuestos.cjs` aprobó sus 59 comprobaciones por separado.
   La prueba nueva `prueba_rentabilidad_122.cjs` aprobó 91 comprobaciones con cinco meses
   inventados, incluyendo historia, pérdida, venta cero, dólares distintos y datos faltantes.
   Verificó resultado y porcentaje contra la cuenta anterior con llave ausente/0, salida fiscal
   completa contra 124 con llave 1, errores, control cero y HTML generado.
   Los ocho bloques ejecutables de JavaScript de la página compilan correctamente.
7. **Ajuste de pruebas existentes:** sólo adapté `prueba_impuestos.cjs`: muestra fiscal con
   llave en 1, sin apagarla cuando la prueba pone las tasas en cero, y comprobación del valor
   inicial del preparador. `rentabilidad_prueba.json` se regeneró con datos inventados y llave 1.
   Las cinco pruebas Python existentes no se modificaron.
8. **Pruebas visuales y capturas pendientes:** intenté `prueba_pantalla.py`,
   `prueba_dispositivos_116.py`, `prueba_menu_123.py`, `prueba_rentabilidad_pantalla.py`,
   `prueba_revision_124.py` y la nueva `prueba_rentabilidad_122.py`. Todas se frenan antes de
   abrir la página: Chromium no puede registrar `MachPortRendezvousServer` por el sandbox
   (`Permission denied (1100)`). Los logs están en `correcciones_126/capturas/`.
   No las doy por aprobadas ni presento las capturas heredadas de 124 como nuevas.
   La prueba nueva está preparada para verificar ambos criterios, A4 e IVA a favor y sacar
   las cuatro capturas pedidas (1456 y 390 px, llaves 0 y 1), cuando se ejecute fuera del sandbox.
9. **Entrega:** reescribí `correcciones_126/INSTALAR.md` con la tabla de archivos cambiados y
   huellas SHA-256 (16 caracteres), base 124 → entrega 126, instrucciones para agregar la fila
   y aclaración de que el número 1 se ve como 100 % si la celda tiene formato porcentaje.
   Sólo se prevé reemplazar backend y HTML del tablero después de la revisión; no hace falta
   instalar el preparador de `hg_datos.gs`. No instalé dependencias, no agregué permisos,
   no abrí Apps Script ni modifiqué planillas. Pendiente: ejecutar y revisar la evidencia visual.

10. **Commit bloqueado:** intenté `git add` y el commit pedido en esta rama. Git no pudo
    crear `index.lock` dentro de `.git/worktrees/finauto-tarea-122/` del repositorio principal:
    `Operation not permitted`. Esa carpeta queda fuera de las raíces habilitadas del sandbox.
    No se creó ningún commit. La consigna quedó guardada en este worktree, lista para agregar
    y commitear desde un entorno con acceso al índice, según la alternativa de `tareas/LEEME.md`.

## Revisión
17/12/2026 (Claude): corridas fuera del sandbox las pruebas de pantalla que Codex no pudo ejecutar. Instalado en /dev con
las huellas verificadas: con la llave apagada, Rentabilidad muestra el mismo resultado que Inicio. Publicado como versión 59
con el OK de Thomas, y /exec verificado. Reemplaza a la versión 58 (tarea 121), que queda sin publicar hasta que los
socios elijan el criterio.

# Tarea 133 — Plataforma: bajadas propias con reintentos (dólar y Galicia)
Estado: lista para revisión
Rama: tarea/plataforma-bajadas-dolar-galicia

## Objetivo
Hasta hoy la plataforma copia los CSV que deja la Mac. Con esta tarea empieza a cargar por su cuenta dos fuentes que no necesitan permisos
nuevos: **el dólar** (oficial, MEP y blue) y **lo que ya bajó el bot de Galicia**. Si algo falla, reintenta sola más tarde, sin perder lo
último bueno, y queda registrado. También deja la base común que después usan Mercado Libre, Mercado Pago y Tiendanube.

## Contexto
- Primera parte de B1 (conectores) y de B2 (reintentos). Leer `plataforma/LEEME.md`, `datos/MAPEO.md`, `datos/integridad.py`,
  `datos/adaptadores/csv_ecommerce.py`, `datos/estado_bajadas.py`, `datos/verificacion.py`, `ingestas/dolar.py`, `ingestas/galicia_datos.py`,
  `ingestas/mercado_datos.py` y la consigna 126.
- **Se reusa `ingestas/` tal cual, sin modificarla**: es lo que usan hoy los clientes. `dolar.bajar`, `dolar.bajar_tipos` y `galicia_datos.leer`
  ya se pueden importar con el entorno de `plataforma/` y sin `keyring`. Las tres leen el CSV anterior de una carpeta y devuelven la
  historia completa, sin escribir nada.
- Todo dato entra por `importar_archivo`: así se guarda el original, el historial y el freno por bajas, y `verificar_integridad` sigue
  sirviendo. **No hay un segundo camino para escribir datos.**
- El bot de Galicia no cambia y nadie más entra al banco. La plataforma solo **lee** la carpeta donde el bot deja sus archivos.
- Nada queda programado en esta tarea: se corre a mano. Instalar la corrida automática lleva el OK de Thomas.

## Archivos permitidos
Solo dentro de `plataforma/` y la sección "Qué hice" de esta consigna. Nada de `ingestas/`, `lector/`, `nucleo/`, `bots/` ni `clientes/`.

## Resultado esperado

### 1. Conectores (`datos/conectores/`)
- Un contrato simple y común: un conector recibe la carpeta de trabajo, el período y su configuración, y devuelve los archivos listos (nombre y
  contenido) y un resumen con la misma forma que `control.json` (`ok`, `filas`, `desde`, `hasta`, `motivo`). **No toca la base.**
- Conectores: `dolar`, `dolar_tipos` y `galicia` (este deja dos archivos: movimientos y saldo).
- Antes de llamar a `ingestas/`, se arma una carpeta temporal privada (permisos 700) con el último original **publicado bien** de cada archivo
  de ese cliente, así la historia continúa. Se borra siempre al terminar, también si falla. Sin original anterior: ver punto 5.
- **Período:** el dólar cierra **ayer** (hora de Buenos Aires), como hoy en `mercado_datos.py`, y arranca en la misma fecha que use ese
  archivo. Galicia replica lo que hace hoy `galicia_datos.leer`, incluidos los archivos del día.
- **Éxito:** si el resumen de `ingestas/` dice `ok=False`, es un fallo: no se publica, queda lo último bueno, se registra el motivo y se
  reintenta. Si el período ya estaba completo antes de consultar y la respuesta es válida, la corrida es una repetida exitosa. Si faltaban
  cotizaciones y no se incorporó ninguna, es fallo: devolver solo la historia anterior no cuenta como bajada.
- **Historia confiable:** antes de usar un original como historia, comprobar que respalda **todos** los datos vigentes de ese archivo en la base
  (una carga buena puede haber conservado filas que no venían en el CSV). Si no los respalda, la fuente se frena y pide una importación completa.
- El CSV se genera igual que en `mercado_datos.py` (mismas columnas y mismo orden). Si el contenido es idéntico al anterior, no se guarda otro
  original y la corrida queda como repetida.
- Galicia toma la carpeta, la cuenta y el prefijo de `galicia_datos.configuracion`. Si un archivo del banco no se puede leer, no se publica
  ninguno de los dos.
- **Repetidos legítimos:** `galicia_datos.leer` descarta movimientos idénticos (misma fecha, concepto, referencia, importe y saldo), pero la
  plataforma los admite como filas distintas. El conector tiene que conservar las repeticiones legítimas, tanto del historial anterior como de
  cada Excel nuevo, **sin multiplicarlas** cuando dos descargas se superponen (por fecha, una fila idéntica cuenta tantas veces como el máximo
  que aparezca en una sola fuente, no la suma). Si no puede garantizarlo, falla sin publicar. Prueba con dos movimientos idénticos en un Excel
  y con dos descargas superpuestas.
- **Cuenta correcta:** `galicia_datos.leer` toma el saldo de la primera empresa del archivo de saldos sin mirar la cuenta. El conector solo acepta
  archivos de una empresa y de la cuenta configurada; con otra cuenta, o si no se puede saber, falla sin publicar.
- **Dos pasos separados:** un proceso aparte baja y prepara los archivos, sin conexión a la base. El proceso principal controla el tiempo, publica
  y registra el resultado.

### 2. Estado de cada bajada
- Modelo `Bajada` (cliente + fuente, único): activa, último intento, último éxito, fallos seguidos, próximo intento y motivo del último
  fallo. Nace **inactiva**: se prende a mano, por cliente y por fuente. Sumarlo a la tabla de reglas de `acceso.py` como "solo consola".
- El resultado actualiza la misma fila de control que usa el panel `/estado/` (`Corrida` con `es_control=True`), con `origen: plataforma` en el
  detalle. **Desde que la fuente está activa en la plataforma, `importar_control` no pisa esa fila** con lo que diga el `control.json` de la Mac:
  si no, una bajada propia rota se vería en verde. Al desactivarla, vuelve a mandar el `control.json`, y mientras no llegue uno nuevo de la
  Mac el panel lo muestra en amarillo ("pausada en la plataforma"), no el último estado de la plataforma como si fuera actual.
- **Mientras una fuente está activa, `importar_csv` saltea sus CSV y su control** (avisándolo en la salida). La única excepción es la
  confirmación manual de bajas, limitada a esa fuente.

### 3. `correr_bajadas --cliente CODIGO`
- Corre las fuentes activas a las que les toca. Opciones: `--fuente` (una sola) y `--ahora` (ignora la espera). Pensado para llamarse cada
  pocos minutos: si no toca nada, termina enseguida y sin error.
- **Éxito:** no vuelve a correr hasta el día siguiente, desde las 07:30. **Fallo:** reintenta a los 5, 15 y 45 minutos, y después cada 2 horas.
  Los tiempos van como constantes con nombre. Un éxito pone los fallos en cero.
- Una fuente rota no frena a las otras. El código de salida es 1 si alguna falló.
- El pedido a internet y la lectura de archivos van **fuera de toda transacción**: no se bloquea al cliente mientras se espera. Recién con los
  archivos listos se publica.
- Los dos archivos de Galicia se publican juntos: o entran los dos o ninguno. `importar_archivo` devuelve el fallo en lugar de lanzar un
  error, así que no alcanza con una transacción alrededor: si cualquiera de los dos falla, se revierten los cambios de datos de **ambos** y quedan
  guardados los dos originales y las dos corridas como fallidas, con cero altas, cambios y bajas. Prueba: falla el segundo después de validar el
  primero.
- **Dos corridas a la vez** de la misma fuente y cliente: la segunda se retira sin hacer nada (candado de Postgres que se suelta solo si el
  proceso muere).
- **Una fuente colgada se corta a los 5 minutos**, cuenta como fallo y sigue la próxima. Drive para escritorio puede dejar una lectura trabada
  para siempre: el corte tiene que funcionar también en ese caso (proceso aparte que se pueda matar, sin conexión a la base).
- Si salta el freno por bajas, queda en fallo con ese motivo y **no se confirma solo**. Se confirma a mano **sobre el original rechazado**,
  identificado por su corrida (`bajada ... --confirmar-bajas CORRIDA`), sin volver a leer una carpeta que pudo cambiar. Solo se puede confirmar
  si no hubo otra publicación posterior de esa fuente. En Galicia se recuperan y publican juntos los dos originales del mismo intento,
  confirmando únicamente las bajas autorizadas.
- Salida en criollo, una línea por fuente. Los motivos nunca llevan importes, conceptos, rutas ni textos crudos de una excepción.

### 4. `bajada --cliente CODIGO --fuente FUENTE`
Una acción por vez: `--activar`, `--pausar`, `--reintentar` (borra la espera) o `--confirmar-bajas CORRIDA`. Sin acción, muestra el estado. Son los "botones" de Thomas hasta
que haya pantalla. Cada cambio queda en `RegistroAcceso`.

### 5. Primera vez
Si el cliente no tiene un original publicado de esa fuente, el dólar baja la historia completa del período. Galicia arma lo que haya en la carpeta
del bot. Si ya hay datos en la base pero ningún original que los respalde, **no corre**: avisa que primero hay que importar el CSV actual, para
no dar de baja historia que sí es buena.

### 6. `comparar_bajadas --cliente CODIGO --carpeta RUTA`
Compara lo que tiene la base con los CSV de la carpeta (los que usa el tablero de hoy), **sin escribir nada**. Solo los cuatro archivos de
esta tarea (`dolar.csv`, `dolar_tipos.csv`, `galicia_movimientos.csv`, `galicia_saldo.csv`), contando repeticiones y en las fechas que tienen
los dos lados: por archivo, cuántas filas coinciden, faltan, sobran o difieren y en qué fechas, sin importes. Devuelve 1 si algo no coincide en
esas fechas. Las fechas que un lado todavía no bajó se informan aparte y no dan error. Es el control diario que dice cuándo una fuente propia está lista.

### 7. Documentación
`plataforma/LEEME.md`: cómo prender una fuente, correrla, pausarla, ver por qué falló y comparar. `MAPEO.md`: los horarios y reintentos.

## Comprobaciones
- `check`, `makemigrations --check` y todas las pruebas en verde (las 120 de hoy siguen pasando). Migración hacia adelante y hacia atrás.
- Pruebas con datos inventados y **sin internet**: éxito; segunda corrida sin cambios; falla de red y cada escalón de espera (con reloj simulado);
  recuperación; respuesta inválida; fuente colgada de verdad (corta y sigue la otra); dos corridas simultáneas; Galicia con un archivo roto (no
  entra ninguno de los dos); Galicia que falla en el segundo archivo; movimientos idénticos; cuenta equivocada; resumen con `ok=False`; dólar
  sin días nuevos; original que no respalda la base; `importar_csv` que saltea una fuente activa; freno por bajas; primera vez con y sin datos; un cliente no toca al otro; fuente inactiva; control de la Mac que no
  pisa al de la plataforma y vuelve a mandar al desactivar; la carpeta temporal se borra también al fallar.
- `verificar_integridad` (común y `--completo`) en verde después de varias bajadas propias.
- `comparar_bajadas` detecta un importe cambiado, una fila de menos y una de más, y no deja rastro en la base.
- `git diff --check` limpio y sin datos reales en el diff.
- Codex no usa la base local ni archivos de clientes. La prueba con una **copia** de los datos del piloto, contra los CSV reales, la hace Claude.

## Fuera de alcance
Mercado Libre, Mercado Pago y Tiendanube (tareas siguientes), avisos por mail o celular, pantallas con botones, la corrida programada y todo lo
del servidor. En el servidor no hay Drive para escritorio: de dónde sale ahí la carpeta de Galicia se decide en B5.

## Qué hice

- Agregué `datos/conectores/` para dólar oficial, tipos de dólar y Galicia. La preparación corre en un proceso aparte sin Django ni conexión a la base; recibe la historia publicada en un temporal con permisos 700. El principal corta la espera, mata al hijo y borra el temporal también ante errores.
- Reutilicé las ingestas sin modificarlas. El dólar conserva el período de la bajada actual y rechaza una respuesta sin novedades si faltaba historia. Galicia trabaja sobre una copia privada, valida cuenta/empresa y procedencia de cada Excel, y conserva las repeticiones por máximo entre fuentes, respetando el orden y los tipos del historial.
- Incorporé `Bajada`, su migración reversible y su clasificación como sólo consola. Sumé `correr_bajadas`, `bajada` y `comparar_bajadas`: horarios, reintentos, candado de sesión, auditoría, controles del panel y confirmación sobre originales rechazados.
- Todo se publica por `importar_archivo`. Antes de continuar una historia se compara el original con todos los vigentes. Galicia publica ambos archivos juntos; si falla uno, se revierten ambos y se conservan dos originales y corridas fallidas con contadores de publicación en cero.
- La Mac no reemplaza CSV ni controles de fuentes activas. Pausar deja el panel amarillo hasta un control posterior de la Mac. La comparación cuenta repeticiones, informa fechas exclusivas aparte y no crea cuentas, originales, corridas ni historial.
- Actualicé `plataforma/LEEME.md` y `datos/MAPEO.md`. Agregué un ejecutor de comprobaciones con Postgres descartable que evita abrir la base habitual.

### Comprobaciones

- `plataforma/.venv/bin/python plataforma/datos/pruebas/entorno_temporal.py`: `check`, `makemigrations --check` y **147 pruebas correctas** (las 120 anteriores y 27 nuevas), con `FINAUTO_DEBUG=1` y un Postgres propio temporal. Tras el ajuste final del estado pausado y la prueba combinada de cuelgue/continuación, repetí las 27 pruebas nuevas, correctas.
- Migración 0012 de ida y vuelta comprobada por una prueba sobre base descartable; mantiene el cliente al retroceder. El conjunto anterior también conserva sus comprobaciones de migraciones e integridad.
- Pruebas sin internet y con archivos inventados: publicación y repetición, recuperación, escalones de espera con reloj fijo, respuesta inválida, resumen falso, ausencia de novedades, primera carga, historia incompleta o sin original, aislamiento, fuentes inactivas y espera pendiente.
- Galicia: proceso real de preparación, Excel roto, cuenta equivocada/desconocida, varias empresas, extracto sin referencia, repeticiones y superposición. Fallo del segundo archivo revierte el primero; las confirmaciones usan los originales, no releen la carpeta, no amplían el permiso al compañero y se rechazan después de otra publicación.
- Cuelgue real de un subproceso, terminado con un límite reducido para la prueba; la siguiente fuente continúa. Segunda conexión de Postgres no obtiene el candado y se retira. Verificado que la consulta externa está fuera de transacciones y que los temporales desaparecen también ante fallos.
- `verificar_integridad` mediante su función compartida, común y completo, correcto después de varias bajadas de dólar y Galicia. `comparar_bajadas` detecta un importe cambiado y repeticiones de más/de menos; no deja registros nuevos.
- `git diff --check` limpio. Sin paquetes nuevos, datos reales, lecturas de carpetas de clientes ni acceso a la base habitual. Apagué los Postgres que inicié; comprobado que no quedó ninguno de los temporales corriendo. Sin merge ni push.

### Correcciones tras la revisión

- Corregí los cuatro bloqueantes de Astra: Galicia exige correspondencia entre saldos y Excel en ambos sentidos; la historia y la comparación distinguen identificador de cuenta y moneda; se rechazan cuentas enmascaradas o ambiguas; la confirmación exige las marcas explícitas de archivo que originó el rechazo y freno por bajas. El motivo de los archivos que realmente fallaron llega a la salida y al panel, aunque falle el segundo.
- Agregué cinco regresiones para esos bloqueantes (la identidad de cuenta cubre también moneda y máscaras). Las ejecuté temporalmente contra los tres archivos de implementación de HEAD, sin los arreglos: las cinco fallaron por las aserciones esperadas, sin errores accidentales. Restauré los arreglos y las 36 pruebas de bajadas pasaron.
- Implementé las cuatro mejoras: espera desde el fin del fallo, captura de `csv.Error` sin cortar la comparación de los demás archivos, reactivación sin marca de pausa y con aviso amarillo de primera corrida pendiente, y manejo del cambio de año. Para este último, un Excel de un año anterior cuyo JSON fue reemplazado sólo se omite si todas sus filas, con sus repeticiones, ya están respaldadas por la historia confiable. Si no, se frena y pide importar historia completa: no se adivina la cuenta de un Excel sin comprobante.
- Fortalecí las tres pruebas observadas: cantidades distintas entre historia y los dos Excel, exigiendo el máximo en cada posición; confirmación que debe republicar un saldo distinto; excepciones específicas para respuesta inválida y Excel roto.
- `comparar_bajadas` muestra por archivo la cantidad de fechas comparadas y filas que coinciden, faltan, sobran o difieren; lista sólo fechas con diferencias, máximo 20 y “y N más”. Las fechas exclusivas se informan por cantidad aparte, sin provocar error ni llenar la consola. Agregué pruebas del límite, del resumen y de continuación ante un CSV inválido.
- Actualicé `plataforma/LEEME.md` y `datos/MAPEO.md`. Las corridas rechazadas antiguas sin las nuevas marcas no se pueden confirmar: requieren un nuevo intento, para no ampliar permisos por inferencia.
- Validación final: `plataforma/.venv/bin/python plataforma/datos/pruebas/entorno_temporal.py`: **156 pruebas correctas**, `check` sin problemas y `makemigrations --check` sin cambios. Incluye migración de ida y vuelta, integridad común/completa, concurrencia y corte de proceso colgado. Postgres descartable cerrado al terminar; pruebas con ejemplos inventados y sin internet. `git diff --check` limpio.
- Sólo modifiqué `plataforma/` y esta sección de la consigna. Sin tocar `ingestas/`, sin paquetes nuevos, datos reales ni base habitual. Commit en la rama de la tarea, sin merge ni push. El enlace local `plataforma/.venv`, que ya estaba sin versionar al comenzar, queda fuera del commit.

## Dudas

- Sin dependencias nuevas ni dudas bloqueantes de implementación. No hice la comparación con datos reales del piloto: queda para Claude sobre una copia, como pide la consigna.
- Galicia exige que `archivo_extracto` en los JSON del bot nombre cada Excel que se lee. Si el JSON sólo identifica un CSV previo a una conversión, no hay evidencia suficiente para atribuir ese Excel a la cuenta: se frena sin publicar. Hay que comprobar esta referencia en la revisión con la copia del piloto; no se modificó el bot ni se supuso una equivalencia de nombres.
- La confirmación autoriza sólo el archivo de la corrida elegida. Si ambos archivos de Galicia necesitan autorización por bajas, el intento sigue frenado; no se confirma el segundo implícitamente. Está documentado en el LEEME.

## Revisión
(La completan Claude y Astra.)

# Tarea 127 — Plataforma: ver el historial, sacar un original y comprobar la base contra los originales
Estado: aprobada y mergeada (21/12/2026)
Rama: tarea/plataforma-verificar-integridad

## Objetivo
La tarea 126 guarda todo lo que llegó y todo lo que cambió. Esta permite usarlo, con tres comandos de consola:
1. **`historial`**: qué cambió en un dato, cuándo, qué decía antes y qué dice ahora, y de qué archivo salió.
2. **`originales`**: lista los archivos guardados y extrae uno tal como llegó.
3. **`verificar_integridad`**: vuelve a armar los datos desde los originales, en un lugar aparte, y comprueba que den lo mismo que la base.

## Contexto
- Cierra el bloque B0 (integridad). Después vienen los conectores directos, que van a correr el control todos los días.
- Leer `plataforma/LEEME.md`, `plataforma/datos/MAPEO.md`, `datos/integridad.py`, `datos/models.py`, los dos adaptadores y la consigna 126.
- Los datos de antes de la 126 no tienen original ni corrida de alta. Cada CSV trae la historia ya bajada, así que el primer original de la
  126 respalda casi todo, pero puede quedar algo viejo sin respaldo. No es un error: se informa aparte.
- Los CSV de ventas pueden cambiar cada 30 minutos. En un año hay miles de originales, por eso la comprobación de todos los días no puede
  repetirlos todos.
- Los comandos los opera quien administra la base. No hay pantallas en esta tarea.

## Qué hacer

### 1. `historial --cliente CODIGO`
- Filtros opcionales, combinables: `--tipo` (venta, movimiento, etc.), `--registro` (el número interno; exige `--tipo`, porque cada tabla
  numera por su cuenta), `--buscar` (el número del origen exacto, donde la base lo conserva: venta de Mercado Libre o Tiendanube, ID de
  Mercado Pago, publicación; en mostrador no se guarda el comprobante y se aclara), `--fuente`, `--desde`, `--hasta` (fechas de Buenos Aires, incluidas) y `--limite`
  (50 por defecto; si hay más, lo dice).
- Del más nuevo al más viejo. Cada cambio en criollo: cuándo, qué dato, acción (cambio, baja, volvió), `campo: antes → después` y el
  original de donde salió (número y archivo). Los productos de una venta se muestran uno por renglón.
- Con `--registro` o `--buscar` suma la situación actual del dato: vigente o de baja, qué corrida lo creó y cuál lo cambió por última vez.
- Filtrar siempre por cliente. Pedir el registro de otro cliente da lo mismo que uno que no existe.

### 2. `originales --cliente CODIGO`
- Lista: número, archivo, primera vez, última corrida que lo usó y su resultado, tamaño y comienzo de la huella. Filtro `--fuente` y
  `--limite`. Al final, cuántos hay y cuánto ocupan comprimidos.
- `--extraer NUMERO --destino RUTA` escribe el archivo tal como llegó. Antes comprueba tamaño y SHA-256. El archivo queda con permisos 600.
  No pisa uno existente. Se niega a escribir dentro de un repositorio git, porque el repo es público y el archivo tiene datos privados.

### 3. `verificar_integridad --cliente CODIGO`
No modifica nada. Devuelve código 1 si algo no coincide. Toma el bloqueo del cliente **antes del primer control** y lo mantiene hasta el final:
las importaciones de ese cliente esperan, y los tres controles miran la misma foto. El LEEME lo aclara. Hace tres controles:

**a. Los originales están sanos.** Se descomprimen y coinciden con su tamaño y su SHA-256. En modo común, los que se van a repetir; con
`--completo`, todos.

**b. El historial cierra.**
- Para cada dato con historial, los cambios encadenan: el `antes` de uno es el `después` del anterior del mismo campo, y el último `después`
  es el valor actual (incluidos los productos y la baja). Incluye los datos de baja y sus productos (`todos`, no `objects`). Los valores se
  comparan con la misma forma con que se guardaron (`serializar()`), para que una fecha o un decimal no den un falso rojo.
- Un dato de baja tiene fecha de baja, corrida de baja y su última anotación de baja. Uno vigente no tiene fecha ni corrida de baja, aunque
  puede tener bajas viejas en el historial si se reactivó.

**c. La base sale de los originales.** Se vuelven a importar los originales en un cliente provisorio y se compara con los datos reales.
- **Dónde:** dentro de una transacción de la misma base que siempre se deshace. Así no hace falta crear otra base, que en el servidor puede
  no estar permitido, y un corte no deja nada. El cliente provisorio no se ve desde afuera. No tiene que quedar ninguna fila; los contadores
  internos de Postgres (secuencias) sí avanzan, y está bien.
- **Modo común** (sin opciones): la última corrida `ok` de cada unidad (archivo CSV, solapa o rango), en orden cronológico. Compara lo que
  esos originales cubren.
- **Modo `--completo`**: todas las corridas `ok` con original, en orden cronológico. Compara todo lo vigente, también lo que quedó fuera
  de la cobertura del último archivo. Avisa al empezar cuántas va a repetir.
- **Cómo se repite:** con los mismos adaptadores, sin copiar su lógica. Se pueden reordenar para repetir **una sola unidad desde los bytes
  guardados**; las importaciones comunes tienen que seguir dando exactamente lo mismo.
  - Una unidad que en su momento terminó `ok` no vuelve a pasar por el freno. En `publicar()` esa opción va **separada** de `confirmar`,
    porque confirmar además da de baja lo posterior. Cada unidad se repite con la confirmación que quedó guardada en su corrida.
  - Del Excel se repite solo la unidad `ok`, con su rango guardado, no el libro entero.
  - El orden es el de las corridas (inicio y, a igualdad, número). Una celda cubierta por dos rangos se compara una sola vez, contra la
    última carga `ok` que la cubrió.
  - `control.json` no se repite: solo entra en el control a.
- **Qué está cubierto:** se usa la misma `fecha()` de `integridad.py`, no otra regla. Contemplar: un CSV vacío confirmado (cubre todo), lo
  anterior al comienzo del archivo, lo posterior al final y una venta que cambió de fecha. En modo común, la cantidad de vigentes
  posteriores tiene que ser la que guardó la última corrida (`posteriores`): si no, es rojo, porque ahí no hay otra forma de ver un borrado.
- **Qué se compara:** el contenido de negocio, contando repetidos, con su cuenta y sus productos. En Galicia, también `orden_origen`, porque
  define cuál es el último saldo del día (`resumen_caja.py`). En el resto no se comparan la posición, los números internos, las corridas ni la clave que arma la plataforma (`clave`, y en mostrador `id_externo`; ahí sí `base_identidad`). El número
  del origen se compara siempre.
- **Resultado por tipo de dato y fuente:** cuántas coinciden, y tres casos separados:
  - **No coincide** (rojo): está en la base y no sale de los originales, o al revés, dentro de lo cubierto.
  - **Fuera de lo cubierto** (aviso, solo modo común): hay que mirarlo con `--completo`.
  - **Sin original que lo respalde** (aviso, solo `--completo`): primero se empareja por contenido y cantidad. De lo que sobra en la base,
    es aviso únicamente lo que no tiene corrida de alta **y** está fuera de todo lo que cubrieron los originales. Lo demás es rojo.
    Límite conocido, va en el LEEME: una fila agregada por SQL sin corrida de alta y fuera de lo cubierto es indistinguible de una vieja.
- Si no hay **ninguna unidad de negocio para repetir** (sin originales, o solo con cargas fallidas o `control.json`), lo dice y termina con
  código 1: no comprobó nada. Lo mismo si una fuente tiene datos vigentes pero ninguna corrida `ok` con original: esa fuente sale como
  "no se pudo comprobar", nunca como coincide.

**Salida:** un renglón por control y por fuente, y un cierre claro: "Todo coincide", "Coincide, con avisos" o "Hay diferencias". Ante una
diferencia, hasta 8 ejemplos por fuente con el tipo y el número interno, **sin valores ni nombres**, para poder pegarla en un chat. Los campos que
difieren se nombran solo si la correspondencia es segura (mismo número del origen y uno solo de cada lado). El detalle se ve con `historial`.

### 4. Documentación
`LEEME.md`: los tres comandos con ejemplos inventados, y qué hacer si la verificación da rojo (no
importar nada más y revisar; **no** recomendar volver a cargar un archivo viejo con confirmación, porque puede dar de baja datos posteriores válidos). `MAPEO.md`: qué campos se comparan.

### Fuera de alcance
Programar el control, avisos, pantallas, roles, cifrado, cuánto tiempo se conservan los originales y comparar contra el tablero.
Corregir datos solo: el comando informa, no arregla. No hace falta migración; si aparece una necesidad real, explicarla en "Dudas".

## Comprobaciones
Con `FINAUTO_DEBUG=1`, desde `plataforma/`.
1. `check`, `makemigrations --check` y `test` completo, sobre Postgres.
2. Pruebas nuevas, con datos inventados, para al menos:
   - después de altas, correcciones, bajas, reactivaciones y un tramo final conservado, los dos modos dan bien y no dejan rastro: las mismas
     filas en todas las tablas, incluidos clientes, corridas y originales, también si la comprobación se corta por un error;
   - un importe cambiado por SQL da rojo; una fila agregada o borrada por SQL da rojo; un producto de una venta cambiado por SQL da rojo.
     Postgres no deja borrar un registro con historial: probar el borrado sobre uno que no tenga;
   - un original con huella equivocada da rojo y no se extrae, y un historial que no encadena da rojo. Postgres no deja modificarlos: el
     caso malo se crea insertándolo;
   - dos movimientos idénticos: si se borra uno por SQL, da rojo;
   - borrar por SQL una fila posterior al final del último archivo da rojo en modo común;
   - en Galicia, cambiar por SQL el orden de dos movimientos del mismo día da rojo;
   - un cliente que solo tiene cargas fallidas y `control.json` termina con código 1;
   - un CSV vacío confirmado, una venta que cambió de fecha y un dato reactivado dan bien;
   - datos sin corrida de alta: fuera de los originales son aviso, y con otro valor son rojo;
   - una carga que falló no se repite; una que necesitó confirmación se repite bien; dos rangos que se pisan, también;
   - ninguno de los tres comandos muestra datos de otro cliente, y la salida de `verificar_integridad` no trae importes ni nombres;
   - `--extraer` devuelve los mismos bytes, no pisa y no escribe dentro de un repo.
3. Con los datos reales del piloto, en una **copia** de la base local en una carpeta propia con permisos 700 (no en la original
   `~/finauto-plataforma/pg/`). Las fuentes se copian antes y en Drive no se escribe nada:
   - migrar, importar dos veces y correr los dos modos: tienen que dar bien. Anotar cuánto tarda cada uno;
   - cambiar un importe por SQL en la copia: tiene que dar rojo y señalar ese registro;
   - si algo no coincide, no ajustar la comparación para que dé bien: explicar la causa en "Dudas".
4. `git diff main --stat` muestra solo `plataforma/` y esta consigna. No queda Postgres corriendo ni bases ni copias temporarias.

**El repo es público:** ni cantidades del piloto, ni montos, ni nombres en la consigna, el código o las pruebas.

## Qué hice

- Agregué `historial`, `originales` y `verificar_integridad`, siempre filtrados por cliente. El historial permite combinar filtros y muestra situación actual, corridas, cambios y productos. La extracción valida tamaño y SHA-256, crea con permisos 600 y rechaza archivos existentes y destinos dentro de git.
- La verificación bloquea al cliente antes del primer control, valida originales e historial y reconstruye una unidad por vez con los lectores existentes. El cliente provisorio vive en una transacción que se revierte siempre. `publicar()` ahora distingue omitir el freno de confirmar bajas; las cargas normales conservan su comportamiento.
- El modo común selecciona en Postgres la última corrida aprobada por unidad antes de traer sus originales. El completo repite todas, en orden. Se comparan contenidos y multiplicidad, cuenta, productos, orden de Galicia y cobertura de fechas o celdas, con control de posteriores y avisos para datos antiguos sin respaldo.
- La salida de verificación evita valores privados, limita ejemplos por fuente y solo nombra campos cuando hay una correspondencia única por número del origen. Agregué documentación de comandos, campos comparados y procedimiento ante rojo en LEEME y MAPEO. Sin dependencias nuevas ni migraciones.

### Comprobaciones y tiempos

- Sobre Postgres temporal, con `FINAUTO_DEBUG=1`: `check` correcto (0,37 s), `makemigrations --check` sin cambios (0,32 s), suite completa **89 pruebas** correctas (7,49 s del runner; 9,08 s del comando). Tras el último ajuste de salida, las **20 pruebas nuevas** volvieron a pasar (1,66 s del runner; 3,18 s del comando).
- Las pruebas nuevas cubren reconstrucción sin cambios en ninguna tabla, también ante excepción; bloqueo efectivo desde otra conexión; altas, correcciones, bajas, reactivación, vacíos confirmados, posteriores, fechas modificadas, rangos superpuestos y confirmaciones. Incluyen alteraciones SQL de importes, productos, orden, inserciones y borrados, multiplicidad, historial roto insertado, original inválido, aislamiento, búsqueda exacta, extracción y permisos. Las pruebas anteriores siguen pasando.
- Copié la base original apagada a una carpeta temporal propia con permisos 700. Copié previamente las fuentes y el Excel; tomé carpeta y rangos de las validaciones privadas. Migración correcta. Dos importaciones correctas (4,07 s y 3,60 s); la segunda sin altas, cambios, bajas ni rechazos. Ningún dato o cantidad del piloto se agregó a los archivos versionados.
- Sobre esa copia, ambos modos dieron bien. Medición final de los comandos de consola: **común 20,98 s; completo 28,51 s**, ambos con código 0. La alteración SQL de un importe devuelve código 1 e identifica el registro. Los tiempos son de esta Mac y esta copia, no una garantía de rendimiento en el servidor.
- La primera comprobación detectó una diferencia textual de huso horario en el historial. Se verificó que ambos valores representaban el mismo instante y se normalizó exclusivamente la comparación de campos de fecha/hora a UTC. Una prueba nueva reproduce el caso y comprueba también el encadenamiento de dos cambios. No se relajó la comparación del contenido de negocio.
- Apagué únicamente los dos Postgres iniciados para la tarea y borré todas las copias temporarias (bases, fuentes y resultados). Confirmé que la base original sigue apagada. No se escribió en Drive ni en la base original.
- `git diff --check` correcto. Cambios propios limitados a `plataforma/` y esta consigna. Sin merge ni push.

### Dudas

- No quedan dudas funcionales bloqueantes. Sigue el límite pedido: una inserción SQL sin corrida de alta y fuera de toda cobertura es indistinguible de una fila antigua; se documenta como aviso en modo completo.
- `main` avanzó con los commits de la tarea 117 después de crear esta rama. Por eso `git diff main --stat` incluye diferencias ajenas en ingestas, pruebas y aquella consigna. No modifiqué esos archivos ni incorporé esos commits: la comparación desde el ancestro común (`git diff main...HEAD --stat`) delimita los cambios propios. No hice merge ni rebase para alterar ese punto de partida.

## Revisión

**Claude y Astra (20/12/2026): aprobada. Thomas dio el OK; mergeada a main y subida a GitHub el 21/12/2026.**

Corregido en la revisión, cada cosa con una prueba que antes fallaba:
- Cambiar el nombre del banco en la cuenta daba un rojo falso.
- Con un archivo vacío aceptado, una fila metida por SQL pasaba como aviso. Ahora es rojo.
- El modo completo traía todos los originales a la memoria juntos. Ahora los lee de a uno.
- Si una unidad no se puede repetir, dice cuál es y qué clase de error, sin el detalle privado.
- `historial` y `originales` avisan si el cliente no existe. Los productos se leen en criollo.

**Primer control de Astra (20/12/2026): no mergear.** Tres bloqueantes y tres mejoras, todo corregido:
- La moneda de la cuenta vuelve a compararse: cambiarla cambia lo que valen los importes.
- El modo completo también controla la cantidad de filas posteriores al archivo.
- Los avisos de la biblioteca de Excel ya no llegan a la consola, porque traen el valor de la celda.
- Una baja anotada sin fecha es rojo; buscar dentro de un rango histórico ya no falla; la prueba de la venta que cambia de fecha comprueba que la
  carga entró de verdad.

Límite anotado en el LEEME: no se ve el borrado por SQL de una fila vieja sin original, anterior al comienzo de los archivos, o posterior al
final si después hubo otra importación.

**Segundo control de Astra (20/12/2026): se puede mergear.** Sin bloqueantes nuevos. Sus dos observaciones menores también quedaron tomadas.

Comprobado con una copia de los datos del piloto: los dos modos coinciden en todo y no dejan rastro. Cuatro alteraciones por SQL (un importe, un
movimiento borrado, las unidades de un producto y una cotización) dan rojo. Un original extraído es igual al archivo.

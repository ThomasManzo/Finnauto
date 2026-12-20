# Tarea 126 — Plataforma: integridad de los datos (originales, cargas completas, bajas e historial)
Estado: aprobada y mergeada (19/12/2026)
Rama: tarea/plataforma-integridad-datos

## Objetivo
Que se pueda confiar en la base sin mirar los archivos de origen. Cuatro cosas:
1. **Se guarda el original** de cada bajada, tal como llegó, para poder rehacer cualquier número.
2. **Se publica solo lo completo.** Si un archivo viene mal, no entra nada de ese archivo y queda lo último bueno.
3. **Lo que desaparece del origen deja de contar**, pero no se borra: queda marcado como baja.
4. **Cada cambio queda anotado**: qué dato, cuándo, qué decía antes y qué dice ahora.

El comando que rehace la base desde los originales y comprueba que da lo mismo va en la tarea 127. Esta tiene que guardar todo lo
que ese comando va a necesitar.

## Contexto
- Es el primer paso (B0) de la base sólida que pidió Thomas. Después vienen los conectores directos a la base, las bajadas
  a horario y las pantallas.
- La plataforma está en `plataforma/`. Leer `plataforma/LEEME.md`, `plataforma/datos/MAPEO.md`,
  `datos/adaptadores/csv_ecommerce.py` y `datos/adaptadores/cargas_excel.py`.
- Cómo es hoy, y qué cambia:
  - no se guarda el archivo de origen;
  - una fila inválida se saltea y el resto entra (`parcial`);
  - si una fila desaparece del origen, la copia vieja sigue sumando;
  - al actualizar una fila se pisa el valor anterior sin dejar rastro.
- Los CSV los arma `ingestas/mercado_datos.py` (leerlo, no tocarlo). Cada archivo trae la historia ya bajada más lo nuevo, y se escribe
  de una sola vez. Dos salvedades:
  - Galicia se reescribe aunque el bot haya fallado ese día. Conserva lo anterior, así que puede venir atrasado, pero no incompleto.
  - Liberaciones detecta huecos entre reportes, pero no si falta el **último**. Puede faltar el final del archivo.
- Juntos pesan unos 5 MB (menos de 1 MB comprimidos) y algunos cambian varias veces por día.
- Consigna revisada por Astra en dos vueltas (19/12/2026). De ahí salen las reglas de identidad, el freno y el dólar por cliente.
- **Regla de oro: no se toca nada de lo que usan los clientes.** Drive se abre solo para leer.
- **El repo es público**: pruebas y ejemplos con datos inventados. En "Qué hice" no van montos reales ni nombres de
  solapas reales.

## Archivos permitidos
Solo dentro de `plataforma/` y la sección "Qué hice" de esta consigna.

## Resultado esperado

### 1. Originales
- Modelo nuevo para el archivo original: cliente, fuente, huella SHA-256, tamaño, contenido comprimido y cuándo se vio por
  primera vez. Va **en la base**, así entra en las mismas copias de seguridad y no depende del disco del servidor.
- El mismo contenido del mismo cliente y fuente se guarda una sola vez. Cada `Corrida` de importación apunta al original que usó.
- El archivo **se lee una sola vez** a memoria. La huella, lo guardado y lo importado salen de esos mismos bytes. Si Drive lo
  cambia en el medio, no se mezclan dos versiones.
- El original se guarda **también cuando la carga falla**, para poder investigar.
- El Excel de cargas se guarda entero una vez, y lo comparten las corridas de sus solapas. Los parámetros de la carga (los
  `--rango-mostrador`) se guardan en la corrida, porque sin ellos no se puede rehacer.
- `control.json` también se guarda.

### 2. Solo cargas completas
- La unidad es el archivo (CSV) o la solapa/rango (Excel). Si **una** fila o grupo se rechaza, no se publica nada de esa
  unidad: ni altas, ni cambios, ni bajas. Queda lo último bueno.
- La corrida queda en `fallo`, con cuántas filas se rechazaron y los números de registro de ejemplo, como hoy. En una carga que no se
  publicó, nuevas, actualizadas, repetidas y bajas van en cero.
- Una unidad que falla no frena a las otras.
- `parcial` deja de usarse en corridas nuevas. Las viejas se siguen mostrando bien en el panel.
- `control.json` es un informe de estado y no plata. Sigue como hoy: cada fuente por separado.
- **Una fila legítima no puede trabar la fuente.** Antes de activar el rechazo total, comparar campo por campo lo que las ingestas pueden
  escribir con lo que el adaptador exige, y aceptar lo que sea válido. Caso conocido: en `mp_liberaciones.csv` los intereses pueden venir
  sin `id` (ejemplo en `tests/test_mp_saldo.py`). Dejar en MAPEO.md la lista de campos opcionales.

### 3. Identidad y bajas
**Identidad**
- Venta, saldo, publicidad diaria y dólar ya tienen una clave propia del origen. Siguen igual.
- Movimientos de Galicia y de Mercado Pago, liberaciones, Flex, publicidad mensual y mostrador usan hoy el **número de aparición**. Eso
  falla si el origen cambia el orden o saca el primero de dos parecidos: el segundo pisa al primero. Se reemplaza por este emparejado,
  dentro de cada grupo con la misma base de clave:
  1. primero se emparejan vigentes y filas del archivo con **contenido idéntico**, respetando cuántos hay de cada uno;
  2. después, las filas que quedan se emparejan con **bajas de contenido idéntico**, que se reactivan en vez de duplicarse;
  3. es una **corrección** solo si la base de clave incluye un identificador del origen (ID de Mercado Pago, comprobante, o período con
     proveedor o plataforma) y en todo el grupo hay un único vigente y una única fila del archivo. Movimientos de Galicia no tiene
     identificador, así que nunca entra acá;
  4. en cualquier otro caso no se adivina: lo viejo es baja y lo nuevo es alta.
- La posición en el archivo no define la identidad. En liberaciones tampoco el saldo intermedio: Mercado Pago lo cambia al reordenar
  movimientos del mismo segundo. Si el resto es igual, es el mismo registro con el saldo corregido.
- Para los rangos de mostrador histórico la identidad sigue siendo la celda. Los rangos se identifican por solapa y coordenadas, no por su
  lugar en el comando. Una celda cubierta por dos rangos cuenta una sola vez.

**Bajas**
- Los datos que vienen de un archivo suman una marca de baja: desde cuándo y por qué corrida. Aplica a movimientos, saldos, ventas,
  publicidad diaria, liberaciones, Flex, publicidad mensual y cotizaciones.
- En una carga completa, lo vigente de ese cliente y esa fuente que no vino queda de baja:
  - **CSV**: solo dentro de lo que el archivo cubre, **de su fecha más vieja a su fecha más nueva**, las dos incluidas. La fecha que manda
    es la que usa la bajada para recortar: en `mp_movimientos.csv`, la de liquidación, o la de transacción si falta.
  - **Lo vigente posterior a la fecha más nueva del archivo** no se da de baja, porque puede faltar el último tramo. Lo demás se publica,
    la corrida queda `ok` con un aviso y la cantidad, y el panel muestra la fuente en amarillo. Se arregla solo cuando llega un archivo que
    cubre esos días, o con `--confirmar-bajas`.
  - **Solapas del Excel**: toda la solapa. **Rangos históricos**: solo las celdas del rango.
- **Lo dado de baja no entra en ningún cálculo, panel ni consulta**, tampoco los productos de una venta dada de baja. Tiene que ser el
  comportamiento por defecto del modelo. Las bajas se ven solo si se piden a propósito. Las cargas sí las ven, para reactivarlas.

**Freno contra archivos cortados.** La unidad no se publica, y queda en `fallo` con el motivo y la cantidad, si ya había datos vigentes y
pasa alguna de estas cosas:
- las bajas superan el mayor entre 5 filas y el 5 % de lo vigente en el período (en solapas del Excel, 3 filas y 25 %);
- el archivo o la solapa no trae ninguna fila;
- la fecha más vieja del archivo es posterior a la más nueva vigente.

Los límites van en constantes con nombre.

**Confirmar un caso legítimo**: `--confirmar-bajas NOMBRE` en `importar_csv` e `importar_cargas`. Vale para ese archivo, solapa o rango y
solo en esa corrida.
- Con la confirmación, las bajas se aplican, incluidas las posteriores a la fecha más nueva del archivo. Si el archivo viene vacío, se da de baja todo lo vigente de esa fuente.
- La corrida guarda que se confirmó, qué período o celdas abarcó y cuántas bajas hubo. La tarea 127 lo necesita.
- Volver a importar el mismo archivo al día siguiente da `ok` sin confirmar otra vez. No puede quedar trabada una fuente ya confirmada.
- Una solapa vacía que nunca tuvo datos es `ok`.

**Dólar por cliente.** Hoy las cotizaciones son compartidas, y la carga de un cliente puede cambiar los números de otro. Pasan a ser
**de cada cliente**, como el resto de los datos: son pocas filas y así el aislamiento, las bajas y el historial siguen una sola regla.
- La migración copia las cotizaciones actuales a cada cliente que tenga importado ese archivo. Si hay filas sin ningún cliente que las
  haya importado, la migración se frena con un mensaje claro, sin borrar nada.
- Ajustar resúmenes, panel, acceso y documentación.

### 4. Historial
- Modelo nuevo de cambios: cliente, corrida, qué tipo de dato, qué registro, acción (`cambio`, `baja`, `reactivacion`), valores de
  antes y de después (solo los campos que cambiaron) y cuándo.
- Las altas no se anotan una por una, porque la primera carga duplicaría la base. Alcanza con que cada dato guarde la corrida
  que lo creó y la última que lo cambió. Los datos cargados antes de esta tarea pueden quedar sin corrida de alta.
- En una venta, el cambio de productos se anota en el historial de la venta, con la lista anterior y la nueva.
- Cambiar solo la posición en el CSV (`orden_origen`) no es un cambio del dato: se actualiza sin anotarlo.
- Los cambios y los originales no se editan ni se borran desde la aplicación: el modelo lo rechaza. No figuran entre los `EDITABLES` de
  `acceso.py`. El historial se puede consultar filtrado por cliente como el resto. El contenido de los originales no se expone
  por `para_usuario`.
- Los datos importados no se cambian a mano: salen de `EDITABLES`. Quedan editables por `para_usuario` la cuenta y los parámetros del
  cliente. Si una prueba anterior guardaba un dato importado por ahí, adaptarla.
- Los vínculos nuevos entre tablas (original, corrida de alta, de cambio y de baja, historial) se validan por cliente también en
  Postgres, como los de la migración 0002.

### 5. Panel y documentación
- El panel `/estado/` y `estado_bajadas` muestran las bajas de la última importación. Si la última importación falló pero hay datos
  de antes, se aclara que se está mostrando lo último bueno y de cuándo es.
- `LEEME.md` y `MAPEO.md` quedan al día, también donde hoy dicen que una fila inválida se saltea o que se conserva la copia de lo
  que se quitó.

### Fuera de alcance
Los comandos para ver el historial, extraer un original y `verificar_integridad` (tarea 127).
Roles, segundo factor, cifrado, bajadas directas desde las APIs, programador, servidor, pantallas nuevas y cuánto tiempo se conservan
los originales.

## Comprobaciones
Con `FINAUTO_DEBUG=1`, desde `plataforma/`.
1. `check`, `makemigrations --check` y `test` completo, sobre Postgres. Las pruebas viejas que esperaban cargas
   parciales se adaptan a la regla nueva. Las migraciones corren sobre una base vacía y sobre una que ya tiene datos de la tarea 125, sin perder filas.
2. Pruebas nuevas, con datos inventados, para al menos:
   - una fila inválida entre varias buenas no publica nada y conserva lo anterior, y el original queda guardado;
   - repetir el mismo archivo no duplica datos, originales ni historial;
   - una corrección deja el antes y el después;
   - de dos movimientos parecidos, si se va el primero o cambia el orden, el otro conserva su registro y sus valores;
   - rangos históricos superpuestos, en otro orden, con una celda que desaparece y vuelve;
   - una fila que desaparece deja de sumar en el resumen del mes, y al volver se reactiva;
   - lo anterior a la fecha más vieja del archivo no se toca. Si desaparece el último día, sigue vigente con aviso, y pasa a baja cuando llega
     un archivo que ya cubre esa fecha;
   - un archivo con las filas opcionales que pueden escribir las ingestas entra completo;
   - el freno salta en cada uno de sus casos, `--confirmar-bajas` lo deja pasar solo para ese archivo, y al repetirlo sin confirmar da `ok`;
   - dos renglones idénticos en el mismo día: si se va uno, queda el otro;
   - un cliente no da de baja ni ve datos, historial, originales ni cotizaciones de otro. La carga de uno no cambia el resumen del otro;
   - el historial y los originales no se pueden editar ni borrar desde el modelo, tampoco en bloque.
3. Con los datos reales del piloto, en una **copia** de la base local (no en la original `~/finauto-plataforma/pg/`):
   - importar los CSV y el Excel, y decir por fuente cuántas altas, cambios, bajas y rechazos hubo (cantidades, sin montos);
   - comparar el resumen de 2026-11 en JSON antes y después. Cualquier diferencia se explica sin montos y se guarda el detalle en
     `~/finauto-plataforma/`;
   - importar dos veces seguidas los mismos archivos: la segunda no da altas, cambios ni bajas;
   - los SHA-256 de los archivos de Drive que no cambió la bajada automática dan igual antes y después.
4. `git diff main --stat` muestra solo `plataforma/` y esta consigna. No queda Postgres corriendo ni bases temporarias.

## Qué hice

- Implementé originales comprimidos y deduplicados por cliente, fuente y SHA-256; CSV, control y Excel se importan desde los mismos bytes guardados. Cada corrida conserva el original y los parámetros del rango o confirmación.
- Separé validación y publicación: un rechazo revierte toda la unidad, conserva lo último bueno y deja en cero altas, cambios, repetidas y bajas. El control mantiene el tratamiento independiente por fuente.
- Agregué emparejado por contenido y multiplicidad, reactivación, corrección única cuando hay identificador, compatibilidad con las claves anteriores de mostrador y rangos estables por coordenadas. El saldo intermedio de liberaciones y la posición no definen identidad.
- Agregué bajas por cobertura, aviso del tramo final conservado, frenos y `--confirmar-bajas` por unidad. Lo anterior al comienzo del CSV se conserva incluso con confirmación; un archivo vacío confirmado cubre todos sus vigentes. Las consultas comunes y los productos excluyen las bajas.
- Incorporé historial de campos y productos, referencias de alta/cambio/baja, originales e historial inmutables, acceso por cliente y validaciones en Postgres. Las cotizaciones pasan a cada cliente; la migración frena ante series sin importador. Solo cuentas y parámetros siguen editables por `para_usuario`.
- Actualicé panel, consola, LEEME y MAPEO, incluidos campos opcionales contrastados con las ingestas. Liberaciones acepta intereses sin ID; movimientos admite identificadores opcionales sin aplicarles la excepción de corrección única.

### Comprobaciones

- Entorno en `plataforma/.venv`, Python 3.13 y únicamente las versiones de `requirements.txt`.
- `check`, `makemigrations --check` y `test --noinput`: correctos sobre Postgres; **52 pruebas** (28 anteriores adaptadas y 24 nuevas). Incluyen rechazo completo, originales, lectura única, historial, duplicados, correcciones, rangos superpuestos/reordenados, bajas/reactivación, resumen, cobertura, opcionales, los frenos, confirmación limitada a una unidad, aislamiento y restricciones del modelo y de Postgres.
- Migraciones sobre base vacía mediante el runner de pruebas y sobre copia de la base existente: **la misma cantidad de filas antes y después** en las nueve tablas de datos. También probé la copia de cotizaciones a dos importadores y el rechazo de una serie huérfana sin borrar la fila.
- Prueba real sobre copia hecha con la base original apagada, en carpeta propia con permisos 700. CSV, control y Excel se copiaron antes de importar; el rango histórico se tomó de la validación local anterior, sin llevar su nombre al repo.

Las cantidades por archivo de la importación real están en la validación privada, fuera del repo.

- Las 15 unidades terminaron `ok`. Segunda importación de las mismas copias: **0 altas, 0 cambios, 0 bajas y 0 rechazos en todas**. Se conservaron los originales y el historial, sin duplicarlos en la repetición.
- Comparé el JSON de noviembre generado por el código anterior, antes de migrar, contra el nuevo después de importar: **idénticos**, sin diferencias que explicar. El detalle privado queda en `~/finauto-plataforma/validacion_126_privada.json` con permisos 600.
- **12 de 12 SHA-256** de las fuentes leídas (CSV, control y Excel) coincidieron antes y después. No se escribió en Drive, en el Excel fuente ni en la base original.
- Se detuvieron únicamente los Postgres iniciados para estas pruebas y se borraron sus carpetas temporarias. La base original permanece apagada. `git diff --check` correcto; cambios limitados a `plataforma/` y esta sección/Estado. Sin push ni merge.

### Dudas y límites

No quedaron dudas bloqueantes. No hice una recorrida manual del navegador: el panel y su control de acceso se verificaron con las pruebas de Django. No ejecuté una reconstrucción desde originales, que corresponde a la tarea 127. Los datos anteriores conservan su corrida de alta vacía cuando no existía esa información.

### Correcciones de la revisión

Codex las empezó y se quedó sin cupo; las terminó Claude desde ese punto.

- Las cotizaciones se reparten solo a clientes con importaciones que publicaron filas.
- Una fila anterior a la cobertura no se usa para corregir otra parecida. Excepción: las que tienen un número único (una venta, el saldo de un día) siguen siendo la misma aunque cambie la fecha.
- Se exigen las columnas obligatorias antes de aceptar un CSV, también si está vacío y con confirmación.
- El freno de los rangos del Excel mira la misma foto inicial para todos; una baja compartida cuenta una vez.
- Un error en una solapa o rango frena solo esa unidad. Los errores de conexión a la base sí suben.
- Migración 0009: Postgres rechaza modificar o borrar originales e historial, y borrar un registro con historial.
- Las filas sin cambios no se guardan. Las claves repetidas dentro de un archivo se rechazan con cantidad y ejemplos.
- **64 pruebas.** Nueve de las nuevas fallan con el código anterior; la de la venta que cambia de fecha también falló antes de su arreglo.
- Reimportar los CSV del piloto sin cambios: de 16,2 s y 155.551 consultas a 1,9 s y 107. La cantidad ya no crece con las filas.

## Revisión

**Claude y Astra (19/12/2026): aprobada y mergeada con el OK de Thomas.**

- `check`, `makemigrations --check` y las 64 pruebas, corridas por mí sobre Postgres.
- Copia nueva de la base: misma cantidad de filas al migrar; 15 unidades `ok` en dos importaciones seguidas, sin bajas ni rechazos, y la segunda sin ningún cambio. Las fuentes de Drive quedaron iguales.
- Noviembre con el código de `main` sobre una copia sin migrar y con la 126 después de importar: los 70 indicadores idénticos.
- Panel con los datos del piloto: todo verde. Con un archivo roto y confirmación: fuente en rojo, filas intactas y aviso de que se muestra lo último bueno.

**Primer control de Astra (19/12/2026): no mergear.** Siete bloqueantes y tres mejoras, todas corregidas arriba.

**Segundo control de Astra (19/12/2026): no mergear.** Ocho de los diez puntos quedaron bien; dos estaban a medias y aparecieron dos casos nuevos. Corregido por Claude:

- Un archivo que llega hasta el día 6 ya no puede pisar un movimiento parecido del día 12. Ahora la cobertura se respeta para los dos lados.
- `001` y ` 001 ` son la misma venta. Si vienen las dos en un archivo, se rechaza en vez de pisar una con la otra. El control de claves repetidas ahora incluye las ventas.
- Cualquier hoja ilegible del Excel (por ejemplo, una duración imposible) frena solo esa unidad. Antes había que nombrar cada tipo de error. Las fallas de la base siguen cortando todo.
- Postgres tampoco deja cambiar el número ni el cliente de un registro con historial.

Comprobado: 69 pruebas, `check` y `makemigrations --check`. Las cuatro pruebas de estos arreglos fallan con el código anterior. Sobre una copia nueva de los datos del piloto: 15 unidades `ok`, segunda importación sin cambios y noviembre idéntico.

Quedan anotadas, sin frenar el merge:

- `TRUNCATE` por SQL saltea la protección del historial. Se cierra en el servidor, con un usuario de aplicación sin ese permiso.
- Una celda rota arriba de un rango hace fallar también ese rango. Queda en rojo y se conserva lo anterior.

**Control final de Astra (19/12/2026): se puede mergear.** Los cuatro arreglos están bien y cubiertos por pruebas, sin fallas nuevas. Las dos mejoras anotadas no frenan.

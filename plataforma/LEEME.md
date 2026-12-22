# Plataforma Finauto

Esta carpeta contiene la base común y los comandos para copiar y revisar datos del piloto de e-commerce. Se usa desde la Terminal de la Mac. Cada cliente tiene sus cuentas, ventas y demás datos en la misma base. Cada cliente tiene también su propia serie de dólar.

## Preparar la plataforma

Desde la raíz del repo, pegar este bloque en la Terminal:

```sh
cd plataforma
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export FINAUTO_DEBUG=1
.venv/bin/python manage.py migrate
```

Los comandos arrancan Postgres local cuando lo necesitan. Los datos quedan en `~/finauto-plataforma/pg/`. La carpeta tiene permisos de lectura y escritura para tu usuario. Si se configura `FINAUTO_DB_URL` en el entorno, Django se conecta a esa base Postgres. Para arrancar con el modo de desarrollo apagado, configurá también `FINAUTO_SECRET_KEY` en el entorno.

## Alta y primera carga

Desde `plataforma/`, cambiar el código, el nombre y la carpeta del ejemplo por los que correspondan:

```sh
export FINAUTO_DEBUG=1
.venv/bin/python manage.py crear_cliente --cliente comercio-ejemplo --nombre "Comercio de ejemplo"
.venv/bin/python manage.py importar_csv --cliente comercio-ejemplo --carpeta "/ruta/a/Datos"
```

Para repetir la carga sin volver a escribir la ruta, podés guardar la carpeta en el entorno de esa Terminal:

```sh
export FINAUTO_CARPETA_CSV="/ruta/a/Datos"
.venv/bin/python manage.py importar_csv --cliente comercio-ejemplo
```

El comando muestra el resultado de cada archivo. `ok` indica que se publicó completo. Si hay una fila inválida, el archivo queda en `fallo` y se conserva lo último bueno: no entran altas, cambios ni bajas de esa unidad. Las corridas antiguas con estado `parcial` siguen visibles. Cada intento guarda el original comprimido en la base, incluso si falla, sin volver a leer el archivo.

Las filas que desaparecen dentro del período del CSV quedan de baja, con historial. Un tramo final ausente se conserva y aparece en amarillo. Un archivo vacío, un salto completo hacia fechas nuevas o demasiadas bajas frenan la publicación. Para confirmar un recorte legítimo, agregá `--confirmar-bajas nombre.csv`. La confirmación vale solo para ese archivo en esa ejecución, e incluye el tramo final ausente. En Excel se usa el nombre de la solapa o la referencia completa del rango. Por ejemplo:

```sh
.venv/bin/python manage.py importar_csv --cliente comercio-ejemplo --confirmar-bajas ml_publicidad.csv
.venv/bin/python manage.py importar_cargas --cliente comercio-ejemplo --archivo "/ruta/a/Datos.xlsx" \
  --confirmar-bajas Logistica_flex
```

Los originales y el historial son privados: contienen lo que llegó de cada cliente. Quedan dentro de las mismas copias de seguridad de Postgres. No se editan ni se borran desde la aplicación. Los comandos para consultarlos y comprobar la base están en «Revisar originales e integridad».


## Consultar el resumen

Para agregar los datos de mostrador, Flex y publicidad, usá una copia descargada de la planilla.
La comisión se guarda por cliente. El valor de abajo es un ejemplo. Para consultar la comisión cargada, omití `--valor`.

```sh
.venv/bin/python manage.py importar_cargas --cliente comercio-ejemplo --archivo "/ruta/a/Datos.xlsx"
.venv/bin/python manage.py parametro --cliente comercio-ejemplo --nombre comision_tiendanube --valor 0.05
```

Para sumar mostrador histórico, pasá un rango de 24 columnas en el orden de Ventas, sin incluir encabezados. El nombre de la solapa y las celdas de abajo son inventados. Podés repetir `--rango-mostrador` para cargar varios bloques. La salida identifica cada rango por una huella de su solapa y coordenadas e indica los números de fila de los rechazos.

```sh
.venv/bin/python manage.py importar_cargas --cliente comercio-ejemplo --archivo "/ruta/a/Datos.xlsx" \
  --rango-mostrador 'Archivo de ejemplo!B5:Y9'
```

```sh
.venv/bin/python manage.py resumen --cliente comercio-ejemplo --mes 2026-11
.venv/bin/python manage.py resumen --cliente comercio-ejemplo --mes 2026-11 --formato json
```

Para guardar el resumen privado, la carpeta de destino ya se creó al preparar la plataforma:

```sh
( umask 077
  .venv/bin/python manage.py resumen --cliente comercio-ejemplo --mes 2026-11 > ~/finauto-plataforma/resumen_2026-11.txt
)
```

Ambos formatos usan los mismos nombres de indicadores. En JSON los importes decimales salen como texto para conservar los centavos y los valores sin dato salen como `null`. Las fechas, los signos y las fórmulas están en [MAPEO.md](datos/MAPEO.md).

## Ver el estado de las bajadas

Desde `plataforma/`, con la base preparada:

```sh
export FINAUTO_DEBUG=1
.venv/bin/python manage.py migrate
.venv/bin/python manage.py estado_bajadas
.venv/bin/python manage.py estado_bajadas --cliente comercio-ejemplo
```

El comando muestra el semáforo, su motivo, la última bajada, las bajas de la última importación y el último día guardado. Si falló la carga, aclara de cuándo es lo último bueno. Devuelve código 1 si hay alguna fuente en rojo.

Para abrir el mismo panel en la Mac, corré `.venv/bin/python manage.py runserver 127.0.0.1:8000 --noreload` y entrá a [Estado de las bajadas](http://127.0.0.1:8000/estado/). Iniciá sesión con un usuario de Django. Quien administra la base asigna los clientes por membresía o da el permiso `datos.ver_todos_los_clientes` para consultar el conjunto. Las reglas de cada color están en [MAPEO.md](datos/MAPEO.md).

## Verificar con ejemplos inventados

```sh
export FINAUTO_DEBUG=1
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check
.venv/bin/python manage.py test
```

Django crea una base de prueba aparte y la borra al terminar. Los comandos de consola los opera quien administra la base. Para futuras pantallas con sesión, `datos.acceso.para_usuario(usuario)` comprueba la membresía al consultar y guardar. Solo permite editar cuentas y parámetros; los datos importados se corrigen desde sus fuentes. El historial se consulta por cliente y los originales no se exponen por esta entrada. El permiso explícito `datos.ver_todos_los_clientes` amplía la lectura. Para guardar hace falta membresía de dueño o el permiso explícito `datos.administrar_todos_los_clientes`. El alta de clientes, la asignación de membresías quedan a cargo de quien administra la base. Las cotizaciones se importan por cliente.

## Revisar originales e integridad

Estos comandos son para quien administra la base. El historial y los originales contienen
información privada; no pegues su detalle en chats ni lo guardes dentro del repo.

```sh
.venv/bin/python manage.py historial --cliente comercio-ejemplo
.venv/bin/python manage.py historial --cliente comercio-ejemplo --tipo venta --registro 123
.venv/bin/python manage.py historial --cliente comercio-ejemplo --buscar ORDEN-EJEMPLO --desde 2026-11-01 --hasta 2026-11-30
.venv/bin/python manage.py originales --cliente comercio-ejemplo --fuente tn_ordenes.csv --limite 20
.venv/bin/python manage.py originales --cliente comercio-ejemplo --extraer 456 --destino /ruta/privada/original.csv
.venv/bin/python manage.py verificar_integridad --cliente comercio-ejemplo
.venv/bin/python manage.py verificar_integridad --cliente comercio-ejemplo --completo
```

`historial` muestra lo más reciente primero, con 50 cambios por defecto (`--limite` lo cambia).
Los filtros se combinan: cliente, tipo, registro, número exacto del origen, fuente y fechas incluidas
en horario argentino. `--registro` necesita `--tipo`, porque cada tabla numera por su cuenta.
Con registro o búsqueda muestra además si sigue vigente, la corrida de alta y la del último cambio.
Mostrador conserva una identidad derivada, pero no el comprobante para buscar por número.

`originales` informa tamaño sin comprimir y el total comprimido. Para extraer comprueba tamaño
y SHA-256, crea el archivo con permisos 600 y rechaza destinos existentes o dentro de git,
incluidos caminos que llegan al repo por un enlace.

`verificar_integridad` toma el bloqueo del cliente antes del primer control y lo mantiene hasta
el final: las importaciones de ese cliente esperan. Comprueba originales e historial, reconstruye
con los mismos lectores y compara contenido y cantidad. En modo común repite la última unidad
aprobada de cada archivo, solapa o rango. `--completo` repite todas las unidades aprobadas con
original, en orden cronológico, y revisa también los originales de cargas fallidas. El control de
bajadas se comprueba como archivo, pero no se repite como dato de negocio.

La reconstrucción usa un cliente provisorio dentro de una transacción que siempre se deshace,
también ante errores. No quedan filas ni se corrigen datos; las secuencias internas pueden avanzar.
El comando anuncia cuántas unidades va a repetir. Devuelve código 1 si hay diferencias o no pudo
comprobar una fuente. Los ejemplos de diferencias llevan tipo y número interno, sin nombres ni
valores. Los campos se nombran solo cuando el número del origen identifica una pareja única.

Si da **Hay diferencias**, no importes nada más: revisá el registro con `historial` y el original
correspondiente. No vuelvas a cargar un archivo viejo con confirmación: puede dar de baja datos
posteriores válidos. Si dice **Coincide, con avisos**, el modo común puede tener datos fuera de su
cobertura; revisalos con `--completo`. En completo, una fila sin corrida de alta y fuera de toda
cobertura puede ser antigua y queda como aviso. Una fila agregada por SQL con esas mismas
condiciones es indistinguible de una vieja: es un límite conocido del control. Tampoco se ve si
alguien borra por SQL una fila vieja sin original, anterior al comienzo de los archivos, o posterior
al final si después hubo otra importación.

## Seguridad

El acceso de las pantallas pasa por `datos.acceso.para_usuario`. Cada modelo está clasificado
allí; una prueba falla si se agrega una tabla sin decidir sus permisos.

| Acceso | Puede ver | Puede guardar |
| --- | --- | --- |
| Dueño | Todo lo de sus clientes, incluidas las membresías | Cuentas y parámetros |
| Operativo | Los datos de sus clientes, sin membresías | Nada por ahora |
| Grupo Finauto | Todos los clientes activos, incluidas las membresías | Cuentas y parámetros de clientes activos |
| Permiso de ver todos solamente | Todos los clientes activos | Sólo donde además tenga membresía de dueño |

Los originales, los secretos y el registro de accesos se usan sólo por consola. El historial de
cambios se puede consultar por cliente. Un cliente inactivo queda afuera para todos. Un usuario
inactivo no accede. Ser superusuario no da acceso por sí solo: hacen falta membresías o permisos
asignados explícitamente. Ser dueño en un cliente no amplía el acceso a otro.

Quien administra la base crea la persona con los mecanismos de Django y le asigna una
`Membresia` con cliente y rol `dueno` u `operativo`. Para el equipo interno puede agregarla al
grupo `Finauto`, creado por la migración. El grupo tiene `datos.ver_todos_los_clientes` y
`datos.administrar_todos_los_clientes`; son permisos separados para no confundir lectura con
escritura. Las contraseñas nuevas se validan con un mínimo de 12 caracteres, sin claves comunes,
sólo numéricas o parecidas al usuario. Quien da el alta por código debe usar los validadores de
Django: `create_user` por sí solo no los ejecuta.

El registro conserva ingresos, fallos, bloqueos, salidas, consultas por cliente, cambios y
operaciones con secretos. Los cambios de cuentas y parámetros incluyen el antes y el después.
No incluye contraseñas ni valores de secretos. La aplicación y Postgres rechazan editarlo,
borrarlo o vaciarlo con TRUNCATE. Las personas se desactivan: no se borran si están referenciadas.
Los rechazos se confirman en una conexión aparte para sobrevivir a un rollback; conservan el
nombre del usuario y los números solicitados en `detalle`, sin depender de filas que podrían
estar bloqueadas o todavía sin confirmar. Las acciones de consola sin persona identificada
conservan el usuario del sistema operativo. Consultar la auditoría también deja una entrada.

```sh
.venv/bin/python manage.py auditoria --cliente comercio-ejemplo
.venv/bin/python manage.py auditoria --usuario operador-ejemplo --accion guardado --desde 2026-11-01 --hasta 2026-11-30 --limite 100
```

Las fechas incluyen el día completo en Buenos Aires. Por defecto muestra los 50 más recientes
y avisa si hay más. El registro es privado: no subir su salida a git.

Después de 3 fallos por nombre de usuario o 20 por IP en 15 minutos, el ingreso queda bloqueado
hasta 15 minutos después del último fallo. Los intentos bloqueados no estiran ese plazo.
Los pedidos simultáneos esperan por usuario e IP antes de comprobar el límite. La sesión rota
al entrar y vence a las 8 horas desde ese ingreso, aunque haya actividad; también se cierra al
cerrar el navegador. Las constantes del bloqueo están en `datos/seguridad.py`.

### Secretos de los conectores

`FINAUTO_CLAVES_CIFRADO` contiene claves Fernet separadas por comas: la primera cifra y todas
sirven para leer. Se cargan por un canal privado del entorno, nunca como argumento ni dentro del
repo. No hay clave de respaldo ni de desarrollo. Sin esa variable la plataforma funciona, pero
ninguna operación de secretos está disponible. La versión guardada es una huella de la clave,
no su posición en la lista: no cambia al retirar una clave vieja.

```sh
.venv/bin/python manage.py secreto guardar --cliente comercio-ejemplo --nombre conector-ejemplo
.venv/bin/python manage.py secreto guardar --general --nombre servicio-ejemplo
.venv/bin/python manage.py secreto listar
.venv/bin/python manage.py secreto rotar
.venv/bin/python manage.py secreto borrar --cliente comercio-ejemplo --nombre conector-ejemplo
.venv/bin/python manage.py secreto borrar --cliente comercio-ejemplo --nombre conector-ejemplo --confirmar
```

Guardar pide el valor sin mostrarlo; si recibe una entrada estándar que no es una terminal,
la lee completa y quita los saltos de línea finales. No acepta el valor como argumento.
Listar muestra nombres, cliente, versión y fechas. No hay comando para revelar un secreto.
Los conectores usan `guardar_secreto(cliente, nombre, valor)` y `leer_secreto(cliente, nombre)`;
para uno general, `cliente=None`.

Para rotar, agregá una clave nueva **primera** y conservá las anteriores en el entorno. Corré
`secreto rotar`: si falla cualquiera, se deshace todo. Después de terminar se pueden retirar
las claves viejas del entorno activo. Repetir la rotación no cambia lo que ya quedó con la nueva.
Conservá las claves necesarias para recuperar copias antiguas en el respaldo privado que se
configure en el servidor. El cifrado usa [Fernet y MultiFernet de cryptography](https://cryptography.io/en/stable/fernet/).

### Entorno de producción

Con `FINAUTO_DEBUG` distinto de `1` hacen falta:

- `FINAUTO_SECRET_KEY`: clave privada de Django, larga y aleatoria.
- `FINAUTO_ALLOWED_HOSTS`: hosts separados por comas, por ejemplo `plataforma.example.test`.
- `FINAUTO_CSRF_TRUSTED_ORIGINS`: orígenes HTTPS separados por comas, por ejemplo `https://plataforma.example.test`.
- `FINAUTO_DB_URL`: conexión privada de Postgres del servidor. Sin ella se usa el Postgres local.
- `FINAUTO_CLAVES_CIFRADO`: sólo cuando se operen secretos.

Si hay proxy, configurar `FINAUTO_DETRAS_DE_PROXY=1` y `FINAUTO_PROXIES_CONFIABLES` con sus IP o
redes separadas por comas. La lista vacía impide arrancar. Sólo desde esas direcciones se acepta
el último valor de `X-Forwarded-For` y `X-Forwarded-Proto`, que debe agregar o reemplazar el proxy.
Desde otras direcciones los encabezados no cambian la IP ni el reconocimiento de HTTPS.
En desarrollo sólo se aceptan `localhost` y `127.0.0.1`.

En producción se fuerza HTTPS, las cookies de sesión y CSRF sólo viajan por HTTPS y HSTS dura
un año. Se evita interpretar contenido como otro tipo y se limita la referencia que se envía a
otros sitios. `manage.py check --deploy` deja visibles **security.W005 y security.W021** porque
HSTS se eligió sin subdominios ni preload, para no afectar otros subdominios. No se silencia
ninguna advertencia.

Quedan para B5 del servidor: ingreso con código por mail, segundo factor de administradores,
copias de seguridad, dos ambientes y usuario de base sin permiso de TRUNCATE. Estas protecciones
no reemplazan la administración del acceso directo a Postgres.

Las pruebas usan otra base. Su runner habilita TRUNCATE únicamente durante la limpieza, dentro
de una transacción y sólo sobre bases cuyo nombre empieza con `test_`; no cambia los triggers
que protegen la ejecución normal. Para probar sin iniciar el Postgres habitual, definir siempre
`FINAUTO_DB_URL` apuntando a un servidor de pruebas aislado.

## Bajadas propias: dólar y Galicia

Las fuentes `dolar`, `dolar_tipos` y `galicia` nacen apagadas. No se instaló ninguna
corrida automática. Para prender una y probarla desde `plataforma/`:

```sh
.venv/bin/python manage.py bajada --cliente comercio-ejemplo --fuente dolar --activar
.venv/bin/python manage.py correr_bajadas --cliente comercio-ejemplo
.venv/bin/python manage.py bajada --cliente comercio-ejemplo --fuente dolar
.venv/bin/python manage.py estado_bajadas --cliente comercio-ejemplo
```

`correr_bajadas --fuente dolar --ahora` fuerza una fuente activa aunque todavía esté esperando.
Sin `--ahora` sólo corre lo que toca. Si alguna falla devuelve código 1 y continúa con las demás.
El estado informa último intento, último éxito, fallos seguidos, próxima fecha y motivo.
`bajada --reintentar` borra la espera; `bajada --pausar` apaga esa fuente. Cada acción deja auditoría.
Para ejecutar sólo las pruebas en una base descartable, sin abrir la habitual:

```sh
.venv/bin/python datos/pruebas/entorno_temporal.py
```

Mientras una fuente está activa, `importar_csv` omite sus CSV y su parte del control de la Mac.
Para volver a una carga manual, pausala. El panel queda amarillo hasta que llegue un control de
la Mac posterior a la pausa. Si una bajada se frena porque el original anterior no respalda toda
la historia, pausá, importá un CSV completo y después volvé a activar. Al reactivar, el panel
quita la pausa y muestra en amarillo que espera su primera corrida.

El dólar consulta desde octubre de 2025 hasta ayer en Buenos Aires. Galicia sólo lee la carpeta,
cuenta y prefijo que devuelve `ingestas.galicia_datos.configuracion`; no entra al banco. Cada
archivo `_SALDOS_Galicia_*.json` debe tener una sola empresa y la cuenta configurada; su campo
`archivo_extracto` debe identificar el Excel correspondiente por su nombre exacto. Se toleran
separadores y ceros iniciales en el número de cuenta, pero no máscaras ni texto ambiguo.
Cada JSON debe tener su Excel disponible y cada Excel debe tener comprobante de cuenta.
Al cambiar de año, el bot puede reemplazar un JSON por otro del mismo día y mes: el Excel
del año anterior sólo se omite si todas sus filas (incluidas las repeticiones) ya están en
el historial confiable; sin ese respaldo, se pide importar historia completa. Un JSON que nombre un CSV anterior a una conversión no alcanza para probar
la procedencia del Excel. Ese caso necesita revisión de la fuente antes de habilitar Galicia.

Ante un freno por bajas, consultá las corridas y originales. La confirmación usa el original
rechazado, aunque la carpeta haya cambiado:

```sh
.venv/bin/python manage.py originales --cliente comercio-ejemplo --fuente dolar.csv
.venv/bin/python manage.py bajada --cliente comercio-ejemplo --fuente dolar --confirmar-bajas 123
```

El número es el de la **corrida**, no el del original. Debe ser la corrida que originó el freno
por bajas: no sirve la del compañero fallido por arrastre ni un rechazo por archivo inválido.
Los rechazos antiguos sin esa marca requieren un nuevo intento. No se admite si hubo una publicación
posterior de esa fuente. En Galicia se recuperan ambos originales juntos, pero sólo se autorizan
las bajas del archivo elegido. Si el compañero también requiere autorización, el conjunto sigue
frenado; no se amplía el permiso automáticamente. Nunca confirma bajas por sí sola.

Para comparar contra una carpeta de CSV, sin guardar nada ni mostrar importes:

```sh
.venv/bin/python manage.py comparar_bajadas --cliente comercio-ejemplo --carpeta /ruta/a/copia
```

Informa un resumen por archivo: fechas comparadas y filas que coinciden, faltan, sobran o
difieren, contando movimientos repetidos y distinguiendo cuenta y moneda. Lista sólo fechas
con diferencias (hasta 20 por archivo y “y N más”). La cantidad de fechas que sólo tiene un
lado se muestra aparte y no causa error; diferencias en fechas comunes o un
archivo ilegible devuelven código 1.

## Cargas a mano desde Excel

`importar_cargas --cliente comercio-ejemplo --archivo /ruta/cargas.xlsx` procesa también Productos,
Contenedores, Contenedor_productos, Contenedor_pagos, Stock_conteo, Mermas, Gastos_fijos, Deudas,
Saldos_a_favor, Impuestos_parametros, DDJJ e Historia_mensual. Acepta encabezados en fila 1 o 2.
Una solapa con errores conserva lo último bueno; las demás siguen. También se rechaza si un título
tiene error o si una fórmula vino sin resultado guardado (abrí el archivo, guardalo y repetí). Las nuevas ausentes se informan
sin dar de baja nada. Capital se omite a propósito, también si se la pide por rango; **el original guardado sigue siendo el Excel completo**.

Para consultar o descargar lo vigente:

```sh
.venv/bin/python manage.py cargas --cliente comercio-ejemplo --solapa Deudas
.venv/bin/python manage.py cargas --cliente comercio-ejemplo --solapa Deudas --csv /ruta/deudas.csv
```

El CSV protege los textos que podrían abrirse como fórmulas. El panel separa las cargas manuales
con su última lectura buena y el motivo de fallo, sin alertas por antigüedad. Los avisos de SKU o
contenedor desconocido y de pago incoherente quedan en `Corrida.parametros`, con cantidad y filas.
Las columnas desconocidas también quedan anotadas allí; las calculadas «en pesos» se ignoran.

Las bajas se confirman, luego de revisar, con `--confirmar-bajas Deudas` (o el nombre correspondiente).
Una solapa vacía con datos anteriores siempre requiere esa confirmación. Para ver cambios usá
`historial --cliente comercio-ejemplo --tipo carga --fuente Deudas`; `--registro` permite elegir
un registro y `--buscar` su clave interna. `verificar_integridad`, también con `--completo`, reconstruye
las cargas desde los originales, sin modificar lo guardado.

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

Para abrir el mismo panel en la Mac, corré `.venv/bin/python manage.py runserver 127.0.0.1:8000 --noreload` y entrá a [Conexiones](http://127.0.0.1:8000/estado/). Iniciá sesión con un usuario de Django. Quien administra la base asigna los clientes por membresía o da el permiso `datos.ver_todos_los_clientes` para consultar el conjunto. Las reglas de cada color están en [MAPEO.md](datos/MAPEO.md).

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

Cuando alguien de finauto entra desde un navegador que no había usado, queda anotado (`equipo_nuevo`) y la tanda manda un mail a
`FINAUTO_AVISOS_PARA`. No le pide nada más a la persona. El navegador guarda una marca firmada que solo viaja a la pantalla de ingreso.

Cada página sale con una regla (`PaginaCerrada`) que le dice al navegador que solo corra nuestros archivos y no mande nada a otro sitio.
Por eso no hay programas escritos adentro de las plantillas: van en `static/datos/pantalla.js`.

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
- `FINAUTO_DB_URL`: conexión privada de Postgres del servidor. Sin ella no arranca; solo en desarrollo se usa el Postgres local.
- `FINAUTO_CLAVES_CIFRADO`: sólo cuando se operen secretos.
- `FINAUTO_CLAVE_RESPALDO`: sólo cuando se hagan o prueben respaldos.

Las claves (`FINAUTO_SECRET_KEY`, las de cifrado y la de respaldo) tienen que ser todas distintas: con una repetida no arranca.

Si hay proxy, configurar `FINAUTO_DETRAS_DE_PROXY=1` y `FINAUTO_PROXIES_CONFIABLES` con sus IP o
redes separadas por comas. La lista vacía impide arrancar. Sólo desde esas direcciones se aceptan `X-Forwarded-For`
(de atrás para adelante, la primera dirección que no sea un proxy propio) y el último valor de `X-Forwarded-Proto`.
Render pone a Cloudflare adelante y no lo documenta: dentro de Render se saltea una sola dirección de Cloudflare y se toma la que esa anotó.
Después de cambiar algo de esto, entrar desde dos conexiones y comprobar en el Historial de ingresos que se vean las dos, y que no sean de Cloudflare:
si no, el freno por dirección podría bloquear a unos por culpa de otros.
Desde otras direcciones los encabezados no cambian la IP ni el reconocimiento de HTTPS.
En desarrollo sólo se aceptan `localhost` y `127.0.0.1`.

En producción se fuerza HTTPS, las cookies de sesión y CSRF sólo viajan por HTTPS y HSTS dura
un año. Se evita interpretar contenido como otro tipo y se limita la referencia que se envía a
otros sitios. `manage.py check --deploy` deja visibles **security.W005 y security.W021** porque
HSTS se eligió sin subdominios ni preload, para no afectar otros subdominios. No se silencia
ninguna advertencia.

Queda para el servidor: dos ambientes, uno de prueba y otro de verdad. Estas protecciones
no reemplazan la administración del acceso directo a Postgres.

Las pruebas usan otra base. Su runner habilita TRUNCATE únicamente durante la limpieza, dentro
de una transacción y sólo sobre bases cuyo nombre empieza con `test_`; no cambia los triggers
que protegen la ejecución normal. Para probar sin iniciar el Postgres habitual, definir siempre
`FINAUTO_DB_URL` apuntando a un servidor de pruebas aislado.

### Arrancar en un servidor

Desde `plataforma/`, con las variables de arriba ya cargadas:

```sh
python -m pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate
gunicorn finauto.wsgi
```

Los dos primeros comandos arman la versión; `migrate` va una sola vez por publicación, antes de prenderla. `gunicorn.conf.py` toma
el puerto de `PORT` y la cantidad de procesos de `FINAUTO_PROCESOS` (2 si no se indica). Los estilos salen de la misma plataforma.
Los errores y los pedidos van a la salida del servidor; los pedidos se anotan sin lo que sigue al `?`, porque una búsqueda puede
llevar un nombre. Un error puede citar un dato: ese registro es privado.

`/salud/` responde `ok`, o 503 si no llega a la base. Es para el control automático del proveedor: no pide ingreso ni muestra datos.
Que dé `ok` dice que la plataforma está prendida, no que las bajadas estén al día: para eso está el panel de estado.

**Al contratar el servidor hay que comprobar** desde qué direcciones llega el proxy y qué valor deja último en `X-Forwarded-For`. Si
fuera la dirección del proveedor y no la de la persona, 20 claves equivocadas de cualquiera frenarían el ingreso de todos.

### Arrancar en Render

`render.yaml` dice qué se crea: la base (cerrada a internet), la web, la tanda cada 5 minutos y `finauto-instalar`. No tiene claves. Las que dicen
`sync: false` se cargan una vez, sin mostrarlas. Solo `finauto-instalar` conoce al usuario dueño de la base; la web y la tanda entran con el limitado.

Nada se publica solo al subir a GitHub. Para cada versión, en este orden:

1. Un respaldo comprobado (`respaldo afuera`).
2. Publicar y correr `finauto-instalar` (`manage.py instalar`: pone la base al día y ajusta el usuario limitado).
3. Publicar la web y la tanda. Si se saltea el paso 2, la web no se publica y sigue andando la anterior (`migrate --check`).

Entre los pasos 2 y 3 la versión anterior trabaja con la base nueva. Agregar tablas o campos no la molesta. Si una versión **saca o cambia** algo que
la anterior usa, va en dos publicaciones, o se frenan antes la web y la tanda. Para cambiar la contraseña del usuario limitado, igual: se frenan las dos,
se corre `finauto-instalar` y se carga la nueva en ambas.

La web no recibe la clave de los respaldos ni la del mail: eso lo tiene solo la tanda.

Antes de que entre un cliente: comprobar las direcciones del proxy como dice arriba, recuperar un respaldo entero en una base nueva, y correr
`finauto-instalar` de nuevo si se restauró algo.

## Respaldos

Un respaldo es la base entera en un archivo cifrado: datos, originales, historial, usuarios y secretos (que además siguen cifrados
con su propia clave). `FINAUTO_CLAVE_RESPALDO` es una clave Fernet, distinta de las de `FINAUTO_CLAVES_CIFRADO`. **Sin esa clave el
respaldo no se abre nunca más**: guardala en un gestor de contraseñas, lejos de los respaldos. Lo mismo vale para las de secretos.

```sh
.venv/bin/python manage.py respaldo crear --carpeta /ruta/privada
.venv/bin/python manage.py respaldo probar --archivo /ruta/privada/finauto_AAAA-MM-DD_HHMMSS.respaldo
```

`crear` anota adentro del archivo cuántas filas tiene cada tabla, una huella de su contenido y las reglas que la protegen. Se puede
usar mientras entran datos. No pisa archivos ni borra los viejos. `probar` lo restaura en un Postgres descartable, compara todo y lo
elimina; no toca la base en uso. Mientras prueba, los datos quedan sin cifrar en una carpeta temporal privada de esa máquina. Si dice
que no es igual, ese respaldo no sirve.

Para recuperarse de una pérdida, creá una base **vacía** de la misma versión de Postgres, cargá su dirección en
`FINAUTO_DB_DESTINO_URL` y corré `manage.py respaldo restaurar --archivo ...`. Si la base tiene alguna tabla, se niega. Cuando
diga que es igual al original, falta un paso: **los permisos no viajan en el respaldo**. Con `FINAUTO_DB_URL` apuntando a la base nueva y
con el usuario dueño, corré `manage.py usuario_base --nombre finauto_app` (si es otro servidor de Postgres, lo crea y pide la
contraseña). Recién ahí apuntá `FINAUTO_DB_URL` a esa base con el usuario limitado. Entra todo o nada.

### Todos los días, fuera del servidor

La tanda hace uno por día, desde las 3 de la mañana: lo crea, lo prueba restaurándolo, lo sube y lo vuelve a bajar para comprobar que
llegó igual y que aparece en la lista. Si falla, reintenta cada hora y avisa por mail. También avisa si pasan más de 26 horas sin uno bueno, o si en un servidor
falta configurarlo. Sirve cualquier almacenamiento compatible con S3, como Cloudflare R2.

| Variable | Para qué |
|---|---|
| `FINAUTO_RESPALDO_URL` | Dirección del almacenamiento, con el nombre del depósito al final. |
| `FINAUTO_RESPALDO_USUARIO`, `FINAUTO_RESPALDO_SECRETO` | La clave de acceso. Tiene que servir solo para ese depósito. |
| `FINAUTO_RESPALDO_REGION` | Si falta, `auto`, que es la de R2. |

El registro de que un respaldo salió bien va sellado con `FINAUTO_CLAVE_RESPALDO`: uno inventado en la base, uno con fecha futura o uno
hecho con otra clave no cuenta, y se hace otro. La clave de acceso tiene que poder subir, leer y ver la lista.

**La plataforma nunca borra ni pisa respaldos.** Cuánto se guardan, y que nadie los pueda pisar ni borrar antes, se define en el almacenamiento.

```sh
.venv/bin/python manage.py respaldo afuera
.venv/bin/python manage.py respaldo traer --carpeta /ruta/privada
```

`afuera` hace uno en el momento. `traer` baja el último, o el que se indique con `--nombre` (así no hace falta permiso para ver la
lista), y prueba que se pueda recuperar.

## Usuario de la base

La plataforma no debería trabajar con el usuario dueño de la base. `usuario_base` crea otro que puede leer y cargar, pero no vaciar
tablas, cambiar su estructura ni tocar los originales, el historial y el registro de accesos. Solo borra en las pocas tablas donde la
plataforma lo necesita (`BORRABLES`, en el comando). Si el usuario ya existía con permisos de más, propios o por otro lado, se niega:

```sh
.venv/bin/python manage.py usuario_base --nombre finauto_app
```

Se corre con el usuario dueño, y **de nuevo después de cada `migrate`**, para que alcance a las tablas nuevas. La contraseña se pide sin
mostrarla. Después, `FINAUTO_DB_URL` usa el usuario nuevo; `migrate` y `usuario_base` siguen con el dueño.

## La tanda: bajadas a horario, avisos y señal de vida

`manage.py tanda` es el único comando que el servidor tiene que llamar, cada 5 minutos. Recorre los clientes activos, corre las fuentes
a las que les toca, manda los avisos y al final da señal de vida. Si una fuente falla, las demás siguen. Si la tanda anterior todavía
trabaja, la nueva se retira sola.

Avisa por mail cuando una fuente falla 3 veces seguidas o pasó más de 26 horas sin una bajada buena. Lo recuerda una vez por día y avisa
cuando se arregla. El mail dice cliente, fuente y desde cuándo; nunca importes. Si no sale, se reintenta en la tanda siguiente.

La señal de vida es una visita a un servicio de afuera, que avisa si deja de recibirla: es la única forma de enterarse si se cayó el
servidor entero. Marca falla solo si la tanda no pudo trabajar o no pudo avisar. Una fuente caída va por mail y no por acá: si no, el
servicio quedaría en rojo y no notaría una caída posterior.

| Variable | Para qué |
|---|---|
| `FINAUTO_MAIL_SERVIDOR`, `FINAUTO_MAIL_PUERTO` | Servidor de mail. El puerto, si falta, es 587. Siempre va cifrado. |
| `FINAUTO_MAIL_USUARIO`, `FINAUTO_MAIL_CLAVE`, `FINAUTO_MAIL_DE` | Obligatorias si se definió el servidor. |
| `FINAUTO_AVISOS_PARA` | Quién recibe los avisos, separados por coma. |
| `FINAUTO_RESUMEN_PARA` | Quién del equipo recibe a las 7:30 el resumen de todas las empresas, sin importes. Vacía, no se manda. |
| `FINAUTO_SERVICIOS` | Para cargar todo junto: un JSON con las `FINAUTO_MAIL_*`, `FINAUTO_RESPALDO_*`, `FINAUTO_AVISOS_PARA` y `FINAUTO_RESUMEN_PARA`. Completa solo las que estén vacías. |
| `FINAUTO_NOTICIAS` | `1` para traer títulos de Ámbito a la cinta de Inicio, una vez por hora. Sin ella no se pide nada. |
| `FINAUTO_LOGOS` | Carpeta con el logo de cada cliente, `<código>.png`. Queda fuera del programa: el repositorio es público. Sin ella va la inicial. |
| `FINAUTO_URL_LATIDO` | Dirección de la señal de vida. Funciona como una clave: no compartirla. |

Los candados usan la conexión directa a Postgres: no sirve una dirección que pase por un repartidor de conexiones (pgbouncer).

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
lado se muestra aparte y no causa error; compara las fuentes que tengan archivos en la carpeta, o una con `--fuente`; diferencias en fechas comunes o un
archivo ilegible devuelven código 1.

## Mercado Libre, Mercado Pago y Tiendanube

Fuentes `mercadolibre`, `mercadolibre_publicidad`, `mercadopago`, `mercadopago_saldo` y `tiendanube`. Nacen apagadas y se prenden con
`manage.py bajada`, igual que el dólar. Usan las mismas ingestas que la Mac, en un proceso aparte que no ve la base ni las claves: recibe
un permiso corto por su entrada y devuelve archivos.

Las ventas se actualizan cada 30 minutos con una búsqueda corta, y una vez por día con la pasada completa. El resto, una vez por día.
Una bajada larga que se queda sin tiempo guarda lo que leyó y sigue en la tanda siguiente.

**Permisos.** Todo lo que se escribe queda oculto y se guarda cifrado:

```sh
.venv/bin/python manage.py permiso aplicacion --fuente mercadolibre
.venv/bin/python manage.py permiso link --fuente mercadolibre
.venv/bin/python manage.py permiso canjear --cliente comercio-ejemplo --fuente mercadolibre
.venv/bin/python manage.py permiso copiar-tiendanube --cliente comercio-ejemplo --llavero comercio-ejemplo
.venv/bin/python manage.py permiso estado --cliente comercio-ejemplo
```

- La aplicación tiene que ser la **nueva**, de la plataforma. Con la que usa hoy la Mac, las dos se anularían los permisos.
- Las ventas necesitan los dos permisos, el de Mercado Libre y el de Mercado Pago.
- El de Tiendanube se copia y no se pide de nuevo: pedir otro anula el que está en uso.
- Si autorizan con una cuenta que ya es de otro cliente, o distinta de la de antes, no se guarda.
- Una base restaurada de un respaldo trae permisos viejos. Si se renovaron después, hay que pedir la autorización otra vez.

**Memoria.** `Guardado` conserva lo que la próxima bajada necesita. De cada venta quedan solo los campos que usan las cuentas: nada del
comprador, salvo la provincia. Los reportes de Mercado Pago se guardan como vienen. Antes de prender las fuentes de un cliente que ya
baja en la Mac, conviene traer lo suyo (solo lee): la publicidad de más de 90 días no se puede volver a pedir.

```sh
.venv/bin/python manage.py memoria traer --cliente comercio-ejemplo --carpeta /ruta/clientes/comercio-ejemplo/.run
```

## Recibir archivos de otra computadora

En el servidor, la plataforma no ve los archivos que las computadoras de cada cliente ya juntan. Se los mandan ellas, con
`herramientas/enviar.py`: arma un paquete con la última foto de cada archivo y lo manda por `https`. La plataforma lo importa con los
comandos de siempre, así que valen los mismos controles: un archivo con errores no pisa lo último bueno, y lo repetido no cambia nada.

Cada computadora tiene su llave. Se crea en ella, queda en su llavero, atada a esa dirección, y no se muestra nunca. En la plataforma se carga solo la
**huella**, que no es secreta. La llave sirve para un cliente y para los tipos que se le den (`csv`, `tango`, `bancos`, `planilla`, `cargas`, `cargado`).

Lo que se cargó a mano en la plataforma (de qué es cada movimiento, archivos de ARCA, vencimientos, parámetros) no sale de esos archivos. Para llevarlo de una
plataforma a otra: `manage.py cargado_a_mano --cliente comercio-ejemplo --sacar cargado.json` y del otro lado `--archivo cargado.json`, o se manda con el tipo `cargado`.
Solo suma: lo que ya está no cambia. Avisa si hay algo cargado que todavía no viaja. Con `cargas` puede ir un `rangos.json` (`["Hoja!A1:X20"]`), que es el `--rango-mostrador` de siempre.

1. En la computadora, con la configuración en `clientes/<cliente>/privado/envio.json` (el ejemplo está al principio de `enviar.py`):
   `python herramientas/enviar.py --config <envio.json> --mirar` muestra qué mandaría, y con `--crear-llave` da el código de esa computadora (su huella).
2. En la plataforma: Conexiones → Computadoras → Sumar computadora. Lo ve solo el equipo de finauto. O por consola:

```sh
.venv/bin/python manage.py llave_envio habilitar --cliente comercio-ejemplo --nombre "notebook" --huella <huella> --tipos tango bancos
.venv/bin/python manage.py llave_envio ver --cliente comercio-ejemplo
.venv/bin/python manage.py llave_envio apagar --cliente comercio-ejemplo --nombre "notebook"
```

3. En la computadora, el mismo programa sin opciones manda lo que cambió. Si algo falla, termina con error y lo reintenta la próxima vez.

Para mandar varios días de un mismo archivo (los saldos que ve el bot en cada banco, de donde sale el descubierto): `{"patron": "Bancos/*/_SALDOS_*.json", "ultimos": 15}`.

Límites: 30 MB por paquete, 120 MB abierto, 200 MB cada Excel al abrirlo, 100 archivos y 300 MB por día y por cliente. A los 20 rechazos en 15 minutos desde una misma dirección, se frena.
Conviene correr `enviar.py` varias veces por día: aunque no haya nada nuevo, avisa que la computadora sigue ahí. Si pasa más de
26 horas sin mandar alguno de sus tipos, o uno no entra bien, sale en el mail de avisos. Si una computadora se pierde, se apaga su llave. Para confirmar bajas no hay atajo: se hace en la plataforma, a mano.

## Datos al día en la Mac

En la Mac no hace falta mandar nada: la plataforma lee las carpetas donde ya quedan los archivos de cada cliente. Sin tocar nada de ahí.

```sh
FINAUTO_ARCHIVOS=/ruta/clientes.json .venv/bin/python manage.py traer             # una pasada
FINAUTO_ARCHIVOS=/ruta/clientes.json .venv/bin/python manage.py traer --cada 10   # mira cada 10 minutos hasta que se cierre quien lo abrió
```

`clientes.json` es privado: `{"clientes": [{"codigo": "comercio-ejemplo", "pasos": [["importar_tango", "/ruta/Datos"]]}]}`. Importa solo si algo cambió
y no más de una vez cada 3 horas. Con esa variable puesta, en «Conexiones» aparece el botón **Actualizar**, que lo hace en el momento.

Si lo que hay que importar es una planilla de Google, el cliente lleva además `"google": [{"planilla": "<número que está en su dirección>", "archivo": "/ruta/copia.xlsx"}]`:
antes de importar, baja la copia de nuevo si la planilla cambió. Solo lee. Hace falta un usuario de servicio de Google con la API de Drive prendida, y compartirle
la planilla como lector. Su archivo se guarda cifrado, una sola vez, con `manage.py planilla_google < archivo.json`. Sin eso no baja nada y se usa la copia que haya.

## Descubiertos

Inicio → Descubiertos. Muestra lo acordado con cada banco y deja cargar cuándo vence, para que avise 30 días antes. Lo cargado no cambia la planilla del
cliente. Si después la planilla trae otra fecha, manda la planilla.

## Compras

Stock → Compras → Cargar proforma. Lee el Excel del proveedor (`conectores/proforma.py`), suma los productos a «En camino» y deja el anticipo y el saldo
en «Por pagar». Si las sumas de la proforma no cierran, no completa nada. Los datos bancarios no se leen. Si el contenedor aparece en la planilla con el
mismo nombre, manda la planilla. Los plazos que propone están al principio de `compras.py`.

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

## Listas de Tango

```sh
.venv/bin/python manage.py importar_tango --cliente comercio-ejemplo --carpeta "/ruta/a/Datos"
```

Toma la última foto de cada lista y empresa, en esa carpeta o un nivel adentro: `A cobranzas 2026-01-31.xlsx`, `A pagos …`, `A cheques terceros …` y `A cheques propios …`.
Son los Excel que ya baja `ingestas/tango_live.py`; acá solo se leen. Cada archivo entra entero o no entra. Lo que ya no figura se da de baja solo: se cobró, se pagó o cambió.
Se frena si viene vacío, si es más viejo que lo guardado o si desaparece más del 40% de las facturas. Después de revisarlo: `--confirmar-bajas "Tango_a_pagar A"`.
Se guarda todo como vino; qué suma y qué hay que revisar se decide al mostrar (`cuentas.py`). Lo que venció antes de la fecha elegida para el cliente no suma:
`parametro --cliente comercio-ejemplo --nombre deuda_vieja_antes_de --valor 2026-01-31`. No se corre sola: se cambia cuando alguien revisa lo viejo. Sin esa fecha, 365 días para atrás. No usa los saldos de Tesorería de Tango: no son la caja.

También trae el detalle de Tesorería (`A tesoreria detalle 2026-01-31.xlsx`): lo que Tango registró en cada cuenta, por comprobante. Es la única lista de Tango que no es una foto completa: trae los últimos meses, y lo anterior queda guardado.

Y las ventas (`A ventas detalle 2026-01-31.xlsx`): un renglón por comprobante y artículo, con el vendedor de ese comprobante. Son la pantalla «Ventas»: facturado sin IVA, menos
bonificaciones y notas de crédito; las notas de débito y los cheques rechazados cargados con factura van aparte. El código y nombre del artículo y la provincia pueden faltar: ahí no se ofrecen esos cruces. También trae un tramo.
Con eso y los bancos, «Bancos y Tango» (`cruce.py`) compara mes a mes qué está igual, qué falta en Tango y qué no aparece en el banco. Las reglas para emparejar son las de `lector/cruce.py`, el mismo archivo que usa el cruce de los miércoles: si se cambia ahí,
cambia en los dos lados. Qué cuenta de Tango es cada cuenta del banco sale del bloque `cruce` de `clientes/<cliente>/perfil.json`; sin ese bloque, la pantalla no aparece. Lo de los últimos 7 días va aparte. El resultado de un mes tarda hasta 2 segundos
la primera vez y queda en memoria hasta que entre otra lista. Si se cambia el perfil, hay que reiniciar el servidor.

Si en la carpeta (o un nivel adentro) está `lista_administracion.json`, la trae también: qué deuda con proveedores es real, según la administración, hasta un día. Lo real suma aunque sea viejo, con su ajuste; lo demás queda en
«Para revisar». Lo que se emitió después sigue las reglas de siempre. Si el archivo viene roto o falta, vale la última lista buena. Para dejar de usarla: el mismo archivo con los dos grupos vacíos y `--confirmar-bajas Lista_proveedores`.

## Bancos y cajas en efectivo

```sh
.venv/bin/python manage.py importar_bancos --cliente comercio-ejemplo --carpeta "/ruta/a/_para la Sheet"
```

Toma el último `para_pegar_bancos_2026-01-31.xlsx` y el último `para_pegar_cajas_2026-01-31.xlsx`, que ya deja ordenados el sistema actual; acá solo se leen. Cada solapa entra entera o no entra.
Se frena si viene vacía, si es más vieja que lo guardado, si trae algo que no sea «Real» o si faltan más de 15 filas y 2% en bancos (60 y 10% en cajas). Después de revisarlo: `--confirmar-bajas Banco_movimientos`.
El saldo de un banco es el último de su extracto. El de una caja es su último cierre más lo que se movió después de ese día (`bancos.py`); sin cierre, dice que falta y no lo inventa.
Dos solapas del Excel de cargas a mano: `Cierres_caja` (cuenta, fecha, saldo) y `Descubiertos` (cuenta, importe). El descubierto nunca se suma a la caja: solo se dice cuánto queda hasta el límite.

Si el cliente tiene la planilla con la solapa Cash, los cierres y los descubiertos salen de la copia en Excel que ella misma deja en Drive, y no hace falta cargarlos de nuevo:

```sh
.venv/bin/python manage.py importar_planilla --cliente comercio-ejemplo --carpeta "/ruta/a/Tablero/fuente"
```

Toma la copia más nueva (`Comercio - Cash Flow 2026-01-31 0900.xlsx`), solo la lee y guarda nada más que esos renglones. Un renglón a medio cargar frena esa lista y deja lo anterior. Si ya se cargaban a mano con el Excel de cargas, la primera
vez pide `--confirmar-bajas Cierres_caja` (o `Descubiertos`): desde ahí manda la planilla.

En la misma carpeta toma `para_pegar_deuda_2026-01-31.xlsx` (cuotas de préstamos) y `para_pegar_impuestos_2026-01-31.xlsx`, si están. Se frenan si faltan más de 15 filas y 40%: pasa cuando se refinancia. Se confirma con
`--confirmar-bajas Cuotas_prestamos` o `--confirmar-bajas Impuestos_a_pagar`. Si la lista tiene más de 35 días, «Cash flow» y Conexiones lo avisan.
«Cash flow» resta las cuotas y los impuestos en su fecha; los que ya vencieron quedan aparte. Los sueldos, los impuestos, las comisiones, los gastos bancarios y los honorarios de todos los meses se estiman con los movimientos ya clasificados (`compromisos.py`): el mes del medio de los
últimos 3 a 6 completos. Para poner el valor justo, se carga en `Deudas` (con vencimiento) o en `Gastos_fijos`: lo cargado a mano reemplaza a la estimación.
Si la factura de un comisionista ya está en Tango, se resta la factura y se descuenta de lo estimado para el mes en que se emitió. Se lo reconoce porque sus pagos anteriores llevan su nombre completo en el concepto y esa categoría.
Si una cuota o un impuesto figura impago pero la plata ya salió (mismo importe, o hasta 5% más en una cuota), no se resta: se muestra aparte y se avisa en Inicio para que corrijan la lista.
«El mes» de quien trae bancos y cajas clasificados (`mes_categorias.py`) muestra en qué entró y en qué se fue la plata por categoría, y controla cuenta por cuenta que eso explique los saldos.
Inicio avisa el día que falta plata (la misma cuenta que «Cash flow») y los descubiertos por vencer, si la planilla tiene la fecha en «Fecha Vto. Final» del renglón del descubierto.
El buscador de arriba (`buscador.py`) mira todas las tablas del cliente: un texto sin importar acentos ni orden, o un importe escrito como venga. El filtro de cada tabla busca igual.

### Ventas

`/c/<cliente>/ventas/` muestra lo vendido por producto, provincia, canal o mes, cruza dos de esas cosas y filtra por las demás. Todo el pedido va en
la dirección, con formato fijo: `desde`, `hasta` (AAAA-MM), `por`, `y`, `medida` (`plata` o `unidades`), `producto`, `provincia`, `canal`. Lo que no
se entiende vuelve a lo normal. La cuenta está en `datos/ventas.py`: usa la misma regla que «El mes» (precio de los productos, sin canceladas,
devueltas ni sin pago) y, si el total no da igual al centavo, no muestra números. Solo pesos. El mostrador se carga por importe, sin producto.

### Respuestas

`datos/respuestas.py` contesta preguntas sin ninguna IA: recibe un pedido con formato fijo y devuelve la frase con el número, el período y lo que hay que
saber (hasta qué día hay datos, qué empresa falta, qué quedó sin provincia). Usa las mismas cuentas que las pantallas. El día que haya IA, ella solo arma el
pedido; `herramienta()` le da el formato, con lo que esa persona puede ver. Lo que no se entiende se rechaza y lo que no está no se contesta como cero. Cada
pregunta queda en el registro de accesos con la acción `respuesta`; las que no salieron bien dicen qué sumar. Para probarlo:

```bash
python manage.py preguntar --cliente ejemplo --usuario ana '{"medida": "vendido", "desde": "2026-11", "hasta": "2026-11", "por": "producto", "cuantos": 5}'
```

Con `--guia` muestra qué se puede pedir. Para sumar algo nuevo, se agrega una `Medida` al catálogo del final del archivo.

### Preguntar desde Claude o ChatGPT

Cada dueño conecta su propia cuenta de Claude o de ChatGPT y pregunta desde ahí. La IA corre en la cuenta de esa persona y la paga ella: finauto no gasta nada.
Se prende con `FINAUTO_ASISTENTES=1` (en Render viene prendido); sin eso, esas direcciones no existen. En Conexiones, «Claude o ChatGPT» da la dirección para pegar.

- `datos/asistentes.py`: quién dio permiso y qué se contesta. `datos/vistas_asistentes.py`: las puertas (`/conector/<cliente>` y las dos de `/.well-known/`).
- **Solo lee**, lo mismo que esa persona ve en sus pantallas y solo de ese cliente. Tres herramientas: `consultar` (el motor de Respuestas), `vencimientos` y `para_resolver`.
- Entra con OAuth, como pide el protocolo MCP (versión 2026-07-28 y las tres anteriores). Los dos programas aceptados están escritos en `PROGRAMAS`, con la única
  dirección a la que pueden volver. Si alguna de las dos empresas la cambia, hay que cambiarla ahí.
- La llave dura una hora y se renueva sola; sin uso, a los 30 días hay que dar permiso de nuevo. En la base queda la huella, nunca la llave.
- Se corta en el momento con «Desconectar», al cambiar la contraseña, al sacarle el acceso a la persona o al apagar el cliente. Cada pregunta queda en el registro de accesos.

### Ingreso de la gente de un cliente

Nadie de un cliente entra hasta que se lo habilita, y ve solamente lo de su empresa. La contraseña la elige cada persona con un link que
sirve una vez y vence en 3 días. Para quien se la olvida, `clave` da un link nuevo.

```sh
.venv/bin/python manage.py usuario_cliente alta --cliente comercio-ejemplo --usuario persona --rol dueno --direccion https://plataforma.ejemplo.com
.venv/bin/python manage.py usuario_cliente clave --usuario persona --direccion https://plataforma.ejemplo.com
.venv/bin/python manage.py usuario_cliente ver --cliente comercio-ejemplo
.venv/bin/python manage.py usuario_cliente baja --cliente comercio-ejemplo --usuario persona
```

- `dueno`: Inicio, Cash flow, Por pagar, Por cobrar, Extractos, Pagos y cobros, Bancos y Tango, El mes, Ventas, Stock y Conexiones.
- `operativo`: Pagos y cobros, Bancos y Tango, Stock y Conexiones. No ve saldos, caja ni ventas del mes.
- Tablas, Historial, Buscar y las descargas son solo del equipo de finauto. Qué ve cada rol está en `PANTALLAS`, en `datos/acceso.py`.
- Si el usuario ya existe en otro cliente, el alta frena: con `--es-la-misma-persona` se le suma este cliente y entra con la contraseña que ya tiene.
- La baja corta en el momento, aunque la persona tenga la página abierta. Todo queda en el registro de accesos.

### Por pagar
La primera pantalla donde se hace algo y no solo se mira (tarea 177). Junta lo que falta pagar de Tango, las cuotas, los impuestos, los contenedores, la planilla y los comprobantes cargados ahí mismo (`gestion.py` hace las cuentas, `vistas_pagos.py` las pantallas).
- **Marcar pagado** (todo o una parte), **Otra fecha**, **Adjuntar** y **Cargar comprobante**. Todo se deshace. Nada de esto escribe en Tango, en los bancos ni en las planillas: queda en las tablas `Marca`, `Comprobante` y `Adjunto`.
- **Los datos de la factura se leen solos** al elegir el archivo (tarea 181), en PDF o foto, sin IA y sin mandar nada afuera. `conectores/comprobante.py` abre el archivo en un proceso aparte: primero el código QR de ARCA y después el texto del PDF, para el vencimiento, el nombre y lo que falte. `lectura.py` arma lo que se propone: el nombre sale de la última vez que se cargó ese CUIT, de Tango o de la factura. Lo que no se lee con seguridad queda vacío y nunca se carga solo. Avisa si es una nota de crédito, si trae varias o si va del otro lado. Lo leído queda en `Adjunto.leido`: con eso la foto y el PDF de una misma factura se reconocen como una.
- Lo marcado se resta hoy en Cash flow hasta que el saldo de esa cuenta sea de ese día o posterior. Lo que salió de «Otra» cuenta no se resta.
- Los archivos (PDF, JPG o PNG, hasta 10 MB) viven en la base, así entran en el respaldo. El tipo se mira en el contenido.
- Guarda el dueño del cliente o quien tenga el permiso `administrar_todos_los_clientes`. El operativo no ve la pantalla.
- **La base no se puede rehacer de cero sin perder lo marcado:** cada marca apunta a la clave del renglón. Hay que importar siempre sobre la misma base.

### Facturas por mail
En Por pagar, «Por mail» (tarea 213). Cada cliente tiene su dirección, `facturas+código@finauto.com.ar`. Lo que llega queda en una bandeja: **no cuenta en ningún número** hasta que una persona la carga.
- `datos/correo.py` recibe, abre y lee; `datos/vistas_correo.py`, las pantallas. Se prende con `FINAUTO_MAIL_FACTURAS` (la dirección sin código; en Render ya viene puesta).
- Quién lo mandó no está comprobado: cualquiera puede escribir cualquier remitente. Por eso nunca se carga sola. Si la dirección se filtra, «Cambiarla» apaga la anterior.
- Entran PDF e imágenes de hasta 10 MB. Los logos de las firmas se descartan por tamaño. Hasta 200 por día y 300 en espera. Lo descartado se borra a los 60 días.
- **En Cloudflare:** la regla de `facturas@` manda al programa `finauto-facturas`, que es `correo/trabajador.js`, con la variable `PLATAFORMA`. Las subdirecciones (lo que va
  después del `+`) están prendidas. Si cambia la dirección web de la plataforma, hay que cambiar `PLATAFORMA`. `contacto@` tiene su propia regla y no se toca.

### Por cobrar
La otra mitad (tarea 178), con el mismo motor. Junta las facturas y los cheques en cartera de Tango, lo cargado a mano y lo que Mercado Pago tiene con fecha de liberación (eso se ve, no se marca).
- **Marcar cobrado** suma a la caja, hoy, hasta que el saldo de esa cuenta sea de ese día o posterior.
- **Con un cheque:** la factura queda cobrada y aparece el cheque con su fecha. Si después llega por Tango, es uno solo. Para deshacer la factura, primero se deshace lo marcado en el cheque.
- **El resto es retención o descuento:** salda la factura y a la caja va lo que entró. También está en los pagos.
- Lo vencido no se cuenta como ingreso hasta ponerle otra fecha. Los cheques con fecha pasada van en «Cheques para revisar», sin sumar.
- **Pagar con un cheque propio** (tarea 182): igual que al cobrar. El cheque queda en «Cheques propios» y se resta el día de su fecha; cuando se debita, se marca pagado. Con fecha pasada y sin marcar, se sigue restando.
  Una factura y su cheque tienen el mismo nombre y el mismo importe: `pagado_con_cheque` evita que lo marcado en una haga desaparecer al otro.

### Conexiones
- `/c/<cliente>/conexiones/`: qué sistemas entran, hasta qué día llega cada uno y cómo está. Tocando uno se abre su ficha.
- Mercado Libre y Mercado Pago se conectan ahí: entrar, pegar el código, ver con qué cuenta quedó y **Traer los datos**. Antes de ese botón no se baja nada.
- **Desconectar** borra el permiso y frena las bajadas; lo que ya entró queda. Tiendanube y el dólar solo se pausan.
- Guarda el dueño o quien tenga `administrar_todos_los_clientes`. El operativo mira.
- En el servidor la bajada la toma la tanda (`correr_bajadas`). En la Mac (`FINAUTO_DEBUG=1`) arranca enseguida en un proceso aparte, con `--hasta-terminar`.
- El detalle técnico de todos los clientes sigue en `/estado/`, solo para el equipo.

### Extractos

Se entra desde Inicio, en «Dónde está la plata» (tarea 179). Se sube el PDF o el Excel del banco, se mira qué trae y se aprieta **Cargar**. Se puede **Quitar**.
- `conectores/extracto.py` lo lee en un proceso aparte con los lectores de siempre (`lector/extractos.py`). Si la cuenta no cierra, no entra.
- Queda en la tabla `Extracto` y se suma al leer (`extractos.sumar`, desde `bancos.datos`). No se escribe sobre las listas: la bajada siguiente no lo borra ni lo repite.
- Un movimiento es el mismo si coinciden cuenta, día e importe, contando cuántos hay. El saldo de un día que está en los dos lados es el del que trae más movimientos.
- Un banco que ya entra conectado (`Cuenta`) no se carga a mano.

### Pantalla interna de finauto

Con el entorno de la plataforma instalado, corré `./.venv/bin/python manage.py usuario_finauto --usuario operador`
desde esta carpeta. Te pide la contraseña dos veces, sin mostrarla, y habilita solamente el permiso de lectura
interna. Si la persona ya existe, pide confirmación y conserva los permisos que tenía.
Después hacé doble clic en `abrir.command`: abre el navegador y deja el servidor en tu propia computadora.
Si faltan migraciones o el puerto está ocupado, avisa; no aplica migraciones. Para apagarlo, usá Control+C en esa terminal.
Entrás por Inicio: la caja, lo que hay para resolver y los números del mes. El ojo que tapa los importes, el panel abierto y las cuentas elegidas se recuerdan en ese navegador.
En «Cash flow» están los próximos 30 días con lo que ya tiene fecha e importe, y los casos «¿Y si…?». No cuenta ventas nuevas ni cambia datos.
En «Pagos y cobros», solo para clientes con Tango, está lo que falta cobrar y pagar, cuándo vence, quién más debe, los cheques y lo que hay que revisar, por empresa.
Con Tango, «Cash flow» suma las facturas a cobrar y los cheques el día que vencen y resta lo que hay que pagar, con lo vencido hoy. Lo que los clientes deben vencido no se cuenta. Sin sueldos, impuestos ni préstamos, salvo que estén cargados.
En «Stock» está cuánto queda de cada producto (último conteo + llegadas − ventas − mermas), para cuántos días alcanza, qué viene y cuánta plata hay parada.
Usa dos parámetros del cliente: `parametro --nombre plazo_reposicion --valor <días>` y `factor_costo` (cuánto suma nacionalizar sobre el FOB, si falta el costo final).
En «El mes», «Caja mes a mes» dice con cuánto empezó y terminó cada mes; si no cierra con lo que entró y salió, muestra la diferencia.
En las otras pantallas podés elegir cliente y mes, consultar tablas, bajar el Excel filtrado y ver qué cambió entre lecturas.
No permite modificar los datos. Los valores sin fuente se avisan; no se presentan como ceros.

### Diseño

Un solo estilo para todas las pantallas (`static/datos/estilo.css`, colores arriba de todo) y un solo archivo de JavaScript (`pantalla.js`): sin él todo se lee igual, menos los gráficos, que tienen su tabla al lado.

- **Sin aclaraciones a la vista.** Nombres cortos; cómo se calcula va plegado al pie. Lo que falta o está viejo sí se ve, con color.
- Rojo: negativo, vencido o urgente. Ámbar: a revisar. Verde: ingresos y lo que mejora. Bordó: dónde estás parado.
- El panel de la izquierda se abre al pasar el mouse o con el teclado y la pantalla se acomoda. «Dejar abierto» lo fija.
- Los logos de los bancos están en `static/datos/logos` y se reconocen por el nombre (`LOGOS`, en `inicio.py`). Un banco sin logo muestra su inicial.
- Las letras y los logos salen de la plataforma: la página no pide nada a otro sitio.

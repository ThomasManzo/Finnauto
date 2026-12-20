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

Django crea una base de prueba aparte y la borra al terminar. Los comandos de consola los opera quien administra la base. Para futuras pantallas con sesión, `datos.acceso.para_usuario(usuario)` comprueba la membresía al consultar y guardar. Solo permite editar cuentas y parámetros; los datos importados se corrigen desde sus fuentes. El historial se consulta por cliente y los originales no se exponen por esta entrada. El permiso explícito `datos.ver_todos_los_clientes` amplía la lectura. Para guardar, sigue haciendo falta una membresía en el cliente. El alta de clientes, la asignación de membresías quedan a cargo de quien administra la base. Las cotizaciones se importan por cliente.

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

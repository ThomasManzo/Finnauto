# Plataforma Finauto

Esta carpeta contiene la base común y los comandos para copiar y revisar datos del piloto de e-commerce. Se usa desde la Terminal de la Mac. Cada cliente tiene sus cuentas, ventas y demás datos en la misma base. El dólar se comparte.

## Preparar la plataforma

Desde la raíz del repo, pegar este bloque en la Terminal:

```sh
cd plataforma
python3.13 -m venv .venv
.venv/bin/pip install -r requirements.txt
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

El comando muestra el resultado de cada archivo. `ok` indica que lo leyó completo, `parcial` que rechazó algunas filas, y `fallo` que faltó el archivo o la carga de ese archivo no entró. Si hubo un error de contenido, la corrida guarda números de registro o de grupo para revisar. Cargar de nuevo una carpeta idéntica deja sus filas como repetidas. Las ventas que cambiaron se actualizan con el conjunto de productos que trae la nueva copia.

## Consultar el resumen

```sh
.venv/bin/python manage.py resumen --cliente comercio-ejemplo --mes 2026-11
```

Para guardar el resumen privado, la carpeta de destino ya se creó al preparar la plataforma:

```sh
( umask 077
  .venv/bin/python manage.py resumen --cliente comercio-ejemplo --mes 2026-11 > ~/finauto-plataforma/resumen_2026-11.txt
)
```

Las fechas, los signos y las fórmulas están en [MAPEO.md](datos/MAPEO.md).

## Verificar con ejemplos inventados

```sh
export FINAUTO_DEBUG=1
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check
.venv/bin/python manage.py test
```

Django crea una base de prueba aparte y la borra al terminar. Los comandos de consola los opera quien administra la base. Para futuras pantallas con sesión, `datos.acceso.para_usuario(usuario)` comprueba la membresía al consultar y guardar. El permiso explícito `datos.ver_todos_los_clientes` amplía la lectura. Para guardar, sigue haciendo falta una membresía en el cliente. El alta de clientes, la asignación de membresías y las cotizaciones quedan a cargo de quien administra la base.

# Tarea 183: los datos se ponen al día solos

Hoy la base de la plataforma es una foto: para ver lo de hoy alguien tiene que importar a mano.

## Qué hace
- Con la plataforma abierta en la Mac, toma sola los archivos que cada cliente **ya** deja en su carpeta. Solo los lee.
- En «Conexiones», el botón **Actualizar** lo hace en el momento.

## Reglas
- Usa los comandos de siempre (`importar_csv`, `importar_tango`, `importar_bancos`, `importar_planilla`, `importar_cargas`), con sus frenos.
- Importa solo si algún archivo cambió, y no más de una vez cada 3 horas: de cada versión se guarda el original y ocupa lugar.
- Un archivo tocado hace menos de un minuto puede estar a medio escribir: espera a la próxima.
- Si algo falla, no pisa nada, se ve en «Conexiones» y se reintenta a las 6 horas o cuando el archivo cambia.
- Las carpetas van en un archivo privado (`FINAUTO_ARCHIVOS`), fuera del repo. Sin él, nada de esto aparece.

# 140 — Plataforma: respaldos comprobados y lista para arrancar en un servidor
Estado: en curso (Claude; Codex y Astra sin cupo hasta el 26/12/2026)

## Contexto
Thomas pidió el 22/12/2026 seguir con la infraestructura antes que con lo visual. Hoy la plataforma solo anda en la Mac, no tiene respaldos y,
con el modo de desarrollo apagado, no sabe servir los estilos ni deja registro de los errores. Esta tarea resuelve lo que no depende de contratar
nada. Va encima de la rama de la 138 (los estilos nacen ahí): **se mergea después de la 136 y la 138**. No cambia nada de lo que ven los clientes.

**Repo público: nada de datos reales, claves ni direcciones de servidores.** Pruebas con datos inventados.

## Qué hacer
### 1. Respaldos (`manage.py respaldo`)
- `crear --carpeta X`: copia completa de la base en un solo archivo **cifrado**, con permisos 600. La clave va en `FINAUTO_CLAVE_RESPALDO`, distinta
  de `FINAUTO_CLAVES_CIFRADO` (si son iguales, no arranca). El archivo lleva adentro un inventario: por tabla, cuántas filas y una huella del
  contenido, sacados **de la misma foto** que la copia. Nunca pisa un archivo, no deja archivos a medias ni datos sin cifrar en el disco, y rechaza
  carpetas dentro de un repo.
- `probar --archivo X`: restaura en un Postgres descartable, compara contra el inventario y lo borra. No toca la base en uso. Código 1 si algo no
  da igual. Un archivo cortado, alterado o con otra clave se rechaza.
- `restaurar --archivo X`: recuperación de verdad en la base que diga `FINAUTO_DB_DESTINO_URL`. Solo si esa base está **vacía**: nunca pisa ni borra.
  Compara igual que `probar`.
- La contraseña de la base nunca va como argumento de un programa ni aparece en los mensajes. Los errores no muestran datos.

### 2. Arranque como servidor
- `finauto/wsgi.py`, Gunicorn, y WhiteNoise para los estilos y las letras, sin pedir nada a otros sitios.
- Con el desarrollo apagado, sin `FINAUTO_DB_URL` no arranca: nunca abre por error la base local.
- Los errores van a la salida del servidor (hoy se pierden), sin claves. Páginas propias para "no encontrado" y "error", en castellano.
- `/salud/`: responde `ok` o 503 si no llega a la base. No pide ingreso, no muestra datos y no depende del dominio ni de HTTPS, para que el proveedor
  pueda consultarla.

### 3. Queda afuera
Contratar y configurar el servidor, guardar los respaldos fuera de él, el horario automático, los avisos al celular, el ingreso con código por mail,
el segundo factor y el usuario de la base con menos permisos.

## Archivos permitidos
`plataforma/finauto/`, `plataforma/requirements.txt`, `plataforma/LEEME.md`, `plataforma/datos/respaldo.py` (nuevo), `plataforma/datos/seguridad.py`,
`plataforma/datos/management/commands/respaldo.py` (nuevo), `plataforma/datos/templates/`, `plataforma/datos/pruebas/`, `.gitignore` y esta consigna.
Sin modelos ni migraciones.

## Pruebas (datos inventados)
1. Crear, probar y restaurar: mismas filas y misma huella; las protecciones contra cambios del historial siguen activas en la base restaurada.
2. Se rechaza: archivo cortado, alterado, con partes cambiadas de lugar, clave equivocada, falta de clave, clave repetida con la de secretos.
3. Un cambio en una fila de la base restaurada, sin cambiar la cantidad, hace fallar la comparación.
4. `restaurar` sobre una base con tablas se niega y no la modifica. `crear` no pisa archivos, y si falla no deja nada.
5. Datos que entran mientras se copia no rompen la comparación.
6. Arranque de verdad con el desarrollo apagado: estilos y letras se sirven, los errores quedan registrados y `/salud/` da 200, y 503 sin base.
7. Las 214 pruebas anteriores siguen pasando.

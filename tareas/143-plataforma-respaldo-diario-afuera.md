# 143 — Plataforma: respaldo diario fuera del servidor y permisos de la base
Estado: lista para revisión (la hizo Claude; Codex y Astra sin cupo hasta el 26/12/2026)

## Contexto
Va encima de la 142 y usa los respaldos de la 140. La cuenta de almacenamiento la crea Thomas. **Repo público: nada de datos reales ni claves.**

## Qué hacer
- La tanda hace un respaldo por día: lo crea, lo prueba restaurándolo, lo sube y lo vuelve a bajar para comprobar que llegó igual. Sirve cualquier
  almacenamiento compatible con S3.
- El programa **nunca borra** respaldos: cuánto se guardan se define en el almacenamiento, para que nadie con acceso al servidor pueda eliminarlos.
- Si pasan más de 26 horas sin un respaldo bueno, entra en los avisos de la 141. Si falta configurarlo en un servidor, también.
- Comando para traer el último respaldo y probarlo.
- `manage.py usuario_base`: crea o ajusta un usuario de Postgres para la aplicación que no puede vaciar tablas, cambiar su estructura ni tocar los
  originales, el historial y el registro de accesos.

## Pruebas
Contra un almacenamiento de mentira en la misma máquina: subida, archivo que llega distinto, sin conexión, clave mal; aviso; una vez por día; el usuario
de la base puede trabajar y no puede lo prohibido.

## Qué hice
- `datos/afuera.py` (subir, bajar, listar, el de todos los días), acciones `respaldo afuera` y `respaldo traer`, comando `usuario_base`. La tanda lo
  corre después de las bajadas y antes de los avisos. Sin dependencias nuevas ni migraciones.
- La firma de los pedidos se comprueba con dos ejemplos publicados por Amazon.
- Probado: 9 pruebas nuevas contra un almacenamiento de mentira en la misma máquina. El usuario limitado importa datos y hace el respaldo; se le
  rechazan once operaciones prohibidas.
- **No probado:** un almacenamiento real. Falta la cuenta.

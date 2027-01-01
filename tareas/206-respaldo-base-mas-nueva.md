# 206 · Que el respaldo se recupere aunque la base del servidor sea más nueva

**Pedido (Thomas, 31/12/2026):** que el servidor ande bien. Al probarlo, el respaldo se creaba pero no se podía recuperar.

## Causa
Render corre Postgres 18.7 y nuestros programas de respaldo vienen con la 18.6 (no hay paquete más nuevo). Desde la 18.7, cada columna lleva un
número interno (`pg_attver`) que las versiones anteriores rechazan. PostgreSQL lo considera esperable: no asegura volver a una versión anterior.

## Qué se hace
- Al recuperar, `pg_restore` arma el texto, se saltean esos renglones y `psql` lo carga. Nunca se miran ni se tocan las filas de una tabla.
- Sigue entrando todo o nada: recién se cierra la carga cuando la lectura terminó entera y sin fallas.
- El control posterior (cantidad de filas, huella, reglas e índices) no cambia.

## Qué hice (Claude, 31/12/2026)
- Dos pruebas nuevas: el filtro, y que un corte a la mitad no deje nada.
- Probado en el servidor de prueba con datos inventados: 46 tablas, 28.477 filas, igual al original.

# Tarea 180: conectar sistemas desde la plataforma

Pedido de Thomas (27/12): «que se pueda conectar con x o y […] que se pueda gestionar desde la propia plataforma».

## Qué hace
- **Conexiones** pasa a ser una pantalla de cada cliente: qué sistemas entran, hasta qué día llega cada uno y cómo está.
- Tocando uno se abre su ficha: conectar, traer los datos, actualizar ahora, pausar, volver a conectar o desconectar.
- **Sumar** muestra lo que falta conectar: Mercado Libre, Mercado Pago, dólar y banco (sube el extracto).
- El detalle técnico de todos los clientes sigue en `/estado/`, solo para el equipo.

## Reglas
- Conectar son dos pasos: autorizar y, con el nombre de la cuenta a la vista, **Traer los datos**. Hasta ese momento no se baja nada.
- Una cuenta de otro cliente, o distinta de la que ya tiene datos guardados, no se acepta.
- Las ventas de Mercado Libre necesitan también el permiso de Mercado Pago: se prenden solas cuando están los dos.
- El código y las claves nunca se muestran, no quedan en el registro ni en la dirección.
- Desconectar borra el permiso y frena las bajadas; los datos que ya entraron quedan. El de Tiendanube solo se pausa: pedir otro anularía el que usa hoy el cliente.
- No se pausa ni se desconecta en medio de una bajada.
- La página no espera la bajada. En el servidor la toma la tanda; en la Mac, que no tiene tanda, arranca un proceso aparte.
- Hacen cambios el dueño y el equipo. El operativo mira.
- Sin tocar nada, todas las pantallas muestran los mismos números.

## Qué hice
- Pantalla y ficha: `vistas_conexiones.py`, `conexiones.html`, `conexion.html`. Las acciones están en `conexiones.py` (`Conector`).
- `bajadas.cambiar` activa, pausa o reintenta: todas las bajadas del sistema o ninguna. Lo usan la pantalla y el comando `bajada`, de a uno por cliente (`bajadas.turno`).
- La cuenta se compara también con lo ya bajado, aunque el permiso se haya borrado, y con la de los otros clientes.
- En Tango, una lista vieja no hace pasar por viejo a todo: se muestra aparte.
- Sin migraciones.

## Cómo se probó
- 1.265 pruebas, 19 nuevas. Las 14 pantallas de importes, iguales que antes.
- En una base de ensayo: el dólar se conectó, bajó de internet, se actualizó, se pausó y siguió. Mercado Libre rechazó un código inventado. Computadora y teléfono.
- **Sin probar:** autorizar una cuenta real de Mercado Libre o Mercado Pago. Se probó con respuestas de mentira.

## Revisión de Astra
Dos pasadas. Corregido: cuenta desconectada que podía tomar otro cliente, cambios a la vez, pausas a medias, tope de vueltas, consola con el mismo turno que la pantalla. Esto último lo pidió en la pasada de cierre y se hizo después: no lo volvió a mirar.
Queda así: reconectar un sistema que ya estaba activo sigue bajando solo (es la misma cuenta), y el campo del código es visible (sirve una vez y vence en minutos).

## Límites
- Tiendanube no se conecta desde la pantalla: pedir otro permiso anularía el que usa hoy el cliente.
- La página que da el código dice que se lo manden a Thomas. Cambiarla necesita su OK: la usan los clientes hoy.
- Antes de conectar a un cliente que ya bajaba por la Mac: `manage.py memoria traer` (la publicidad de más de 90 días no se puede pedir de nuevo).

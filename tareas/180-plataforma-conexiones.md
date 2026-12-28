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

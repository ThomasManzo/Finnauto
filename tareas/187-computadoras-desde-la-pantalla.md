# Tarea 187: sumar y apagar computadoras desde «Conexiones»

Antes había que hacerlo por consola (`llave_envio`). El comando sigue y usa la misma lógica (`computadoras.py`).

## Qué hace
- Conexiones → Computadoras (solo el equipo de finauto): cuáles mandan archivos, cuándo se comunicó cada una y si lo último no entró.
- Sumar: nombre, el código que muestra `enviar.py --crear-llave` en esa computadora y qué manda. Apagar: deja de poder mandar.

## Reglas
- La llave no pasa por la pantalla: se crea y queda en la computadora. El código es la huella y no sirve para entrar.
- Desde la pantalla no se pisa una computadora que ya anda: primero se apaga. Por consola sí se puede cambiar.

## Qué hice (28/12/2026)
- `computadoras.py`, la vista `computadoras` y su plantilla. El comando `llave_envio` usa lo mismo.

## Revisión de Astra (28/12/2026)
- Las altas de un cliente van de a una por vez.

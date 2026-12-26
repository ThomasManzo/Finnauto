# 168 · Plataforma: recibir los archivos de otra computadora

Rama `tarea/plataforma-recibir-archivos`, apilada sobre la 167. Programada por Claude (Codex sin cupo). Espera a Astra.

## Por qué
Hoy la plataforma lee los archivos de la misma Mac. En un servidor no los ve: los de cada cliente los juntan otras computadoras.
Falta la puerta por donde se los mandan, sin tocar los programas que ya andan.

## Qué tiene que hacer
- Un programa chico (`herramientas/enviar.py`) que junte la última foto de cada archivo, arme un paquete y lo mande solo si cambió.
  No modifica, mueve ni borra nada. No sigue desvíos y exige `https`.
- Una dirección (`/recibir/<cliente>/<tipo>/`) que lo importe con los comandos que ya existen, con los mismos controles.
- Una llave por computadora: vale para un cliente y para los tipos que se le den, se puede apagar, y de ella se guarda solo la huella.
- Que un paquete malicioso o roto no pueda escribir afuera de su carpeta, llenar el disco ni mostrar datos en los errores.
- Nada se instala en lo de los clientes en esta tarea.

## Aceptación
- Pruebas con datos inventados: camino completo, archivo malo, llave de otro cliente o tipo, llave apagada, frenos y paquetes rotos.
- Con una copia de los datos reales, mandar todo por la puerta tiene que dar lo mismo que importarlo directo.

## Qué hice
- `datos/recepcion.py`, modelo `LlaveEnvio` (migración 0019), comando `llave_envio`, `herramientas/enviar.py` y la guía en `plataforma/LEEME.md`.
- La llave se crea en la computadora que manda y no se muestra nunca: a la plataforma se lleva su huella, que no es secreta.
- Ensayo con una copia real de los dos clientes: todo «repetidas», cero filas nuevas o cambiadas. Segunda vuelta: «sin cambios».
- Queda para después: armar la configuración de cada computadora con los nombres justos, y programar el envío. Con el OK de Thomas.

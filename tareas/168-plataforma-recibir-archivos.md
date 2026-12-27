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
- `datos/recepcion.py`, modelo `LlaveEnvio` (migración 0020), comando `llave_envio`, `herramientas/enviar.py` y la guía en `plataforma/LEEME.md`.
- La llave se crea en la computadora que manda y no se muestra nunca: a la plataforma se lleva su huella, que no es secreta.
- Ensayo con una copia real de los dos clientes: todo «repetidas», cero filas nuevas o cambiadas. Segunda vuelta: «sin cambios».
- Queda para después: armar la configuración de cada computadora con los nombres justos, y programar el envío. Con el OK de Thomas.

**Segunda vuelta, con Astra (26/12).** Ocho puntos corregidos, cada uno con su prueba:
1. Tope a lo que ocupa cada Excel al abrirlo (200 MB) y a lo que manda un cliente por día (300 MB).
2. El error ya no devuelve el nombre del cliente.
3. Apagar la llave corta también lo que estaba llegando.
4. La memoria del envío se escribe aparte y se cambia de una: no pisa otro archivo si el nombre es un enlace.
5. Una foto con fecha imposible no tapa la buena.
6. Volver a un archivo de antes, después de una falla, se manda de nuevo.
7. Un paquete roto se avisa, y cada tipo por su lado: que ande uno no tapa al que dejó de llegar.
8. El resultado se anota con el candado tomado, y dos cuentas del aviso del cruce no se pisan.

Además, la llave queda atada a la dirección con la que se creó.

## Tercera vuelta de Astra
- Apagar una llave corta también lo que se está importando: se controla después de cada archivo.
- El tope de un Excel se controla por el contenido, no por el nombre del archivo.
- `enviar.py` recuerda lo enviado por dirección y por cliente.

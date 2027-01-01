# Tarea 210: llevar los clientes al servidor y cargar juntas las claves que faltan

**Para qué.** El servidor ya anda, vacío. Falta llevarle los clientes con los mismos números que en la Mac, y cargarle de una sola vez el mail y los respaldos.

## Qué hice (Claude, 01/01/2027)
- **Lo cargado a mano viaja** (`datos/cargado.py`, comando `cargado_a_mano`, tipo de envío `cargado`): de qué es cada movimiento, archivos de ARCA, lo de aduana del IVA, vencimientos de
  descubiertos, parámetros, lo que cada banco dejaba usar día por día y cuánto tardó en pagar cada cliente. Solo suma; entra todo o nada. Los archivos de ARCA se vuelven a leer al llegar.
  Si hay algo cargado que todavía no se sabe llevar, lo avisa.
- **Las cargas con sus bloques viejos**: el paquete `cargas` acepta un `rangos.json`, que es el `--rango-mostrador` de siempre.
- **Una sola variable para el mail y los respaldos** (`FINAUTO_SERVICIOS`): completa las que están vacías, no pisa ninguna y no acepta otras.
- Lo que mueve los datos es un programa de esta Mac, fuera del repo: crea una llave que vive solo mientras corre, la apaga al terminar y compara pantalla por pantalla.

## Cómo se probó
- Pruebas nuevas en `test_cargado.py`, `test_recepcion.py` y `test_tanda.py`.
- Ensayo de punta a punta en una base vacía de la Mac: 49 pantallas de 49 iguales entre los dos lados.

## Qué no hace
No prende bajadas, no copia permisos de Mercado Libre ni de Mercado Pago, no crea usuarios y no toca nada de los clientes.

## Lo que marcó Astra (una revisión, 19.699 tokens)
Corregido: la llave se apaga aunque falle la preparación, y solo la propia; si un paquete no entra, no se sigue con ese cliente; los datos se controlan enteros antes de mirar si ya están; la historia
de cobros llega hasta un momento y de ahí en adelante cuenta lo de cada lado, así ninguno vale dos veces; los archivos de ARCA pasan por el mismo control de fechas; se avisa también por reclamos,
contactos y propuestas (una prueba revisa que no se escape ninguna tabla nueva); la comparación mira todo el texto y exige las 49 pantallas abiertas.
No se hizo: cargar primero en un área aparte. El servidor está vacío y volver a correrlo retoma; los importadores ya no dejan un archivo a medias.

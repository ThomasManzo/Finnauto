# 172 · Plataforma: noticias en la cinta de Inicio

Rama `tarea/plataforma-noticias`, apilada sobre la 171. Programada por Claude (Codex sin cupo). Espera a Astra.

## Por qué
Thomas pidió que la cinta de Inicio corra con noticias, además del dólar, las ventas y el próximo pago.

## Qué tiene que hacer
- Hasta seis títulos de economía argentina que le sirvan a una pyme: impuestos, bancos, tasas, sueldos, comercio exterior, consumo. Cada uno con el medio, el día y el link a la nota.
- Solo título, medio y link. Nada del texto de la nota ni fotos.
- Fuente: los canales RSS de Ámbito, que los ofrece para publicarlos en otros sitios. Infobae lo prohíbe para uso comercial: no se usa. Sumar otro medio exige leer antes sus condiciones.
- Se buscan cada hora, desde el servidor. Son iguales para todos los clientes y al medio no le llega nada de ninguno.
- Si el medio no contesta, la cinta sigue con lo demás. No es una falla: no manda mail ni frena la tanda.
- Una noticia vieja no se muestra: dos días; las fiscales, siete.

## Aceptación
- Un archivo raro, enorme, con código adentro o con links a otro sitio no rompe nada ni llega a la pantalla.
- La cinta corre a la misma velocidad aunque tenga más cosas.

## Qué hice
- `datos/noticias.py`: baja tres canales de Ámbito (economía, finanzas y novedades fiscales), una vez por hora y como paso aparte de la tanda. Guarda título, día y link en una tabla
  pública (`Titulares`), sin cliente. Un filtro de palabras deja lo que le sirve a una pyme; saca la cotización del día, lo de afuera y lo de color. Dos de los seis lugares son para lo fiscal.
- Apagadas salvo que el servidor tenga `FINAUTO_NOTICIAS=1`. Así las pruebas nunca salen a internet.
- La cinta mide lo que lleva y ajusta el tiempo: siempre la misma velocidad.
- 1.010 pruebas. Probada con noticias de verdad y los dos clientes, en computadora y teléfono.

## Límites
- El filtro es por palabras: alguna noticia floja puede pasar. Se ajusta en `SIRVE` y `SOBRA`.
- Ámbito ofrece los canales para publicarlos, pero no se encontró un texto que hable de uso comercial. Conviene avisarles por mail antes de vender la plataforma.

## Correcciones de Astra (26/12)
- No sigue redirecciones a otro sitio, y cada canal tiene 20 segundos en total: uno que contesta de a poco no frena el respaldo ni los avisos.
- Un canal roto (o una fecha imposible) no frena a los demás. Si llega una página de error, quedan los titulares anteriores.
- Con el teclado la cinta queda quieta y muestra entera la noticia elegida.

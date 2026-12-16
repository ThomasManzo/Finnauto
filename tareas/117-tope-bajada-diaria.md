# Tarea 117 — Tope de tiempo para la bajada de Mercado Libre / Mercado Pago
Estado: lista para revisión
Rama: tarea/tope-bajada

## Objetivo
Que una bajada de `ingestas/mercado_datos.py` que se cuelga se corte sola al pasar un tiempo máximo,
suelte el candado y deje correr a las demás. Hoy, si la bajada diaria queda trabada, todas las bajadas
rápidas de ventas (las de cada rato) se saltean ("Hay otra bajada en curso; esta se saltea.") y el
tablero se queda sin las ventas del día.

## Contexto
- Pasó el 16/12/2026: la bajada diaria (la de las 6:30, con `--solo-pendientes`) tardó casi 3 horas,
  cuando lo normal son minutos. Mientras tanto ninguna bajada rápida (`--rapida`) entró.
- El candado es `candado()` en `ingestas/mercado_datos.py` (flock sobre `.run/mercado_datos.lock`).
  El sistema operativo lo suelta solo cuando el proceso termina, aunque termine de golpe.
- Cada fuente escribe su CSV de forma atómica (`ml.atomico`) y conserva el anterior si no se completa,
  así que cortar en la mitad no rompe archivos. Lo que no se terminó queda pendiente y la próxima
  corrida diaria con `--solo-pendientes` lo repite.
- Corre en macOS (launchd, con `caffeinate -i`) y también puede correr en Windows: el tope tiene que
  funcionar en los dos (no depender solo de `signal.alarm`, que en Windows no existe).
- No sabemos todavía qué parte se trabó. Por eso, además del corte, el log tiene que decir en qué
  fuente estaba cuando se cortó.

## Decisiones tomadas
- Tope de la bajada completa: **30 minutos**. Tope de la bajada rápida: **10 minutos**.
  Los dos se pueden cambiar con un argumento (`--tope-minutos`), con esos valores por defecto.
- Al llegar al tope: escribir una línea clara en el log (en criollo, con la fuente en curso y los
  minutos), y terminar el proceso con código distinto de 0. No marcar como "bien" la fuente cortada.
- Cada fuente que bajó bien antes del corte sí queda marcada como bien (no se repite).

## Archivos permitidos
- `ingestas/mercado_datos.py`
- `tests/test_mercado_datos.py`
- esta consigna (sección "Qué hice" y `Estado:`)

## Resultado esperado
- Un vigilante de tiempo (por ejemplo un hilo con temporizador que, al vencer, escribe el aviso y
  termina el proceso con `os._exit`) que arranca apenas se toma el candado.
- El estado de las fuentes que ya terminaron bien se guarda en disco a medida que terminan (si hoy se
  guarda solo al final, cambiarlo para que un corte no pierda lo ya bajado).
- Comentarios en criollo que expliquen el porqué.

## Comprobaciones
- Las pruebas que ya existen siguen pasando: `.venv/bin/python -m pytest tests/test_mercado_datos.py -q`
  (o el comando de pruebas que use el archivo).
- Prueba nueva con una fuente falsa que se queda dormida y un tope chico (segundos): el proceso se corta,
  el log dice en qué fuente, el candado queda libre y las fuentes anteriores quedan marcadas como bien.
- Sin datos reales en código ni pruebas (el repo es público).

## Qué hice

- `ingestas/mercado_datos.py`: agregué `--tope-minutos`, con 30 minutos para la diaria y 10 para
  la rápida. Acepta decimales y rechaza valores que no sirven para el temporizador. El vigilante
  arranca al tomar el candado y se cancela al terminar, también si hay una excepción.
- Al vencer el tope, escribe en stderr (con vaciado inmediato) los minutos y la fuente o paso en
  curso, y corta el proceso con código 1. Usa un hilo y `os._exit`, sin depender de alarmas de Unix.
- El estado diario ya se guardaba de forma atómica después de cada fuente buena: conservé ese
  comportamiento y dejé un comentario sobre por qué permite retomar después de un corte.
- `tests/test_mercado_datos.py`: agregué pruebas de los topes, argumentos inválidos, cancelación y
  un corte real en un subproceso con una fuente falsa dormida y un tope de 1,2 segundos. Verifiqué
  el aviso, código 1, CSV anterior intacto, estado de la fuente terminada, candado libre y una nueva
  corrida que retoma sin repetir esa fuente. También probé el corte con `fcntl` deshabilitado.
- Corregí la preparación de las pruebas para simular `mp_saldo.armar_liberaciones`: las bajadas
  falsas no generan sus reportes. Antes de corregirlo confirmé las mismas cinco fallas con el
  código original de la rama, sin el vigilante.
- Comprobación: `.venv/bin/python -m unittest tests.test_mercado_datos -q`: **21 pruebas OK**.
  `pytest` no está instalado en este entorno; usé el ejecutor de la biblioteca estándar que ya
  admite el archivo, sin instalar dependencias. `git diff --check`: OK.
- Todo se probó con datos inventados y carpetas temporales, sin red ni llavero. No hubo ejecución
  en Windows: se verificó aquí la variante sin `flock`; el candado de Windows sigue con el
  comportamiento previo. No quedan dudas de implementación ni se tocaron archivos fuera de la
  consigna. La entrada `.venv` que ya estaba sin seguimiento queda fuera del commit.

## Revisión

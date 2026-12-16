# 118 — Tablero HG: menú del costado que se pueda achicar
Estado: lista para revisión (16/12/2026)
Rama: tarea/menu-plegable

## Contexto
Tablero web de Horizon (Apps Script). Lo que está en /dev = entrega `correcciones_122/` en Drive
(`Clientes/Horizon Global/04 Sistema/Scripts/`), todavía sin publicar. Trabajar sobre una copia en
`correcciones_123/` (copiar toda la 122 y cambiar solo lo necesario). Leer `correcciones_122/INSTALAR.md`.
No tocar el proyecto de Apps Script (lo instala Claude). Nada de datos reales en este archivo ni en commits.

## Problema
El menú oscuro de la izquierda (logo, cliente y secciones) ocupa mucho ancho. En pantallas de notebook,
las tablas anchas (Cashflow por semanas, Rentabilidad) quedan con barra de desplazamiento.

## Qué hacer
1. Un botón en el menú (arriba, al lado del logo) que lo **achique**: queda una franja angosta solo con
   los íconos de cada sección (con el nombre como globito al pasar el mouse) y el contenido ocupa el resto.
   El mismo botón lo vuelve a abrir.
2. Recordar la elección en el navegador (localStorage), así no hay que achicarlo cada vez.
3. En teléfono no cambia nada de lo que hay hoy.
4. Que al imprimir no aparezca el botón y la impresión quede igual que hoy.
5. Mismo estilo visual del tablero (colores, tipografía); animación corta o ninguna.

## Cómo
- Solo `pagina2.html` (si hace falta otro archivo, anotarlo en "Qué hice").
- Pasar `prueba_backend.cjs`, `prueba_pantalla.py` y `prueba_dispositivos_116.py`; agregar una prueba de
  pantalla con capturas del menú abierto y achicado (escritorio y teléfono) en `correcciones_123/capturas`.
- `correcciones_123/INSTALAR.md`: archivos cambiados y huellas SHA-256 (16 primeros). Sección "Qué hice"
  en esta consigna.

## Qué hice

- Copié toda la entrega `correcciones_122/` a `correcciones_123/` en Drive.
  El único archivo de la aplicación cambiado es `pagina2.html`; los `.gs` quedaron
  idénticos a la base. No toqué Apps Script ni publiqué.
- Agregué el botón junto al logo: menú abierto de 248 píxeles o franja de 64 con los
  once íconos y globitos con sus nombres (mouse y teclado). El contenido aprovecha
  el ancho; conserva filtros y navegación. Se recuerda la elección en localStorage
  y funciona también si el navegador bloquea ese almacenamiento. Sin animación.
- Respeté los modos existentes: plegado en el menú lateral de Notebook/Automática
  de escritorio; teléfono y tablet mantienen su barra. La impresión no muestra
  el botón ni los globitos.
- Agregué `prueba_menu_123.py`, las 12 capturas `menu_*.png` en `capturas/` y
  actualicé `INSTALAR.md` con pasos de instalación y huellas SHA-256 (16 caracteres).
  Huella de `pagina2.html`: base `1750f2d6e45b74e9`, entrega `20f8c0c28538b809`.
- Pasaron `prueba_backend.cjs` (441 comprobaciones), `prueba_pantalla.py`
  (70 combinaciones, Rentabilidad/Empresa y A4), `prueba_dispositivos_116.py`
  (55 vistas, sin desbordes ni errores JS) y la nueva `prueba_menu_123.py`.
  Esta última verificó ambas letras, once secciones, teclado, globitos, recarga,
  cambio de tamaño y almacenamiento bloqueado. Comparó contra 122 la geometría
  en teléfono/tablet y la impresión nativa/A4, idénticas con ambas preferencias.
  Revisé las capturas de escritorio y teléfono. Pruebas con datos inventados;
  sin dependencias nuevas.
- Sin dudas de implementación. Queda la revisión e instalación de `pagina2.html`
  por Claude. Solo esta consigna va al commit; código, pruebas y capturas quedan
  en Drive.

- **Agregado del 16/12/2026:** actualicé `pagina2.html` en la misma carpeta
  `correcciones_123/`. Con la preferencia achicada, el mouse abre el menú completo
  superpuesto después de 300 ms y lo cierra 300 ms después de salir. Cruzar rápido
  no lo abre; volver durante la pausa evita que se cierre. La tabla conserva su
  posición, ancho y contenido. El botón sigue fijando y guardando la elección;
  mirar el menú temporalmente no la cambia.
- Tab abre el superpuesto y permite recorrerlo y salir; Escape lo cierra dejando
  el foco en el botón. En notebook táctil, el primer toque abre sin navegar por
  accidente, el siguiente permite elegir y tocar afuera cierra. El botón conserva
  su acción directa. Se probó también mouse y toque en el mismo equipo emulado.
- Amplié `prueba_menu_123.py`: pausas, cruce rápido, reentrada, teclado, fijación
  desde el superpuesto, preferencia conservada, dos tamaños de notebook táctil y
  regreso desde teléfono. Agregué seis capturas `*_superpuesto.png` en `capturas/`
  (cuatro de escritorio con ambas letras y dos de notebook táctil emulada).
- Volvieron a pasar `prueba_backend.cjs` (441 comprobaciones), `prueba_pantalla.py`
  (70 combinaciones, Rentabilidad/Empresa y A4), `prueba_dispositivos_116.py`
  (55 vistas sin desbordes ni errores JS) y `prueba_menu_123.py`. Teléfono/tablet
  conservan la geometría de 122. Impresión nativa y A4 idénticas a 122 también
  con el menú superpuesto. Revisé capturas de escritorio, notebook táctil y teléfono.
- Actualicé `correcciones_123/INSTALAR.md`, incluidos los pasos para reemplazar la
  primera parte ya instalada en /dev. Huella nueva de `pagina2.html`:
  `921c0d24b2f652ea` (anterior: `20f8c0c28538b809`). Los cinco `.gs` siguen idénticos
  a 122. Datos de prueba inventados, sin dependencias nuevas. No toqué Apps Script
  ni publiqué. Queda revisar e instalar este agregado; solo la consigna va al commit.

## Revisión

- 16/12/2026 (Claude): capturas de escritorio revisadas; .gs idénticos a la 122. pagina2.html (20f8c0c28538b809) instalado en /dev y verificado después de recargar. Falta: OK de Thomas para publicar junto con la 116.

## Agregado (16/12/2026, pedido de Thomas)
Trabajar sobre `correcciones_123/` (misma carpeta; actualizar huellas en su INSTALAR.md).
1. Con el menú achicado, en escritorio con mouse: al pasar el mouse por la franja de íconos, el menú se abre
   **superpuesto** al contenido (no lo corre), después de una pausa corta (~300 ms) para que no se abra al
   cruzar sin querer. Al sacar el mouse se vuelve a achicar (con una pausa corta similar).
2. El botón sigue fijando el menú abierto o achicado, como ahora.
3. Pantallas táctiles: teléfono y tablet sin cambios (su barra de siempre). En una notebook táctil, tocar la
   franja abre el menú superpuesto y tocar afuera lo cierra.
4. Teclado: al llegar con Tab a la franja, se abre igual que con el mouse.
5. Impresión sin cambios.
Comprobaciones: las mismas de arriba más capturas del menú superpuesto en escritorio.
- 16/12/2026 (Claude): agregado revisado (captura superpuesta OK, .gs iguales a 122); pagina2.html 921c0d24b2f652ea instalado en /dev y verificado después de recargar.

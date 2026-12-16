# 118 — Tablero HG: menú del costado que se pueda achicar
Estado: consigna (16/12/2026)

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

## Revisión

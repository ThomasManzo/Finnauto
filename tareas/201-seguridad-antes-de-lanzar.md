# Tarea 201 — Seguridad antes de lanzar

**Para qué.** Thomas preguntó (30/12) qué estaba flojo antes de poner la plataforma en un servidor. Esto es lo que se arregla con código.

1. **Lector de PDF al día:** pypdf 6.19 tenía 19 fallas conocidas; pasa a 7.4.2. Pillow 13.0 tiene una sin arreglo publicado, en una función que no se usa.
2. **Páginas cerradas:** cada página le dice al navegador que solo corra nuestros archivos y no mande nada afuera (`PaginaCerrada`).
3. **Ingreso desde un equipo nuevo:** si entra alguien de finauto desde un navegador que no había usado, sale un mail. No pide nada más. Los clientes no reciben avisos.
4. **Respaldo cifrado de la Mac:** fuera del repo, en `~/finauto-plataforma/respaldar_todo.py`. Una vez por día, al abrir la plataforma, manda cifrados la base y los archivos que no están en GitHub, los vuelve a bajar y comprueba que se abren.

**Queda para cuando esté el servidor:** intentar atacarlo, y recuperar un respaldo entero en una base nueva.

# 164 — Pasar el repo a privado sin cortar nada
Estado: en curso

## Contexto
El repo es público y quedaron adentro datos de identificación de un cliente, repartidos en unos 25 archivos y en el historial. Limpiarlos uno por uno
obliga a tocar los lectores de extractos y los bots que corren todos los días, y a reescribir el historial con ramas apiladas esperando revisión. Pasarlo a privado tapa todo
junto, historial incluido, no cambia ningún programa y se puede deshacer.

## Qué depende de que sea público
1. `actualizar.ps1`: la notebook baja `main.zip` de GitHub sin contraseña.
2. La página de vuelta de las autorizaciones de Mercado Libre, Mercado Pago y Tiendanube, en GitHub Pages: con el plan gratis no se publica desde un repo privado.

## Qué se quiere
- `herramientas/publicar_notebook.sh <cliente>` (Mac): arma un ZIP de `main` con lo que esa notebook usa, lo deja en `Scripts/` de la carpeta de Drive del cliente y muestra el comando para pegar allá.
  Sin la plataforma, las consignas ni los otros clientes. Solo si `main` ya está subido a GitHub.
- `actualizar.ps1` lo toma de Drive. Como esa carpeta la puede editar más gente, no instala nada si la huella del ZIP no es la del comando.
  Si algo falla, se detiene antes de copiar. Sigue sin tocar `.venv`, `.run` ni `privado`.
- La página, sin cambios, lista para un repo público aparte que da la misma dirección: así no se tocan las aplicaciones de Mercado Libre, Mercado Pago ni Tiendanube.

## Archivos permitidos
`clientes/navar/herramientas/actualizar.ps1`, `herramientas/publicar_notebook.sh`, `tests/` y esta consigna.

## Pruebas
Qué entra y qué no en el ZIP, que con esos archivos los programas de la notebook arranquen, y que se niegue con `main` sin subir. El `.ps1` no se puede correr en la Mac: se prueba en la notebook.

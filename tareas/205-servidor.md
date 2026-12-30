# 205 · Dejar lista la instalación en el servidor

**Pedido (Thomas, 30/12/2026):** contratar el servidor. La cuenta la crea y la paga él; todo lo demás lo prepara Claude.

## Qué se hace
- `plataforma/render.yaml`: base cerrada a internet, web, tanda cada 5 minutos y preparador de la base. Sin claves.
- `manage.py instalar`: pone la base al día y ajusta el usuario limitado, sin preguntar nada. Se corre con el usuario dueño.
- La web se niega a publicarse si la base no está al día. La versión anterior sigue andando.
- Se acepta la dirección que pone Render, para probar antes de conectar `app.finauto.com.ar`.

## Qué no
- Nada cambia en la Mac ni para los clientes. No se suben datos reales en esta tarea.

## Qué hice (Claude, 30/12/2026)
- Ensayo completo en la Mac con una base vacía y un dueño sin superusuario: instalar dos veces, control previo, web, tanda, respaldo, restauración en otra base.
- Astra marcó 8 puntos. Corregidos: la web ya no recibe las claves de respaldos ni de mail, fecha del preparador, mensaje cuando queda a medias, guía para cambios
  incompatibles y las dos pruebas. Las claves iguales en web y tanda las carga un mismo programa. El de `pg_dump` no aplica: los programas de Postgres 18
  vienen con `embedded-postgres`; se confirma en el servidor.
- Falta: la cuenta de Render (Thomas) y probar en el servidor de verdad.

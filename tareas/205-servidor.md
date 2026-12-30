# 205 · Dejar lista la instalación en el servidor

**Pedido (Thomas, 30/12/2026):** contratar el servidor. La cuenta la crea y la paga él; todo lo demás lo prepara Claude.

## Qué se hace
- `plataforma/render.yaml`: base cerrada a internet, web, tanda cada 5 minutos y preparador de la base. Sin claves.
- `manage.py instalar`: pone la base al día y ajusta el usuario limitado, sin preguntar nada. Se corre con el usuario dueño.
- La web se niega a publicarse si la base no está al día. La versión anterior sigue andando.
- Se acepta la dirección que pone Render, para probar antes de conectar `app.finauto.com.ar`.

## Qué no
- Nada cambia en la Mac ni para los clientes. No se suben datos reales en esta tarea.

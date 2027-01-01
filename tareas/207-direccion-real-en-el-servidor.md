# 207 · Que el servidor anote la dirección de la persona y no la del intermediario

**Pedido (Thomas, 31/12/2026):** probar que el servidor ande bien. Thomas entró desde el teléfono y el Historial guardó direcciones de Cloudflare.

## Causa
Render pone a Cloudflare adelante y no lo documenta. Tomábamos la primera dirección ajena a Render, que es la de Cloudflare. Con eso, el freno de
20 claves erróneas por dirección podía bloquear a alguien por culpa de otro, y el Historial no servía para saber desde dónde entró cada uno.

## Qué se hace
- Solo dentro de Render, se saltea **una** dirección de Cloudflare y se toma la que esa anotó. Lo que esté más a la izquierda no se mira: se puede inventar.
- Las redes son las públicas de Cloudflare. Fuera de Render no cambia nada.

## Qué hice (Claude, 31/12/2026)
- 1.859 pruebas bien. Astra: sin fallas; se sumó la prueba que pidió (fuera de Render no se saltea a nadie).

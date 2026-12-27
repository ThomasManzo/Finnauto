# 141 — Plataforma: bajadas a horario y avisos
Estado: lista para revisión (la hizo Claude; Codex y Astra sin cupo hasta el 26/12/2026)

## Contexto
Va encima de la 140. Todavía no se instala en ningún lado: se deja listo para que el servidor llame a un solo comando cada pocos minutos.
**Repo público: nada de datos reales, mails ni direcciones.** No cambia nada de lo que ven los clientes.

## Qué hacer
- `manage.py tanda`: recorre todos los clientes activos y corre las fuentes activas a las que les toca. Una falla no frena al resto. Dos tandas no se
  pisan: la segunda se retira sola. Después revisa los avisos y, al final, da señal de vida.
- **Avisos por mail**, uno solo por tanda con todo junto. Se avisa cuando una fuente activa falla 3 veces seguidas o lleva más de 26 horas sin una
  bajada buena; se recuerda una vez por día mientras siga; y se avisa cuando se arregló. Sin importes ni textos que vengan de los datos. Si el mail no
  sale, se vuelve a intentar en la próxima tanda.
- **Señal de vida** a una dirección externa (`FINAUTO_URL_LATIDO`): si el servidor se cae, el que avisa es ese servicio, porque deja de recibirla. Si
  hay algo sin resolver, manda la señal de falla. No lleva nombres de clientes.
- Sin configurar el mail o la señal, la tanda funciona igual y lo dice.

## Pruebas
Dos clientes y uno falla; no se repite el aviso; recordatorio; arreglado; mail caído y reintento; señal bien, mal y sin respuesta; dos tandas a la vez;
la clave del mail y la dirección de la señal no aparecen en ningún mensaje; las 228 anteriores siguen pasando.

## Qué hice
- `manage.py tanda` (`datos/tanda.py`, `datos/avisos.py`), tabla `Aviso` (migración 0015) y variables de mail y señal de vida en `settings.py`.
- **Cambié un punto de la consigna:** la señal de vida no marca falla por una fuente caída, solo si la tanda no pudo trabajar o no pudo avisar. Si
  marcara falla por cada fuente, el servicio quedaría en rojo durante días y no notaría que además se cayó el servidor.
- El aviso de "más de 26 horas" no salta si la próxima corrida está en fecha: una bajada buena a las 00:30 tiene la siguiente a las 07:30 del otro día.
- El proceso que sale a internet recibía por el entorno la clave de cifrado y la de Django. Ahora no recibe ninguna variable `FINAUTO_*`, salvo la carpeta de Drive.
- Probado: 14 pruebas nuevas, 242 en total. No probado: un servidor de mail real ni un servicio de señal real (no hay cuentas todavía).

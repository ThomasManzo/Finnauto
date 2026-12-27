# 142 — Plataforma: Mercado Libre, Mercado Pago y Tiendanube directo a la base
Estado: lista para revisión (la hizo Claude; Codex y Astra sin cupo hasta el 26/12/2026)

## Contexto
Va encima de la 141. Hoy esas bajadas corren en la Mac y dejan archivos. **`ingestas/` no se toca**: es lo que usa el cliente todos los días. La
plataforma lo reusa en un proceso aparte. **Repo público: nada de datos reales.**

## Qué hacer
- Fuentes nuevas: `mercadolibre`, `mercadolibre_publicidad`, `mercadopago`, `mercadopago_saldo` y `tiendanube`. Nacen apagadas.
- **Permisos** (`manage.py permiso`): el de Mercado Libre y el de Mercado Pago se renuevan solos y quedan cifrados en la base. Un solo lugar renueva
  y guarda el permiso nuevo antes de usarlo: el viejo deja de servir. Aplicaciones propias de la plataforma, nunca las de la Mac. El de Tiendanube no
  vence y **pedir otro anula el que usa el cliente**: solo se copia, no se puede pedir desde acá.
- El proceso que sale a internet no ve la base, ni las claves, ni el permiso para renovar: recibe solo el permiso corto, por un canal que no queda
  escrito en disco ni en los argumentos.
- **Memoria de las bajadas** (`Guardado`): lo que hoy queda en archivos de la Mac (ventas ya leídas, reportes, publicidad vieja que la API ya no
  devuelve) se guarda en la base, porque un servidor no conserva archivos. De cada venta quedan solo los campos que se usan: sin nombre, dirección ni
  teléfono del comprador. Comando para traer lo que ya está en la Mac, en solo lectura.
- Lo bajado se guarda aunque la corrida se corte por tiempo, y la próxima sigue desde ahí.
- Ventas cada 30 minutos con la búsqueda corta, y una completa por día. El resto, una vez por día. Mercado Pago después de las ventas.

## Pruebas
Con respuestas inventadas, sin internet: renovación, permiso perdido, dos a la vez, falla al guardar; el recorte no cambia ni un número; corte por
tiempo con avance; fuentes nuevas de punta a punta; aislamiento entre clientes. Además, con lo guardado en la Mac y sin conexión: las ventas armadas con
la memoria recortada dan igual que con la original.

## Qué hice
- `datos/permisos.py` (renovador único, comando `permiso`), `datos/memoria.py` (tabla `Guardado`, comando `memoria`), `datos/conectores/ecommerce.py`
  (el proceso aparte) y cambios en `datos/bajadas.py`. Migración 0016. `ingestas/` sin tocar.
- Si rechazan un permiso que por fecha servía, se renueva en el intento siguiente. Antes de renovar se comprueba que la base guarda.
- Si las ventas se recuperan después de una falla, Mercado Pago se repite para vincular los cobros.
- **Error encontrado en lo anterior:** al comparar la historia guardada con el archivo, la hora y los importes se escribían distinto en la base y en
  el archivo. Con dólar y Galicia no se notaba; con ventas y cobros habría frenado la segunda bajada de cada fuente.
- Probado: 24 pruebas nuevas con respuestas inventadas. Con una copia de los datos de un cliente real y sin internet, los seis archivos que arman los
  conectores son iguales, fila por fila, a los que deja la Mac; la memoria recortada da las mismas cuentas que la original.
- **No probado:** una consulta real a los tres servicios. Falta que aprueben la aplicación de Mercado Libre y cargar las credenciales.
- Para saber: cada cambio en las ventas guarda el archivo completo. En un cliente con 7.000 ventas son unos 190 MB por mes como máximo.

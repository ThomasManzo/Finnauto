# 142 — Plataforma: Mercado Libre, Mercado Pago y Tiendanube directo a la base
Estado: en curso (Claude; Codex y Astra sin cupo hasta el 26/12/2026)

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
(pendiente)

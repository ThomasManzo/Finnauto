# 151 — Plataforma: bancos y cajas de un cliente con Tango
Estado: en curso (la programa Claude; Codex y Astra sin cupo hasta el 26/12/2026)

## Contexto
Con la 149 la plataforma sabe qué falta cobrar y pagar, pero no cuánta plata hay: «Caja» dice «Falta el saldo». El sistema actual ya deja todos los días dos Excel con eso resuelto:
`para_pegar_bancos_<fecha>.xlsx` (solapas «Saldos Bancarios» y «Movimientos») y `para_pegar_cajas_<fecha>.xlsx` (solapa «Movimientos»). Cada uno trae la historia entera, no solo el día.
La plataforma lee esos mismos archivos: no vuelve a interpretar extractos ni toca nada de lo que el cliente usa. Va encima de la 149. **Repo público: pruebas con datos inventados.**

## Regla
- Cada solapa es una **foto completa**: entra entera o no entra; lo que ya no está, se da de baja y queda en el historial. La columna ID se ignora: se renumera cada día.
- **Frenos:** vacío; foto más vieja que la última guardada; fecha futura; bajas por encima de 15 y 2% en bancos, de 60 y 10% en cajas (en cajas se corrigen comprobantes de Tango todo el tiempo:
  medido en 77 días, la mayor fue de 59).
- **Saldo de un banco:** el último del extracto. **Saldo de una caja:** el último cierre cargado a mano más sus movimientos posteriores. Sin cierre no se inventa: «Falta el saldo de Caja X».
- Dos solapas nuevas en el Excel de cargas a mano: `Cierres_caja` (cuenta, fecha, saldo) y `Descubiertos` (cuenta, importe): lo acordado con cada banco.
- El descubierto **no es plata propia**: nunca se suma a la caja. Al lado del saldo se dice cuánto queda hasta el límite, banco por banco.
- Un saldo viejo se usa, pero se avisa de qué día es.

## «Caja», lo que viene, con Tango
- Entra: facturas a cobrar que todavía no vencieron, el día que vencen, y cheques de terceros en su fecha. Sale: facturas a pagar y cheques propios.
- Lo vencido **a cobrar no se cuenta** (no hay fecha cierta) y se dice cuánto es. Lo vencido **a pagar se resta hoy**. Ante la duda, resta de más.
- Lo que «Cuentas» manda a revisar no entra. Son las mismas reglas y los mismos números que «Cuentas».
- «¿Y si…?»: los clientes pagan 15 días más tarde; se cobra lo vencido dentro de los 30 días.
- Decir que no están sueldos, impuestos ni cuotas de préstamos, salvo que estén cargados.
- Un cliente sin ventas online no ve «Si se sigue vendiendo» ni las tarjetas de ventas, publicidad y mercadería de Inicio.

## Qué hacer
1. `importar_bancos --cliente X --carpeta Y`: la última foto de cada archivo. `--confirmar-bajas NOMBRE` como en los otros.
2. Inicio y «Caja» con esos saldos. Conexiones: un renglón por banco, con el día al que llega su extracto, y uno por las cajas.
3. Las listas nuevas en Tablas, en el Historial y en la verificación de integridad.

## Archivos permitidos
`plataforma/datos/` (sin migraciones), `plataforma/LEEME.md` y esta consigna. Sin dependencias nuevas.

## Pruebas
Alta, repetición, corrección, baja, vuelta; movimientos iguales el mismo día; frenos y confirmación; columna faltante, celda con error, archivo roto; cierre + movimientos, cierre nuevo que reemplaza, movimiento del mismo
día del cierre; caja sin cierre; descubierto; saldo viejo; la caja futura contra una cuenta a mano; cada «¿Y si…?»; cliente sin Tango idéntico a la 149; otro cliente; verificación.

## No entra
Leer extractos de bancos en la plataforma, «El mes» por categorías, cuotas de préstamos, sueldos e impuestos, la lista de la administración y la bajada automática.

## Qué hice

## Revisión

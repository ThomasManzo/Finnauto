# 153 — Plataforma: los cierres de caja y los descubiertos salen de la planilla
Estado: programada, espera la revisión de Astra (Codex y Astra sin cupo hasta el 26/12/2026)

## Contexto
Desde la 151 la plataforma sabe cuánta plata hay en cada caja y cuánto queda de descubierto, pero los cierres de caja y los descubiertos acordados hay que cargarlos a mano otra vez: hoy viven solo en la planilla de Google del cliente.
Esa planilla ya deja sola, cada vez que importa algo, una copia completa en Excel en Drive (`Tablero/fuente/<cliente> - Cash Flow <fecha> <hora>.xlsx`, tarea 52). Se lee esa copia: **no se toca la planilla ni sus scripts, ni hace falta una clave nueva.**
Va encima de la 152. **Repo público: pruebas con datos inventados.**

## Regla
- Comando `importar_planilla --cliente --carpeta`: toma la copia más nueva (fecha y hora del nombre).
- **Cierres de caja:** solapa `Saldos Bancarios`, los renglones de una «Caja …» que no salieron de un extracto. Los bancos no: ya entran por su lista. Si hay un saldo de banco puesto a mano, no se toma y se avisa.
- **Descubiertos:** solapa `Deuda Bancaria`, solo la tabla de líneas de crédito (no el cronograma de cuotas que puede venir abajo), los renglones de descubierto con importe acordado. Mismo criterio que la pantalla Cash: suma por banco.
  Sin importe acordado no es cero: no se informa.
- De la copia se guarda solo lo que se usa, no la planilla entera: trae mucho más de lo que hace falta y cambia a cada hora.
- Cada lista entra entera o no entra. Un renglón a medio cargar frena esa lista y deja lo anterior. Los cierres se acumulan: se frena si faltan más de 2 y 10%. Descubiertos: si falta más de la mitad.
- Si ya había cierres o descubiertos cargados a mano por el Excel de cargas, no los pisa sin `--confirmar-bajas`.
- Conexiones muestra un renglón «Planilla», con la fecha de la copia, y avisa si quedó vieja o falló.

## Archivos permitidos
`plataforma/datos/` (sin migraciones), `plataforma/LEEME.md` y esta consigna. Sin dependencias nuevas.

## Pruebas
Elegir la copia más nueva; alta, repetición, corrección, baja y freno; renglón a medio cargar; solapa o columna que falta; banco cargado a mano; cronograma debajo de las líneas; dos líneas del mismo banco; descubierto sin importe; dos cierres
de la misma caja el mismo día; lo cargado antes a mano; que el original guardado no tenga nada más; Conexiones, Tablas, Historial y verificación; el saldo de la caja y el descubierto en Inicio.

## No entra
Leer la planilla por internet, cambiar los scripts del cliente, y correr sola a horario (con el servidor).

## Qué hice
La programó Claude, porque Codex no tenía cupo.
- `adaptadores/planilla_excel.py` y el comando `importar_planilla`: buscan la copia más nueva, recortan lo que se usa y lo publican con los mismos frenos y la misma verificación que las demás listas. Sin tablas ni migraciones.
- El original que se guarda es el recorte (`planilla.json`), no la planilla. Traer dos veces lo mismo no lo guarda dos veces.
- `publicar_foto` (compartido con la 149 y la 151) acepta también el contenido ya recortado, y no pisa sin confirmar lo que se cargó con el Excel de cargas.
- Conexiones: renglón «Planilla». Los cierres que vienen de ahí ya no figuran como carga a mano.
- Comprobado con datos reales en una copia descartable: los saldos de las siete cuentas, en los siete días que muestra la pantalla Cash, iguales a los de la planilla, y los descubiertos también.
  La solapa «Cash histórico» puede diferir: guarda cada día como estaba al salir del Cash, y después el sistema de gestión corrige comprobantes. Los movimientos de hoy de la planilla y de la lista son los mismos.
- A un cliente sin planilla no le cambia nada: diez pantallas iguales a las de la 152. Batería completa bien, con 12 pruebas nuevas.

### Para más adelante
- Correrlo solo, a horario, con el servidor. El vencimiento de cada acuerdo de descubierto está en un texto libre: para avisar antes de que venza hace falta una columna con la fecha.

## Revisión

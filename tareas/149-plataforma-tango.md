# 149 — Plataforma: Tango, qué falta cobrar y pagar
Estado: programada, espera la revisión de Astra (Codex y Astra sin cupo hasta el 26/12/2026)

## Contexto
La plataforma solo entiende e-commerce. Para que entre un cliente con Tango faltan sus listas de pendientes: a cobrar, a pagar, cheques de terceros y cheques propios.
Los Excel ya los baja `ingestas/tango_live.py`; acá se leen esos mismos archivos, sin tocar la bajada ni nada de lo que hoy usa el cliente. Va encima de la 148.
**Repo público: pruebas con datos inventados.**

## Regla
- Cada archivo es la **foto completa** de una lista de una empresa en un día: `<empresa> <lista> <AAAA-MM-DD>.xlsx`. Entra entera o no entra.
- Lo que ya no está en la foto nueva se cobró, se pagó o cambió de estado: se da de baja solo y queda en el historial.
- **Frenos:** archivo vacío; una foto más vieja que la última guardada; en facturas, si desaparece más del 40% (y más de 15). En cheques no hay tope: depositar o endosar casi
  toda la cartera en un día es normal.
- Un comprobante puede tener varios vencimientos: la identidad es empresa + número interno + vencimiento. En cheques, empresa + número interno.
- Se guarda todo como vino. Las reglas se aplican **al mostrar**, y lo que no suma se dice aparte:
  - pendiente de $1 o menos: resto de redondeo, no se muestra; negativo: saldo a favor, a revisar;
  - vencido hace más de `dias_deuda_vieja` (365 si el cliente no tiene otro): deuda vieja, a revisar. Es una ventana que corre día a día, no el 1° de enero: con un corte
    por año calendario, el 1/1 casi todo lo vencido dejaría de sumar de golpe;
  - cheques de terceros: suman los que están en cartera (código C) con fecha de hoy en adelante; con fecha pasada, a revisar;
  - cheques propios: suman los «Al Cobro» con fecha de hoy en adelante; hasta 30 días atrás, a revisar; más viejos o en otro estado, no se muestran.
- Los saldos de Tesorería de Tango no son la caja: no se usan.

## Qué hacer
1. Comando `importar_tango --cliente X --carpeta Y`: toma la última foto de cada lista y empresa, mirando la carpeta y un nivel adentro. `--confirmar-bajas NOMBRE` como en los otros.
2. Pantalla «Cuentas», en el menú solo si el cliente tiene Tango: totales, cuándo vence cada cosa, quién más debe y a quién más se debe, y para revisar. Con filtro por empresa si hay más de una.
3. Las cuatro listas en Tablas (grupo «Tango», solo si hay datos), en el Historial, en la verificación de integridad y en Conexiones, con la fecha de la foto.

## Archivos permitidos
`plataforma/datos/`: `inicio.py` (que «Falta pagar» no diga «nada» si está en Tango), `cuentas.py` y `adaptadores/tango_excel.py` (nuevos), `management/commands/importar_tango.py` (nuevo), `management/commands/parametro.py`, `cargas.py`, `integridad.py`,
`verificacion.py`, `tablas.py`, `historial.py`, `estado_bajadas.py`, `vistas.py`, `templates/`, `static/datos/`, `pruebas/`; `plataforma/finauto/urls.py`, `plataforma/LEEME.md` y esta consigna.
Sin migraciones ni dependencias.

## Pruebas
Alta, repetición, cobro (baja), cobro parcial, vuelta; dos vencimientos de un comprobante; dos empresas que no se pisan; vacío, foto vieja, tope de facturas y su confirmación, cheques
sin tope; columna faltante, celda con error y archivo roto (no cambia nada); todas las reglas y sus límites; historial; verificación; Conexiones con foto vieja; cliente sin Tango; otro cliente; permisos.

## No entra
Bancos y tesorería del cliente (sin eso «Caja» sigue diciendo «Falta el saldo»), la lista de proveedores de la administración, categorías, y la bajada automática desde la notebook (con el servidor).

## Qué hice
La programó Claude, porque Codex no tenía cupo.
- `adaptadores/tango_excel.py` e `importar_tango`: la última foto de cada lista y empresa. Se guardan como `Carga`, con esquemas propios en `cargas.py` (`TANGO`): sin tablas ni migraciones nuevas.
- `publicar` acepta un tope de bajas propio de cada fuente. La verificación rehace las fotos desde los originales, igual que el resto.
- `cuentas.py` y «Cuentas»: cuatro totales, seis tramos de vencimiento, los diez que más pesan de cada lado y lo que no suma, con el motivo. Si una lista no llega, lo dice.
- Inicio: a cobrar y a pagar, y un aviso con lo vencido y los cheques propios de la semana. «Caja» aclara que lo de Tango no está en esa cuenta.
- A un cliente sin Tango no le cambia nada: comprobado, sus ocho pantallas salen idénticas a las de la 148.
- Comprobado con datos reales en una copia descartable: tres meses de fotos cargadas día por día y comparadas cada día contra `lector/tango.py`, 588 listas, ninguna diferencia.
  Se rechazaron solo las 27 primeras, exportadas a mano y sin todas las columnas. Ningún freno saltó de más. La reconstrucción completa coincide.
- Batería completa: 393 pruebas bien.

### Para más adelante
- La lista de proveedores de la administración (qué deuda es real y qué ajuste lleva): sin eso «A pagar» difiere un poco de lo que hoy ve el cliente.
- Bancos y tesorería, para que «Caja» funcione; y la bajada sola desde la máquina del cliente, con el servidor.
- «Ventas», «Publicidad» y «Mercadería» dicen «Sin dato» en un cliente sin e-commerce: conviene que Inicio se arme según lo que cada uno tiene.

## Revisión

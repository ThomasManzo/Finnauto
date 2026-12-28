"""Las mismas fuentes y alertas para la consola y la página."""
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from django.db.models import Max
from django.utils import timezone

from .bancos import hasta_donde
from .cargas import PROVEEDORES, partir_tango
from .compromisos import CUOTAS, DIAS_LISTA, IMPUESTOS, fechas_listas
from .cuentas import fecha_lista
from .models import Carga, Corrida, Cotizacion, Liberacion, Movimiento, PublicidadDiaria, SaldoDiario, Venta

HORAS_AMARILLO = 26
HORAS_ROJO = 50
DIAS_HABILES_AMARILLO = 2
ORDEN = {"rojo": 0, "amarillo": 1, "verde": 2}

# Una bajada puede dejar dos archivos. Cada uno conserva su importación y su última fecha.
FUENTES = {
    "galicia": ("Galicia", "galicia_movimientos.csv", "galicia_saldo.csv"),
    "mercadopago": ("Mercado Pago", "mp_movimientos.csv"),
    "mercadopago_saldo": ("Saldo de Mercado Pago", "mp_saldo.csv", "mp_liberaciones.csv"),
    "dolar": ("Dólar oficial", "dolar.csv"),
    "dolar_tipos": ("Tipos de dólar", "dolar_tipos.csv"),
    "mercadolibre": ("Ventas de Mercado Libre", "ml_ventas.csv"),
    "tiendanube": ("Ventas de Tiendanube", "tn_ordenes.csv"),
    "mercadolibre_publicidad": ("Publicidad de Mercado Libre", "ml_publicidad.csv"),
}
DIARIAS = {"galicia", "mercadopago", "mercadopago_saldo", "dolar", "dolar_tipos", "tango", "cajas", "planilla"}
MODELOS_CON_FECHA = (Movimiento, SaldoDiario, Liberacion, Venta, PublicidadDiaria)


LISTAS_TANGO = {'Tango_a_cobrar': 'A cobrar', 'Tango_a_pagar': 'A pagar', 'Tango_cheques_terceros': 'Cheques de terceros', 'Tango_cheques_propios': 'Cheques propios',
                'Tango_tesoreria': 'Tesorería', 'Tango_ventas': 'Ventas'}


@dataclass
class Archivo:
    nombre: str
    importacion: Corrida | None
    ultimo_dato: date | None

    @property
    def resultado(self):
        corrida = self.importacion
        if corrida is None:
            return "Sin importación"
        return (
            f"{corrida.get_estado_display()} · {corrida.nuevas} nuevas · "
            f"{corrida.bajas} bajas · {corrida.rechazadas} rechazadas"
            + self.ultimo_bueno
        )

    @property
    def ultimo_bueno(self):
        corrida = self.importacion
        if corrida and corrida.estado == 'fallo' and self.ultimo_dato:
            buena = Corrida.objects.filter(cliente_id=corrida.cliente_id, fuente=corrida.fuente,
                es_control=False, estado='ok').order_by('-fin', '-pk').first()
            fecha = timezone.localtime(buena.fin).strftime('%d/%m/%Y %H:%M') if buena else str(self.ultimo_dato)
            return f' · Se muestra lo último bueno de {fecha}'
        return ''


@dataclass
class Fuente:
    nombre: str
    bajada: Corrida | None
    hasta: date | None
    archivos: list[Archivo]
    color: str
    motivo: str
    cuentas: tuple = ()  # Cada cuenta con el día al que llega, cuando hay más de una.

    @property
    def dato_hasta(self):
        """Hasta qué día se ve en la plataforma. Lo bajado que no se pudo importar todavía no está."""
        fechas = [a.ultimo_dato for a in self.archivos if a.ultimo_dato]
        fallidos = [a for a in self.archivos if a.importacion and a.importacion.estado == 'fallo']
        if self.hasta and not fallidos:
            return self.hasta
        viejas = [a.ultimo_dato for a in fallidos if a.ultimo_dato]
        return min([self.hasta, *viejas]) if self.hasta and viejas else max(fechas, default=None)


def dias_habiles(hasta, hoy):
    """Contar de lunes a viernes desde el día siguiente a 'hasta', incluido hoy."""
    semanas, resto = divmod(max((hoy - hasta).days, 0), 7)
    return semanas * 5 + sum((hasta.weekday() + dia) % 7 < 5 for dia in range(1, resto + 1))


def semaforo(clave, bajada, hasta, archivos, ahora):
    # Primero van los problemas que frenan una bajada o importación.
    # Si hay varias causas del mismo color, se muestran juntas.
    if bajada and bajada.detalle_control.get("pausada"):
        return "amarillo", "Pausada en la plataforma; esperando un control nuevo de la Mac."
    if bajada and bajada.detalle_control.get("esperando"):
        return "amarillo", "Activa en la plataforma; esperando su primera corrida."
    rojos, amarillos = [], []
    if bajada and bajada.estado == Corrida.Estado.FALLO:
        motivo = str(bajada.detalle_control.get("motivo") or "").strip()
        rojos.append(f"La bajada falló ({motivo})" if motivo else "La bajada falló")

    referencia = bajada.fin if bajada else None
    aviso_edad = "La última bajada"
    if bajada is None:
        # Sin control, miramos cuándo se intentó importar un archivo de la fuente por última vez.
        referencia = max((archivo.importacion.fin for archivo in archivos if archivo.importacion), default=None)
        aviso_edad = "No hay control de la bajada y la última importación"
        if referencia is None and any(archivo.ultimo_dato for archivo in archivos):
            amarillos.append("Sin control ni importación registrada")

    if referencia is not None:
        edad = ahora - timezone.localtime(referencia, timezone.get_default_timezone())
        if edad >= timedelta(hours=HORAS_AMARILLO):
            horas, minutos = divmod(int(edad.total_seconds()) // 60, 60)
            avisos = rojos if edad > timedelta(hours=HORAS_ROJO) else amarillos
            avisos.append(f"{aviso_edad} fue hace {horas} h {minutos:02d} min")

    for archivo in archivos:
        corrida = archivo.importacion
        if corrida is None:
            continue
        if corrida.estado == Corrida.Estado.FALLO:
            rojos.append(f"Falló la importación de {archivo.nombre}")
        elif corrida.posteriores:
            amarillos.append(f"{archivo.nombre}: {corrida.posteriores} filas posteriores conservadas; falta el tramo final")
        elif corrida.estado == Corrida.Estado.PARCIAL or corrida.rechazadas:
            amarillos.append(f"Hay que revisar la importación de {archivo.nombre}")

    corregidos = bajada.detalle_control.get("saldos_corregidos") if bajada else None
    if corregidos:
        desde = date.fromisoformat(corregidos[0]).strftime("%d/%m/%Y")
        amarillos.append(f"Mercado Pago cambió el saldo de {len(corregidos)} días que ya teníamos, desde el {desde}; se conserva el guardado")

    # En ventas y publicidad puede haber días sin movimientos aunque la bajada funcione.
    if clave in DIARIAS and hasta:
        atraso = dias_habiles(hasta, ahora.date())
        if atraso > DIAS_HABILES_AMARILLO:
            amarillos.append(f"El archivo llega hasta hace {atraso} días hábiles")

    if rojos:
        return "rojo", " · ".join(rojos)
    if amarillos:
        return "amarillo", " · ".join(amarillos)
    return "verde", ""


def fuentes_bancos(id_cliente, corridas, ahora):
    """Un renglón por banco, con el día al que llega su extracto, y otro por las cajas."""
    fuentes = []
    saldos, movimientos, cajas = (corridas.get((id_cliente, False, n)) for n in ('Banco_saldos', 'Banco_movimientos', 'Caja_movimientos'))
    if saldos or movimientos:
        ultimo = lambda solapa: Carga.objects.filter(cliente_id=id_cliente, solapa=solapa).aggregate(f=Max('fecha'))['f']
        listas = [Archivo('Saldos', saldos, ultimo('Banco_saldos')), Archivo('Movimientos', movimientos, ultimo('Banco_movimientos'))]
        color, motivo = semaforo('bancos', None, None, listas, ahora)
        bancos = hasta_donde(id_cliente)
        viejos = [f'{nombre} llega al {dia:%d/%m/%Y}' for nombre, dia in bancos if dias_habiles(dia, ahora.date()) > DIAS_HABILES_AMARILLO]
        if viejos:
            color, motivo = 'amarillo' if color == 'verde' else color, ' · '.join([motivo] * bool(motivo) + viejos)
        fuentes.append(Fuente('Bancos', None, min((dia for _, dia in bancos), default=None),
                              [Archivo(f'Saldos de {nombre}', saldos, dia) for nombre, dia in bancos] + listas[1:] if bancos else listas, color, motivo, tuple(bancos) if len(bancos) > 1 else ()))
    elif bancos := hasta_donde(id_cliente):
        # Solo extractos subidos a mano: no hay una importación que mirar, alcanza con hasta qué día llegan.
        viejos = [f'{nombre} llega al {dia:%d/%m/%Y}' for nombre, dia in bancos if dias_habiles(dia, ahora.date()) > DIAS_HABILES_AMARILLO]
        fuentes.append(Fuente('Bancos', None, min(dia for _, dia in bancos), [Archivo(f'Extractos de {nombre}', None, dia) for nombre, dia in bancos], 'amarillo' if viejos else 'verde', ' · '.join(viejos), tuple(bancos) if len(bancos) > 1 else ()))
    if cajas:
        hasta = Carga.objects.filter(cliente_id=id_cliente, solapa='Caja_movimientos').aggregate(f=Max('fecha'))['f']
        listas = [Archivo('Movimientos de las cajas', cajas, hasta)]
        fuentes.append(Fuente('Cajas', None, hasta, listas, *semaforo('cajas', None, hasta, listas, ahora)))
    # Los cierres y descubiertos también se pueden cargar a mano: ahí van con las demás cargas.
    # Manda lo último que entró bien: un intento a mano que falló no esconde la planilla.
    de = lambda n, **filtros: Corrida.objects.filter(cliente_id=id_cliente, fuente=n, es_control=False, **filtros).order_by('-pk').first()
    planilla = {}
    for n in ('Cierres_caja', 'Descubiertos'):
        buena, traida = de(n, estado='ok'), de(n, parametros__has_key='foto')
        if traida and (buena is None or 'foto' in buena.parametros):
            planilla[n] = traida
    if planilla:
        buenas = [de(n, estado='ok', parametros__has_key='foto') for n in planilla]
        hasta = min((date.fromisoformat(c.parametros['foto']) for c in buenas if c), default=None)
        ultimo = Carga.objects.filter(cliente_id=id_cliente, solapa='Cierres_caja').aggregate(f=Max('fecha'))['f']
        listas = [Archivo({'Cierres_caja': 'Cierres de caja'}.get(n, n), c, ultimo if n == 'Cierres_caja' else hasta) for n, c in planilla.items()]
        color, motivo = semaforo('planilla', None, hasta, listas, ahora)
        avisos = [c.mensaje for c in planilla.values() if c.estado == 'ok' and c.mensaje]
        if avisos:
            color, motivo = 'amarillo' if color == 'verde' else color, ' · '.join([motivo] * bool(motivo) + avisos)
        fuentes.append(Fuente('Planilla', None, hasta, listas, color, motivo))
    # Se arman a mano cada tanto: lo que importa es de qué día es la lista, no cuándo se copió.
    llegaron = fechas_listas(id_cliente)
    for lista, nombre in ((CUOTAS, 'Cuotas de préstamos'), (IMPUESTOS, 'Impuestos')):
        corrida, foto = corridas.get((id_cliente, False, lista)), llegaron.get(lista)
        if corrida:
            fallo, vieja = corrida.estado == 'fallo', foto and (ahora.date() - foto).days > DIAS_LISTA
            motivo = ' · '.join(['Falló la importación de Vencimientos'] * fallo + [f'La lista es del {foto:%d/%m/%Y}'] * bool(vieja))
            color = 'rojo' if fallo else 'amarillo' if vieja else 'verde'
            fuentes.append(Fuente(nombre, None, foto, [Archivo('Vencimientos', corrida, foto)], color, motivo))
    return fuentes


def fecha_hasta(bajada):
    if bajada:
        try:
            return date.fromisoformat(bajada.detalle_control.get("hasta"))
        except (TypeError, ValueError):
            pass
    return None


def _ultimos_datos(clientes):
    fechas = {}
    for modelo in MODELOS_CON_FECHA:
        filas = (
            modelo.objects.filter(cliente_id__in=clientes)
            .values("cliente_id", "fuente").annotate(ultima=Max("fecha"))
        )
        for fila in filas:
            fecha = fila["ultima"]
            if isinstance(fecha, datetime):
                fecha = timezone.localdate(fecha, timezone.get_default_timezone())
            fechas[fila["cliente_id"], fila["fuente"]] = fecha
    return fechas


def panel_bajadas(clientes, *, ahora=None):
    """Recibe solo los clientes autorizados y busca la última fecha por archivo."""
    ahora = timezone.localtime(ahora or timezone.now(), timezone.get_default_timezone())
    ids = [cliente["id"] for cliente in clientes]
    if not ids:
        return []

    # El id desempata importaciones terminadas a la misma hora.
    corridas = {
        (corrida.cliente_id, corrida.es_control, corrida.fuente): corrida
        for corrida in Corrida.objects.filter(cliente_id__in=ids)
        .order_by("cliente_id", "es_control", "fuente", "-fin", "-pk")
        .distinct("cliente_id", "es_control", "fuente")
    }
    from .adaptadores.cargas_excel import SOLAPAS
    buenas = {(c.cliente_id, c.fuente): c for c in Corrida.objects.filter(
        cliente_id__in=ids, es_control=False, estado='ok', fuente__in=SOLAPAS)
        .order_by('cliente_id', 'fuente', '-fin', '-pk').distinct('cliente_id', 'fuente')}
    # De Tango interesa de qué día es la última lista buena: la fecha de los comprobantes no dice si está al día.
    fotos = {(c.cliente_id, c.fuente): date.fromisoformat(c.parametros['foto']) for c in Corrida.objects.filter(
        cliente_id__in=ids, es_control=False, estado='ok', fuente__startswith='Tango_')
        .order_by('cliente_id', 'fuente', '-pk').distinct('cliente_id', 'fuente')}
    fechas = _ultimos_datos(ids)
    # Cada cliente consulta solamente su propia serie.
    cotizaciones = {
        (fila["cliente_id"], fila["origen"]): fila["ultima"]
        for fila in Cotizacion.objects.filter(cliente_id__in=ids).values("cliente_id", "origen").annotate(ultima=Max("fecha"))
    }
    panel = []
    for cliente in sorted(clientes, key=lambda cliente: cliente["nombre"].casefold()):
        id_cliente = cliente["id"]
        fuentes = []
        for clave, (nombre, *nombres_archivo) in FUENTES.items():
            bajada = corridas.get((id_cliente, True, clave))
            archivos = []
            for archivo in nombres_archivo:
                importacion = corridas.get((id_cliente, False, archivo))
                fecha = fechas.get((id_cliente, archivo))
                if bajada or importacion or fecha:
                    archivos.append(Archivo(archivo, importacion, cotizaciones.get((id_cliente, archivo), fecha)))
            if archivos:
                hasta = fecha_hasta(bajada)
                color, motivo = semaforo(clave, bajada, hasta, archivos, ahora)
                fuentes.append(Fuente(nombre, bajada, hasta, archivos, color, motivo))
        listas = [Archivo(f'{LISTAS_TANGO[lista]}, empresa {empresa}', corrida, fotos.get((id_cliente, archivo)))
                  for (dueno, control, archivo), corrida in corridas.items() if dueno == id_cliente and not control
                  for lista, empresa in [partir_tango(archivo)] if lista]
        if listas:
            hasta = min((a.ultimo_dato for a in listas if a.ultimo_dato), default=None)
            if revisada := corridas.get((id_cliente, False, PROVEEDORES)):
                # Se arma a mano y vale hasta que manden otra: su fecha no dice si Tango está al día.
                listas.append(Archivo('Proveedores revisados', revisada, fecha_lista(id_cliente)))
            fuentes.append(Fuente('Tango', None, hasta, listas, *semaforo('tango', None, hasta, listas, ahora)))
        fuentes += fuentes_bancos(id_cliente, corridas, ahora)
        fuentes.sort(key=lambda fuente: (ORDEN[fuente.color], fuente.nombre.casefold()))
        manuales = [{'nombre': nombre, 'ultima': corridas.get((id_cliente, False, nombre)),
                     'buena': buenas.get((id_cliente, nombre))} for nombre in SOLAPAS
                    if (id_cliente, False, nombre) in corridas and 'foto' not in corridas[id_cliente, False, nombre].parametros]
        panel.append({"cliente": cliente, "fuentes": fuentes, "manuales": manuales})
    return panel


def contar_colores(panel):
    return Counter(fuente.color for bloque in panel for fuente in bloque["fuentes"])

"""Macro: pide movimientos, controla el Excel y recién entonces lo publica."""
import datetime as dt
from decimal import Decimal
from pathlib import Path
import re
import time
import uuid

from bots.base import BotBanco
from bots.bbva.navar import BotBbvaNavar, PATRON_CUIT, PATRON_NAVAR, _esperar_unico, _hay_visible, _visibles
from bots.galicia.navar import CLAVE_ENVIADA_SIN_CONFIRMAR
from lector.extractos import _filas_planilla
from nucleo.log import log, captura
from nucleo.utilidades import _parse_monto


# Pedido de captcha o de código. Ojo: el login de Macro tiene SIEMPRE un cartel antiestafas que dice
# "NO INGRESES TOKEN"; eso no es un pedido. Por eso se busca "ingresá/introducí/escribí (el/tu) código
# o token" (con la "á" del pedido, no la "es" de "ingreses") o "te enviamos ... código".
PATRON_DESAFIO = re.compile(r'\b(ingres[aá]|introduc[ií]|escrib[ií])\s+(el|tu|un|la)?\s*(c[oó]digo|token)'
                            r'|\benviamos\b.{0,40}c[oó]digo|no soy un robot', re.I)

# Cartel de Macro cuando quedó una sesión abierta (relevado por Thomas el 10/12/2026).
PATRON_SESION_ACTIVA = re.compile(r'sesi[oó]n\s+activa', re.I)

# 10/12/2026: Macro muestra a veces un cartel de publicidad ("Popup - Oferta exclusiva", de la
# herramienta de marketing Evergage: todo lo suyo empieza con "evg-") que tapa la pantalla y no deja
# hacer clic. Es solo publicidad: se lo oculta en NUESTRA vista con una regla de estilo. No se toca
# nada de seguridad ni se acepta ninguna oferta.
ESTILO_SIN_PUBLICIDAD = ('#evg-exit-intent-popup, [id^="evg-"], .evg-overlay, .evg-visible[role=dialog] '
                         '{display:none !important; visibility:hidden !important; pointer-events:none !important}')
SCRIPT_SIN_PUBLICIDAD = '''(() => {
  const poner = () => {
    if (document.getElementById('finauto-sin-publicidad') || !document.head) return;
    const s = document.createElement('style');
    s.id = 'finauto-sin-publicidad';
    s.textContent = %s;
    document.head.appendChild(s);
  };
  poner();
  document.addEventListener('DOMContentLoaded', poner);
})()''' % repr(ESTILO_SIN_PUBLICIDAD)


def ocultar_publicidad(page):
    """Pone la regla que oculta la publicidad en cada marco ya abierto (los nuevos la reciben solos)."""
    for marco in page.frames:
        try:
            marco.evaluate(SCRIPT_SIN_PUBLICIDAD)
        except Exception:
            pass


class MotivoMacro(RuntimeError):
    """Error escrito por este bot (no por Playwright): solo describe qué pasó, nunca trae lo tipeado,
    así que se puede mostrar en el log y en el _ESTADO_."""


def digitos(valor):
    return re.sub(r'\D', '', str(valor or ''))


def monto(texto):
    return _parse_monto(str(texto).replace('$', '').replace(' ', ''))


def numero_excel(filas):
    valores = [digitos(r[2]) for r in filas if len(r) > 2 and str(r[0]).strip() == 'Número']
    if len(valores) != 1 or not valores[0]:
        raise ValueError('Falta un único Número de cuenta en el Excel.')
    return valores[0]


def validar_excel(ruta, cuenta, pedido, hoy=None, dias_atras_tolerados=45):
    """No escribe nada: devuelve filas aprobadas y avisos para preparar la copia limpia."""
    hoy = hoy or dt.date.today()
    filas = _filas_planilla(ruta)
    textos = [' '.join(str(c) for c in r if c is not None) for r in filas]
    for titulo in ('Últimos Movimientos', 'CUENTA CORRIENTE BANCARIA'):
        if not any(titulo in t for t in textos):
            raise ValueError('El Excel no es de movimientos de cuenta corriente.')
    if numero_excel(filas) != digitos(cuenta):
        raise ValueError('El Número de cuenta no coincide con el inicio.')
    if not any(str(r[0]).strip() == 'Moneda' and 'PESOS' in t for r, t in zip(filas, textos)):
        raise ValueError('La moneda no es PESOS.')
    empresas = [t for t in textos if t.startswith('Empresa:')]
    cuit = re.match(r'Empresa:\s*([\d-]+)\s*-', empresas[0]) if len(empresas) == 1 else None
    if not cuit or not PATRON_CUIT.fullmatch(cuit[1]):
        raise ValueError('El CUIT del Excel no corresponde a la empresa.')
    pies = [t for t in textos if t.startswith('Fecha de descarga:')]
    if len(pies) != 1:
        raise ValueError('Falta una única Fecha de descarga.')
    fecha = re.search(r'\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2}', pies[0])
    if not fecha or dt.datetime.strptime(fecha[0], '%d/%m/%Y %H:%M:%S') < pedido - dt.timedelta(minutes=2):
        raise ValueError('Fecha de descarga anterior al pedido.')
    cabeceras = [i for i, r in enumerate(filas) if 'Fecha' in r and 'Importe' in r and 'Saldo' in r]
    if len(cabeceras) != 1:
        raise ValueError('Falta una única tabla de movimientos.')
    n = cabeceras[0]
    ix = {k: filas[n].index(k) for k in ('Fecha', 'Importe', 'Saldo')}
    movimientos = []
    for i in range(n + 1, len(filas)):
        r = filas[i]
        if textos[i].startswith('Fecha de descarga:'):
            break
        if not any(c not in (None, '') for c in r):
            continue
        f = r[ix['Fecha']]
        if isinstance(f, dt.datetime):
            f = f.date()
        elif not isinstance(f, dt.date):
            f = dt.datetime.strptime(str(f).strip(), '%d/%m/%Y').date()
        importe, saldo = (Decimal(str(r[ix[k]])) for k in ('Importe', 'Saldo'))
        if not importe.is_finite() or not saldo.is_finite():
            raise ValueError('Importe o saldo inválido.')
        if f < hoy - dt.timedelta(days=dias_atras_tolerados):
            raise ValueError('Movimiento demasiado viejo.')
        movimientos.append((i, f, importe, saldo))
    for nuevo, viejo in zip(movimientos, movimientos[1:]):
        if nuevo[1] < viejo[1]:
            raise ValueError('Los movimientos no están del más nuevo al más viejo.')
        if nuevo[3].quantize(Decimal('.01')) != (viejo[3] + nuevo[2]).quantize(Decimal('.01')):
            raise ValueError('La cadena de saldos no cierra al centavo.')
    futuros = [m for m in movimientos if m[1] > hoy]
    quedan = [m for m in movimientos if m[1] <= hoy]
    quitar = {m[0] for m in futuros}
    avisos = []
    if futuros:
        avisos.append('Se apartaron %d movimientos futuros; fechas: %s; suma de importes: %.2f.' % (
            len(futuros), ', '.join(sorted({m[1].isoformat() for m in futuros})), sum(m[2] for m in futuros)))
    return dict(filas=[r for i, r in enumerate(filas) if i not in quitar], movimientos=quedan,
                futuros=len(futuros), avisos=avisos, cuenta=numero_excel(filas))


def elegir_fila(filas, pedido):
    """Cada fila contiene las seis celdas de la bandeja. Empates se rechazan por seguridad."""
    candidatas = []
    for i, c in enumerate(filas):
        if len(c) < 6 or c[0].strip() != 'Últimos Movimientos' or c[2].strip().lower() != 'xls':
            continue
        try:
            fecha = dt.datetime.strptime(c[3].strip(), '%d/%m/%Y %H:%M')
        except ValueError:
            continue
        if fecha >= pedido.replace(second=0, microsecond=0) - dt.timedelta(minutes=2):
            candidatas.append((fecha, i))
    if not candidatas:
        return None
    ultima = max(f for f, _ in candidatas)
    indices = [i for f, i in candidatas if f == ultima]
    if len(indices) != 1:
        raise ValueError('Bandeja ambigua: más de una fila del mismo pedido.')
    i = indices[0]
    return i if filas[i][5].strip() == 'Finalizado' else None


def elegir_celda_cuenta(celdas):
    """celdas = [(fila, texto)] de las celdas con el id de la cuenta. Todas tienen que ser de la
    MISMA fila (una sola cuenta); se prefiere la del nombre de la cuenta. Devuelve su posición."""
    filas = {fila for fila, _ in celdas}
    if len(filas) != 1:
        raise MotivoMacro('El inicio muestra %d cuentas; el bot espera una sola. Revisar.' % len(filas))
    for i, (_, texto) in enumerate(celdas):
        if texto.upper() == 'CUENTA CORRIENTE BANCARIA':
            return i
    return 0


# El botón del cartel: empieza con "Ir a bandeja de descargas" (la frase larga del cartel empieza con
# "Te informamos", así que no se confunde).
EMPIEZA_IR_A_BANDEJA = re.compile(r'^\s*ir\s+a\s+(la\s+)?bandeja\s+de\s+descargas', re.I)


def texto_exacto(texto):
    """El texto entero, sin importar mayúsculas ni espacios de más (para botones y títulos de Macro)."""
    return re.compile(r'^\s*' + r'\s+'.join(re.escape(p) for p in texto.split()) + r'\s*$', re.I)


def ajustar_saldo(saldos, datos, avisos):
    """El núcleo conserva este mismo diccionario: corregimos antes de que escriba _SALDOS_."""
    ultimo = datos['movimientos'][0][3] if datos['movimientos'] else None
    actual = saldos.get('actual')
    if ultimo is None or actual is None or Decimal(str(actual)).quantize(Decimal('.01')) != ultimo.quantize(Decimal('.01')):
        saldos['actual'] = None
        avisos.append('Saldo de pantalla sin confirmar contra los movimientos publicados; saldo_actual queda vacío.')


class BotMacroNavar(BotBanco):
    nombre = 'Macro'
    url = 'https://www.macro.com.ar/biempresas/'

    def __init__(self, cfg):
        self.clave_empresa = None
        self.cuenta = None
        self.prefijo = cfg.get('prefijo_archivo', 'Movimientos Macro')
        self.dias = cfg.get('dias_atras_tolerados', 45)
        self.avisos = []
        self.saldos = {}
        self.saldo_inicio = None
        self.intento_login = False

    @staticmethod
    def unico(page, selector, timeout):
        # La descripción lleva el selector (es nuestro, no trae datos): así el log dice QUÉ no encontró.
        return _esperar_unico(page, [lambda m: m.locator(selector)], 'el elemento %s' % selector[:70], timeout)

    @staticmethod
    def frenar_desafio(page):
        # El cartel NO INGRESES TOKEN no es un desafío. Buscamos campos o pedidos explícitos.
        if _hay_visible(page, lambda m: m.locator('input')):
            for marco in page.frames:
                for campo in _visibles(marco.locator('input')):
                    descripcion = ' '.join(campo.get_attribute(a) or '' for a in ('id', 'name', 'placeholder', 'aria-label'))
                    if re.search(r'token|captcha|otp|sms|c[oó]digo.*seguridad', descripcion, re.I):
                        raise MotivoMacro('Macro pide captcha o segundo factor; continuar manualmente.')
        if _hay_visible(page, lambda m: m.get_by_text(PATRON_DESAFIO)):
            raise MotivoMacro('Macro pide captcha o segundo factor; continuar manualmente.')
        if _hay_visible(page, lambda m: m.locator('iframe[src*="captcha"]')):
            raise MotivoMacro('Macro muestra captcha; continuar manualmente.')

    def hacer_login(self, page, usuario, clave, timeout):
        enviado = False
        accion = 'empezando'
        paso = 'usuario'
        try:
            if self.intento_login:
                raise MotivoMacro('Ya se intentó entrar en esta corrida.')
            self.intento_login = True
            if not self.clave_empresa:
                raise MotivoMacro('Falta clave empresa; ejecutar setup_credenciales.py --cliente navar --banco macro')
            accion = 'abriendo la página'
            # Toda página que abra esta pestaña recibe la regla que oculta la publicidad.
            page.add_init_script(SCRIPT_SIN_PUBLICIDAD)
            self.vigilar_ventana(page)
            page.goto(self.url, timeout=timeout)
            self.frenar_desafio(page)
            accion = 'buscando el campo Usuario y su botón'
            # Relevado el 10/11/2026: el usuario se tipea OCULTO (campo de tipo clave, como en BBVA):
            # input#textField1, placeholder "Usuario Banca Empresas", etiqueta "Ingresá tu usuario",
            # y el botón es "CONTINUAR" (button#processCustomerLogin). Al lado del campo hay un botón
            # de ojito sin texto ("show-pass") que NO hay que tocar.
            campo = _esperar_unico(page, [lambda m: m.locator('input#textField1'),
                lambda m: m.locator('input[placeholder="Usuario Banca Empresas"]')], 'campo Usuario', timeout)
            boton = _esperar_unico(page, [lambda m: m.locator('button#processCustomerLogin'),
                lambda m: m.get_by_role('button', name=re.compile(r'^\s*Continuar\s*$', re.I))], 'botón Continuar', timeout)
            accion = 'cargando el usuario'
            campo.fill(usuario, timeout=timeout)
            boton.click(timeout=timeout)
            paso = 'contraseña'
            accion = 'esperando el campo de la contraseña'
            campo = self.unico(page, 'input#login_textField2[type=password]', timeout)
            boton = self.unico(page, 'button#processSystem_UserLogin', timeout)
            self.frenar_desafio(page)
            accion = 'cargando la contraseña'
            campo.fill(clave, timeout=timeout)
            enviado = True
            boton.click(timeout=timeout)
            paso = 'clave empresa'
            accion = 'esperando el campo de la clave empresa'
            campo = self.unico(page, 'input#login_textField1[type=password]', timeout)
            boton = self.unico(page, 'button#actionButtonInit2', timeout)
            self.frenar_desafio(page)
            if not self.capturar_empresa_activa(page):
                raise MotivoMacro('No se confirmó la empresa NAVAR SA en la pantalla de la clave empresa.')
            accion = 'cargando la clave empresa'
            campo.fill(self.clave_empresa, timeout=timeout)
            boton.click(timeout=timeout)
            paso = 'inicio'
            accion = 'esperando la tabla de cuentas del inicio'
            self.unico(page, 'table#collectionTableCuentas', timeout)
            self.frenar_desafio(page)
            if not self.capturar_empresa_activa(page) or _hay_visible(page, lambda m: m.locator('input[type=password]')):
                raise MotivoMacro('Inicio no confirmado.')
        except Exception as e:
            # Del error solo se muestra el texto si lo escribió este bot (MotivoMacro). De cualquier otro
            # (Playwright puede incluir lo tipeado) se muestra únicamente qué se estaba haciendo.
            detalle = str(e)[:150] if isinstance(e, MotivoMacro) else accion
            # 10/12/2026: si quedó una sesión abierta, Macro muestra "Ya contás con una sesión activa"
            # y hay que esperar unos 10 minutos. Se dice eso en vez de un error genérico.
            try:
                if _hay_visible(page, lambda m: m.get_by_text(PATRON_SESION_ACTIVA)):
                    detalle = 'Macro dice que ya hay una sesión activa: esperar 10 minutos y volver a probar'
            except Exception:
                pass
            # Playwright puede incluir valores tipeados en sus errores. No propagamos ese texto.
            # El núcleo saca una foto al fallar: cerrar la pestaña impide fotografiar secretos.
            try:
                page.close()
            except Exception:
                # Si la pestaña no responde, cerrar su navegador también impide la captura.
                page.context.close()
            marca = CLAVE_ENVIADA_SIN_CONFIRMAR + ': ' if enviado else ''
            raise RuntimeError(marca + 'Macro no confirmó el paso ' + paso + ' (' + detalle + '); revisar '
                               'formulario o segundo factor. No se reintentó.') from None

    @staticmethod
    def vigilar_ventana(page):
        """17/12/2026: la ventana se cerró sola justo después de pedir el XLS. Para saber por qué, el log
        anota si Chrome se colgó, si se abrió otra pestaña, si la página mostró un cartelito del navegador
        (alert/confirm) o si se cerró. Los textos son del banco; los números se tapan con 9."""
        tapar = lambda t: re.sub(r'\d', '9', str(t or ''))[:120]
        def cartelito(d):
            log('   El banco mostró un cartelito del navegador (%s): "%s". Se cierra con Cancelar.' % (d.type, tapar(d.message)))
            try:
                d.dismiss()   # lo mismo que hace Playwright por su cuenta cuando nadie escucha
            except Exception:
                pass
        def otra(p):
            try:
                host = p.url.split('/')[2] if '://' in p.url else p.url[:40]
            except Exception:
                host = '?'
            log('   Se abrió otra pestaña (%s).' % tapar(host))
            # 17/12/2026: la pestaña nueva nace vacía; se anota adónde va (sin lo que va después del "?"),
            # si baja un archivo y si se cierra, para entender qué hace el XLS.
            try:
                p.on('framenavigated', lambda f: f == p.main_frame and log('   La otra pestaña fue a: %s' % tapar(f.url.split('?')[0])))
                p.on('download', lambda d: log('   La otra pestaña bajó un archivo: %s' % tapar(d.suggested_filename)))
                p.on('close', lambda *_: log('   La otra pestaña se cerró.'))
            except Exception:
                pass
        page.on('crash', lambda *_: log('   Chrome se colgó en la página del banco.'))
        page.on('close', lambda *_: log('   La pestaña del banco se cerró.'))
        page.on('dialog', cartelito)
        try:
            page.context.on('page', otra)
            page.context.on('close', lambda *_: log('   El navegador se cerró.'))
        except Exception:
            pass

    def capturar_empresa_activa(self, page):
        return 'NAVAR SA' if _hay_visible(page, lambda m: m.get_by_text(PATRON_NAVAR)) else None

    def descubrir_empresas(self, page, timeout, excluir, solo=None):
        return []

    def cambiar_a_empresa(self, page, nombre, timeout):
        raise RuntimeError('Macro trabaja con una sola empresa.')

    def ir_a_cuenta(self, page, timeout):
        if not self.capturar_empresa_activa(page):
            raise RuntimeError('Empresa no confirmada.')
        # Solo cerramos carteles por su cruz o botón de cierre, nunca sus propuestas.
        ocultar_publicidad(page)
        cierres = _visibles(page.locator('[role=dialog] button[aria-label*="Cerrar"], .modal:visible .close, .ui-dialog-titlebar-close:visible'))
        if len(cierres) > 1:
            raise RuntimeError('Hay más de un cierre de cartel.')
        if cierres:
            cierres[0].click(timeout=timeout)
        # 10/12/2026: Macro le pone el MISMO id (collectionTableCuentas_ON-REGISTER) a varias celdas de
        # la fila de la cuenta (nombre, número...): cualquiera abre la misma cuenta. Por eso no se pide
        # una sola celda sino UNA SOLA FILA; si aparecen celdas de dos filas, hay dos cuentas y se frena.
        celda = self.celda_de_la_cuenta(page, timeout)
        self.cuenta, self.saldo_inicio = None, None
        try:
            textos = celda.locator('xpath=ancestor::tr[1]/td').all_inner_texts()
            numeros = [digitos(t) for t in textos if re.fullmatch(r'[\d\s-]{8,}', t.strip())]
            montos = [t.strip() for t in textos if '$' in t]
            if len(numeros) == 1:
                self.cuenta = numeros[0]
            if len(montos) == 1:
                self.saldo_inicio = montos[0]
        except Exception as e:
            log('   Aviso: no pude leer la fila de la cuenta en el inicio (%s); sigo con el detalle.' % type(e).__name__)
        ocultar_publicidad(page)
        celda.click(timeout=timeout)
        self.confirmar_cuenta(page, timeout)

    @staticmethod
    def celda_de_la_cuenta(page, timeout):
        """Devuelve la celda a clickear de la fila de la cuenta del inicio. Espera a que aparezca."""
        limite = time.monotonic() + max(timeout, 0) / 1000.0
        while True:
            celdas = []
            for marco in page.frames:
                try:
                    for celda in _visibles(marco.locator('td#collectionTableCuentas_ON-REGISTER')):
                        # A qué fila pertenece: el número de orden de su <tr> dentro de la página.
                        fila = celda.evaluate('td => [...document.querySelectorAll("tr")].indexOf(td.closest("tr"))')
                        celdas.append(((marco.url, fila), celda.inner_text().strip(), celda))
                except Exception:
                    pass  # la página se está armando: se vuelve a mirar
            if celdas:
                elegida = elegir_celda_cuenta([(fila, texto) for fila, texto, _ in celdas])
                log('   Cuenta del inicio: %d celdas en una sola fila.' % len(celdas))
                return celdas[elegida][2]
            if time.monotonic() >= limite:
                raise MotivoMacro('No apareció la cuenta en la tabla del inicio.')
            page.wait_for_timeout(250)

    def confirmar_cuenta(self, page, timeout):
        """Confirma que se está adentro de la cuenta corriente. El Número del detalle es el que vale
        (se compara después con el del Excel); si también se leyó en el inicio, tienen que coincidir."""
        self.unico(page, 'p[role=heading]:text-is("CUENTA CORRIENTE BANCARIA")', timeout)
        self.unico(page, 'button#logMov', timeout)
        self.unico(page, 'table#collectionTableMovimientos', timeout)
        numero = digitos(self.unico(page, 'xpath=//*[normalize-space(text())="Número"]/following-sibling::*[1]', timeout).inner_text())
        if len(numero) < 8:
            raise MotivoMacro('No pude leer el Número de la cuenta en el detalle.')
        if self.cuenta is None:
            self.cuenta = numero
        elif numero != self.cuenta:
            raise MotivoMacro('La cuenta abierta no coincide con la del inicio.')

    def capturar_saldos(self, page):
        self.saldos = dict(actual=None, actual_texto=self.saldo_inicio, disponible=None, disponible_texto=None)
        for clave, etiqueta in (('actual', 'Saldo disponible'), ('disponible', 'SALDO A GIRAR'), ('acuerdo', 'ACUERDO')):
            try:
                texto = self.unico(page, 'xpath=//*[normalize-space(text())="%s"]/following-sibling::*[1]' % etiqueta, 1500).inner_text()
                if clave == 'acuerdo':
                    log('   Acuerdo: %s' % texto)
                else:
                    self.saldos[clave + '_texto'] = texto
            except Exception:
                log('   No pude leer %s.' % etiqueta)
        for clave in ('actual', 'disponible'):
            self.saldos[clave] = monto(self.saldos[clave + '_texto'])
        return self.saldos

    def aplicar_filtro_fechas(self, page, desde, hasta, timeout):
        return True

    @staticmethod
    def apretar_xls(page, timeout, espera_ms=45000):
        """Aprieta el XLS de "Descargar listado completo" y espera el archivo.
        17/12/2026: Thomas lo probó a mano y el XLS BAJA DIRECTO (no hace falta la bandeja). El banco lo
        baja desde una pestaña nueva que se abre y se cierra sola; por eso se escucha la descarga en la
        pestaña del banco Y en cualquier pestaña nueva. Si en 45 s no bajó nada, devuelve None y se
        sigue por la Bandeja de descargas, que es como lo hacía el banco en el recorrido de noviembre."""
        bajadas = []
        def anotar(d):   # Playwright pide una función común, no bajadas.append
            bajadas.append(d)
        def nueva(p):
            try:
                p.on('download', anotar)
            except Exception:
                pass
        page.on('download', anotar)
        page.context.on('page', nueva)
        try:
            ocultar_publicidad(page)
            page.locator('#actionButtonDescargaXlsCuentas').first.scroll_into_view_if_needed(timeout=timeout)
            BotMacroNavar.unico(page, '#actionButtonDescargaXlsCuentas', timeout).click(timeout=timeout)
            log('   Apreté XLS de "Descargar listado completo"; espero el archivo.')
            limite = time.monotonic() + espera_ms / 1000.0
            while not bajadas and time.monotonic() < limite and not page.is_closed():
                page.wait_for_timeout(500)
        finally:
            for quitar in (lambda: page.remove_listener('download', anotar),
                           lambda: page.context.remove_listener('page', nueva)):
                try:
                    quitar()
                except Exception:
                    pass
        if len(bajadas) > 1:
            raise ValueError('Macro bajó %d archivos con un solo clic; no sé cuál es.' % len(bajadas))
        if bajadas:
            log('   Bajó directo: %s' % re.sub(r'\d', '9', bajadas[0].suggested_filename))
            return bajadas[0]
        log('   No bajó nada directo en %d s; voy a la Bandeja de descargas.' % (espera_ms // 1000))
        return None

    def _bandeja(self, page, pedido, timeout):
        # 10/12/2026: el cartel con "IR A BANDEJA DE DESCARGAS" tarda unos segundos en aparecer después
        # de pedir el XLS, y la página puede escribir los textos en minúscula y mostrarlos en mayúscula.
        # 17/12/2026: en la notebook no se vio el botón en 30 s; se lo busca también como link y aceptando
        # algo más después del texto (un ícono, por ejemplo). Si no aparece, se anota en el log qué hay
        # en pantalla con la palabra "bandeja" (son rótulos de la página, nunca datos ni claves).
        try:
            boton = _esperar_unico(page, [
                lambda m: m.get_by_role('button', name=EMPIEZA_IR_A_BANDEJA),
                lambda m: m.get_by_role('link', name=EMPIEZA_IR_A_BANDEJA),
                lambda m: m.get_by_text(EMPIEZA_IR_A_BANDEJA)], 'botón Ir a bandeja de descargas', 30000)
        except RuntimeError as e:
            log('   No vi el botón del cartel (%s); voy por el menú.' % str(e)[:80])
            self.anotar_rotulos(page, 'bandeja')
            boton = None
        ocultar_publicidad(page)
        if boton:
            boton.click(timeout=timeout)
        else:
            self.abrir_bandeja_por_menu(page, timeout)
        limite = time.monotonic() + 180
        while True:
            tabla = self.unico(page, 'table:has-text("Fecha de inicio"):has-text("Estado")', timeout)
            filas = tabla.locator('tr').all()
            textos = [f.locator('td').all_inner_texts() for f in filas]
            try:
                indice = elegir_fila(textos, pedido)
                if indice is not None:
                    botones = _visibles(filas[indice].locator('td').nth(5).locator('a, button, input[type=image], [role=button]'))
                    if len(botones) != 1:
                        raise ValueError('No hay una única flecha de descarga en Estado.')
                    return botones[0]
            except ValueError:
                captura(page, 'ERROR_bandeja_ambigua')
                raise
            if time.monotonic() >= limite:
                captura(page, 'ERROR_bandeja_demora')
                raise RuntimeError('Macro no finalizó el pedido en 180 segundos.')
            page.wait_for_timeout(10000)
            ocultar_publicidad(page)
            # Botón redondo de recargar; si no se lo reconoce, se vuelve a entrar a la bandeja por el menú.
            try:
                _esperar_unico(page, [lambda m: m.get_by_role('button', name=re.compile('recargar|actualizar', re.I)),
                    lambda m: m.locator('[title*="ecargar" i], [title*="ctualizar" i], [aria-label*="ecargar" i], [aria-label*="ctualizar" i]')],
                    'recargar bandeja', 5000).click(timeout=timeout)
            except RuntimeError:
                self.abrir_bandeja_por_menu(page, timeout)

    def abrir_bandeja_por_menu(self, page, timeout):
        """Más > Bandeja de descargas. 17/12/2026: "Consultas y Solicitudes" es un TÍTULO (h3) del menú
        desplegable, no un botón: no se lo aprieta. Se abre "Más" y se va directo al link de la bandeja."""
        mas = _esperar_unico(page, [lambda m: m.locator('a#more'),
            lambda m: m.get_by_role('link', name=texto_exacto('Más'))], 'menú Más', timeout)
        mas.click(timeout=timeout)
        texto = texto_exacto('Bandeja de descargas')
        # 17/12/2026 (corrida con Chrome): el link es a#BandejadeDescargas. Buscar "a o menuitem con ese
        # texto" lo encontraba DOS veces (el link y el renglón del menú que lo contiene), y el bot no
        # aprieta si hay dos. Ahora se busca primero por su id y después solo entre links.
        abrir = [lambda m: m.locator('a#BandejadeDescargas'),
                 lambda m: m.locator('a').filter(has_text=texto),
                 lambda m: m.locator('[role=menuitem]:not(:has(a))').filter(has_text=texto),
                 lambda m: m.locator('button').filter(has_text=texto),
                 lambda m: m.locator('[onclick]').filter(has_text=texto)]
        try:
            link = _esperar_unico(page, abrir, 'link Bandeja de descargas', 5000)
        except RuntimeError:
            # Algunos menús se despliegan al pasar el mouse, no con el clic.
            mas.hover(timeout=timeout)
            try:
                link = _esperar_unico(page, abrir, 'link Bandeja de descargas', 10000)
            except RuntimeError:
                self.anotar_rotulos(page, 'bandeja|consultas')
                raise
        link.click(timeout=timeout)

    @staticmethod
    def anotar_rotulos(page, palabras):
        """Para el próximo arreglo: deja en el log los rótulos visibles que contienen esas palabras, con
        su etiqueta (a, button, h3...). Son textos fijos de la página, cortados a 60 caracteres."""
        try:
            vistos = []
            for marco in page.frames:
                for el in _visibles(marco.get_by_text(re.compile(palabras, re.I))):
                    etiqueta = el.evaluate('e => e.tagName.toLowerCase() + (e.id ? "#" + e.id : "")')
                    vistos.append('%s "%s"' % (etiqueta, re.sub(r'\d', '9', el.inner_text().strip())[:60]))
            log('   En pantalla con "%s": %s' % (palabras, '; '.join(vistos[:8]) or 'nada'))
        except Exception as e:
            log('   No pude anotar los rótulos (%s).' % type(e).__name__)

    def descargar_csv(self, page, carpeta_destino, nombre_empresa, timeout, ctx):
        try:
            if nombre_empresa != 'NAVAR SA':
                raise RuntimeError('Empresa no confirmada.')
            for viejo in Path(ctx.descargas_dir).glob('macro_por_validar_*'):
                if viejo.is_file() and viejo.stat().st_mtime < time.time() - 7 * 86400:
                    viejo.unlink()
            self.confirmar_cuenta(page, timeout)
            pedido = dt.datetime.now()
            ocultar_publicidad(page)
            descarga = self.apretar_xls(page, timeout)
            if descarga is None:
                flecha = self._bandeja(page, pedido, timeout)
                ocultar_publicidad(page)
                with page.expect_download(timeout=timeout) as info:
                    flecha.click(timeout=timeout)
                descarga = info.value
            extension = Path(descarga.suggested_filename).suffix.lower()
            if extension not in ('.xls', '.xlsx'):
                raise ValueError('Macro no entregó el XLS esperado.')
            temporal = Path(ctx.descargas_dir) / ('macro_por_validar_' + uuid.uuid4().hex + extension)
            descarga.save_as(str(temporal))
            datos = validar_excel(temporal, self.cuenta, pedido, dias_atras_tolerados=self.dias)
            self.avisos.extend(datos['avisos'])
            ajustar_saldo(self.saldos, datos, self.avisos)
            if not datos['movimientos']:
                self.avisos.append('Sin novedades: no quedaron movimientos para publicar.')
                return None
            original = temporal
            if datos['futuros']:
                from openpyxl import Workbook
                temporal = temporal.with_suffix('.xlsx')
                wb = Workbook()
                for fila in datos['filas']:
                    wb.active.append(list(fila))
                wb.save(temporal)
                wb.close()
            destino = BotBbvaNavar.publicar(str(temporal), carpeta_destino, '%s %s%s' % (self.prefijo, dt.date.today(), temporal.suffix))
            temporal.unlink()
            if original != temporal:
                original.unlink()
            return destino
        finally:
            self.salir(page)

    def salir(self, page):
        """Aprieta "Salir" una sola vez. La llama la descarga al terminar y también el núcleo al final
        de la corrida, aunque haya fallado antes (10/11/2026): si la sesión queda abierta, Macro no
        deja volver a entrar por unos 10 minutos."""
        if getattr(self, 'salio', False) or not self.intento_login:
            return
        if page.is_closed():
            log('   Aviso: la pestaña ya estaba cerrada; Macro puede pedir esperar 10 minutos para volver a entrar.')
            return
        self.salio = True
        try:
            ocultar_publicidad(page)
            self.unico(page, 'a#widgetLogoutBtn', 3000).click(timeout=3000)
            # La salida tarda: se espera a que el botón Salir desaparezca (vuelve al ingreso), hasta 15 s.
            page.locator('a#widgetLogoutBtn').first.wait_for(state='hidden', timeout=15000)
            log('   Salí de Macro.')
        except Exception:
            log('   Aviso: no pude confirmar la salida de Macro; puede pedir esperar 10 minutos.')

    def extraer_cuenta_id(self, archivo_csv):
        return numero_excel(_filas_planilla(archivo_csv)) if archivo_csv else self.cuenta

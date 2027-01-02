"""Lee un extracto del banco en un proceso aparte: un archivo roto o armado con mala intención no puede frenar ni ensuciar la plataforma.

Recibe una carpeta con `archivo.<pdf|xls|xlsx>` y `pedido.json`, y deja `resultado.json`. Quién lee cada banco es `lector/extractos.py`, el de siempre.
"""
import json
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from lector import extractos as lector  # noqa: E402

PAGINAS, MOVIMIENTOS, MEMORIA = 300, 20000, 1024 ** 3
VARIAS = 'El archivo trae más de una cuenta. Bajá una por vez.'
SIN_CUENTA = '0' * 14  # Nación exige un número en el nombre del archivo. Con este se sabe que no lo traía.
NO_SE_RECONOCE = 'No reconozco este archivo. Subí el extracto tal como lo bajás del banco: BBVA, Galicia, Macro, Nación o Corrientes.'
OTRA_MONEDA = 'Por ahora solo se cargan cuentas en pesos.'


class Problema(Exception):
    """Algo que se le puede decir tal cual a quien subió el archivo."""


def movimientos_galicia(texto):
    """El PDF «Movimientos de CC» de Office Banking: fecha, descripción, saldo, signo e importe; el detalle viene en los renglones de abajo."""
    cuenta, movs = re.search(r'Movimientos de C[CA] \$ (\d{7}-\d \d{3}-\d)', texto)[1], []
    for linea in texto.split('\n'):
        x = re.match(r'(\d\d)/(\d\d)/(\d{4}) (.+?) \$ (' + lector.NUM_AR + r')([+-]) \$ (' + lector.NUM_AR + r')\s*$', linea)
        if x:
            importe = lector._ar(x[7]) * (1 if x[6] == '+' else -1)
            movs.append(lector._mov(date(int(x[3]), int(x[2]), int(x[1])), x[4], importe, lector._ar(x[5]), cuenta, 'pdf'))
        elif movs and linea.strip() and not re.match(r'Fecha de descarga|SaldosFecha|Office Banking|Movimientos de|CBU|\d\d/\d\d/\d\d - ', linea):
            movs[-1]['concepto'] = f"{movs[-1]['concepto']} {' '.join(linea.split())}"[:300]
    return dict(cuenta=cuenta, movimientos=movs)


def acuerdo_galicia(texto):
    """El descubierto acordado que trae el resumen de Galicia: cuánto y hasta cuándo. Si trae más de uno no se elige."""
    vistos = set(re.findall(r'Acuerdo Vigente[^\n]*Vencimiento\s*\n[^\n$]*\$\s?(' + lector.NUM_AR + r') %[\d,]+ \d\d-\d\d-\d{4} (\d\d)-(\d\d)-(\d{4})', texto))
    if len(vistos) != 1:
        return None
    importe, dia, mes, ano = vistos.pop()
    try:
        return dict(importe=f'{lector._ar(importe):.2f}', vence=date(int(ano), int(mes), int(dia)).isoformat())
    except ValueError:
        return None


def ano_bbva(texto, ruta):
    """El PDF de BBVA trae día y mes, sin año, y el lector lo saca del nombre del archivo. Acá sale de las fechas completas que hay adentro."""
    completas = sorted(date(int(a), int(mes), 15) for mes, a in re.findall(r'\b[0-3]\d/(0[1-9]|1[0-2])/(20\d\d)\b', texto))
    meses = re.findall(r'^[0-3]\d/(0[1-9]|1[0-2])\s+.*\d,\d\d\s*$', texto, re.M)
    if not completas or not meses:
        raise Problema(NO_SE_RECONOCE)
    medio, mes = completas[len(completas) // 2], meses[-1]
    ano = min((medio.year - 1, medio.year, medio.year + 1), key=lambda a: abs((date(a, int(mes), 15) - medio).days))
    return ruta.rename(ruta.with_name(f'{ano % 100:02d}-{mes}.pdf'))


def leer_pdf(ruta):
    from pypdf import PdfReader
    if len(PdfReader(ruta).pages) > PAGINAS:
        raise Problema(f'El PDF tiene más de {PAGINAS} páginas. Bajá un período más corto.')
    texto = lector._texto_pdf(str(ruta))
    if len(texto.strip()) < 50:
        raise Problema('Este PDF es una imagen y no se puede leer. Bajá los movimientos en Excel desde el banco.')
    for encabezado in (r'Movimientos de C[CA] (\S+ \d{7}-\d \d{3}-\d)', r'CUENTA CORRIENTE BANCARIA NRO\.:?\s*(\S+)', r'N° (\d{7}-\d \d{3}-\d)', r'^(C[CA] \S+ \d{3}-\d{6}/\d)'):
        if len(set(re.findall(encabezado, texto, re.M))) > 1:
            raise Problema(VARIAS)
    if re.search(r'Movimientos de C[CA] ', texto) and 'Office Banking' in texto:
        if not re.search(r'Movimientos de C[CA] \$ \d{7}-\d \d{3}-\d', texto):
            raise Problema(OTRA_MONEDA)
        return 'galicia', movimientos_galicia(texto)
    if 'Banco BBVA' in texto:
        if not re.search(r'CC \$ \d{3}-\d{6}/\d', texto):
            raise Problema(OTRA_MONEDA)
        return 'bbva', lector.leer_pdf_bbva(str(ano_bbva(texto, ruta)))
    if 'CUENTA CORRIENTE BANCARIA NRO.' in texto:
        return 'macro', lector.leer_pdf_macro(str(ruta))
    if re.search(r'Resumen de Cuenta Corriente en Pesos', texto) and re.search(r'N° \d{7}-\d \d{3}-\d', texto):
        return 'galicia', dict(lector.leer_pdf_galicia(str(ruta)), acuerdo=acuerdo_galicia(texto))
    if 'Cta Cte Empresa (PF y PJ)' in texto:
        lectura = lector.leer_pdf_corrientes(str(ruta))
        if lectura['cuenta'] == '?':
            numero = re.search(r'^(\d{6}) \S', texto, re.M)
            lectura['cuenta'] = numero[1] if numero else '?'
        return 'corrientes', lectura
    raise Problema(NO_SE_RECONOCE)


def leer_planilla(ruta, numero):
    try:
        filas = lector._filas_planilla(str(ruta))
    except Exception:
        raise Problema('No se pudo abrir el Excel. Bajalo de nuevo del banco y subilo sin cambiarle nada.') from None
    arriba = [lector._norm(v) for f in filas[:25] for v in f if v not in (None, '')]
    if any(re.search(r'U\$S|USD|DOLAR', v) for v in arriba[:20]):
        raise Problema(OTRA_MONEDA)
    tiene = set(arriba).issuperset
    if tiene({'CAUSAL', 'NRO. DE REFERENCIA'}):
        return 'macro', lector.leer_planilla_macro(str(ruta))
    if tiene({'GRUPO DE CONCEPTOS', 'DEBITOS', 'CREDITOS'}):
        # No trae el número de cuenta, y el lector pondría uno fijo.
        return 'galicia', lector.leer_planilla_galicia(str(ruta), cuenta='?')
    if tiene({'COMPROBANTE', 'CONCEPTO', 'MONTO', 'SALDO'}):
        return 'nacion', lector.leer_planilla_nacion(str(ruta.rename(ruta.with_name(f'{numero or SIN_CUENTA}{ruta.suffix}'))))
    if any(v.startswith('EMPRESA:') for v in arriba) and tiene({'CREDITO', 'DEBITO'}):
        return 'bbva', lector.leer_planilla_bbva(str(ruta))
    raise Problema(NO_SE_RECONOCE)


def encadena(movs):
    return all(abs(antes['saldo'] + x['importe'] - x['saldo']) <= .011 for antes, x in zip(movs, movs[1:]))


def en_orden(movs):
    """Los movimientos del más viejo al más nuevo, si renglón por renglón cierran. Es la prueba más fuerte."""
    if any(x['saldo'] is None for x in movs):
        return None
    for lista in (movs, movs[::-1]):  # Con un solo día, las fechas no dicen en qué orden vienen.
        if encadena(lista):
            return lista
    # Macro escribe algún ajuste de centavos sin el signo. Con importes más grandes no se adivina: puede faltar un movimiento.
    corregidos = [movs[0]]
    for x in movs[1:]:
        antes = corregidos[-1]['saldo']
        al_reves = abs(x['importe']) < 1 and abs(antes + x['importe'] - x['saldo']) > .011 and abs(antes - x['importe'] - x['saldo']) <= .006
        corregidos.append(dict(x, importe=-x['importe']) if al_reves else x)
    return corregidos if encadena(corregidos) else None


def cerrar(movs, informados):
    """Los movimientos en orden y el saldo de cada día, si la cuenta cierra. Si no, falta un movimiento y no se carga nada."""
    lector._ordenar_cronologico(movs)
    ordenados = en_orden(movs)
    cierra, movs = ordenados is not None, ordenados or movs
    por_dia = {}
    for x in movs:
        por_dia.setdefault(x['fecha'], []).append(x)
    saldos = {}
    for dia, suyos in por_dia.items():
        cadena = suyos[-1]['saldo'] if cierra else lector._cierre_por_cadena(suyos)
        saldo = informados.get(dia, cadena if cadena is not None else suyos[-1]['saldo'])
        if cierra and cadena is not None and abs(saldo - cadena) > .02:
            raise Problema(f'El extracto no cierra el {dia:%d/%m/%Y}. Bajalo de nuevo del banco.')
        if saldo is None:
            raise Problema('El archivo no trae los saldos. Bajá los movimientos con el saldo incluido.')
        saldos[dia] = round(saldo, 2)
    dias = sorted(por_dia)
    for antes, dia in zip(dias, dias[1:]):
        falta = round(saldos[dia] - saldos[antes] - sum(x['importe'] for x in por_dia[dia]), 2)
        if abs(falta) > .02:
            pesos = f'{abs(falta):,.2f}'.translate(str.maketrans(',.', '.,'))
            raise Problema(f'El extracto no cierra: entre el {antes:%d/%m/%Y} y el {dia:%d/%m/%Y} hay una diferencia de $ {pesos}. Bajalo de nuevo del banco.')
    # El primer día no tiene un saldo anterior con qué compararlo: se mira por dentro.
    if not cierra and len(por_dia[dias[0]]) > 1 and all(x['saldo'] is not None for x in por_dia[dias[0]]) and lector._cierre_por_cadena(por_dia[dias[0]]) is None:
        raise Problema(f'El extracto no cierra el {dias[0]:%d/%m/%Y}. Bajalo de nuevo del banco.')
    return movs, saldos


def leer(carpeta):
    pedido = json.loads((carpeta / 'pedido.json').read_text())
    ruta = next(carpeta.glob('archivo.*'))
    try:
        banco, lectura = leer_pdf(ruta) if ruta.suffix == '.pdf' else leer_planilla(ruta, pedido.get('numero'))
    except Problema:
        raise
    except ValueError as error:
        # Los lectores explican por qué no cierra, pero nombran cosas internas.
        raise Problema('El extracto no cierra: puede faltar un movimiento. Bajalo de nuevo del banco.' if 'cierra' in str(error) or 'SALDO FINAL' in str(error) else NO_SE_RECONOCE) from None
    movs = [x for x in lectura['movimientos'] if x['importe']]
    if not movs:
        raise Problema('El extracto no tiene movimientos.')
    if len(movs) > MOVIMIENTOS:
        raise Problema('El extracto trae demasiados movimientos. Bajá un período más corto.')
    nombre, cuit = lector.BANCOS[banco]['nombre'], pedido.get('cuit') or lectura.get('cuit')
    if len({x['cuenta'] for x in movs}) > 1:
        raise Problema(VARIAS)
    movs, saldos = cerrar(movs, lectura.get('saldos_por_dia') or {})
    filas = []
    for x in movs:
        tipo, categoria, medio, interno, nota = lector.clasificar(x, cuit)
        notas = ' · '.join(p for p in ('INTERNO (no es ingreso ni gasto)' if interno else '', f'Extracto {nombre}', nota) if p)
        filas.append(dict(fecha=x['fecha'].isoformat(), tipo=tipo, categoria=categoria, concepto=x['concepto'], importe=f"{x['importe']:.2f}", medio=medio,
                          referencia=None if x['ref'] in (None, '') else str(x['ref']), notas=notas))
    cuenta = '' if lectura['cuenta'] in ('?', SIN_CUENTA, None) else lectura['cuenta']
    return dict(banco=nombre, cuenta=cuenta, movimientos=filas, saldos={d.isoformat(): f'{v:.2f}' for d, v in sorted(saldos.items())}, acuerdo=lectura.get('acuerdo'))


def main():
    carpeta = Path(sys.argv[1])
    try:  # Un archivo chico puede ocupar muchísimo al abrirlo. En la Mac este tope no existe.
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEMORIA, MEMORIA))
    except (ImportError, ValueError, OSError):
        pass
    try:
        resultado = leer(carpeta)
    except Problema as error:
        resultado = dict(error=str(error))
    except Exception:  # Lo que tenga adentro el archivo no se muestra ni se anota.
        resultado = dict(error=NO_SE_RECONOCE)
    (carpeta / 'resultado.json').write_text(json.dumps(resultado))


if __name__ == '__main__':
    main()

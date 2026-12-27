// Datos inventados: prueba los tres mails nuevos (tarea 160) sin Google y sin mandar nada.
// Uso: node lector/pruebas/probar_avisos_nuevos.cjs
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const assert = require('node:assert/strict');
const eq = (a, b) => assert.deepEqual(JSON.parse(JSON.stringify(a)), b);

const ZONA = 'America/Argentina/Buenos_Aires';
const Utilities = {formatDate(f, z, formato) {
  assert.equal(z, ZONA);
  const p = {};
  new Intl.DateTimeFormat('en-CA', {timeZone: ZONA, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit',
    minute: '2-digit', hourCycle: 'h23'}).formatToParts(f).forEach(x => { p[x.type] = x.value; });
  return formato.replace(/yyyy|MM|dd|HH|mm/g, m => ({yyyy: p.year, MM: p.month, dd: p.day, HH: p.hour, mm: p.minute})[m]);
}};

function mundo(propiedades = {}) {
  const mails = [], registro = [];
  const ctx = vm.createContext({Date, Intl, Utilities, Logger: {log() {}}, CARPETA_RAIZ: 'X', _registrar_: (...a) => registro.push(a),
    MailApp: {sendEmail: (para, asunto, cuerpo, op) => mails.push({para, asunto, cuerpo, op})},
    PropertiesService: {getScriptProperties: () => ({getProperty: k => k in propiedades ? propiedades[k] : null,
      setProperty: (k, v) => { propiedades[k] = v; }})}});
  for (const f of ['aviso_diario', 'resumen_semanal', 'cruce_semanal', 'avisos_nuevos'])
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../../clientes/navar/herramientas', f + '.gs'), 'utf8'), ctx);
  return {ctx, mails, registro, propiedades};
}

// Miércoles 07/10/2026. Bancos inventados: Galicia con bot y "Prueba" a mano.
const f = (dia, hora = '05:50') => new Date(`${dia}T${hora}:00-03:00`);
function datos(hoy, cambios = {}) {
  return Object.assign({entradas: [{nombre: 'A cobranzas ' + hoy + '.xlsx', ruta: 'Tango/x.xlsx', tipo: 'tango', fecha: f(hoy)}],
    publicados: [], retenidos: [], log: [], errores: {}, ilegibles: [], ultimaPasada: f(hoy, '07:20'),
    tangoParte: {fecha: f(hoy), ok: 11, total: 11, fallas: []},
    bancosPartes: {galicia: {fecha: f(hoy), ok: true, detalle: ''}},
    registro: [{tipo: 'tango', estado: 'ok', fecha: f(hoy, '06:30'), detalle: 'listo'}],
    saldos: [{banco: 'Galicia', origen: 'Extracto Galicia', empresa: 'A', fecha: f('2026-10-02', '00:00')},
      {banco: 'Prueba', origen: 'Extracto Prueba', empresa: 'A', fecha: f(hoy, '00:00')},
      {banco: 'Caja A', origen: 'Manual', empresa: 'A', fecha: f('2026-09-01', '00:00')}]}, cambios);
}
const conPrueba = (d, ultimo) => { d.saldos[1].fecha = f(ultimo, '00:00'); return d; };
const estadoDe = (e, clave) => e.fuentes.find(x => x.clave === clave);

// ---- el interruptor
{
  const {ctx} = mundo({AVISOS_NUEVOS: 'diario, Miercoles'});
  assert.equal(ctx._usaMailNuevo_('diario'), true);
  assert.equal(ctx._usaMailNuevo_('miercoles'), true);
  assert.equal(ctx._usaMailNuevo_('lunes'), false);
  assert.equal(mundo().ctx._usaMailNuevo_('diario'), false, 'sin la propiedad salen los de siempre');
  ctx.avisoSeguimiento();                                       // con el diario nuevo no hay seguimiento de la tarde
}

// ---- diario: qué falta y quién lo resuelve
{
  const {ctx} = mundo(), hoy = '2026-10-07', ahora = f(hoy, '07:30');
  let e = ctx._estadoDiario_(ahora, datos(hoy));
  eq(e.fuentes.map(x => [x.nombre, x.estado]), [['Tango', 'ok'], ['Galicia', 'ok'], ['Prueba', 'ok']]);   // la caja no es banco

  e = ctx._estadoDiario_(ahora, conPrueba(datos(hoy), '2026-10-05'));
  const m = ctx._armarDiarioNuevo_(ahora, e, '', []);
  assert.equal(m.asunto, 'NAVAR 07/10 · falta el extracto de Prueba');
  assert.match(m.texto, /Llegó todo menos 1/);
  assert.match(m.texto, /desde el 06\/10 y subirlo a la carpeta Bancos › prueba/);
  assert.match(m.texto, /Último extracto: 05\/10 \(1 día hábil sin datos\)\.$/m);
  assert.match(ctx._armarDiarioNuevo_(ahora, e, 'Fulana', []).html, /Responsable: Fulana/);

  // Un extracto subido vale hasta la fecha de su nombre, no hasta el día en que se subió.
  const subido = conPrueba(datos(hoy), '2026-09-20');
  subido.entradas.push({nombre: 'Prueba 02.10.1.xlsx', ruta: 'Bancos/prueba/Prueba 02.10.1.xlsx', tipo: 'bancos', fecha: f(hoy)});
  assert.equal(estadoDe(ctx._estadoDiario_(ahora, subido), 'prueba').desde, '2026-10-02');
  assert.equal(ctx._fechaExtractoNuevo_('Prueba 28.12.xlsx', '2027-01-04'), '2026-12-28');
  assert.equal(ctx._fechaExtractoNuevo_('Prueba 28.12.25.xlsx', '2027-01-04'), '2025-12-28');
  assert.equal(ctx._fechaExtractoNuevo_('Prueba 02-10-2026.pdf', '2026-10-07'), '2026-10-02');
  assert.equal(ctx._fechaExtractoNuevo_('Prueba 28.12.26.xlsx', '2026-10-07'), '');
  // Sin fecha en el nombre no se da por vigente: se pide la fecha, sin pedir que lo bajen otra vez.
  const mudo = conPrueba(datos(hoy), '2026-09-20');
  mudo.entradas.push({nombre: 'Resumen.pdf', ruta: 'Bancos/prueba/Resumen.pdf', tipo: 'bancos', fecha: f(hoy)});
  const em = ctx._estadoDiario_(ahora, mudo), xm = estadoDe(em, 'prueba');
  eq([xm.estado, xm.desde, xm.problema], ['falta', '2026-09-20', 'sin fecha']);
  assert.match(ctx._armarDiarioNuevo_(ahora, em, '', []).texto, /Qué hacer hoy: poner en el nombre del archivo «Resumen.pdf» hasta qué día llega/);
  assert.equal(ctx._fechaExtractoNuevo_('Prueba 31.02.xlsx', '2026-10-07'), '');
  assert.equal(ctx._fechaExtractoNuevo_('Resumen.pdf', '2026-10-07'), '');

  // Un archivo que no se pudo leer es un problema técnico: al cliente no se le pide que lo suba otra vez.
  const raro = conPrueba(datos(hoy, {ilegibles: [{banco: 'prueba', archivo: 'raro.pdf', motivo: 'escaneado'}]}), '2026-09-20');
  e = ctx._estadoDiario_(ahora, raro);
  assert.equal(estadoDe(e, 'prueba').estado, 'tecnico');
  assert.doesNotMatch(ctx._armarDiarioNuevo_(ahora, e, '', []).texto, /escaneado|raro\.pdf/);

  // Tango: servidor apagado lo ve el cliente; otra falla, finauto.
  const tango = fallas => ctx._estadoDiario_(ahora, datos(hoy, {tangoParte: {fecha: f(hoy), ok: 9, total: 11, fallas}}));
  assert.match(estadoDe(tango(['A pagos: getaddrinfo failed', 'A cobranzas: WinError 10061']), 'tango').accion, /servidor de Tango/);
  assert.equal(estadoDe(tango(['A pagos: columna desconocida']), 'tango').estado, 'tecnico');

  // Notebook apagada: una sola línea para todo lo que frena.
  const apagada = datos(hoy, {ultimaPasada: f('2026-10-06', '20:00'), tangoParte: {fecha: f('2026-10-06'), ok: 11, total: 11, fallas: []}, bancosPartes: {}});
  e = ctx._estadoDiario_(ahora, apagada);
  const n = ctx._armarDiarioNuevo_(ahora, e, '', []);
  assert.equal(n.asunto, 'NAVAR 07/10 · faltan Tango y el extracto de Galicia');
  assert.equal(n.texto.match(/^- /gm).length, 1);
  assert.doesNotMatch(n.texto + n.html, /Responsable/);      // sin la propiedad no se nombra a nadie
}

// ---- diario: el ritmo (3 días hábiles y después los lunes)
{
  const {ctx} = mundo();
  let memoria = null;
  const dia = (hoy, faltan) => { const r = ctx._ritmoDiario_(hoy, faltan, memoria); memoria = r.memoria; return [r.mandar, r.pasanALunes.length]; };
  const extracto = desde => [{clave: 'prueba', nombre: 'Prueba', extracto: true, desde}];
  // Último extracto: viernes 02/10. El martes falta 1 día hábil (el lunes).
  eq(dia('2026-10-06', extracto('2026-10-02')), [true, 0]);
  eq(dia('2026-10-07', extracto('2026-10-02')), [true, 0]);
  eq(dia('2026-10-08', extracto('2026-10-02')), [true, 1]);     // tercer día: se avisa que pasa a los lunes
  eq(dia('2026-10-09', extracto('2026-10-02')), [false, 0]);
  eq(dia('2026-10-13', extracto('2026-10-02')), [true, 0]);     // el lunes 12/10 es feriado: el recordatorio pasa al martes
  eq(dia('2026-10-14', extracto('2026-10-02')), [false, 0]);
  eq(dia('2026-10-14', extracto('2026-10-09')), [true, 0]);     // llegó uno nuevo pero no alcanza: empieza de nuevo
  eq(dia('2026-10-15', []), [false, 0]);
  eq(memoria, {});
  // Algo nuevo que falta vuelve a mandar el mail aunque lo viejo ya esté en "solo los lunes".
  const tango = [{clave: 'tango', nombre: 'Tango', desde: '2026-10-14'}];
  eq([dia('2026-10-15', tango), dia('2026-10-16', tango), dia('2026-10-19', tango), dia('2026-10-20', tango)],
    [[true, 0], [true, 0], [true, 1], [false, 0]]);
  // Si cambia el problema (era la notebook y ahora es el servidor), se avisa de nuevo desde el principio.
  const con = problema => [{...tango[0], problema}];
  memoria = null;
  eq([dia('2026-10-19', con('notebook')), dia('2026-10-20', con('notebook')), dia('2026-10-21', con('notebook')), dia('2026-10-22', con('notebook')),
    dia('2026-10-23', con('servidor'))], [[true, 0], [true, 0], [true, 1], [false, 0], [true, 0]]);
  // Y si lo que cambió es un extracto que falta hace mucho, sigue contando desde el cambio los días siguientes.
  const ext = problema => [{...extracto('2026-10-02')[0], problema}];
  memoria = {prueba: {desde: '2026-10-02', problema: '', primero: '2026-10-06', avisado: true}};
  eq([dia('2026-10-20', ext('sin fecha')), dia('2026-10-21', ext('sin fecha')), dia('2026-10-22', ext('sin fecha')), dia('2026-10-23', ext('sin fecha'))],
    [[true, 0], [true, 0], [true, 1], [false, 0]]);
  eq(ctx._fechaExtractoNuevo_('Del 2026-10-01 al 2026-10-16.xlsx', '2026-10-20'), '2026-10-16');
}

// ---- los feriados no son hábiles
{
  const {ctx} = mundo({FERIADOS: '2026-12-07, 2026-12-24'});
  eq(ctx._feriadosDelAnio_(2026).sort(), ['2026-01-01', '2026-02-16', '2026-02-17', '2026-03-24', '2026-04-02', '2026-04-03', '2026-05-01',
    '2026-05-25', '2026-06-15', '2026-06-20', '2026-07-09', '2026-08-17', '2026-10-12', '2026-11-23', '2026-12-08', '2026-12-25']);
  eq(ctx._feriadosDelAnio_(2027).filter(d => d < '2027-04-01').sort(), ['2027-01-01', '2027-02-08', '2027-02-09', '2027-03-24', '2027-03-26']);
  assert.equal(ctx._esHabil_('2026-12-24'), false, 'los de la propiedad FERIADOS también cuentan');
  assert.equal(mundo().ctx._esHabil_('2026-12-24'), true);
  assert.equal(ctx._habilAnteriorNuevo_('2026-12-28'), '2026-12-23');      // salta el finde, Navidad y el 24
  assert.equal(ctx._habilesEntre_('2026-12-30', '2027-01-04'), 2);         // 31/12 y 04/01; no el 01/01
  assert.equal(ctx._esPrimerHabil_('2026-12-28'), true);
  assert.equal(ctx._esPrimerHabil_('2026-12-29'), false);
}

// ---- diario: a quién le llega cada cosa
{
  const correr = (hoy, d, props) => { const m = mundo(props); m.ctx._leerDatosAviso_ = () => d; m.ctx._mandarDiarioNuevo_(f(hoy, '07:30')); return m; };
  const props = () => ({DESTINATARIOS: 'cliente@prueba', DESTINATARIOS_FALLA: 'finauto@prueba'});
  assert.equal(correr('2026-10-07', datos('2026-10-07'), props()).mails.length, 0, 'si llegó todo no se manda nada');
  assert.equal(correr('2026-10-10', conPrueba(datos('2026-10-10'), '2026-10-01'), props()).mails.length, 0, 'sábado');
  assert.equal(correr('2026-10-11', conPrueba(datos('2026-10-11'), '2026-10-01'), props()).mails.length, 0, 'domingo');
  assert.equal(correr('2026-12-25', conPrueba(datos('2026-12-25'), '2026-12-01'), props()).mails.length, 0, 'Navidad');

  let m = correr('2026-10-07', conPrueba(datos('2026-10-07'), '2026-10-05'), props());
  eq(m.mails.map(x => x.para), ['cliente@prueba']);
  assert.match(m.mails[0].op.htmlBody, /●/);

  // Retenido y banco con falla: solo a finauto. Y no se repite al día siguiente.
  const roto = hoy => datos(hoy, {retenidos: [{nombre: 'para_pegar_x.xlsx', tipo: 'x', fecha: f('2026-10-06')}],
    bancosPartes: {galicia: {fecha: f(hoy), ok: false, detalle: 'no abrió la página'}}});
  const memoria = props();
  m = correr('2026-10-07', roto('2026-10-07'), memoria);
  eq(m.mails.map(x => x.para), ['finauto@prueba']);
  assert.match(m.mails[0].cuerpo, /no abrió la página/);
  assert.match(m.mails[0].cuerpo, /Archivo retenido/);
  assert.equal(correr('2026-10-08', roto('2026-10-08'), memoria).mails.length, 0);
  assert.equal(correr('2026-10-12', roto('2026-10-12'), memoria).mails.length, 0, 'feriado');
  assert.equal(correr('2026-10-13', roto('2026-10-13'), memoria).mails.length, 1, 'primer día hábil de la semana');
  // Sin DESTINATARIOS_FALLA no se le manda al cliente: queda en Registro.
  m = correr('2026-10-07', roto('2026-10-07'), {DESTINATARIOS: 'cliente@prueba'});
  assert.equal(m.mails.length, 0);
  assert.equal(m.registro[0][0], 'aviso_tecnico');
}

// ---- lunes
{
  const {ctx} = mundo();
  const fila = (empresa, tipo, puesto, nombre, saldo, vencido, ultimo = '2026-09-30') => ({empresa, tipo, puesto, nombre, saldo, vencido, ultimo, viejo: '2026-08-01'});
  const antes = {dia: '2026-09-28', filas: [fila('A', 'Cliente', 1, 'UNO', 9e6, 2e6), fila('A', 'Cliente', 2, 'SE FUE', 5e6, 5e6),
    fila('AA', 'Cliente', 1, 'DOS', 3e6, 1e6), fila('A', 'Proveedor', 1, 'TRES', 4e6, 0), fila('AA', 'Proveedor', 1, 'CUATRO', 4e6, 1e6, '')]};
  const ahora = {dia: '2026-10-05', filas: [fila('A', 'Cliente', 1, 'UNO', 9e6, 3e6), fila('A', 'Cliente', 2, 'NUEVO, JUAN', 4e6, 0),
    fila('AA', 'Cliente', 1, 'DOS', 3e6, 1.5e6), fila('A', 'Proveedor', 1, 'TRES', 4e6, 0.2e6), fila('AA', 'Proveedor', 1, 'CUATRO', 4e6, 1e6, '')]};
  const m = ctx._armarLunesNuevo_('2026-10-05', ahora, antes);
  assert.equal(m.asunto, 'NAVAR 05/10 · vencido de clientes: bajó $3,5 M · a proveedores: subió $0,2 M');
  eq(m.filas.map(x => [x.nombre, x.total, x.vencido, x.cambio]), [['Clientes A', 13e6, 3e6, -4e6], ['Clientes AA', 3e6, 1.5e6, 0.5e6],
    ['Proveedores A', 4e6, 0.2e6, 0.2e6], ['Proveedores AA', 4e6, 1e6, 0]]);
  eq(m.mirar.map(x => x.nombre), ['UNO', 'DOS', 'CUATRO']);       // dos subas y uno sin pagos
  assert.doesNotMatch(m.html, /SE FUE|NUEVO/, 'altas y bajas van solo en el PDF');
  const pdf = ctx._htmlCambiosLunes_('2026-10-05', ahora, antes);
  assert.match(pdf, /NUEVO, JUAN: debe \$4,0 M, sin vencido/);
  assert.match(pdf, /SE FUE/);
  // Sin foto anterior: ni cambio ni subas inventadas.
  const primera = ctx._armarLunesNuevo_('2026-10-05', ahora, null);
  assert.ok(primera.filas.every(x => x.cambio === null));
  assert.match(primera.asunto, /vencido: clientes \$4,5 M, proveedores \$1,2 M/);
}

// ---- lunes: de qué día son los datos de Tango
{
  const m = mundo(), {ctx} = m, dia = '2026-10-05';
  const parejas = d => ({'Clientes A': d, 'Clientes AA': d, 'Proveedores A': d, 'Proveedores AA': d});
  assert.equal(ctx._textoTangoLunes_(dia, parejas(dia)), '', 'al día no se dice nada');
  assert.match(ctx._textoTangoLunes_(dia, parejas('2026-10-02')), /^Los datos de Tango son del 02\/10, los últimos/);
  assert.match(ctx._textoTangoLunes_(dia, Object.assign(parejas(dia), {'Proveedores AA': '2026-10-01'})), /no son de hoy: Proveedores AA \(del 01\/10\)\. Lo que/);

  // Registro: vale la última carga que salió bien. Drive: el listado más nuevo hasta esa fecha.
  const uno = x => { let queda = x ? [x] : []; return {hasNext: () => queda.length > 0, next: () => queda.shift()}; };
  const armar = (registro, archivos) => {
    ctx.DriveApp = {getFoldersByName: () => uno({getFoldersByName: () => uno({getFilesByName: n => uno(archivos.includes(n) && n)})})};
    return {getSheetByName: () => ({getDataRange: () => ({getValues: () => [['Cuándo', 'Qué', 'Archivo', 'Estado', 'Detalle']].concat(registro)})})};
  };
  const carga = (d, estado = 'ok') => [f(d), 'tango', `para_pegar_en_la_sheet_${d}.xlsx`, estado, ''];
  const listados = d => ['A cobranzas', 'AA cobranzas', 'A pagos', 'AA pagos'].map(n => `${n} ${d}.xlsx`);
  // El de hoy está en Drive, pero la Sheet no lo pudo cargar: los números siguen siendo del 02/10.
  let ss = armar([carga(dia, 'ERROR'), carga('2026-10-02'), carga('2026-10-01')], [...listados(dia), ...listados('2026-10-02')]);
  eq(ctx._fechasTangoLunes_(ss), parejas('2026-10-02'));
  // Hoy se cargó, pero un listado no bajó y quedó el anterior.
  ss = armar([carga(dia)], [...listados(dia).slice(0, 3), ...listados('2026-10-01')]);
  eq(ctx._fechasTangoLunes_(ss), Object.assign(parejas(dia), {'Proveedores AA': '2026-10-01'}));
  // Sin datos para saberlo: no se inventa una fecha y queda anotado.
  assert.equal(ctx._avisoTangoLunes_(armar([], []), dia), 'No se pudo confirmar de qué día son los datos de Tango.');
  assert.match(m.registro[0][3], /sin la fecha de Tango/);
  const foto = {dia, filas: []}, con = ctx._armarLunesNuevo_(dia, foto, null, 'Los datos de Tango son del 02/10'), sin = ctx._armarLunesNuevo_(dia, foto, null, '');
  assert.ok(con.html.includes('son del 02/10') && con.texto.includes('son del 02/10'));
  assert.doesNotMatch(sin.html + sin.texto, /son del|undefined/);
}

// ---- lunes: los dos PDF, también en la prueba, y si uno falla el mail sale con el otro
{
  const m = mundo({DESTINATARIOS_FALLA: 'finauto@prueba', DESTINATARIOS: 'cliente@prueba'}), {ctx} = m;
  const foto = {dia: '2026-10-05', filas: []};
  Object.assign(ctx, {SpreadsheetApp: {getActiveSpreadsheet: () => ({})}, _leerDatosAviso_: () => datos('2026-10-07'), _leerListasSemanal_: () => ({}),
    _calcularFotoSemanal_: () => foto, _fotoAnteriorSemanal_: () => null, _leerCruceSemanal_: () => null,
    _avisoTangoLunes_: () => '', _pdfPrincipalesSemanal_: () => 'los 20', _pdfCambiosLunes_: () => 'cambios'});
  ctx.probarMailsNuevos();
  assert.ok(m.mails.every(x => x.para === 'finauto@prueba' && x.asunto.startsWith('[PRUEBA]')));
  eq(m.mails.map(x => x.op.attachments || []), [[], ['los 20', 'cambios']]);
  ctx._pdfPrincipalesSemanal_ = () => { throw new Error('HTTP 500'); };
  eq(ctx._adjuntosLunes_({}, '2026-10-05', foto, null), ['cambios']);
  assert.match(m.registro[0][3], /HTTP 500/);
}

// ---- miércoles
{
  const {ctx} = mundo();
  eq([0, 3, 4, 14, 15, null].map(d => ctx._colorBanco_(d)), ['verde', 'verde', 'amarillo', 'amarillo', 'rojo', 'rojo']);
  const semana = (fecha, cantidad, meses = ['septiembre', 'octubre']) => ({fecha, cantidad, importe: cantidad * 1e6, meses});
  const d = {fecha: '2026-10-07', dias: 7, aviso: '', nuevo: {anuladas: 2, gastos: ['Septiembre: cargados en Tango y coinciden: Uno.'], gastos_revisar: ['Dos'], errores: ['REC 1 con fecha imposible'], archivo: 'x.xlsx',
    bancos: [{banco: 'Uno ··1111', hasta: '2026-10-06', dias: 1, cantidad: 2, importe: 1}, {banco: 'Dos ··2222', hasta: '2026-09-01', dias: 36, cantidad: 0, importe: 0}],
    semanas: [semana('2026-09-30', 5, ['agosto', 'septiembre']), semana('2026-10-07', 2)]}};
  const m = ctx._armarMiercolesNuevo_(d);
  assert.equal(m.asunto, 'Cruce banco-Tango 07/10 · 2 movimientos para cargar · falta el extracto de Dos ··2222');
  assert.match(m.html, /miraba agosto y septiembre; este mira septiembre y octubre/);
  assert.match(m.html, />−3</);
  assert.match(m.html, /REC 1 con fecha imposible/);
  // Los gastos se comparan por mes: nunca más "renglones sin cargar" de algo que ya se cargó junto.
  assert.match(m.html, /Gastos de los bancos/);
  assert.match(m.texto, /revisar los gastos bancarios de Dos/);
  assert.doesNotMatch(m.html, /sin cargar/);
  d.nuevo.gastos_revisar = []; delete d.nuevo.gastos;
  d.nuevo.semanas = [semana('2026-10-07', 0)]; d.nuevo.errores = []; d.nuevo.bancos.pop();
  assert.match(ctx._armarMiercolesNuevo_(d).texto, /^Esta semana no hay nada que cargar\./);
}

// ---- el HTML: lo que viene de afuera no puede romperlo
{
  const {ctx} = mundo();
  assert.equal(ctx._html_('<b>"X" & Y'), '&lt;b&gt;&quot;X&quot; &amp; Y');
  assert.match(ctx._barra_([[0.5, '#000'], [0.7, '#111']]), /width="50%".*width="50%"/);
}
console.log('OK: los tres mails nuevos, a quién va cada uno, el ritmo del diario y el interruptor. Datos inventados.');

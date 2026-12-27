/**
 * avisos_nuevos.gs — la versión nueva de los tres mails automáticos (tarea 160).
 * Va en el mismo proyecto de Apps Script que aviso_diario.gs, resumen_semanal.gs y cruce_semanal.gs:
 * usa lo que esos archivos ya leen. Lo viejo NO se borró: queda detrás de un interruptor.
 *
 * EL INTERRUPTOR
 *   Propiedades del script → AVISOS_NUEVOS, con los mails que ya usan la versión nueva separados por
 *   coma: diario, lunes, miercoles. Vacía o sin crear = salen los de siempre. Para volver atrás se
 *   borra la palabra; no hay que tocar el código.
 *
 * OTRAS PROPIEDADES
 *   DESTINATARIOS y DESTINATARIOS_CRUCE  los de siempre (los mails no van en el código: el repo es público).
 *   DESTINATARIOS_FALLA   a quién van los errores técnicos. Si falta, no se le mandan a nadie más.
 *   AVISO_RESPONSABLE     opcional: quién tiene que subir lo que falta. Sin ella, el mail no nombra a nadie.
 *   FERIADOS              opcional: días que no son hábiles y no salen de la ley (puentes turísticos, asuetos),
 *                         como 2027-03-22, 2027-12-24. Los feriados nacionales ya los calcula el script.
 *   aviso_racha y aviso_tecnico  las escribe el script: qué falta desde cuándo y qué ya se avisó.
 *
 * QUÉ CAMBIA
 *   Diario: los días hábiles y solo si falta algo que el cliente puede resolver. Lo técnico va aparte,
 *     a DESTINATARIOS_FALLA. Sin seguimiento de la tarde. Lo que falta hace 3 días hábiles se avisa una
 *     vez y después solo los lunes (si el lunes es feriado, el primer día hábil de la semana).
 *   Lunes: un cuadro de cuatro filas con barras y hasta tres nombres. Las altas y bajas van en un PDF.
 *     Si los datos de Tango no son de ese día, arriba dice de qué fecha son.
 *   Miércoles: qué cargar, un semáforo por banco y la comparación con la semana anterior. La lista de
 *     movimientos va en el Excel.
 *
 * PARA PROBAR: probarMailsNuevos manda los tres solo a DESTINATARIOS_FALLA, sin guardar nada.
 * Sin Google: lector/pruebas/probar_avisos_nuevos.cjs.
 */

// Bancos que bajan solos con un bot en la notebook. Al sumar otro bot, se lo agrega acá.
var NUEVO_BANCOS_CON_BOT = ["galicia", "nacion", "macro"];
var NUEVO_DIAS_REPETIDO = 3;         // días hábiles faltando lo mismo antes de pasar a "solo los lunes"
var NUEVO_VERDE_HASTA = 3;           // semáforo de los miércoles: días sin extracto
var NUEVO_AMARILLO_HASTA = 14;
var NUEVO_MINIMO_SUBA = 50000;       // una suba de vencido menor a esto no se nombra
var NUEVO_COLOR = {tinta: "#1B1A17", suave: "#6B685F", linea: "#E1DDD2", barra: "#CFC9BA",
  verde: "#2F6B45", amarillo: "#B97A2A", rojo: "#B4321F"};


// ---------------------------------------------------------------- el interruptor y la prueba

function _usaMailNuevo_(cual) {
  var valor = PropertiesService.getScriptProperties().getProperty("AVISOS_NUEVOS") || "";
  return valor.toLowerCase().split(",").map(function (x) { return x.trim(); }).indexOf(cual) >= 0;
}

// Manda los tres mails con los datos de este momento, solo a DESTINATARIOS_FALLA. No guarda foto ni memoria.
function probarMailsNuevos() {
  var para = _propiedadNueva_("DESTINATARIOS_FALLA");
  if (!para) throw new Error("Falta la propiedad DESTINATARIOS_FALLA: la prueba no se manda a nadie más.");
  var ahora = new Date(), datos = _leerDatosAviso_(ahora, NUEVO_BANCOS_CON_BOT);
  var estado = _estadoDiario_(ahora, datos);
  var mails = [_armarDiarioNuevo_(ahora, estado, _propiedadNueva_("AVISO_RESPONSABLE"), [])];
  var ss = SpreadsheetApp.getActiveSpreadsheet(), dia = _diaSemanal_(ahora);
  var actual = _calcularFotoSemanal_(_leerListasSemanal_(ss), dia), anterior = _fotoAnteriorSemanal_(ss, dia);
  var lunes = _armarLunesNuevo_(dia, actual, anterior, _avisoTangoLunes_(ss, dia));
  lunes.adjuntos = _adjuntosLunes_(ss, dia, actual, anterior);
  mails.push(lunes);
  var cruce = _leerCruceSemanal_(null);
  if (cruce && cruce.datos.nuevo) mails.push(_armarMiercolesNuevo_(cruce.datos));
  mails.forEach(function (m) { _mandarHtml_(para, "[PRUEBA] " + m.asunto, m, m.adjuntos || []); });
}

function _propiedadNueva_(nombre) {
  return PropertiesService.getScriptProperties().getProperty(nombre) || "";
}

// El texto plano va siempre: es lo que muestran los avisos del celular y los programas sin HTML.
function _mandarHtml_(para, asunto, mail, adjuntos) {
  var opciones = {htmlBody: mail.html};
  if (adjuntos.length) opciones.attachments = adjuntos;
  MailApp.sendEmail(para, asunto, mail.texto, opciones);
}


// ---------------------------------------------------------------- DIARIO

function _mandarDiarioNuevo_(ahora) {
  var hoy = _diaAviso_(ahora);
  if (!_esHabil_(hoy)) return;
  var props = PropertiesService.getScriptProperties();
  var datos = _leerDatosAviso_(ahora, NUEVO_BANCOS_CON_BOT), estado = _estadoDiario_(ahora, datos);
  // Lo técnico primero y por separado: un problema con un mail no puede frenar el otro.
  try { _mandarTecnico_(ahora, estado, _alertasTecnicas_(_armarAviso_(ahora, datos)), props); }
  catch (e) { _registrar_("aviso_tecnico", "", "ERROR", _textoAviso_(e && e.message || e, 300)); }

  var ritmo = _ritmoDiario_(hoy, estado.faltan, _leerJsonAviso_(props, "aviso_racha"));
  if (ritmo.mandar) {
    if (!DESTINATARIOS) throw new Error("Falta la propiedad DESTINATARIOS en Configuración del proyecto; no se mandó el aviso.");
    var mail = _armarDiarioNuevo_(ahora, estado, _propiedadNueva_("AVISO_RESPONSABLE"), ritmo.pasanALunes);
    _mandarHtml_(DESTINATARIOS, mail.asunto, mail, []);
  }
  props.setProperty("aviso_racha", JSON.stringify(ritmo.memoria));
}

// Domingo 0 … sábado 6. El día ya viene en hora de Buenos Aires.
function _diaDeSemana_(dia) { return new Date(dia + "T12:00:00Z").getUTCDay(); }

function _sumarDias_(dia, n) {
  var f = new Date(dia + "T12:00:00Z");
  f.setUTCDate(f.getUTCDate() + n);
  return f.toISOString().slice(0, 10);
}

// Los feriados nacionales de un año, por la ley 27.399: los fijos, los que dependen de Pascua y los cuatro
// que se corren (martes o miércoles, al lunes anterior; jueves o viernes, al lunes siguiente). Los puentes
// turísticos los fija el Gobierno cada año: van en la propiedad FERIADOS.
function _feriadosDelAnio_(anio) {
  var fijos = ["01-01", "03-24", "04-02", "05-01", "05-25", "06-20", "07-09", "12-08", "12-25"].map(function (d) { return anio + "-" + d; });
  // Domingo de Pascua (cuenta de Gauss para el calendario gregoriano).
  var a = anio % 19, b = Math.floor(anio / 100), c = anio % 100, h = (19 * a + b - Math.floor(b / 4) - Math.floor((b - Math.floor((b + 8) / 25) + 1) / 3) + 15) % 30;
  var l = (32 + 2 * (b % 4) + 2 * Math.floor(c / 4) - h - c % 4) % 7, m = Math.floor((a + 11 * h + 22 * l) / 451);
  var mes = Math.floor((h + l - 7 * m + 114) / 31), dia = (h + l - 7 * m + 114) % 31 + 1;
  var pascua = anio + "-" + ("0" + mes).slice(-2) + "-" + ("0" + dia).slice(-2);
  var moviles = [-48, -47, -2].map(function (n) { return _sumarDias_(pascua, n); });       // carnaval y Viernes Santo
  var corridos = ["06-17", "08-17", "10-12", "11-20"].map(function (d) {
    return _sumarDias_(anio + "-" + d, [0, 0, -1, -2, 4, 3, 0][_diaDeSemana_(anio + "-" + d)]);
  });
  return fijos.concat(moviles, corridos);
}

function _esHabil_(dia) {
  if (_diaDeSemana_(dia) === 0 || _diaDeSemana_(dia) === 6) return false;
  return _feriadosDelAnio_(Number(dia.slice(0, 4))).indexOf(dia) < 0 && _propiedadNueva_("FERIADOS").indexOf(dia) < 0;
}

// El último día hábil antes de `dia`. El aviso viejo tiene la suya, sin feriados: no se toca.
function _habilAnteriorNuevo_(dia) {
  do { dia = _sumarDias_(dia, -1); } while (!_esHabil_(dia));
  return dia;
}

// ¿Es el día del recordatorio semanal? El lunes o, si es feriado, el primer día hábil de la semana.
function _esPrimerHabil_(dia) {
  return _esHabil_(dia) && _habilAnteriorNuevo_(dia) < _sumarDias_(dia, 1 - _diaDeSemana_(dia));
}

// Cuántos días hábiles hay después de `desde` y hasta `hasta` inclusive.
function _habilesEntre_(desde, hasta) {
  var n = 0;
  while (desde < hasta) {
    desde = _sumarDias_(desde, 1);
    if (_esHabil_(desde)) n++;
  }
  return n;
}

// La fecha que dice el nombre de un extracto subido a mano ("Banco al 16.12.xlsx"), sin pasar de `tope`.
function _fechaExtractoNuevo_(nombre, tope) {
  // "Del 2026-12-01 al 2026-12-16" llega hasta la última.
  var isos = nombre.match(/(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)/g) || [], iso = isos.map(function (x) { return _fechaNombreAviso_(x); }).filter(Boolean).pop();
  if (iso) return iso <= tope ? iso : "";
  // "16.12", "16.12.26" o "16-12-2026". En "16.12.1" el 1 es el número de archivo, no un año.
  var re = /(^|\D)(\d{1,2})[.\-](\d{1,2})(?:[.\-](20\d{2}|[2-9]\d)(?!\d))?(?!\d)/g, m, ultimo = null;
  while ((m = re.exec(nombre))) ultimo = m;
  if (!ultimo) return "";
  // Si dice el año, es ese. Si no, "28.12" visto en enero es del año pasado.
  var anio = ultimo[4] ? 2000 + Number(ultimo[4]) % 100 : Number(tope.slice(0, 4));
  for (var i = 0; i < (ultimo[4] ? 1 : 2); i++, anio--) {
    var dia = anio + "-" + ("0" + ultimo[3]).slice(-2) + "-" + ("0" + ultimo[2]).slice(-2);
    var f = new Date(dia + "T12:00:00Z");
    if (isNaN(f) || f.toISOString().slice(0, 10) !== dia) return "";
    if (dia <= tope) return dia;
  }
  return "";
}

// Una entrada por fuente. estado:
//   ok       llegó.
//   falta    no llegó y el cliente puede hacer algo: `accion` dice qué.
//   tecnico  no llegó (o no se pudo comprobar) y lo tiene que mirar finauto: `detalle` va solo a Thomas.
function _estadoDiario_(ahora, datos) {
  var errores = datos.errores || {}, hoy = _diaAviso_(ahora), cierre = _habilAnteriorNuevo_(hoy);
  var entradas = datos.entradas || [], partes = datos.bancosPartes || {}, fuentes = [];
  function valida(f) { return f instanceof Date && !isNaN(f) && f <= ahora; }
  function deHoy(p) { return p && valida(p.fecha) && _diaAviso_(p.fecha) === hoy; }
  var viva = valida(datos.ultimaPasada) && ahora - datos.ultimaPasada <= 60 * 60 * 1000;
  var PRENDER_NOTEBOOK = "fijarse que la notebook de finauto esté prendida y con internet";
  function poner(clave, nombre, estado, extra) {
    fuentes.push(Object.assign({clave: clave, nombre: nombre, estado: estado, desde: "", accion: "", detalle: "", problema: ""}, extra || {}));
  }

  // --- Tango
  var parte = datos.tangoParte, ultimoTango = "";
  entradas.forEach(function (f) {
    if (f.tipo === "tango" && valida(f.fecha) && _diaAviso_(f.fecha) > ultimoTango) ultimoTango = _diaAviso_(f.fecha);
  });
  if (deHoy(parte) && parte.ok === parte.total && parte.total === TANGO_BAJADAS && !parte.fallas.length) poner("tango", "Tango", "ok");
  else if (!deHoy(parte)) {
    if (!viva && !errores.Latido && !errores.TangoParte) poner("tango", "Tango", "falta", {desde: ultimoTango, problema: "notebook", accion: PRENDER_NOTEBOOK});
    else poner("tango", "Tango", "tecnico", {desde: ultimoTango, detalle: errores.TangoParte || "la bajada no corrió hoy y la notebook está prendida"});
  } else {
    var sinServidor = parte.fallas.length && parte.fallas.every(function (f) {
      return /getaddrinfo|11001|10061|refused|ECONNREFUSED|timed? ?out|no se pudo conectar/i.test(f);
    });
    if (sinServidor) poner("tango", "Tango", "falta", {desde: ultimoTango, problema: "servidor",
      accion: "fijarse que el servidor de Tango esté prendido" +
        (Number(_fechaAviso_(ahora, "HH")) < TANGO_REINTENTA_HASTA ? "; después baja solo" : "")});
    else poner("tango", "Tango", "tecnico", {desde: ultimoTango,
      detalle: parte.ok + " de " + parte.total + " bajadas. " + parte.fallas.join(" | ")});
  }

  // --- Bancos: los que están en Saldos Bancarios (mismas reglas que el aviso viejo)
  var bancos = {};
  (datos.saldos || []).forEach(function (r) {
    var nombre = _esExtractoAviso_(r.origen) ? _bancoExtractoAviso_(r) : _textoAviso_(r.banco);
    if (!nombre || /^(\(varios\)|varios|caja( aa?)?)$/i.test(nombre)) return;
    var clave = nombre.toLowerCase(), d = valida(r.fecha) ? _diaAviso_(r.fecha) : "";
    if (!(clave in bancos)) bancos[clave] = "";
    if (_esExtractoAviso_(r.origen) && d > bancos[clave]) bancos[clave] = d;
  });
  Object.keys(bancos).sort().forEach(function (clave) {
    var nombre = _nombreBancoAviso_(clave), hasta = bancos[clave];
    if (NUEVO_BANCOS_CON_BOT.indexOf(clave) >= 0) {
      var p = partes[clave], error = errores[clave === "galicia" ? "GaliciaParte" : clave + "Parte"];
      if ((deHoy(p) && p.ok) || (hasta && hasta >= cierre)) poner(clave, nombre, "ok");
      else if (!deHoy(p) && !viva && !error && !errores.Latido) poner(clave, nombre, "falta", {desde: hasta, problema: "notebook", accion: PRENDER_NOTEBOOK});
      else poner(clave, nombre, "tecnico", {desde: hasta, detalle: error || (deHoy(p) ? p.detalle : "el bot no corrió hoy y la notebook está prendida")});
      return;
    }
    if (errores.Extracto || errores.Drive) { poner(clave, nombre, "tecnico", {desde: hasta, detalle: errores.Extracto || errores.Drive}); return; }
    var raros = (datos.ilegibles || []).filter(function (x) { return x.banco === clave; });
    // Un extracto subido cuenta hasta la fecha de su nombre. Si no la dice, no se da por vigente: puede ser uno
    // viejo. Cuenta recién cuando se leyeron sus movimientos, y mientras tanto se pide la fecha.
    var sinFecha = null;
    entradas.forEach(function (f) {
      var ruta = String(f.ruta || "").replace(/\\/g, "/").toLowerCase();
      if (ruta.indexOf("bancos/" + clave + "/") !== 0 || !valida(f.fecha)) return;
      if (raros.some(function (x) { return x.archivo === f.nombre; })) return;
      var subido = _diaAviso_(f.fecha), d = _fechaExtractoNuevo_(f.nombre, subido);
      if (d > hasta) hasta = d;
      if (!d && (!sinFecha || subido > sinFecha.subido)) sinFecha = {nombre: f.nombre, subido: subido};
    });
    if (hasta && hasta >= cierre) { poner(clave, nombre, "ok"); return; }
    if (raros.length) {
      poner(clave, nombre, "tecnico", {desde: hasta, detalle: "no se pudo leer «" + raros[0].archivo + "» (" + raros[0].motivo + ")"});
      return;
    }
    if (sinFecha && sinFecha.subido > hasta && sinFecha.subido >= cierre) {
      poner(clave, nombre, "falta", {desde: hasta, extracto: true, problema: "sin fecha", accion: "poner en el nombre del archivo «" + sinFecha.nombre +
        "» hasta qué día llega (por ejemplo, «" + nombre + " al " + _ddmmAviso_(cierre).replace("/", ".") + "»)"});
      return;
    }
    poner(clave, nombre, "falta", {desde: hasta, extracto: true, accion: "bajar el extracto del banco" +
      (hasta ? " desde el " + _ddmmAviso_(_sumarDias_(hasta, 1)) : "") + " y subirlo a la carpeta Bancos › " + clave + " de Drive"});
  });
  return {fuentes: fuentes, hoy: hoy, cierre: cierre,
    faltan: fuentes.filter(function (f) { return f.estado === "falta"; }),
    tecnicos: fuentes.filter(function (f) { return f.estado === "tecnico"; })};
}

function _ddmmAviso_(dia) { return dia.slice(8, 10) + "/" + dia.slice(5, 7); }

// ¿Se manda hoy? memoria: {clave: {desde, problema, primero, avisado, cambio}}. Una fuente que llega sale de la memoria;
// si vuelve a faltar, si cambia el problema (era la notebook y ahora es el servidor) o si llega un extracto que
// no alcanza a ponerla al día, empieza de nuevo.
//   - los lunes (o el primer día hábil de la semana) se manda siempre que falte algo;
//   - lo que falta hace menos de 3 días hábiles se avisa cada día;
//   - al tercer día se avisa una vez más, diciendo que pasa a los lunes, y se deja de repetir.
function _ritmoDiario_(hoy, faltan, memoria) {
  memoria = memoria || {};
  var nueva = {}, mandar = false, pasan = [], lunes = _esPrimerHabil_(hoy);
  faltan.forEach(function (f) {
    var antes = memoria[f.clave];
    var problema = f.problema || "", sigue = antes && antes.desde === f.desde && (antes.problema || "") === problema;
    var x = {desde: f.desde, problema: problema, primero: sigue ? antes.primero : hoy, avisado: sigue ? antes.avisado : false};
    // Un extracto falta desde el día siguiente al último que llegó; lo demás, desde que se vio.
    var dias = f.extracto && f.desde ? _habilesEntre_(f.desde, _habilAnteriorNuevo_(hoy)) : _habilesEntre_(x.primero, hoy) + 1;
    // Un problema que cambió se cuenta desde que cambió, aunque el extracto falte hace mucho: ese día y los que siguen.
    if (antes && antes.desde === f.desde && (!sigue || antes.cambio)) { x.cambio = true; dias = _habilesEntre_(x.primero, hoy) + 1; }
    if (dias < NUEVO_DIAS_REPETIDO) mandar = true;
    else if (!x.avisado) { mandar = true; x.avisado = true; pasan.push(f.nombre); }
    nueva[f.clave] = x;
  });
  if (lunes && faltan.length) mandar = true;
  return {mandar: mandar, memoria: nueva, pasanALunes: pasan};
}

// "Uno", "Uno y Dos", "Uno, Dos y Tres"
function _listar_(nombres) {
  return nombres.length < 2 ? nombres.join("") : nombres.slice(0, -1).join(", ") + " y " + nombres[nombres.length - 1];
}

// "el extracto de X", "los extractos de X y Z", "Tango y el extracto de X"
function _queFalta_(faltan) {
  var extractos = faltan.filter(function (f) { return f.clave !== "tango"; }).map(function (f) { return f.nombre; });
  var otros = extractos.length < faltan.length ? ["Tango"] : [];
  if (extractos.length) otros.push((extractos.length === 1 ? "el extracto de " : "los extractos de ") + _listar_(extractos));
  return _listar_(otros);
}

function _armarDiarioNuevo_(ahora, estado, responsable, pasanALunes) {
  var faltan = estado.faltan, sinLlegar = faltan.length + estado.tecnicos.length;
  var asunto = "NAVAR " + _ddmmAviso_(estado.hoy) + " · " + (faltan.length ?
    (faltan.length === 1 ? "falta " : "faltan ") + _queFalta_(faltan) : sinLlegar ? "lo que falta lo está viendo finauto" : "llegó todo");
  // Lo que se resuelve con la misma acción va en una sola línea (la notebook apagada frena varias fuentes).
  var grupos = [];
  faltan.forEach(function (f) {
    var g = grupos.filter(function (x) { return x.accion === f.accion; })[0];
    if (g) { g.nombres.push(f.nombre); if (f.desde < g.desde) g.desde = f.desde; }
    else grupos.push({accion: f.accion, nombres: [f.nombre], desde: f.desde, extracto: f.extracto, problema: f.problema});
  });
  var hacer = !grupos.length ? "Hoy no hay que hacer nada." : "Qué hacer hoy: " + (
    faltan.every(function (f) { return f.extracto && !f.problema; }) ? "subir a Drive " + _queFalta_(faltan) + "." :
    grupos.map(function (g) { return g.extracto && !g.problema ? "subir el extracto de " + g.nombres[0] : g.accion; }).join("; ") + ".");
  var titulo = sinLlegar ? "Llegó todo menos " + sinLlegar : "Llegó todo";
  var lineas = grupos.map(function (g) {
    var cuando = !g.desde ? "" : g.extracto ?
      "Último extracto: " + _ddmmAviso_(g.desde) + " (" + _plural_(_habilesEntre_(g.desde, estado.cierre), "día hábil", "días hábiles") + " sin datos)." :
      "Último dato: " + _ddmmAviso_(g.desde) + ".";
    return {nombre: _listar_(g.nombres), accion: g.accion.charAt(0).toUpperCase() + g.accion.slice(1) + ".", cuando: cuando,
      responsable: responsable ? "Responsable: " + responsable : ""};
  });
  estado.tecnicos.forEach(function (f) {
    lineas.push({nombre: f.nombre, accion: "Lo está viendo finauto. No hay que hacer nada.", cuando: "", responsable: ""});
  });
  var pie = pasanALunes.length ? "Hace " + NUEVO_DIAS_REPETIDO + " días hábiles o más que falta lo mismo (" + _listar_(pasanALunes) +
    "). Para no repetirlo todos los días, desde ahora el recordatorio llega solo los lunes." : "";

  var fila = estado.fuentes.map(function (f) {
    return '<span style="display:inline-block;margin:0 14px 6px 0;white-space:nowrap">' +
      _punto_(f.estado === "ok" ? "verde" : "rojo") + " " + _html_(f.nombre) + (f.estado === "ok" ? "" : " (falta)") + "</span>";
  }).join("");
  var html = _hoja_("Datos del " + _ddmmAviso_(estado.hoy), hacer,
    _subtituloMail_(titulo) + '<div style="font-size:15px;line-height:1.7">' + fila + "</div>" +
    lineas.map(function (l) {
      return '<div style="border-top:1px solid ' + NUEVO_COLOR.linea + ';padding:12px 0"><b>' + _html_(l.nombre) + "</b><br>" + _html_(l.accion) +
        [l.cuando, l.responsable].filter(Boolean).map(function (t) { return '<br><span style="color:' + NUEVO_COLOR.suave + '">' + _html_(t) + "</span>"; }).join("") + "</div>";
    }).join("") + (pie ? _nota_(pie) : ""));
  var texto = [hacer, "", titulo, estado.fuentes.map(function (f) { return f.nombre + ": " + (f.estado === "ok" ? "llegó" : "falta"); }).join(" · "), ""]
    .concat(lineas.map(function (l) { return "- " + [l.nombre + ": " + l.accion, l.cuando, l.responsable].filter(Boolean).join(" "); }), pie ? ["", pie] : []).join("\n");
  return {asunto: asunto, html: html, texto: texto};
}

// Las alertas del aviso viejo (archivos retenidos, lo que la Sheet no pudo cargar o leer, la notebook)
// más la Sheet que no importó, que el viejo mostraba como faltante.
function _alertasTecnicas_(viejo) {
  return viejo.alertas.concat(viejo.automaticos.filter(function (a) { return !a.ok && /^La Sheet/.test(a.clave); })
    .map(function (a) { return a.texto.replace("☐ ", ""); }));
}

// Los errores técnicos, solo a finauto: cuando aparece algo nuevo y, si sigue, los lunes.
function _mandarTecnico_(ahora, estado, alertas, props) {
  var lista = estado.tecnicos.map(function (f) { return f.nombre + ": " + _textoAviso_(f.detalle, 400); }).concat(alertas);
  var hoy = _diaAviso_(ahora), antes = _leerJsonAviso_(props, "aviso_tecnico") || [];
  // Las horas cambian en cada corrida: sin sacarlas, el mismo problema parecería nuevo todos los días.
  var huellas = lista.map(function (t) { return t.replace(/\d{1,2}\/\d{2}( \d{2}:\d{2})?|\d{1,2}:\d{2}/g, "").slice(0, 120); });
  var hayNuevo = huellas.some(function (h) { return antes.indexOf(h) < 0; });
  if (lista.length && (hayNuevo || _esPrimerHabil_(hoy))) {
    var para = _propiedadNueva_("DESTINATARIOS_FALLA");
    if (!para) throw new Error("Falta la propiedad DESTINATARIOS_FALLA; hay " + lista.length + " aviso(s) técnico(s) sin mandar.");
    MailApp.sendEmail(para, "NAVAR " + _ddmmAviso_(hoy) + " · técnico · " + _plural_(lista.length, "cosa", "cosas") + " para mirar",
      "Esto no le llega al cliente.\n\n- " + lista.join("\n- "));
  }
  props.setProperty("aviso_tecnico", JSON.stringify(huellas));
}


// ---------------------------------------------------------------- LUNES

var NUEVO_NOMBRE_BLOQUE = {Cliente: "Clientes ", Proveedor: "Proveedores "};

// De qué día son los datos de Tango de cada fila del cuadro: {"Clientes A": "2026-10-02", ...}.
// Se parte del último archivo de Tango que la Sheet cargó bien (solapa Registro): uno que ya llegó a Drive pero
// todavía no se importó no cuenta. Ese archivo lleva la fecha del día en que se armó aunque ese día haya bajado
// solo una parte, así que además se busca, para cada fila, el listado más nuevo hasta esa fecha.
function _fechasTangoLunes_(ss) {
  var h = ss.getSheetByName("Registro"), cuando = null, cargado = "";
  if (!h) throw new Error("falta la solapa Registro");
  h.getDataRange().getValues().forEach(function (r) {
    var m = String(r[2]).match(/^para_pegar_en_la_sheet_(\d{4}-\d{2}-\d{2})\.xlsx$/);
    if (m && r[0] instanceof Date && r[1] === "tango" && r[3] === "ok" && (!cuando || r[0] > cuando)) { cuando = r[0]; cargado = m[1]; }
  });
  if (!cargado) throw new Error("Registro no tiene ninguna carga de Tango");
  var raices = DriveApp.getFoldersByName(CARPETA_RAIZ), fechas = {};
  if (!raices.hasNext()) throw new Error("no encontré " + CARPETA_RAIZ);
  var raiz = raices.next();
  SEMANAL_BLOQUES.forEach(function (b) {
    var nombre = b.tipo === "Cliente" ? "Cuentas a cobrar" : "Cuentas a pagar", carpetas = raiz.getFoldersByName(nombre);
    if (!carpetas.hasNext()) throw new Error("falta la carpeta " + nombre);
    var carpeta = carpetas.next(), dia = cargado, listado = b.empresa + (b.tipo === "Cliente" ? " cobranzas " : " pagos ");
    for (var i = 0; i < 60 && !carpeta.getFilesByName(listado + dia + ".xlsx").hasNext(); i++) dia = _sumarDias_(dia, -1);
    if (i === 60) throw new Error("no encontré ningún listado «" + listado.trim() + "» de los últimos 60 días");
    fechas[NUEVO_NOMBRE_BLOQUE[b.tipo] + b.empresa] = dia;
  });
  return fechas;
}

// La línea del mail. Vacía si todo es de hoy.
function _textoTangoLunes_(dia, fechas) {
  var filas = Object.keys(fechas), viejas = filas.filter(function (f) { return fechas[f] < dia; });
  if (!viejas.length) return "";
  var iguales = viejas.length === filas.length && viejas.every(function (f) { return fechas[f] === fechas[viejas[0]]; });
  return (iguales ? "Los datos de Tango son del " + _ddmmSemanal_(fechas[viejas[0]]) + ", los últimos que se pudieron bajar." :
    "Hay datos de Tango que no son de hoy: " + _listar_(viejas.map(function (f) { return f + " (del " + _ddmmSemanal_(fechas[f]) + ")"; })) + ".") +
    " Lo que se cobró, pagó o facturó después todavía no figura.";
}

// Si no se puede saber la fecha, el mail sale igual, lo dice y queda anotado en Registro.
function _avisoTangoLunes_(ss, dia) {
  try { return _textoTangoLunes_(dia, _fechasTangoLunes_(ss)); }
  catch (e) {
    _registrar_("resumen_semanal", "", "ERROR", "sin la fecha de Tango: " + _textoSemanal_(e && e.message || e, 200));
    return "No se pudo confirmar de qué día son los datos de Tango.";
  }
}

function _armarLunesNuevo_(dia, actual, anterior, avisoTango) {
  var filas = SEMANAL_BLOQUES.map(function (b) {
    var ahora = _delBloqueSemanal_(actual, b), antes = anterior ? _delBloqueSemanal_(anterior, b) : [];
    var x = {nombre: NUEVO_NOMBRE_BLOQUE[b.tipo] + b.empresa, tipo: b.tipo, total: _sumaSemanal_(ahora, "saldo"),
      vencido: _sumaSemanal_(ahora, "vencido"), cambio: null};
    // Sin la foto de este bloque en la semana anterior no hay cambio que mostrar.
    if (antes.length) x.cambio = _redondoSemanal_(x.vencido - _sumaSemanal_(antes, "vencido"));
    return x;
  });
  function cambioDe(tipo) {
    var suyas = filas.filter(function (f) { return f.tipo === tipo; });
    return suyas.some(function (f) { return f.cambio === null; }) ? null : suyas.reduce(function (s, f) { return s + f.cambio; }, 0);
  }
  function frase(d) { return Math.abs(d) < NUEVO_MINIMO_SUBA ? "igual" : (d < 0 ? "bajó " : "subió ") + _plataSemanal_(Math.abs(d)); }
  var cli = cambioDe("Cliente"), pro = cambioDe("Proveedor");
  var asunto = "NAVAR " + _ddmmSemanal_(dia) + " · " + (cli === null || pro === null ?
    "vencido: clientes " + _plataSemanal_(filas[0].vencido + filas[1].vencido) + ", proveedores " + _plataSemanal_(filas[2].vencido + filas[3].vencido) :
    "vencido de clientes: " + frase(cli) + " · a proveedores: " + frase(pro));
  var mirar = _paraMirarLunes_(actual, anterior);
  var hacer = mirar.length ? "Qué hacer: revisar " + _listar_(mirar.map(function (m) { return m.nombre; })) + "." :
    "Qué hacer: nada urgente, ningún principal empeoró esta semana.";
  var comparado = anterior ? "Cambio del vencido contra el " + _ddmmSemanal_(anterior.dia) + "." : "Es la primera foto: el cambio aparece desde la próxima.";

  var maximo = Math.max.apply(null, filas.map(function (f) { return f.total; }).concat([1]));
  var celda = 'style="padding:10px 0 4px 8px;text-align:right;white-space:nowrap"';
  var cuadro = '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="font-size:14px;border-collapse:collapse">' +
    '<tr style="color:' + NUEVO_COLOR.suave + ';font-size:12px"><td>Los 20 principales</td><td align="right">Total</td><td align="right">Vencido</td><td align="right">Cambio</td></tr>' +
    filas.map(function (f) {
      var color = f.cambio === null || Math.abs(f.cambio) < NUEVO_MINIMO_SUBA ? NUEVO_COLOR.suave : f.cambio < 0 ? NUEVO_COLOR.verde : NUEVO_COLOR.rojo;
      return '<tr><td style="padding:10px 0 4px 0"><b>' + f.nombre + "</b></td><td " + celda + ">" + _plataSemanal_(f.total) + "</td><td " + celda + ">" +
        _plataSemanal_(f.vencido) + "</td><td " + celda.replace('nowrap"', "nowrap;color:" + color + '"') + ">" +
        (f.cambio === null ? "—" : Math.abs(f.cambio) < NUEVO_MINIMO_SUBA ? "igual" : _difSemanal_(f.cambio)) + "</td></tr>" +
        '<tr><td colspan="4" style="padding-bottom:8px">' + _barra_([[f.vencido / maximo, NUEVO_COLOR.rojo], [(f.total - f.vencido) / maximo, NUEVO_COLOR.barra]]) + "</td></tr>";
    }).join("") + "</table>" + _nota_("Barra: el total; en rojo, lo vencido. " + comparado);
  var html = _hoja_("Principales clientes y proveedores · " + _ddmmSemanal_(dia), hacer,
    (avisoTango ? '<div style="font-size:14px;line-height:1.5;margin-bottom:14px;color:' + NUEVO_COLOR.rojo + '">' + _html_(avisoTango) + "</div>" : "") + cuadro +
    (mirar.length ? _subtituloMail_("Para mirar") + mirar.map(function (m) {
      return '<div style="padding:6px 0"><b>' + _html_(m.nombre) + "</b> · " + _html_(m.bloque) + "<br>" + _html_(m.motivo) + "</div>"; }).join("") : "") +
    _nota_("Datos según Tango. En los PDF adjuntos: los 20 de cada grupo, y las altas, bajas y cambios de la semana."));
  var texto = [hacer, ""].concat(avisoTango ? [avisoTango, ""] : [], filas.map(function (f) {
    return f.nombre + ": total " + _plataSemanal_(f.total) + ", vencido " + _plataSemanal_(f.vencido) + (f.cambio === null ? "" : " (" + _difSemanal_(f.cambio) + ")");
  }), ["", comparado, ""], mirar.map(function (m) { return "- " + m.nombre + " (" + m.bloque + "): " + m.motivo; })).join("\n");
  return {asunto: asunto, html: html, texto: texto, filas: filas, mirar: mirar};
}

// Hasta tres nombres: los dos que más subieron su vencido y el principal con más vencido que no tiene
// ningún pago registrado. Si de un grupo no hay, se completa con el otro.
function _paraMirarLunes_(actual, anterior) {
  var previo = {}, subas = [], sinPagos = [];
  (anterior ? anterior.filas : []).forEach(function (f) { previo[f.empresa + "|" + f.tipo + "|" + f.nombre] = f; });
  actual.filas.forEach(function (f) {
    var clave = f.empresa + "|" + f.tipo + "|" + f.nombre, antes = previo[clave];
    // Sin comas en el nombre: arriba se listan separados por comas.
    var x = {clave: clave, nombre: _textoSemanal_(f.nombre, 40).replace(/,/g, ""), bloque: (f.tipo === "Cliente" ? "cliente " : "proveedor ") + f.empresa};
    var suba = antes ? f.vencido - antes.vencido : 0;
    if (suba >= NUEVO_MINIMO_SUBA) subas.push(Object.assign({orden: suba,
      motivo: "Su vencido subió " + _plataSemanal_(suba) + ": ahora es " + _plataSemanal_(f.vencido) + (f.ultimo ? "." : ", sin pagos registrados en Tango.")}, x));
    if (!f.ultimo && f.vencido >= NUEVO_MINIMO_SUBA) sinPagos.push(Object.assign({orden: f.vencido,
      motivo: "Vencido " + _plataSemanal_(f.vencido) + (f.viejo ? " (lo más viejo, del " + _ddmmSemanal_(f.viejo) + "/" + f.viejo.slice(0, 4) + ")" : "") + ", sin pagos registrados en Tango."}, x));
  });
  function mayor(a, b) { return b.orden - a.orden; }
  subas.sort(mayor); sinPagos.sort(mayor);
  var elegidos = [];
  function sumar(lista, tope) {
    lista.forEach(function (x) {
      if (elegidos.length < tope && !elegidos.some(function (e) { return e.clave === x.clave; })) elegidos.push(x);
    });
  }
  sumar(subas, 2); sumar(sinPagos, 3); sumar(subas, 3);
  return elegidos;
}

// La hoja que va en PDF: quién entró y salió, quién subió y bajó, y los principales sin pagos.
function _htmlCambiosLunes_(dia, actual, anterior) {
  function lista(filas) { return filas.length ? "<ul>" + filas.map(function (t) { return "<li>" + _html_(t) + "</li>"; }).join("") + "</ul>" : "<p>Ninguno.</p>"; }
  return '<html><head><meta charset="utf-8"></head><body style="font-family:Helvetica,Arial,sans-serif;font-size:11px;color:' + NUEVO_COLOR.tinta + '">' +
    "<h1 style=\"font-size:18px\">NAVAR · Cambios en los 20 principales</h1><p>Foto del " + _ddmmSemanal_(dia) +
    (anterior ? " contra la del " + _ddmmSemanal_(anterior.dia) : "") + ". Datos según Tango.</p>" + SEMANAL_BLOQUES.map(function (b) {
      var ahora = _delBloqueSemanal_(actual, b), antes = anterior ? _delBloqueSemanal_(anterior, b) : [], previo = {}, hoy = {};
      antes.forEach(function (f) { previo[f.nombre] = f; });
      ahora.forEach(function (f) { hoy[f.nombre] = f; });
      var cambios = ahora.filter(function (f) { return previo[f.nombre]; }).map(function (f) { return {f: f, d: _redondoSemanal_(f.vencido - previo[f.nombre].vencido)}; })
        .filter(function (x) { return Math.abs(x.d) >= NUEVO_MINIMO_SUBA; }).sort(function (x, y) { return y.d - x.d; });
      function saldo(f) { return f.nombre + ": debe " + _plataSemanal_(f.saldo) + ", " + vencido(f); }
      function vencido(f) { return f.vencido < NUEVO_MINIMO_SUBA ? "sin vencido" : "vencido " + _plataSemanal_(f.vencido); }
      return '<h2 style="font-size:14px;border-top:1px solid ' + NUEVO_COLOR.linea + ';padding-top:8px">' + NUEVO_NOMBRE_BLOQUE[b.tipo] + b.empresa + "</h2>" +
        "<b>Entraron</b>" + lista(anterior ? ahora.filter(function (f) { return !previo[f.nombre]; }).map(saldo) : []) +
        "<b>Salieron</b> (con lo que tenían en la foto anterior)" + lista(antes.filter(function (f) { return !hoy[f.nombre]; }).map(saldo)) +
        "<b>Cambió su vencido</b>" + lista(cambios.map(function (x) { return x.f.nombre + ": " + _difSemanal_(x.d) + ", ahora " + vencido(x.f); })) +
        "<b>Sin pagos registrados en Tango</b>" + lista(ahora.filter(function (f) { return !f.ultimo; }).map(saldo));
    }).join("") + "</body></html>";
}

// Los dos PDF del lunes: la solapa Principales 20 y los cambios. Son un extra: si uno falla, el mail sale igual
// y queda anotado en Registro.
function _adjuntosLunes_(ss, dia, actual, anterior) {
  var adjuntos = [];
  [function () { return _pdfPrincipalesSemanal_(ss, dia); }, function () { return _pdfCambiosLunes_(dia, actual, anterior); }].forEach(function (armar) {
    try { adjuntos.push(armar()); }
    catch (e) { _registrar_("resumen_semanal", "", "ERROR", "sin un PDF: " + _textoSemanal_(e && e.message || e, 200)); }
  });
  return adjuntos;
}

function _pdfCambiosLunes_(dia, actual, anterior) {
  return Utilities.newBlob(_htmlCambiosLunes_(dia, actual, anterior), "text/html", "cambios.html").getAs("application/pdf")
    .setName("NAVAR - Cambios en los 20 principales " + dia + ".pdf");
}


// ---------------------------------------------------------------- MIÉRCOLES

function _colorBanco_(dias) {
  return dias === null || dias === undefined || dias > NUEVO_AMARILLO_HASTA ? "rojo" : dias > NUEVO_VERDE_HASTA ? "amarillo" : "verde";
}

function _armarMiercolesNuevo_(datos) {
  var n = datos.nuevo, semanas = n.semanas, esta = semanas[semanas.length - 1], previa = semanas[semanas.length - 2] || null;
  var dia = _ddmmCruce_(datos.fecha), gastos = n.gastos || [], revisar = n.gastos_revisar || [];
  var atrasados = n.bancos.filter(function (b) { return _colorBanco_(b.dias) === "rojo"; }).map(function (b) { return b.banco; });
  var asunto = "Cruce banco-Tango " + dia + " · " + (esta.cantidad ? _plural_(esta.cantidad, "movimiento", "movimientos") + " para cargar" : "nada para cargar") +
    (atrasados.length ? " · " + (atrasados.length === 1 ? "falta el extracto de " : "faltan los extractos de ") + _listar_(atrasados) : "");
  var hacer = [];
  if (esta.cantidad) hacer.push("cargar en Tango " + (esta.cantidad === 1 ? "1 movimiento" : "los " + esta.cantidad + " movimientos") + " del Excel (solapa «Falta cargar en Tango»)");
  if (atrasados.length) hacer.push("subir " + (atrasados.length === 1 ? "el extracto de " : "los extractos de ") + _listar_(atrasados));
  if (n.errores.length) hacer.push(n.errores.length === 1 ? "revisar un posible error de carga" : "revisar " + n.errores.length + " posibles errores de carga");
  if (revisar.length) hacer.push("revisar los gastos bancarios de " + _listar_(revisar));
  hacer = hacer.length ? "Qué hacer: " + _listar_(hacer) + "." : "Esta semana no hay nada que cargar.";

  var gris = "color:" + NUEVO_COLOR.suave, chico = ' style="' + gris + ';font-size:12px"', linea = "border-top:1px solid " + NUEVO_COLOR.linea + ";";
  var bancos = '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="font-size:14px;border-collapse:collapse">' +
    "<tr" + chico + '><td>Banco</td><td align="right">Extracto hasta</td><td align="right">Para cargar</td></tr>' + n.bancos.map(function (b) {
      return '<tr><td style="' + linea + 'padding:8px 0;white-space:nowrap">' + _punto_(_colorBanco_(b.dias)) + " " + _html_(b.banco) + '</td><td align="right" style="' + linea + 'padding:8px 0 8px 8px">' +
        (b.hasta ? _ddmmCruce_(b.hasta) + ' <span style="' + gris + ';white-space:nowrap">(' + _haceDias_(b.dias) + ")</span>" : "sin extracto") + '</td><td align="right" style="' + linea + 'padding:8px 0 8px 8px">' + b.cantidad + "</td></tr>";
    }).join("") + "</table>" + _nota_("Verde: hasta " + NUEVO_VERDE_HASTA + " días sin extracto. Amarillo: hasta " + NUEVO_AMARILLO_HASTA + ". Rojo: más.");

  function filaSemana(nombre, cantidad, importe, unidad) {
    var c = previa ? esta[cantidad] - previa[cantidad] : null;
    var color = !c ? NUEVO_COLOR.suave : c < 0 ? NUEVO_COLOR.verde : NUEVO_COLOR.rojo;
    function valor(s) { return s ? "<b>" + s[cantidad] + '</b><br><span style="' + gris + ';font-size:12px">' + _plataSemanal_(s[importe]) + "</span>" : "—"; }
    return '<tr><td style="' + linea + 'padding:8px 0">' + nombre + '<br><span style="' + gris + ';font-size:12px">' + unidad + "</span></td>" +
      [valor(previa), valor(esta), '<span style="color:' + color + '">' + (c === null ? "—" : c === 0 ? "igual" : (c > 0 ? "+" : "−") + Math.abs(c)) + "</span>"]
        .map(function (v) { return '<td align="right" style="' + linea + 'padding:8px 0 8px 8px">' + v + "</td>"; }).join("") + "</tr>";
  }
  var comparacion = '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="font-size:14px;border-collapse:collapse"><tr' + chico +
    '><td></td><td align="right">' + (previa ? _ddmmCruce_(previa.fecha) : "Antes") + '</td><td align="right">' + dia + '</td><td align="right">Cambio</td></tr>' +
    filaSemana("Para cargar", "cantidad", "importe", "movimientos") + "</table>";
  // Cada cruce mira el mes anterior y el actual. Al cambiar de mes sale lo más viejo, esté cargado o no.
  if (previa && previa.meses.join() !== esta.meses.join()) comparacion += _nota_("Ojo al comparar: el cruce del " + _ddmmCruce_(previa.fecha) + " miraba " + previa.meses.join(" y ") +
    "; este mira " + esta.meses.join(" y ") + ". Lo de " + previa.meses[0] + " que no se cargó salió de la cuenta.");

  var maximo = Math.max.apply(null, semanas.map(function (s) { return s.cantidad; }).concat([1]));
  var barras = '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="font-size:13px">' + semanas.map(function (s) {
    return '<tr><td width="48" style="padding:3px 0;' + gris + '">' + _ddmmCruce_(s.fecha) + '</td><td style="padding:3px 0">' +
      _barra_([[s.cantidad / maximo, s === esta ? NUEVO_COLOR.tinta : NUEVO_COLOR.barra]]) + '</td><td width="34" align="right">' + s.cantidad + "</td></tr>";
  }).join("") + "</table>";

  var html = _hoja_("Cruce banco-Tango · " + dia, hacer, (datos.aviso ? _nota_("Ojo: " + datos.aviso + ".") : "") + _subtituloMail_("Bancos") + bancos +
    _subtituloMail_("Esta semana contra la anterior") + comparacion + _subtituloMail_("Movimientos para cargar, por semana") + barras +
    // Se cargan juntos una vez por mes: se compara el total, no renglón por renglón (lector/gastos_banco.py).
    (gastos.length ? _subtituloMail_("Gastos de los bancos") + gastos.map(function (g) { return '<div style="padding:4px 0">' + _html_(g) + "</div>"; }).join("") : "") +
    (n.errores.length ? _subtituloMail_("Posibles errores de carga") + n.errores.map(function (e) { return '<div style="padding:4px 0">' + _html_(e) + "</div>"; }).join("") : "") +
    _nota_("Cuenta lo que tiene más de " + datos.dias + " días en el banco y no está en Tango (empresa A), de " + esta.meses.join(" y ") + "." +
      (n.anuladas ? " No cuenta " + n.anuladas + " movimientos que se anulan entre sí: están en el Excel." : "") +
      " El detalle está en el Excel adjunto. Si algo ya está cargado o no corresponde, respondan este mail."));
  var texto = [hacer, ""].concat(n.bancos.map(function (b) {
    return "- " + b.banco + ": extracto hasta " + (b.hasta ? _ddmmCruce_(b.hasta) + " (" + _haceDias_(b.dias) + ")" : "sin extracto") + ", " + b.cantidad + " para cargar"; }),
    ["", "Para cargar: " + esta.cantidad + " por " + _plataSemanal_(esta.importe) + (previa ? " (semana anterior: " + previa.cantidad + " por " + _plataSemanal_(previa.importe) + ")" : ""),
      ""], gastos.map(function (g) { return "Gastos de los bancos, " + g.charAt(0).toLowerCase() + g.slice(1); }), [""],
    n.errores, ["El detalle está en el Excel adjunto."]).join("\n");
  return {asunto: asunto, html: html, texto: texto};
}

function _haceDias_(dias) { return dias === 0 ? "hoy" : dias === 1 ? "ayer" : "hace " + dias + " días"; }


// ---------------------------------------------------------------- piezas del HTML
// Gmail en el celular ignora hojas de estilo y muchas imágenes: todo va en tablas, con el estilo en cada
// etiqueta, y las barras son celdas pintadas. El color nunca es la única señal: siempre hay un texto.

function _html_(texto) {
  return String(texto == null ? "" : texto).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function _plural_(n, uno, muchos) { return n + " " + (n === 1 ? uno : muchos); }

function _punto_(color) { return '<span style="color:' + NUEVO_COLOR[color] + ';font-size:16px">●</span>'; }

function _subtituloMail_(texto) { return '<div style="font-size:17px;font-weight:bold;margin:22px 0 8px 0">' + _html_(texto) + "</div>"; }

function _nota_(texto) { return '<div style="font-size:12px;line-height:1.5;color:' + NUEVO_COLOR.suave + ';margin-top:10px">' + _html_(texto) + "</div>"; }

// tramos: [[parte del ancho entre 0 y 1, color], ...]
function _barra_(tramos) {
  var usado = 0, celdas = tramos.map(function (t) {
    var ancho = Math.min(100 - usado, Math.max(0, Math.round(t[0] * 100)));
    usado += ancho;
    return ancho ? '<td width="' + ancho + '%" bgcolor="' + t[1] + '" style="background:' + t[1] + ';height:10px;font-size:1px;line-height:1px">&nbsp;</td>' : "";
  }).join("");
  if (usado < 100) celdas += '<td width="' + (100 - usado) + '%" style="height:10px;font-size:1px;line-height:1px">&nbsp;</td>';
  return '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="table-layout:fixed"><tr>' + celdas + "</tr></table>";
}

function _hoja_(encabezado, hacer, contenido) {
  return '<div style="max-width:560px;margin:0 auto;font-family:Helvetica,Arial,sans-serif;font-size:15px;line-height:1.45;color:' + NUEVO_COLOR.tinta + '">' +
    '<div style="font-size:12px;color:' + NUEVO_COLOR.suave + '">finauto · ' + _html_(encabezado) + "</div>" +
    '<div style="font-size:16px;font-weight:bold;border-left:4px solid ' + NUEVO_COLOR.tinta + ';padding:4px 0 4px 12px;margin:10px 0 18px 0">' + _html_(hacer) + "</div>" +
    contenido + "</div>";
}

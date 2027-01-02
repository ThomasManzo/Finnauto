// Lo que se mueve en la pantalla: tapar importes, panel, cinta, gráficos y qué cuentas ver. Sin este archivo quedan los mismos números, en tablas.
(function () {
  var raiz = document.documentElement;
  // Navegador sin memoria: lo elegido dura hasta cambiar de pantalla.
  function leer(k, donde) { try { return (donde || localStorage).getItem(k); } catch (e) { return null; } }
  function guardar(k, v, donde) { try { (donde || localStorage).setItem(k, v); } catch (e) { /* sin memoria */ } }
  // Esto va antes de dibujar: los importes tapados no aparecen ni un instante, y el panel abierto no parpadea al pasar de una pantalla a otra.
  raiz.classList.toggle('oculto', leer('finauto-ocultar') === '1');
  raiz.classList.toggle('fijo', leer('finauto-panel') === '1');
  try { if (sessionStorage.getItem('finauto-entrando')) { raiz.classList.add('entrando'); sessionStorage.removeItem('finauto-entrando'); } } catch (e) { /* sin memoria */ }

  var MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
  function dia(f) { var p = f.split('-'); return +p[2] + ' ' + MESES[p[1] - 1]; }
  function numero(n, decimales) { return Math.abs(n).toLocaleString('es-AR', { minimumFractionDigits: decimales || 0, maximumFractionDigits: decimales === undefined ? 1 : decimales }); }
  function corto(n, moneda) { return (n < 0 ? '−' : '') + (moneda || '') + (Math.abs(n) >= 1e6 ? numero(n / 1e6) + ' M' : numero(n, 0)); }
  function globo(caja) { var g = document.createElement('div'); g.className = 'globo'; g.setAttribute('aria-hidden', 'true'); caja.appendChild(g); return g; }
  function mostrar(g, x, y, ancho, arriba, valor) { g.textContent = arriba; var b = document.createElement('b'); b.textContent = valor; g.appendChild(b); g.style.cssText = 'left:' + Math.max(70, Math.min(ancho - 70, x)) + 'px;top:' + y + 'px;opacity:1'; }

  // Líneas de fondo en números redondos, con el cero siempre a la vista.
  function escala(piso, techo) {
    var r = (techo - piso) || 1, p = Math.pow(10, Math.floor(Math.log10(r / 3))), paso = [1, 2, 2.5, 5, 10, 20].map(function (k) { return k * p; }).find(function (k) { return r / k <= 4.2; }), v, o = [];
    for (v = Math.floor(piso / paso) * paso; v < techo + paso * 0.999; v += paso) o.push(v);
    return o.length > 1 ? o : [0, 1];
  }
  function ejes(marcas, Y, izq, ancho) {
    return marcas.map(function (v) {
      var cero = Math.abs(v) < 1;
      return '<line x1="' + izq + '" x2="' + ancho + '" y1="' + Y(v) + '" y2="' + Y(v) + '" stroke="' + (cero ? '#A39F93' : '#E9E5DB') + '"/><text class="m" x="' + (izq - 12) + '" y="' + (Y(v) + 4) + '" text-anchor="end">' + (cero ? '0' : corto(v)) + '</text>';
    }).join('');
  }
  function etiqueta(x, y, texto, color, abajo, ancla) {
    return '<circle cx="' + x + '" cy="' + y + '" r="4.5" fill="' + color + '" stroke="#F7F5EF" stroke-width="2"/><text class="m v" x="' + x + '" y="' + (y + (abajo ? 24 : -13)) + '" text-anchor="' + (ancla || 'middle') + '" fill="' + color + '" style="fill:' + color + '">' + texto + '</text>';
  }

  // Una sola línea: lo que pasó, llena; lo previsto, punteada y sobre fondo gris.
  function linea(caja, svg, datos, moneda) {
    var c = datos.hoy, P = datos.puntos, corte = P.findIndex(function (p) { return p[1] !== null; });
    P = P.slice(corte); c -= corte;
    if (P.length < 2) { caja.hidden = true; return; }
    var W = caja.clientWidth, H = 300, L = 66, B = 30, T = 30, valores = P.map(function (p) { return p[1]; }), M = escala(Math.min.apply(0, valores.concat(0)), Math.max.apply(0, valores.concat(0)));
    var paso = (W - L - 14) / (P.length - 1), piso = M[0], techo = M[M.length - 1], n = P.length - 1;
    var X = function (i) { return L + i * paso; }, Y = function (v) { return T + (techo - v) * (H - T - B) / (techo - piso); };
    var trazo = function (a, b) { var t = ''; for (var i = a; i <= b; i++) t += (i > a ? 'L' : 'M') + X(i).toFixed(1) + ',' + Y(P[i][1]).toFixed(1); return t; };
    var ancla = function (i) { return W - X(i) < 110 ? 'end' : X(i) - L < 60 ? 'start' : 'middle'; };
    var peor = c, i, h = ejes(M, Y, L, W), z = Y(0), cada = W < 560 ? 14 : 7;
    for (i = c; i <= n; i++) if (P[i][1] < P[peor][1]) peor = i;
    if (n > c) h += '<rect x="' + X(c) + '" y="' + (T - 10) + '" width="' + (W - X(c)) + '" height="' + (H - B - T + 10) + '" fill="#EFEDE6" opacity=".6"/><text x="' + (W - 10) + '" y="' + (H - B - 10) + '" text-anchor="end">previsto</text>';
    if (c > 0) h += '<path d="' + trazo(0, c) + 'L' + X(c) + ',' + z + 'L' + X(0) + ',' + z + 'Z" fill="#7E1F2D" opacity=".07"/><path d="' + trazo(0, c) + '" fill="none" stroke="#7E1F2D" stroke-width="2" stroke-linejoin="round"/>';
    if (n > c) h += '<path d="' + trazo(c, n) + '" fill="none" stroke="#7E1F2D" stroke-width="2" stroke-dasharray="1 5" stroke-linecap="round"/>';
    for (i = 0; i <= n; i++) if ((i - c) % cada === 0 && i !== c) h += '<text x="' + X(i) + '" y="' + (H - 4) + '" text-anchor="' + (i === 0 ? 'start' : i === n ? 'end' : 'middle') + '">' + dia(P[i][0]) + '</text>';
    h += '<text x="' + X(c) + '" y="' + (H - 4) + '" text-anchor="' + (c === n ? 'end' : 'middle') + '" style="fill:#1B1A17;font-weight:500">Hoy</text>' + etiqueta(X(c), Y(P[c][1]), corto(P[c][1], moneda), '#1B1A17', false, X(c) - L > 130 ? 'end' : ancla(c));
    // Si en algún momento falta plata, se marca el peor día con su fecha. Si no, cómo termina.
    if (n > c && P[peor][1] < 0 && peor > c + 2) h += etiqueta(X(peor), Y(P[peor][1]), dia(P[peor][0]) + ': ' + corto(P[peor][1], moneda), '#B4321F', true, ancla(peor));
    else if (n > c) h += etiqueta(X(n), Y(P[n][1]), corto(P[n][1], moneda), '#1B1A17', false, 'end');
    svg.setAttribute('height', H); svg.innerHTML = h + '<circle r="5" fill="#F7F5EF" stroke="#7E1F2D" stroke-width="2" visibility="hidden"/>';
    var g = caja.querySelector('.globo') || globo(caja), punto = svg.lastChild;
    svg.onpointermove = function (e) {
      var i = Math.max(0, Math.min(n, Math.round((e.clientX - svg.getBoundingClientRect().left - L) / paso)));
      mostrar(g, X(i), Y(P[i][1]), W, (i === c ? 'Hoy' + (datos.saldo ? ' · saldo del ' + datos.saldo : '') : dia(P[i][0])) + (i > c ? ' · previsto' : ''), corto(P[i][1], moneda));
      punto.setAttribute('cx', X(i)); punto.setAttribute('cy', Y(P[i][1])); punto.setAttribute('visibility', 'visible');
    };
    svg.onpointerleave = function () { g.style.opacity = 0; punto.setAttribute('visibility', 'hidden'); };
  }

  // Dos gráficos con el mismo calendario: arriba el saldo, abajo lo que entra y lo que sale.
  function barras(caja, svg, S) {
    var W = caja.clientWidth, L = 66, ancho = (W - L) / S.length, barra = Math.min(46, ancho / 2.4), alto = 190, chico = ancho < 74, breve = function (n) { return !chico ? corto(n) : (n < 0 ? '−' : '') + (Math.abs(n) >= 1e5 ? numero(n / 1e6, Math.abs(n) < 1e7 ? 1 : 0) + ' M' : numero(n / 1e3, 0) + ' mil'); };
    var finales = S.map(function (s) { return s.termina; }), otros = S.map(function (s) { return s.antes; }).filter(function (v) { return v !== null; });
    var todos = finales.concat(otros, 0), M = escala(Math.min.apply(0, todos), Math.max.apply(0, todos)), piso = M[0], techo = M[M.length - 1];
    var X = function (i) { return L + ancho * (i + 0.5); }, Y = function (v) { return 30 + (techo - v) * (alto - 46) / (techo - piso); };
    var mayor = Math.max.apply(0, S.map(function (s) { return Math.max(s.entra, -s.sale, 1); })), z = alto + 110, largo = function (v) { return v / mayor * 62; };
    var h = ejes(M, Y, L, W), puntos = function (clave) { return S.map(function (s, i) { return (i ? 'L' : 'M') + X(i) + ',' + Y(s[clave]); }).join(''); };
    if (otros.length) h += '<path d="' + puntos('antes') + '" fill="none" stroke="#B9B3A4" stroke-width="2" stroke-dasharray="5 4"/>';
    h += '<path d="' + puntos('termina') + '" fill="none" stroke="#1B1A17" stroke-width="2" stroke-linejoin="round"/>';
    S.forEach(function (s, i) { h += etiqueta(X(i), Y(s.termina), breve(s.termina), s.termina < 0 ? '#B4321F' : '#1B1A17', s.termina < s.empieza - 1); });
    h += '<line x1="' + L + '" x2="' + W + '" y1="' + z + '" y2="' + z + '" stroke="#A39F93"/><text x="' + (L - 12) + '" y="' + (z - 22) + '" text-anchor="end">Entra</text><text x="' + (L - 12) + '" y="' + (z + 30) + '" text-anchor="end">Sale</text>';
    S.forEach(function (s, i) {
      [[s.entra, '#4F8F66', false], [-s.sale, '#A8434F', true]].forEach(function (b) {
        if (b[0] < 1) return;
        var v = Math.max(2, largo(b[0]));
        h += '<rect x="' + (X(i) - barra / 2) + '" y="' + (b[2] ? z + 1 : z - 1 - v) + '" width="' + barra + '" height="' + v + '" rx="3" fill="' + b[1] + '"/><text class="m" x="' + X(i) + '" y="' + (b[2] ? z + v + 18 : z - v - 9) + '" text-anchor="middle">' + breve(b[0]) + '</text>';
      });
      var partes = s.nombre.split(' al '), nombre = !chico || !partes[1] ? s.nombre : partes[0].indexOf(' ') > 0 ? partes[0] : partes[0] + ' ' + partes[1].split(' ')[1];
      h += '<text text-anchor="middle" style="fill:#1B1A17" x="' + X(i) + '" y="' + (alto * 2 + 36) + '">' + nombre + '</text>';
    });
    svg.setAttribute('height', alto * 2 + 56); svg.setAttribute('class', chico ? 'finito' : ''); svg.innerHTML = h;
  }

  function dibujar() {
    document.querySelectorAll('.cg').forEach(function (caja) {
      var svg = caja.querySelector('svg'), datos = JSON.parse(document.getElementById(caja.dataset.datos).textContent);
      if (!svg) { svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); svg.setAttribute('aria-hidden', 'true'); caja.appendChild(svg); }
      if (caja.dataset.grafico === 'linea') linea(caja, svg, datos, caja.dataset.moneda); else barras(caja, svg, datos);
    });
  }

  // Qué cuentas ver. Las que no se eligen se juntan en «Otras», así el total siempre cierra. Se guarda en este navegador, por cliente.
  function elegirCuentas(boton) {
    var tabla = document.getElementById(boton.dataset.elegir);
    if (!tabla || tabla.tBodies[0].rows.length < 2) return;
    var clave = 'finauto-' + tabla.id + '-' + tabla.dataset.cliente, filas = [].slice.call(tabla.tBodies[0].rows), otras = null, eligiendo = false;
    var fuera = (leer(clave) || '').split(',').filter(Boolean);
    function pintar() {
      if (otras) otras.remove();
      var juntas = filas.filter(function (f) { return fuera.indexOf(f.dataset.cuenta) > -1; });
      filas.forEach(function (f) { var c = f.querySelector('input'); c.hidden = !eligiendo; c.checked = juntas.indexOf(f) < 0; f.hidden = !eligiendo && juntas.indexOf(f) > -1; });
      if (!eligiendo && juntas.length) {
        var suma = juntas.reduce(function (a, f) { return a + Number(f.dataset.importe); }, 0), moneda = tabla.id.split('-')[1] === 'USD' ? 'US$ ' : '$ ';
        otras = filas[0].cloneNode(true); otras.hidden = false; otras.removeAttribute('data-cuenta');
        [].forEach.call(otras.cells, function (c) { c.textContent = ''; c.removeAttribute('title'); });
        otras.cells[0].textContent = juntas.length === 1 ? 'Otra' : 'Otras ' + juntas.length;
        // Un dato viejo o un descubierto pasado se sigue avisando, aunque la cuenta no esté a la vista.
        if (juntas.some(function (f) { return f.querySelector('.chip.rojo, .uso.rojo'); })) { var ojo = document.createElement('span'); ojo.className = 'chip rojo'; ojo.textContent = 'A revisar'; otras.cells[0].append(' ', ojo); }
        var ultima = otras.cells[otras.cells.length - 1]; ultima.textContent = (suma < 0 ? '-' : '') + moneda + numero(suma, 2); ultima.classList.toggle('rojo', suma < 0);
        tabla.tBodies[0].appendChild(otras);
      }
      boton.textContent = eligiendo ? 'Listo' : 'Elegir cuentas';
    }
    filas.forEach(function (f) { f.querySelector('input').addEventListener('change', function () {
      fuera = fuera.filter(function (c) { return c !== f.dataset.cuenta; }); if (!this.checked) fuera.push(f.dataset.cuenta);
      guardar(clave, fuera.join(','));
    }); });
    boton.hidden = false; boton.addEventListener('click', function () { eligiendo = !eligiendo; pintar(); }); pintar();
  }

  // Un segundo toque mientras se está guardando no manda el formulario otra vez.
  function unaVez(donde) { donde.querySelectorAll('main form[method="post"], dialog form[method="post"], .ficha form[method="post"]').forEach(function (f) { f.addEventListener('submit', function (e) { if (f.dataset.va) e.preventDefault(); f.dataset.va = '1'; setTimeout(function () { delete f.dataset.va; }, 4000); }); }); }

  // «El resto es retención o descuento» aparece cuando se escribe menos de lo que falta.
  function resto(donde) { donde.querySelectorAll('[data-resto]').forEach(function (r) {
    var i = r.closest('form').elements.importe, n = function (t) { t = t.replace(/[^\d.,]/g, ''); return parseFloat(t.indexOf(',') > -1 || /^\d{1,3}(\.\d{3})+$/.test(t) ? t.replace(/\./g, '').replace(',', '.') : t); };
    var ver = function () { r.hidden = !(n(i.value) < parseFloat(r.closest('form').elements.queda.value)); if (r.hidden) r.querySelector('input').checked = false; };
    i.addEventListener('input', ver); ver();
  }); }

  document.addEventListener('DOMContentLoaded', function () {
    var ocultar = document.getElementById('ocultar'), fijar = document.getElementById('fijar'), lado = document.getElementById('lado'), cinta = document.querySelector('.cinta');
    if (ocultar) {
      var pintar = function () {
        var tapado = raiz.classList.contains('oculto');
        ocultar.setAttribute('aria-pressed', tapado);
        ocultar.title = tapado ? 'Mostrar importes' : 'Ocultar importes';
        // También para quien usa un lector de pantalla: tapado con color, igual se lo leería. Y el cartelito del mouse, que lleva el importe exacto.
        document.querySelectorAll('.plata, td.num, .dato').forEach(function (e) { if (tapado) e.setAttribute('aria-hidden', 'true'); else e.removeAttribute('aria-hidden'); });
        document.querySelectorAll(tapado ? 'main [title*="$"]' : '[data-titulo]').forEach(function (e) {
          if (tapado) { e.dataset.titulo = e.title; e.removeAttribute('title'); } else { e.title = e.dataset.titulo; e.removeAttribute('data-titulo'); }
        });
      };
      ocultar.hidden = false; pintar();
      ocultar.addEventListener('click', function () { guardar('finauto-ocultar', raiz.classList.toggle('oculto') ? '1' : '0'); pintar(); });
    }
    if (fijar) {
      var decir = function () { var si = raiz.classList.contains('fijo'); fijar.setAttribute('aria-pressed', si); fijar.querySelector('.txt').textContent = si ? 'Achicar solo' : 'Dejar abierto'; };
      fijar.hidden = false; decir();
      fijar.addEventListener('click', function () { guardar('finauto-panel', raiz.classList.toggle('fijo') ? '1' : '0'); decir(); });
      // Se tocó una pantalla con el panel abierto: la próxima lo dibuja abierto y se achica cuando el mouse se va.
      lado.addEventListener('click', function (e) { if (e.target.closest('a') && lado.matches(':hover')) guardar('finauto-entrando', '1', window.sessionStorage); });
      lado.addEventListener('pointerleave', function () { raiz.classList.remove('entrando'); });
      document.addEventListener('pointermove', function (e) { if (!lado.contains(e.target)) raiz.classList.remove('entrando'); }, { once: true });
    }
    if (cinta && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
      // Se repite hasta pasar dos veces el ancho, para que no quede un hueco. Las copias no se leen ni se recorren con el teclado.
      var lista = cinta.firstElementChild, veces = Math.max(1, Math.ceil(cinta.parentNode.clientWidth / lista.scrollWidth));
      for (var i = 1; i < veces * 2; i++) { var otra = lista.cloneNode(true); otra.setAttribute('aria-hidden', 'true'); otra.querySelectorAll('a').forEach(function (a) { a.tabIndex = -1; }); cinta.appendChild(otra); }
      cinta.style.animationDuration = Math.max(40, Math.round(lista.scrollWidth * veces / 45)) + 's';
      cinta.classList.add('anda');
    }
    // El importe completo de un número grande: con el mouse sale solo; en el teléfono, tocándolo.
    document.querySelectorAll('.kpi .gr[title]').forEach(function (e) { var breve = e.textContent; e.addEventListener('click', function () { if (e.title) { e.textContent = e.textContent === breve ? e.title : breve; e.classList.toggle('entero', e.textContent !== breve); } }); });
    var mes = document.getElementById('mes'), ver = document.getElementById('ver-mes');
    if (mes && ver) { ver.hidden = true; mes.addEventListener('change', function () { mes.form.submit(); }); }
    // Los formularios de una sola elección se mandan solos; sin este archivo tienen su botón.
    document.querySelectorAll('form.sola').forEach(function (f) { f.querySelector('button').hidden = true; f.addEventListener('change', function () { f.submit(); }); });
    document.querySelectorAll('[data-elegir]').forEach(elegirCuentas);
    // Ingresos se ve abierto y egresos cerrado, que son muchos.
    document.querySelectorAll('.semanas .grupo').forEach(function (g) {
      if (!g.querySelector('.hijo')) return;
      var titulo = g.querySelector('.cabeza th'), b = document.createElement('button'), abrir = function (si) { g.classList.toggle('cerrado', !si); b.setAttribute('aria-expanded', si); };
      b.type = 'button'; b.textContent = titulo.textContent; titulo.textContent = ''; titulo.appendChild(b);
      abrir(g.dataset.grupo === 'entra'); b.addEventListener('click', function () { abrir(g.classList.contains('cerrado')); });
    });
    // La ficha de un pago se abre al costado, sin perder el lugar en la lista. Sin este archivo es una pantalla común.
    document.querySelectorAll('[data-ficha]').forEach(function (e) { e.addEventListener('click', function (ev) {
      if (ev.metaKey || ev.ctrlKey || ev.shiftKey || !window.HTMLDialogElement) return;
      ev.preventDefault();
      fetch(e.href, { credentials: 'same-origin' }).then(function (r) { if (!r.ok || r.redirected) throw 0; return r.text(); }).then(function (t) {
        var ficha = new DOMParser().parseFromString(t, 'text/html').getElementById('ficha'), d = document.createElement('dialog'), x = document.createElement('button');
        if (!ficha) throw 0;
        x.type = 'button'; x.className = 'cerrar'; x.textContent = '×'; x.setAttribute('aria-label', 'Cerrar');
        d.setAttribute('aria-label', ficha.querySelector('h1').textContent); d.append(x, document.importNode(ficha, true)); document.body.appendChild(d);
        x.onclick = function () { d.close(); }; d.onclick = function (c) { if (c.target === d) d.close(); }; d.onclose = function () { d.remove(); e.focus(); };
        unaVez(d); resto(d); d.showModal(); (d.querySelector('.paso[open] input:not([type="hidden"])') || d.querySelector('h1')).focus();
        if (ocultar && raiz.classList.contains('oculto')) pintar();
      }).catch(function () { location.href = e.href; });
    }); });
    unaVez(document); resto(document);
    // Mientras se actualiza un sistema, la lista se vuelve a mirar sola. Con una ficha abierta no: se perdería lo escrito.
    document.querySelectorAll('[data-imprimir]').forEach(function (b) { b.addEventListener('click', function () { window.print(); }); });
    if (document.querySelector('[data-refresca]')) setInterval(function () { if (!document.querySelector('dialog')) location.reload(); }, 15000);
    // Buscar dentro de la lista, sin ir al servidor: abre los tramos que tienen algo.
    var filtrar = document.getElementById('filtrar');
    if (filtrar) {
      var liso = function (t) { return t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase(); }, tramos = [].slice.call(document.querySelectorAll('.tramo, .tramo .mas')), estaban = tramos.map(function (d) { return d.open; });
      filtrar.hidden = false;
      filtrar.addEventListener('input', function () {
        var q = liso(filtrar.value.trim()), hay = 0;
        document.querySelectorAll('.pagos [data-busca]').forEach(function (f) { var si = liso(f.dataset.busca).indexOf(q) > -1; f.hidden = !si; hay += si; });
        tramos.forEach(function (d, i) { var si = !q || d.querySelector('[data-busca]:not([hidden])'); d.hidden = !si; d.open = q ? !!si : estaban[i]; });
        document.getElementById('sin-resultados').hidden = !!hay;
        document.body.classList.toggle('buscando', !!q); // Los totales de cada tramo no son los de la búsqueda.
      });
      if (filtrar.value) filtrar.dispatchEvent(new Event('input'));
    }
    // Copiar un texto, y abrir WhatsApp con lo que haya quedado escrito.
    document.querySelectorAll('[data-copiar]').forEach(function (b) { b.addEventListener('click', function () {
      var campo = document.getElementById(b.dataset.copiar), listo = function () { var antes = b.textContent; b.textContent = 'Copiado'; setTimeout(function () { b.textContent = antes; }, 1500); };
      if (navigator.clipboard) navigator.clipboard.writeText(campo.value).then(listo); else { campo.select(); document.execCommand('copy'); listo(); }
    }); });
    document.querySelectorAll('[data-whatsapp]').forEach(function (a) { a.addEventListener('click', function () { a.href = a.href.split('?')[0] + '?text=' + encodeURIComponent(document.getElementById('mensaje').value); }); });
    // Cargar un comprobante: el nombre del archivo elegido, arrastrarlo, y lo del pago solo si ya se pagó.
    var carga = document.querySelector('.carga');
    if (carga) {
      var zona = carga.querySelector('.soltar'), archivo = zona.querySelector('input'), si = carga.querySelector('[data-si]');
      // El archivo se lee apenas se elige. Un extracto no tiene otra cosa que completar; un comprobante vuelve con los datos puestos, para revisar.
      var directo = carga.hasAttribute('data-directo'), lee = carga.hasAttribute('data-lee');
      archivo.addEventListener('change', function () { if (!archivo.files.length) return; zona.querySelector('[data-nombre]').textContent = directo || lee ? 'Leyendo ' + (archivo.files.length > 1 ? archivo.files.length + ' archivos' : archivo.files[0].name) + '…' : archivo.files[0].name; if (lee) { var orden = document.createElement('input'); orden.type = 'hidden'; orden.name = 'leer'; orden.value = '1'; carga.appendChild(orden); } if (directo || lee) carga.submit(); });
      if (directo) carga.querySelector('[data-sin-js]').hidden = true;
      ['dragover', 'dragleave', 'drop'].forEach(function (t) { zona.addEventListener(t, function () { zona.classList.toggle('encima', t === 'dragover'); }); });
      if (si) {
        var ver = function () { var dolares = carga.elements.moneda.value === 'USD'; si.hidden = !carga.elements.pagado.checked; si.querySelector('[data-si-moneda]').hidden = !dolares; carga.elements.cuenta.required = carga.elements.dia.required = !si.hidden; };
        carga.addEventListener('change', ver); ver();
      }
    }
    if (document.querySelector('.cg')) { dibujar(); new ResizeObserver(dibujar).observe(document.getElementById('contenido')); }
  });
})();

// Tarea 166. Datos inventados: la cobranza estimada del cash entra en el vencimiento más los días reales de cobro.
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm'), assert = require('node:assert/strict');
const ctx = vm.createContext({Logger: {log() {}}});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../../clientes/navar/herramientas/crear_cash.gs'), 'utf8'), ctx);
vm.runInContext(`R = new Proxy({}, {get: (_, k) => String(k)});`, ctx);

const facturas = [                      // vencimiento (en días), empresa, pendiente
  {v: 85, e: 'A', p: 1}, {v: 95, e: 'A', p: 10}, {v: 101, e: 'A', p: 100}, {v: 109, e: 'A', p: 1000},
  {v: 98, e: 'AA', p: 7}, {v: 104, e: 'AA', p: 70},
  {v: 101, e: 'A', p: 5e6, estado: 'Cobrado'}, {v: 101, e: 'A', p: 5e6, obs: 'REVISAR: vieja'},
];
function SUMIFS(col, ...pares) {
  return facturas.reduce((t, f) => {
    const fila = {cobPend: f.p, cobEmp: f.e, cobVto: f.v, cobEstado: f.estado || 'Pendiente', cobObs: f.obs || 'Tango Live'};
    for (let i = 0; i < pares.length; i += 2) {
      const x = fila[pares[i]], c = String(pares[i + 1]);
      const ok = c.startsWith('>=') ? x >= +c.slice(2) : c === '<>REVISAR*' ? !x.startsWith('REVISAR') :
        c.startsWith('<>') ? x !== c.slice(2) : c.startsWith('<') ? x < +c.slice(1) : x === c;
      if (!ok) return t;
    }
    return t + fila[col];
  }, 0);
}
// Una columna que va de D a F (sin incluir F); extracto y caja hasta `corte`.
function valor(formula, D, F, corte, demora) {
  const js = formula.replace(/'Días de cobro'!\$B\$5/g, demora.A).replace(/'Días de cobro'!\$B\$6/g, demora.AA)
    .replace(/\{D\}/g, D).replace(/\{F\}/g, F).replace(/\$B\$[35]/g, corte).replace(/&/g, '+')
    .replace(/\b(cob\w+)\b/g, '"$1"');
  return Function('SUMIFS', 'MAX', 'return ' + js)(SUMIFS, Math.max);
}
const ing = ctx._renglones_('dia').ingresos, A = ing[0].est, AA = ing[1].est;
const dias = {A: 10, AA: 3}, cero = {A: 0, AA: 0};
// Sin demora: como siempre, por vencimiento y desde el día siguiente al extracto (100).
assert.equal(valor(A, 101, 102, 100, cero), 100);
assert.equal(valor(A, 95, 96, 100, cero), 0);
// Con 10 días: la que venció el 95 entra el 105; la del 101, el 111.
assert.equal(valor(A, 105, 106, 100, dias), 10);
assert.equal(valor(A, 101, 102, 100, dias), 0);
assert.equal(valor(A, 111, 112, 100, dias), 100);
// Todo el horizonte: cada factura una sola vez; la vencida hace más que la demora (85) no entra.
let suma = 0; for (let d = 94; d < 125; d++) suma += valor(A, d, d + 1, 100, dias);
assert.equal(suma, 1110);
assert.equal(valor(A, 94, 125, 100, dias), 1110);        // semana o mes suman lo mismo que sus días
assert.equal(valor(AA, 94, 125, 100, dias), 77);         // AA con su propia demora
assert.equal(valor(AA, 101, 102, 100, dias), 7);
// En el mensual, A va por promedio de lo cobrado (sin tocar) y AA por fecha con la demora.
const mes = ctx._renglones_('mes').ingresos;
assert.equal(mes[0].est, ''); assert.equal(mes[0].como, 'prom'); assert.equal(mes[1].lista, AA);
// Lo único que se corre es la cobranza: ni cheques, ni egresos, ni deuda, ni lo atrasado.
for (const p of ['dia', 'semana', 'mes']) {
  const r = ctx._renglones_(p);
  const otros = [...r.ingresos.slice(2), ...r.egresos, ...r.deudaAuto, ...r.deudaDec, ...r.atrasado];
  assert.ok(!JSON.stringify(otros).includes('Días de cobro'));
}

// El dato que llega de la notebook.
const escrito = {};
const hoja = {getRange: f => ({setValues: v => { escrito[f] = v[0]; }})};
ctx._escribirDiasDeCobro_(hoja, {fecha: '2026-03-17', empresas: {A: {dias: 10, pactado: 20, real: 30, facturas: 40}}});
assert.deepEqual([...escrito[5]].filter((_, i) => i !== 3), [20, 30, 40, 10]);
assert.equal(escrito[5][3].getDate(), 17); assert.equal(escrito[5][3].getMonth(), 2);
assert.deepEqual([...escrito[6]], ['', '', '', '', '']);  // sin dato de AA: vacío, va en el vencimiento
assert.throws(() => ctx._escribirDiasDeCobro_(hoja, {empresas: {}}), /forma esperada/);
assert.throws(() => ctx._escribirDiasDeCobro_(hoja, {fecha: '2026-03-17'}), /forma esperada/);
// Si el archivo no está, se borran los días; si Drive falla, quedan los últimos.
let borrado = null;
ctx.SpreadsheetApp = {getActiveSpreadsheet: () => ({getSheetByName: n => n === 'Días de cobro' ?
  {getRange: (...r) => ({clearContent: () => { borrado = r; }})} : null})};
ctx._carpetaFuente_ = () => { throw Error('Error de servicio: Drive'); };
assert.throws(() => ctx.actualizarDiasDeCobro(), /Drive/);
assert.equal(borrado, null);
ctx._carpetaFuente_ = () => ({getFilesByName: () => ({hasNext: () => false})});
assert.equal(ctx.actualizarDiasDeCobro(), false);
assert.deepEqual(borrado, [5, 3, 2, 5]);
// El cartel: con dato dice los días; sin dato, que va en el vencimiento.
const cartel = d => Function('IF', 'return ' + ctx._fxCartelDemora_().slice(1).replace(/'Días de cobro'!\$B\$5/g, d.A)
  .replace(/'Días de cobro'!\$B\$6/g, d.AA).replace(/&/g, '+'))((c, a, b) => c ? a : b);
assert.equal(cartel({A: 10, AA: 0}), 'cobranza estimada: A entra 10 días después del vencimiento · AA en su vencimiento (solapa Días de cobro)');
console.log('OK: días reales de cobro en las pantallas del cash.');

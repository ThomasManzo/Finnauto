// Hoja inventada: controla límites físicos y copia separada de datos, formato y reglas.
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const path = require('node:path');
const ctx = vm.createContext({SpreadsheetApp: {flush() {}, CopyPasteType: {
  PASTE_FORMAT: 'formato', PASTE_DATA_VALIDATION: 'validacion', PASTE_FORMULA: 'formula'
}}});
vm.runInContext(fs.readFileSync(path.join(__dirname,
  '../../clientes/navar/herramientas/importar_cashflow.gs'), 'utf8'), ctx);
class Hoja {
  constructor(max, filas) {
    this.max = max; this.filas = filas; this.inserciones = [];
    this.formato = {}; this.validacion = {}; this.formula = {};
  }
  getName() { return 'Lista ejemplo'; }
  getFilter() { return null; }
  showRows() {}
  getMaxRows() { return this.max; }
  getLastRow() { return this.max; }
  getLastColumn() { return 5; }
  insertRowsAfter(f, n) { assert.equal(f, this.max); this.max += n; this.inserciones.push(n); }
  getRange(f, c, n = 1, a = 1) {
    assert.ok(f + n - 1 <= this.max, 'rango fuera de la hoja');
    const h = this;
    return {
      f, c, n, a,
      getValues() { return Array.from({length:n}, (_, i) =>
        Array.from({length:a}, (_, j) => h.filas[f+i-1]?.[c+j-1] ?? '')); },
      setValues(v) { v.forEach((r,i) => { h.filas[f+i-1] ??= [];
        r.forEach((x,j) => { h.filas[f+i-1][c+j-1] = x; }); }); },
      clearContent() { this.setValues(Array.from({length:n}, () => Array(a).fill(''))); },
      getFormula() { return h.formula[f+','+c] || ''; },
      copyTo(d, tipo) {
        for(let i=0;i<d.n;i++) for(let j=0;j<d.a;j++) {
          const origen = h[tipo][f+','+(c+j)];
          // Las referencias relativas de la fórmula modelo deben seguir a la fila destino.
          h[tipo][(d.f+i)+','+(d.c+j)] = tipo === 'formula' && origen
            ? origen.replace(/B\d+/g, 'B'+(d.f+i)) : origen;
        }
      }
    };
  }
}
const enc = ['ID', 'Nombre', 'Marca', 'Semana', 'Extra'];
const cfg = {formulas:['Semana'], colMarca:'Marca', marcas:['Auto'], conId:true};
function destino(max, inicio=1) {
  const h = new Hoja(max, []);
  h.filas[inicio-1] = enc;
  h.filas[inicio] = [1,'Manual','Manual','','dato manual'];
  h.formula[(inicio+1)+',4'] = '=B'+(inicio+1);
  h.formula[max+',4'] = '=B'+max;
  h.formato[max+',2'] = 'modelo';
  h.validacion[max+',3'] = 'regla';
  return h;
}
const o = new Hoja(4, [enc, [1,'Uno','Auto'], [2,'Dos','Auto'], [3,'Tres','Auto']]);
for (const inicio of [1, 4]) {
  const d = destino(inicio+2, inicio);
  const r = ctx._volcar_(o,d,inicio,d.max,cfg);
  assert.equal(r.cargadas,3);
  assert.deepEqual(d.inserciones,[2002]);
  assert.equal(d.filas[inicio][1],'Manual');
  assert.equal(d.filas[inicio+3][1],'Tres');
  for(let f=inicio+3;f<=d.max;f++) {
    assert.equal(d.formula[f+',4'],'=B'+f);
    assert.equal(d.formato[f+',2'],'modelo');
    assert.equal(d.validacion[f+',3'],'regla');
    assert.equal(d.validacion[f+',5'],undefined);
    assert.equal(d.filas[f-1][4],'');
  }
  ctx._volcar_(o,d,inicio,d.max,cfg);
  assert.equal(d.inserciones.length,1);
}
const amplio = destino(10);
ctx._volcar_(o,amplio,1,10,cfg);
assert.equal(amplio.inserciones.length,0);
const bloqueA = destino(10);
const antes = JSON.stringify(bloqueA.filas);
assert.throws(() => ctx._volcar_(o,bloqueA,1,3,cfg), /no hay lugar/);
assert.equal(bloqueA.inserciones.length,0);
assert.equal(JSON.stringify(bloqueA.filas),antes);
console.log('OK: listas y bloque B crecen con margen, fórmulas, formato y reglas; bloque A se frena.');

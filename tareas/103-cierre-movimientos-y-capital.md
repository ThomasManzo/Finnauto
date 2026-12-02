# Tarea 103 — Cierre: ver los movimientos de caja y el capital/pérdida
Estado: lista para revisión
Rama: tarea/cierre-movimientos-y-capital

Pedido de Thomas (02/12/2026), primer cierre con el cliente (noviembre). Partir de la versión instalada:
Drive `Clientes/<cliente>/04 Sistema/Scripts/correcciones_102/` (`cierre_web.gs`, `cierre_pagina/cierre.js`,
`cierre_pagina/cierre.css`, `pagina2.html` = página completa instalada, v39). Leer su `INSTALAR.md`.

## 1. Movimientos de caja, uno por uno
Hoy el Cierre muestra la caja por concepto (totales). Thomas quiere poder ver **los movimientos de cada concepto**:
- En vista Tablero, cada concepto de entradas y de salidas se despliega (`<details>`) y lista sus movimientos:
  fecha, cuenta (Galicia / Mercado Pago), descripción, importe, y si la categoría salió de regla, de elección manual
  o de sugerencia. Ordenados por fecha. Los pases entre cuentas también, en su propio desplegable.
- Un buscador simple (texto) y un filtro por cuenta arriba de la lista.
- Que sume igual que el total del concepto (control visible: "N movimientos · total $X").
- En la Presentación no hace falta la lista completa (sí, si entra, los 10 más grandes por concepto).
- El servidor (`webCierre`) tiene que devolver los movimientos ya clasificados del período; cuidar el tamaño de la
  respuesta (un mes tiene ~1.000 movimientos: mandar solo campos necesarios).

## 2. Capital y pérdida contra lo aportado
En el resumen y en la lámina de la Foto agregar:
- **Capital aportado por los socios** (total y por socio) hasta la fecha de cierre: HG Tablero → Foto ya lo calcula
  ("Capital aportado por los socios", "Capital por socio") a partir de HG Datos → Capital.
- **Ganancia o pérdida contra lo aportado** = valor de la empresa − capital aportado, en USD y en % (la Foto ya trae
  "~ Ganancia o pérdida contra lo aportado").
- Comparado con el cierre anterior (cómo cambió el %): "arrancaron perdiendo X%, hoy Y%".
- Aclarar en la lámina que el valor de la empresa **incluye la mercadería pagada en tránsito** (adelantos) y los
  saldos a favor de impuestos (criterio de Alejandro), como ya suma la Foto.

## Reglas
- Copiar a una carpeta nueva `04 Sistema/Scripts/correcciones_103/` y trabajar ahí; no pisar `correcciones_102`.
- Regenerar ahí `pagina2.html` completa (v39 + cambios) y un `INSTALAR.md` con huellas SHA-256 (16).
- Pruebas con datos inventados (node), como `prueba_cierre_102.js`; las existentes tienen que seguir pasando.
- No instalar ni publicar nada en Google. Nada de datos reales en el repo (es público).
- Comentarios en criollo. Al terminar, "Qué hice" al final de esta consigna.


## Qué hice (02/12/2026)
- Copié la versión instalada a `04 Sistema/Scripts/correcciones_103/`; la carpeta 102 quedó intacta.
- `cierre_web.gs`: devuelve los movimientos mínimos por concepto, ordenados por fecha y con origen
  de clasificación. Incluye conceptos con neto cero y pases. El período anterior no lleva el detalle.
- `cierre_pagina/cierre.js` y `cierre.css`: desplegables en Tablero, búsqueda y filtro por cuenta,
  conteo y subtotal visible, con control contra el total completo. Presentación conserva los totales.
- Capital: usa `_capital.usd_neto` (misma base de Foto), resta retiros y respeta la fecha elegida.
  Resumen y Foto muestran total, reparto por socio, diferencia en USD/% y cambio en puntos porcentuales
  contra el cierre anterior. Aclara tránsito pagado y saldos a favor de impuestos.
- Si falta foto exacta no se inventa el valor; sin capital positivo no hay porcentaje. Si el reparto
  actual no coincide con el capital histórico guardado, se avisa y se omite ese reparto.
- Regeneré `pagina2.html` desde v39 y comprobé que fuera de los dos bloques de Cierre es idéntica.
  `INSTALAR.md` contiene instrucciones y huellas SHA-256 de 16 caracteres.
- Agregué `prueba_cierre_103.js`, con datos inventados: sumas por concepto, fechas, reglas/manual/
  sugerencias, pases, neto cero, filtros, escape HTML, capital y retiros, falta de datos, comparación
  y tamaño de respuesta para mil movimientos. Pasó junto a `prueba_cierre_102.js` y `prueba_subida.js`.
- No instalé dependencias ni publiqué en Google. Los scripts permanecen en Drive, fuera del repo público.
  No se probaron con datos reales ni se verificó visualmente la página instalada; eso queda para revisión.
- Entrega en worktree propio; sin merge ni push. El repo solo incorpora esta consigna y su cierre.

## Revisión
Pendiente.

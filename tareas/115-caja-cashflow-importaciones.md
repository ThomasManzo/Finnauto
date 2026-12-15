# 115 — Tablero HG: Caja, Cashflow e Importaciones en secciones separadas
Estado: consigna (15/12/2026)

## Contexto
Tablero web del cliente Horizon (Apps Script). La versión publicada (54) es la entrega de
`correcciones_120/` en Drive (`Clientes/Horizon Global/04 Sistema/Scripts/`). Trabajar sobre una
copia en `correcciones_121/` (mismos archivos: hg_tablero.gs, hg_tablero_datos.gs, pagina2.html,
proformas_web.gs y las pruebas). Leer `correcciones_120/INSTALAR.md` primero. No tocar el proyecto de
Apps Script: lo instala Claude. Nada de datos reales en este archivo ni en commits.

## Qué pide Thomas (tras revisarlo con el cliente)
1. **Caja** vuelve a ser como antes de la 114: saldos de hoy con **líquido (disponible) y a liberar
   bien separados**, y sin el cuadro "Caja hoy" que suma los dos (al cliente le confunde: no tiene esa
   plata hoy). Nada del cashflow en Caja.
2. **Cashflow**: sección nueva en el menú, con todo lo del cashflow de la 114 (cuadros, tabla
   semanal/mensual, escenarios, aportes, parámetros, proyección de ventas).
3. **Escenario pesimista** pasa a significar: **ventas cobradas al X % de lo proyectado** (parámetro
   nuevo `pesimista_pct_ventas` en Cashflow_parametros, valor inicial 0,8) **y** nacionalización con
   `factor_pesimista`. El texto en pantalla tiene que explicarlo en criollo ("vendemos 80 % de lo
   proyectado y la importación sale más cara"). Base queda igual.
4. **Importaciones**: sección nueva con todo lo de contenedores: stock en tránsito, contenedores
   editables (tarea 112), calculadora de precosteo (113), nacionalización estimada por contenedor
   (base y pesimista) y pagos pendientes a proveedores. Sacar esos bloques de donde estén hoy
   (no duplicar).

## Cómo
- Reutilizar las funciones existentes; mover bloques, no reescribirlos.
- El control "cero" del cashflow (sin nacionalización adicional ni IVA = HG Plan) sigue intacto y en
  base; agregar una prueba de que el pesimista con `pesimista_pct_ventas = 1` y factor = base da igual
  que base.
- Pasar `prueba_backend.cjs` y `prueba_pantalla.py` (actualizar las combinaciones de secciones).
- Al final, en `correcciones_121/INSTALAR.md`: qué archivos cambiaron, huellas SHA-256 (16 primeros) y
  pasos de instalación. Sección "Qué hice" en esta consigna.

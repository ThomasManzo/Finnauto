# Tarea 134 — HG Tablero: la excepción de publicidad y dos textos, del cambio a mano al código

**Quién:** Claude (cambio chico, 22/12/2026). Revisa Astra antes de instalar.

## Por qué
El 21/12 se corrigieron a mano en la planilla HG Tablero tres cosas que el código no tenía:
1. En `_margen!X2` (de dónde sale la publicidad de Mercado Libre de cada mes) alguien agregó a mano una
   excepción: un mes puntual va con la planilla del cliente aunque la API de Mercado Ads cubra el mes entero.
2. El texto de Controles del renglón "Publicidad: API vs su planilla" decía que siempre manda la API.
3. La leyenda de "Margen mes a mes" (R1) decía que no incluye mostrador; ya lo incluye.

Si alguien vuelve a correr el armado de la planilla, las tres cosas se perdían. Esta tarea las pasa al código
(`hg_tablero.gs`, que vive en Drive, no en este repo: es el script pegado en la planilla).

## Qué se hizo
- `ML_ADS_MESES_PLANILLA`: lista de meses ("AAAA-MM") que van con la planilla. Hoy tiene uno.
- `_mlAdsExcepcion_()` / `_mlAdsExcepcionCierre_()`: agregan a X2 el "si el mes está en la lista y hay
  planilla → su planilla" antes de la regla de siempre. Con la lista vacía la fórmula queda igual que antes.
- `_mlAdsTextoControl_()`: arma el texto de Controles nombrando los meses de la lista.
- Leyenda de R1 igual a la que quedó en la planilla.

## Cómo se probó
`correcciones_134/prueba_134.cjs` (en Drive): la fórmula armada es igual a la que está viva en la planilla
(pasada a inglés), los textos son iguales a los de la planilla, y con la lista vacía queda la fórmula de antes.

## Instalar
Pegar `hg_tablero.gs` en Código.gs del Apps Script de HG Tablero. No hace falta volver a armar la planilla
(ya tiene lo mismo a mano) ni publicar una versión nueva del tablero web (no cambia la página).

## Qué hice
- 22/12/2026: código y prueba en `correcciones_134`. Astra aprobó con tres observaciones menores (fila 16 de Margen, texto con varios meses, prueba con la fórmula real del código); corregidas y re-aprobadas. Instalado en Código.gs (huella en `INSTALAR.md`).

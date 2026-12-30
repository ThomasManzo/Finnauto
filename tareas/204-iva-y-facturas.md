# 204 · IVA y facturas

**Qué falta.** La plataforma no sabe cuánto IVA queda a pagar o a favor, ni si cada venta tiene su factura. Hoy se arma a mano con lo que se baja de ARCA.

**Qué se hace.** Una pantalla «IVA», mes por mes. Se suben de a varios los archivos tal como los da ARCA: comprobantes emitidos, recibidos y el PDF de la declaración (F.2051).
- **La cuenta** es la misma de la declaración: IVA de ventas (facturas hechas + notas de crédito recibidas) menos IVA de compras (facturas recibidas + notas de crédito hechas + aduana) menos lo que venía a favor. Aduana y retenciones se escriben a mano. Las facturas B y C recibidas no dan IVA.
- Si está la declaración, vale lo presentado, se muestra la diferencia y lo que quedó a favor pasa al mes siguiente. Con un mes incompleto en el medio no se arrastra nada: dice que falta.
- **Para revisar:** facturas sin venta, ventas sin factura, pagos sin factura y números salteados. ARCA y Mercado Libre no tienen un dato en común, así que se cruza por importe y fecha: con varias facturas iguales se sabe cuántas sobran, no cuáles, y así se muestra.
- El mismo comprobante en dos archivos cuenta una vez. Lo de otra empresa se rechaza. Un archivo que no cierra se rechaza entero.

**Cómo se comprueba.** Pruebas en `test_iva.py`. Con datos reales: un mes ya presentado tiene que dar lo mismo que su declaración.

**Fuera de alcance.** Conectarse a ARCA (necesita certificado), Ingresos Brutos.

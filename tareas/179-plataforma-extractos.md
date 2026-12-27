# Tarea 179: cargar extractos del banco desde la plataforma

Pedido de Thomas (27/12): «que se pueda gestionar desde la propia plataforma» y «Sí, seguí» a cargar ahí el extracto del banco.

## Qué hace
- Pantalla **Extractos**, con un botón en Inicio («Dónde está la plata»): se sube el PDF o el Excel tal como lo da el banco.
- Reconoce solo el banco y la cuenta: BBVA, Galicia, Macro, Nación (Excel) y Corrientes. Son los lectores de siempre (`lector/extractos.py`), sin tocarlos.
- Antes de cargar muestra la cuenta, el período, el saldo y cuántos movimientos son nuevos. Recién se suma al apretar **Cargar**. Se puede **Quitar**.

## Reglas
- El extracto queda guardado aparte y se suma al leer (`bancos.datos`). No se escribe sobre las listas que llegan solas: la próxima bajada no lo borra.
- Un movimiento que ya está no se suma otra vez. Son el mismo si coinciden cuenta, día e importe, y se cuenta cuántos hay de cada uno.
- Si un día está en los dos lados, vale el saldo del que trae más movimientos de ese día. Si empatan, el de la lista.
- Si la cuenta no cierra (saldo anterior más movimientos igual a saldo), no se carga y se dice entre qué días falta.
- Si los saldos no coinciden con los que ya hay en esa cuenta, no se carga: es de otra.
- Si el archivo no dice de qué cuenta es, se elige.
- Un banco que ya está conectado por la otra vía (`Cuenta`) no se carga a mano: se contaría dos veces.
- Sin extractos cargados, todos los números tienen que ser iguales a los de antes.
- Solo el dueño y el equipo. Repo público: pruebas con datos inventados.

## Qué hice
- `conectores/extracto.py` lee el archivo en un proceso aparte (sin base ni claves, 60 segundos como máximo) y controla que la cuenta cierre. `extractos.py` guarda y suma; `vistas_extractos.py` son las pantallas; migración 0024 (solo agrega una tabla).
- Suma un formato que no se leía: el PDF «Movimientos de CC» de Office Banking (Galicia).
- Un movimiento que nombra el número de otra cuenta propia es un pase, aunque el banco escriba solo «transferencia».
- `requirements.txt`: `pypdf` y `xlrd`, para el lector.

## Cómo se probó
- Pruebas nuevas en `test_extractos.py`, con datos inventados.
- Extractos reales en una base de ensayo: 230 archivos. Se leen 225; los otros 5 son 3 imágenes y 2 a los que les faltan movimientos, y la pantalla lo dice.
- Diciembre rearmado solo con extractos: los 573 movimientos y sus categorías dan igual que la lista ya validada.
- Sin extractos cargados, las 14 pantallas principales dan los mismos importes.

## Revisión de Astra
Marcó 8 cosas y se corrigieron todas, con prueba: que una coincidencia suelta no alcance para aceptar un extracto (0 de 949 cruces con cuentas ajenas pasan), qué saldo gana entre dos extractos, PDF con dos cuentas, no adivinar signos salvo centavos, banco que se conecta mientras se mira la vista previa, pases solo con el mismo importe del otro lado, tope de memoria y de lecturas a la vez, y poder elegir otra cuenta aunque todo parezca repetido.
En el cierre marcó tres casos más, corregidos con prueba: dos cuentas que arrancan el día en cero, un pase con fechas lejanas y un PDF de BBVA con dos cuentas. Si el archivo no dice de qué cuenta es, siempre se puede cambiar.

## Límites conocidos
- El saldo queda al día del último movimiento, no al día en que se bajó el archivo.
- Solo cuentas en pesos. No se cargan bancos que ya entran conectados.
- «Tablas» sigue mostrando las listas como llegan; los extractos tienen su pantalla.

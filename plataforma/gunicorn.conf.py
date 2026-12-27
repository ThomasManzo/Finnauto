"""Ajustes de Gunicorn; los toma solo al arrancar desde esta carpeta."""
import os

bind = '0.0.0.0:' + os.environ.get('PORT', '8000')
workers = int(os.environ.get('FINAUTO_PROCESOS', '2'))
# La primera carga de un cliente trae todo el historial: 10 segundos en la Mac, bastante más en un servidor chico. Los envíos esperan hasta 120.
timeout = 110
accesslog = '-'
# Sin lo que va después del "?": una búsqueda puede llevar el nombre de un proveedor.
access_log_format = '%(t)s %(m)s %(U)s %(s)s %(M)sms'

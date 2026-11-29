"""Colores del reporte y de la app: los mismos significados en los dos lados."""
VERDE, AMBAR, ROJO, GRIS, AZUL = '#1a7f37', '#b8860b', '#cf222e', '#6e7781', '#2a78d6'

# semáforos del reporte
SEMAFORO = {'verde': VERDE, 'amarillo': AMBAR, 'rojo': ROJO, 'gris': GRIS}

# estado de un mes o de un archivo: ok verde, alerta ámbar, roto rojo, rechazado gris, en espera azul
ESTADO = {'ok': VERDE, 'alerta': AMBAR, 'roto': ROJO, 'error': ROJO, 'emergencia': ROJO, 'rechazado': GRIS,
          'sin cambios': GRIS, 'sin procesar': GRIS, 'en espera': AZUL}

# una por estrategia, en el orden de config.toml (E1, E2, E3, E4, ...)
SERIES = ['#2a78d6', '#eb6834', '#1baf7a', '#9d4edd', '#6e7781']

# modo de operación de la app
ENSAYO, PRODUCCION = AZUL, ROJO

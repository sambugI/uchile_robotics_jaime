"""Lecturas del panel del PC para la pantalla de batería de la tablet."""

import asyncio
import http.client
import json
import math

from websockets.exceptions import ConnectionClosed

MAX_EDAD_MS = 10_000
MAX_RESPUESTA = 64 * 1024
_pendientes = {}


def numero(valor):
    if isinstance(valor, bool) or not isinstance(valor, (str, int, float)):
        return None
    try:
        n = float(valor)
    except (ValueError, OverflowError):
        return None
    return n if math.isfinite(n) else None


def lectura_activa(lectura, ahora):
    if not isinstance(lectura, dict) or lectura.get('present') is not True:
        return None
    actualizado = numero(lectura.get('updated_at_ms'))
    porcentaje = numero(lectura.get('percentage'))
    if (actualizado is None or porcentaje is None
            or not 0 <= ahora - actualizado < MAX_EDAD_MS
            or not 0 <= porcentaje <= 100):
        return None
    return {
        'present': True,
        'percentage': porcentaje,
        'charging': lectura.get('charging') is True,
        'voltage': numero(lectura.get('voltage')),
        'current': numero(lectura.get('current')),
    }


def analizar(datos):
    respuesta = {'estado': 'sin_fuente', 'kobuki': None, 'bms': None}
    if not isinstance(datos, dict):
        return respuesta
    ahora = numero(datos.get('time_ms'))
    baterias = datos.get('robot_battery')
    if ahora is None or not isinstance(baterias, dict):
        return respuesta
    for nombre in ('kobuki', 'bms'):
        respuesta[nombre] = lectura_activa(baterias.get(nombre), ahora)
    respuesta['estado'] = 'ok' if respuesta['kobuki'] or respuesta['bms'] else 'sin_lecturas'
    return respuesta


def desde_panel():
    conexion = http.client.HTTPConnection('127.0.0.1', 8767, timeout=2.5)
    try:
        conexion.request('GET', '/api/telemetry')
        respuesta = conexion.getresponse()
        if respuesta.status != 200:
            return None
        cuerpo = respuesta.read(MAX_RESPUESTA + 1)
        return json.loads(cuerpo) if len(cuerpo) <= MAX_RESPUESTA else None
    except (OSError, http.client.HTTPException, ValueError):
        return None
    finally:
        conexion.close()


async def enviar_bateria_robot(websocket):
    try:
        datos = await asyncio.wait_for(asyncio.to_thread(desde_panel), timeout=2.8)
    except asyncio.TimeoutError:
        datos = None
    try:
        await websocket.send(json.dumps({'type': 'robot_battery_state', **analizar(datos)}))
    except (ConnectionClosed, OSError):
        pass


def programar_bateria_robot(websocket):
    # El panel puede pedirle su estado a la tablet. El bucle de recepción no
    # debe esperar el HTTP, para que pueda recibir esa respuesta de la tablet.
    if websocket in _pendientes:
        return
    tarea = asyncio.create_task(enviar_bateria_robot(websocket))
    _pendientes[websocket] = tarea
    tarea.add_done_callback(lambda _: _pendientes.pop(websocket, None))

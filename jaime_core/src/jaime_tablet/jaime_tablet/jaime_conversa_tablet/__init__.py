"""Conversación de la tablet sobre el WebSocket que ya usa Jaime."""
import asyncio
import base64
import json
import re
from pathlib import Path

from websockets.exceptions import ConnectionClosed

from . import memoria_jaime
from .jaime_llm import JaimeError, limpiar_entrada, responder
from .piper_jaime import PiperLocal, voz_lista
from .preferencia import VOZ

memoria_jaime.CARPETA = Path.home() / '.local/share/jaime-memoria-tablet'
PIPER = PiperLocal()
MAX_WAV_TABLET = 2 * 1024 * 1024
activo = None


"""def procesar(data):
    sid = data['sesion']
    if data['type'] == 'conversation_clear':
        memoria_jaime.borrar(sid)
        return {'cleared': True}
    voz_tablet = data.get('voz_tablet') is True
    print ("[CONVERSACION] Voz tablet es true?", voz_tablet)    
    texto = limpiar_entrada(data['texto'])
    historial, datos = memoria_jaime.contexto(sid, texto)
    salida = responder(texto, historial, datos)
    memoria_jaime.guardar_turno(sid, {'texto': texto, **salida}, datos)
    # JAIME_VOZ_UNICA_TABLET_V1
    voz_tablet = data.get('voz_tablet') is True
    wav = b''
    if not voz_tablet and voz_lista(VOZ):
        try:
            wav = PIPER.emitir(salida['respuesta'], VOZ)
        except (OSError, ValueError) as exc:
            print(f'Voz tablet: {type(exc).__name__}', flush=True)
    audio = base64.b64encode(wav).decode('ascii') if 44 < len(wav) <= MAX_WAV_TABLET else ''
    return {'texto': salida['respuesta'], 'cara': salida['expresion'], 'audio': audio}"""

def procesar(data):
    sid = data['sesion']

    if data['type'] == 'conversation_clear':
        memoria_jaime.borrar(sid)
        return {'cleared': True}

    voz_tablet = data.get('voz_tablet') is True
    print("[CONVERSACION] Voz tablet es true?", voz_tablet)

    if voz_tablet:
        return {
            'texto': 'Es un gusto conocerte.',
            'cara': 'happy',
            'audio': ''
        }

    texto = limpiar_entrada(data['texto'])
    historial, datos = memoria_jaime.contexto(sid, texto)
    salida = responder(texto, historial, datos)
    memoria_jaime.guardar_turno(sid, {'texto': texto, **salida}, datos)

    wav = b''
    if voz_lista(VOZ):
        try:
            wav = PIPER.emitir(salida['respuesta'], VOZ)
        except (OSError, ValueError) as exc:
            print(f'Voz tablet: {type(exc).__name__}', flush=True)

    audio = base64.b64encode(wav).decode('ascii') if 44 < len(wav) <= MAX_WAV_TABLET else ''

    return {
        'texto': salida['respuesta'],
        'cara': salida['expresion'],
        'audio': audio
    }


async def enviar(ws, mensaje):
    try:
        await ws.send(json.dumps(mensaje, ensure_ascii=False))
        print ("[WS]Se envió mensaje al cliente:", mensaje, flush=True)
        return True
    except (ConnectionClosed, OSError) as exc:
        print(f"[WS] Error enviando mensaje: {exc}")
        return False

async def completar(ws, data):
    info = {'type': 'conversation_result', 'id': data['id']}
    try:
        print ("[CONVERSACION] Procesando turno de conversación...", flush=True)
        salida = await asyncio.to_thread(procesar, data)
        await enviar(ws, {**info, 'ok': True, **salida})
    except (JaimeError, memoria_jaime.ErrorMemoria) as exc:
        await enviar(ws, {**info, 'ok': False, 'error': str(exc)})
    except Exception as exc:
        print(f'Conversación tablet: {type(exc).__name__}', flush=True)
        await enviar(ws, {**info, 'ok': False, 'error': 'No pude procesar el turno.'})




async def recibir_conversacion(ws, data):
    global activo
    tipo = data['type']
    if tipo == 'conversation_probe':
        await enviar(ws, {'type': 'conversation_ready'})
        return
    identificador = data.get('id')
    if not isinstance(identificador, str) or not re.fullmatch(r'[a-z0-9-]{1,48}', identificador):
        return
    
    error = None
    try:
        memoria_jaime.ruta(data.get('sesion') or '')
    except (ValueError, TypeError):
        error = 'La tablet no tiene un identificador de conversación válido.'
    print ("[CONVERSACION] Se encontró un id:", identificador)
    texto = data.get('texto')
    print ("[CONVERSACION] El texto es:", texto)
    
    if tipo == 'conversation_turn' and (not isinstance(texto, str) or not 1 <= len(texto.strip()) <= 300):
        error = 'Di una frase de hasta 300 caracteres.'
    if not error and activo is not None and not activo.done():
        error = 'Jaime está respondiendo otro turno. Prueba de nuevo en un momento.'
    if error:
        await enviar(ws, {'type': 'conversation_result', 'id': identificador, 'ok': False, 'error': error})
        return
    # El hilo del WebSocket queda libre para el heartbeat, los modos y los sensores.
    activo = asyncio.create_task(completar(ws, data))
    
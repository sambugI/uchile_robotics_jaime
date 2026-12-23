"""Adaptador asíncrono entre el protocolo de conversación de Android y ROS 2."""

import asyncio
import json
import os
import re
import time

from websockets.exceptions import ConnectionClosed

from .jaime_llm import limpiar_entrada


TIMEOUT_CONVERSACION = float(os.environ.get("JAIME_CONVERSATION_TIMEOUT", "90"))
PAUSA_RESPUESTA_ROS = float(os.environ.get("JAIME_ROS_RESPONSE_SETTLE", "1.5"))
activo = None
_activo_websocket = None
solicitudes_pendientes = {}
_ids_sesion_ros = {}
_siguiente_id_ros = int(time.time())
_sesion_activa_ros = None


def procesar(data):
    """Valida y prepara datos; el LLM y su memoria viven en el nodo ROS 2."""
    tipo = data.get("type")
    sesion = data.get("sesion")
    if tipo not in ("conversation_turn", "conversation_clear"):
        raise ValueError("Operación de conversación no admitida.")
    if not isinstance(sesion, str) or not re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", sesion
    ):
        raise ValueError("La tablet no tiene un identificador de conversación válido.")
    if tipo == "conversation_clear":
        return {"operacion": tipo, "sesion": sesion}

    texto = data.get("texto")
    if not isinstance(texto, str) or not 1 <= len(texto.strip()) <= 300:
        raise ValueError("Di una frase de hasta 300 caracteres.")
    texto_limpio = limpiar_entrada(texto)
    if not texto_limpio:
        raise ValueError("Di una frase de hasta 300 caracteres.")
    return {"operacion": tipo, "sesion": sesion, "texto": texto_limpio}


async def enviar(ws, mensaje):
    try:
        await ws.send(json.dumps(mensaje, ensure_ascii=False))
        return True
    except (ConnectionClosed, OSError):
        return False


def _id_sesion_ros(sesion):
    global _siguiente_id_ros, _sesion_activa_ros
    if sesion != _sesion_activa_ros or sesion not in _ids_sesion_ros:
        if _siguiente_id_ros > 2_147_483_647:
            raise RuntimeError("Se agotaron los identificadores de sesión ROS.")
        _ids_sesion_ros[sesion] = _siguiente_id_ros
        _siguiente_id_ros += 1
        _sesion_activa_ros = sesion
    return _ids_sesion_ros[sesion]


def _rotar_id_sesion_ros(sesion):
    """Aísla respuestas tardías de un turno que expiró o se desconectó."""
    global _siguiente_id_ros
    if _siguiente_id_ros <= 2_147_483_647:
        _ids_sesion_ros[sesion] = _siguiente_id_ros
        _siguiente_id_ros += 1


async def _cerrar_respuesta(pendiente):
    try:
        await asyncio.sleep(PAUSA_RESPUESTA_ROS)
        if not pendiente["future"].done():
            pendiente["future"].set_result(" ".join(pendiente["fragmentos"]).strip())
    except asyncio.CancelledError:
        pass


def recibir_respuesta_ros(datos):
    """Acumula los mensajes por frase de BERT hasta que cesa el flujo."""
    if not isinstance(datos, dict):
        return
    conversation_id = datos.get("conversation_id")
    texto = datos.get("texto")
    if isinstance(conversation_id, bool) or not isinstance(conversation_id, int):
        return
    if not isinstance(texto, str) or not texto.strip():
        return
    pendiente = next(
        (item for item in solicitudes_pendientes.values()
         if item["conversation_id"] == conversation_id and item["estado"] == "esperando"),
        None,
    )
    if pendiente is None:
        return
    pendiente["fragmentos"].append(texto.strip())
    timer = pendiente.get("timer")
    if timer is not None:
        timer.cancel()
    pendiente["timer"] = asyncio.create_task(_cerrar_respuesta(pendiente))


def recibir_error_ros(datos):
    """Completa la solicitud con un error reportado por el puente."""
    if not isinstance(datos, dict):
        return
    conversation_id = datos.get("conversation_id")
    error = datos.get("error")
    if (isinstance(conversation_id, bool) or not isinstance(conversation_id, int)
            or not isinstance(error, str) or not error.strip()):
        return
    pendiente = next(
        (item for item in solicitudes_pendientes.values()
         if item["conversation_id"] == conversation_id and item["estado"] == "esperando"),
        None,
    )
    if pendiente is not None and not pendiente["future"].done():
        pendiente["future"].set_exception(OSError(error))


async def completar(ws, data, publicar_conversacion):
    """Publica por TCP y espera la respuesta sin bloquear el WebSocket."""
    identificador = data["id"]
    base = {"type": "conversation_result", "id": identificador}
    pendiente = None
    publicada = False
    try:
        solicitud = procesar(data)
        if solicitud["operacion"] == "conversation_clear":
            await enviar(ws, {
                **base, "ok": False,
                "error": "El nodo ROS 2 no ofrece una operación para borrar la conversación.",
            })
            return

        conversation_id = _id_sesion_ros(solicitud["sesion"])
        futuro = asyncio.get_running_loop().create_future()
        pendiente = {
            "websocket": ws,
            "sesion": solicitud["sesion"],
            "conversation_id": conversation_id,
            "timestamp": time.time(),
            "estado": "esperando",
            "future": futuro,
            "fragmentos": [],
            "timer": None,
        }
        solicitudes_pendientes[identificador] = pendiente

        if not await publicar_conversacion({
            "texto": solicitud["texto"], "conversation_id": conversation_id,
        }):
            raise OSError("No se pudo publicar la solicitud TCP en el puente ROS 2.")
        publicada = True

        texto = await asyncio.wait_for(futuro, timeout=TIMEOUT_CONVERSACION)
        pendiente["estado"] = "completada"
        await enviar(ws, {
            **base, "ok": True, "texto": texto, "cara": "happy", "audio": "",
        })
    except asyncio.TimeoutError:
        await enviar(ws, {**base, "ok": False, "error": "El nodo ROS 2 tardó demasiado en responder."})
    except (ValueError, RuntimeError, OSError) as exc:
        await enviar(ws, {**base, "ok": False, "error": str(exc)})
    except Exception as exc:
        print(f"Conversación ROS 2: {type(exc).__name__}: {exc}", flush=True)
        await enviar(ws, {**base, "ok": False, "error": "No pude procesar el turno."})
    finally:
        if pendiente is not None:
            if publicada and pendiente["future"].cancelled():
                _rotar_id_sesion_ros(pendiente["sesion"])
            pendiente["estado"] = "finalizada"
            timer = pendiente.get("timer")
            if timer is not None:
                timer.cancel()
            if solicitudes_pendientes.get(identificador) is pendiente:
                solicitudes_pendientes.pop(identificador, None)

async def recibir_conversacion(ws, data, publicar_conversacion=None):
    """Conserva el protocolo Android y delega los turnos por TCP al puente ROS."""
    global activo, _activo_websocket
    tipo = data.get("type")
    if tipo == "conversation_probe":
        await enviar(ws, {"type": "conversation_ready"})
        return

    identificador = data.get("id")
    if not isinstance(identificador, str) or not re.fullmatch(r"[a-z0-9-]{1,48}", identificador):
        return
    if tipo not in ("conversation_turn", "conversation_clear"):
        return
    try:
        solicitud = procesar(data)
    except ValueError as exc:
        await enviar(ws, {"type": "conversation_result", "id": identificador,
                          "ok": False, "error": str(exc)})
        return
    print ("Se recibió conversation de tipo:", tipo, "con id:", identificador, "y datos:", data.get ("texto"), flush=True)
    if tipo == "conversation_clear":
        await completar(ws, data, publicar_conversacion or _publicador_tcp_no_disponible)
        return
    if activo is not None and not activo.done():
        await enviar(ws, {"type": "conversation_result", "id": identificador,
                          "ok": False,
                          "error": "Jaime está respondiendo otro turno. Prueba de nuevo en un momento."})
        return
    if publicar_conversacion is None:
        await enviar(ws, {"type": "conversation_result", "id": identificador,
                          "ok": False, "error": "El puente ROS 2 no está disponible."})
        return
    _activo_websocket = ws
    activo = asyncio.create_task(completar(ws, data, publicar_conversacion))


async def _publicador_tcp_no_disponible(_datos):
    return False


def desconectar_websocket(ws):
    """Retira y cancela solicitudes que pertenecen a una tablet desconectada."""
    global activo, _activo_websocket
    if _activo_websocket is ws and activo is not None and not activo.done():
        activo.cancel()
        _activo_websocket = None
    for identificador, pendiente in tuple(solicitudes_pendientes.items()):
        if pendiente["websocket"] is ws:
            timer = pendiente.get("timer")
            if timer is not None:
                timer.cancel()
            futuro = pendiente["future"]
            if not futuro.done():
                futuro.cancel()
            solicitudes_pendientes.pop(identificador, None)

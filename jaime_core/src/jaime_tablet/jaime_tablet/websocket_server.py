import asyncio
from jaime_conversa_tablet.baterias_robot import programar_bateria_robot
from jaime_conversa_tablet import (
    desconectar_websocket,
    recibir_conversacion,
    recibir_error_ros,
    recibir_respuesta_ros,
)
import base64
import binascii
import json
import math
import socket
import time
import uuid

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

import jaime_panel
from jaime_whisper_client import transcribir_para_ws


# Eventos locales para el proceso ROS 2. Una falla del puente nunca detiene WebSocket.
_ros_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
_ros_destino = ("127.0.0.1", 18767)
_conversation_bridge = None
_conversation_bridge_lock = None
CONVERSATION_TCP_PORT = 18769


def publicar_ros(tipo, datos):
    try:
        paquete = json.dumps({
            "type": tipo, "data": datos, "timestamp": time.time(),
        }, ensure_ascii=False).encode("utf-8")
        if len(paquete) <= 8192:
            _ros_socket.sendto(paquete, _ros_destino)
            return True
    except (OSError, TypeError, ValueError):
        return False
    return False


async def publicar_conversacion_tcp(datos):
    """Envía una solicitud JSON por línea al puente ROS conectado por TCP."""
    if _conversation_bridge_lock is None:
        return False
    async with _conversation_bridge_lock:
        writer = _conversation_bridge
        if writer is None or writer.is_closing():
            return False
        try:
            paquete = json.dumps({
                "type": "conversation_turn", "data": datos,
            }, ensure_ascii=False).encode("utf-8") + b"\n"
            if len(paquete) > 8192:
                return False
            writer.write(paquete)
            await asyncio.wait_for(writer.drain(), timeout=1.0)
            return True
        except (OSError, asyncio.TimeoutError, ConnectionError):
            return False


async def manejar_puente_tcp(reader, writer):
    """Lee las respuestas del puente en el canal TCP de conversación."""
    global _conversation_bridge
    if _conversation_bridge is not None and not _conversation_bridge.is_closing():
        writer.close()
        await writer.wait_closed()
        return
    _conversation_bridge = writer
    print("Puente ROS conectado por TCP para conversación", flush=True)
    try:
        while True:
            linea = await reader.readline()
            if not linea:
                break
            if len(linea) > 8192:
                break
            try:
                evento = json.loads(linea.decode("utf-8"))
            except (UnicodeError, json.JSONDecodeError):
                continue
            if not isinstance(evento, dict):
                continue
            if evento.get("type") == "conversation_response":
                recibir_respuesta_ros(evento.get("data"))
            elif evento.get("type") == "conversation_error":
                recibir_error_ros(evento.get("data"))
    except (ConnectionError, OSError, asyncio.IncompleteReadError,
            asyncio.LimitOverrunError, ValueError) as error:
        print(f"Canal TCP del puente ROS cerrado: {error}", flush=True)
    finally:
        if _conversation_bridge is writer:
            _conversation_bridge = None
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass


INTERVALO_REPORTE_ACELEROMETRO = 2.0
INTERVALO_REPORTE_GIROSCOPIO = 2.0
INTERVALO_REPORTE_ORIENTACION = 2.0
INTERVALO_REPORTE_CAMARA = 5.0

ACCIONES_PERMITIDAS = {
    "status",
    "camera_start",
    "camera_stop",
}
MODOS_PERMITIDOS = {"STANDBY", "DEMO", "TELEOP"}
estado_modo = {"value": "STANDBY"}

tableta_activa = None
ordenes_pendientes = {}


async def cambiar_modo(valor):
    if not isinstance(valor, str) or valor.strip().upper() not in MODOS_PERMITIDOS:
        raise ValueError("Modo no válido; usa STANDBY, DEMO o TELEOP")

    nuevo_modo = valor.strip().upper()
    if nuevo_modo == "TELEOP" and tableta_activa is None:
        raise ValueError("La tablet debe estar conectada para activar TELEOP")

    estado_modo["value"] = nuevo_modo
    print("Modo Jaime:", nuevo_modo)
    if tableta_activa is not None:
        try:
            await tableta_activa.send(json.dumps({
                "type": "mode_status", "value": nuevo_modo,
            }))
        except ConnectionClosed:
            if nuevo_modo == "TELEOP":
                estado_modo["value"] = "STANDBY"
            publicar_ros("mode", estado_modo["value"])
            raise ValueError("La tablet se desconectó") from None
    publicar_ros("mode", estado_modo["value"])
    return estado_modo["value"]


async def enviar_ack(websocket, tipo, sensor=None, value=None):
    respuesta = {
        "type": "ack",
        "received_type": tipo,
        "timestamp": int(time.time() * 1000),
    }

    if sensor is not None:
        respuesta["sensor"] = sensor

    if value is not None:
        respuesta["value"] = value

    await websocket.send(json.dumps(respuesta))


async def recibir_mensajes(websocket):
    global tableta_activa

    tableta_activa = websocket
    jaime_panel.conectada(True)
    publicar_ros("connection", True)
    publicar_ros("mode", estado_modo["value"])
    print("Tablet conectada")

    ultimo_reporte_acelerometro = 0.0
    ultimo_reporte_giroscopio = 0.0
    ultimo_reporte_orientacion = 0.0
    ultima_bateria = None

    muestras_acelerometro = 0
    muestras_giroscopio = 0
    muestras_orientacion = 0

    frames_camara = 0
    frames_intervalo = 0
    bytes_jpeg_intervalo = 0
    bytes_ws_intervalo = 0
    inicio_intervalo = time.monotonic()

    try:
        await websocket.send(json.dumps({
            "type": "mode_status", "value": estado_modo["value"],
        }))
        async for mensaje in websocket:
            try:
                data = json.loads(mensaje)
            except json.JSONDecodeError:
                print("Mensaje JSON inválido")
                continue

            if not isinstance(data, dict):
                print("Mensaje JSON inválido")
                continue

            tipo = data.get("type")
            if tipo == "robot_battery_probe":
                programar_bateria_robot(websocket)
                continue
            if tipo in ("conversation_probe", "conversation_turn", "conversation_clear"):
                await recibir_conversacion(websocket, data, publicar_conversacion_tcp)
                continue
            if tipo == "voice_audio":
                respuesta_voz = await transcribir_para_ws(data)
                print ("[Whisper] Respuesta de voz:", respuesta_voz, flush=True)
                if respuesta_voz.get("ok") is True and texto_voz.strip():
                    await websocket.send(json.dumps({
                        "type": "audio_directo",
                        "texto": "Esto es una prueba de audio directo",
                    }, ensure_ascii=False))
                await websocket.send(json.dumps(respuesta_voz, ensure_ascii=False))
                continue
            if tipo == "mode":
                try:
                    modo = await cambiar_modo(data.get("value"))
                    await enviar_ack(websocket, tipo, value=modo)
                except ValueError as error:
                    await websocket.send(json.dumps({
                        "type": "mode_status",
                        "value": estado_modo["value"],
                        "ok": False,
                        "error": str(error),
                    }, ensure_ascii=False))
                continue

            if tipo == "mode_get":
                await websocket.send(json.dumps({
                    "type": "mode_status", "value": estado_modo["value"],
                }))
                continue

            if tipo == "interaction":
                publicar_ros("interaction", data)
                await enviar_ack(websocket, tipo)

                if data.get("event") == "request":
                    respuestas = {
                        "informacion": "Soy Jaime, un prototipo de interacción humano-robot. Puedo escucharte, responder en voz alta, orientarte hacia el laboratorio de robótica y transmitir video en vivo desde la tablet al computador.",
                        "orientacion": "El laboratorio de robótica está en el tercer piso del edificio de Ingeniería Eléctrica, en Beauchef 850.",
                    }
                    texto = respuestas.get(data.get("option"))
                    if texto:
                        await websocket.send(json.dumps({
                            "type": "interaction_response",
                            "text": texto,
                        }, ensure_ascii=False))
                continue		
            if tipo == "command_result":
                publicar_ros("command_result", data)
                identificador = data.get("id")

                respuesta_pendiente = (
                    ordenes_pendientes.pop(identificador, None)
                    if isinstance(identificador, str)
                    else None
                )

                if (
                    respuesta_pendiente is not None
                    and not respuesta_pendiente.done()
                ):
                    respuesta_pendiente.set_result(data)

                continue

            if tipo == "ping":
                respuesta = {
                    "type": "pong",
                    "timestamp": data.get("timestamp"),
                    "server_timestamp": int(time.time() * 1000),
                }

                await websocket.send(json.dumps(respuesta))
                continue

            # Se conserva la vía JPEG por WebSocket para compatibilidad.
            if tipo == "camera_frame":
                imagen_base64 = data.get("data", "")

                if not isinstance(imagen_base64, str):
                    print("Frame de cámara inválido")
                    continue

                if "," in imagen_base64:
                    imagen_base64 = imagen_base64.split(",", 1)[1]

                try:
                    imagen_bytes = base64.b64decode(
                        imagen_base64,
                        validate=True,
                    )

                    with open("latest_frame.jpg", "wb") as archivo:
                        archivo.write(imagen_bytes)

                except (binascii.Error, OSError, ValueError) as error:
                    print("Error procesando frame:", error)
                    continue

                frames_camara += 1
                frames_intervalo += 1
                bytes_jpeg_intervalo += len(imagen_bytes)
                bytes_ws_intervalo += len(mensaje.encode("utf-8"))

                ahora = time.monotonic()
                duracion = ahora - inicio_intervalo

                if duracion >= INTERVALO_REPORTE_CAMARA:
                    print(
                        "\n----- RENDIMIENTO CÁMARA -----\n"
                        f"Frames totales: {frames_camara}\n"
                        f"FPS recibidos: {frames_intervalo / duracion:.2f}\n"
                        "Tamaño promedio JPEG: "
                        f"{bytes_jpeg_intervalo / frames_intervalo / 1024:.1f} KB\n"
                        f"Datos JPEG: "
                        f"{bytes_jpeg_intervalo * 8 / duracion / 1_000_000:.3f} Mbps\n"
                        f"Tráfico WebSocket: "
                        f"{bytes_ws_intervalo * 8 / duracion / 1_000_000:.3f} Mbps\n"
                        "------------------------------\n"
                    )

                    inicio_intervalo = ahora
                    frames_intervalo = 0
                    bytes_jpeg_intervalo = 0
                    bytes_ws_intervalo = 0

                continue

            if tipo == "telemetry":
                sensor = data.get("sensor")
                valores = data.get("data") or {}
                jaime_panel.registrar(sensor, valores)
                publicar_ros("telemetry", {"sensor": sensor, "data": valores})

                if sensor == "battery":
                    try:
                        with open("/tmp/jaime_bateria_ros.json", "w", encoding="utf-8") as salida:
                            json.dump({
                                "level": valores.get("level"),
                                "charging": valores.get("charging"),
                                "timestamp": time.time()
                            }, salida)
                    except (OSError, TypeError) as error:
                        print(f"No se pudo guardar batería para ROS 2: {error}")

                if sensor == "battery":
                    nivel = valores.get("level")
                    cargando = bool(valores.get("charging", False))
                    fuente = valores.get("power_source", "none")

                    estado_bateria = (
                        nivel,
                        cargando,
                        fuente,
                    )

                    if estado_bateria != ultima_bateria:
                        estado_carga = (
                            "cargando" if cargando else "sin cargar"
                        )

                        print(
                            f"Batería | {nivel}% | "
                            f"{estado_carga} | fuente: {fuente}"
                        )

                        ultima_bateria = estado_bateria

                    await enviar_ack(
                        websocket,
                        tipo,
                        sensor=sensor,
                    )
                    continue

                if sensor == "accelerometer":
                    try:
                        x = float(valores.get("x", 0.0))
                        y = float(valores.get("y", 0.0))
                        z = float(valores.get("z", 0.0))

                    except (TypeError, ValueError):
                        print("Datos inválidos del acelerómetro")
                        continue

                    muestras_acelerometro += 1
                    ahora = time.monotonic()

                    if (
                        ahora - ultimo_reporte_acelerometro
                        >= INTERVALO_REPORTE_ACELEROMETRO
                    ):
                        magnitud = math.sqrt(
                            x * x + y * y + z * z
                        )

                        print(
                            "Acelerómetro | "
                            f"X: {x:7.3f} | "
                            f"Y: {y:7.3f} | "
                            f"Z: {z:7.3f} | "
                            f"Magnitud: {magnitud:7.3f} m/s² | "
                            f"Muestras: {muestras_acelerometro}"
                        )

                        ultimo_reporte_acelerometro = ahora

                    await enviar_ack(
                        websocket,
                        tipo,
                        sensor=sensor,
                    )
                    continue

                if sensor == "gyroscope":
                    try:
                        x = float(valores["x"])
                        y = float(valores["y"])
                        z = float(valores["z"])

                    except (KeyError, TypeError, ValueError):
                        print("Datos inválidos del giroscopio")
                        continue

                    muestras_giroscopio += 1
                    ahora = time.monotonic()

                    if (
                        ahora - ultimo_reporte_giroscopio
                        >= INTERVALO_REPORTE_GIROSCOPIO
                    ):
                        print(
                            "Giroscopio | "
                            f"X: {x:7.3f} | "
                            f"Y: {y:7.3f} | "
                            f"Z: {z:7.3f} rad/s | "
                            f"Muestras: {muestras_giroscopio}"
                        )

                        ultimo_reporte_giroscopio = ahora

                    await enviar_ack(
                        websocket,
                        tipo,
                        sensor=sensor,
                    )
                    continue

                if sensor == "orientation":
                    try:
                        azimuth = float(valores["azimuth"])
                        pitch = float(valores["pitch"])
                        roll = float(valores["roll"])

                    except (KeyError, TypeError, ValueError):
                        print("Datos inválidos de orientación")
                        continue

                    muestras_orientacion += 1
                    ahora = time.monotonic()

                    if (
                        ahora - ultimo_reporte_orientacion
                        >= INTERVALO_REPORTE_ORIENTACION
                    ):
                        print(
                            "Orientación | "
                            f"Azimut: {azimuth:6.1f}° | "
                            f"Inclinación: {pitch:6.1f}° | "
                            f"Giro lateral: {roll:6.1f}° | "
                            f"Muestras: {muestras_orientacion}"
                        )

                        ultimo_reporte_orientacion = ahora

                    await enviar_ack(
                        websocket,
                        tipo,
                        sensor=sensor,
                    )
                    continue

                if sensor == "sensor_status":
                    print(
                        "Sensores disponibles | "
                        "Acelerómetro: "
                        f"{bool(valores.get('accelerometer'))} | "
                        "Giroscopio: "
                        f"{bool(valores.get('gyroscope'))} | "
                        "Orientación: "
                        f"{bool(valores.get('orientation'))}"
                    )

                    await enviar_ack(
                        websocket,
                        tipo,
                        sensor=sensor,
                    )
                    continue

                print("Telemetría desconocida:", data)

                await enviar_ack(
                    websocket,
                    tipo,
                    sensor=sensor,
                )
                continue

            print("Mensaje recibido:", data)

            await enviar_ack(
                websocket,
                tipo,
                value=data.get("value"),
            )

    except ConnectionClosed:
        print("Tablet desconectada")

    except Exception as error:
        print("Conexión cerrada:", error)

    finally:
        desconectar_websocket(websocket)
        if tableta_activa is websocket:
            tableta_activa = None
            jaime_panel.conectada(False)
            publicar_ros("connection", False)
            if estado_modo["value"] == "TELEOP":
                estado_modo["value"] = "STANDBY"
                print("Tablet desconectada: modo STANDBY")
                publicar_ros("mode", "STANDBY")

            for futuro in ordenes_pendientes.values():
                if not futuro.done():
                    futuro.set_result(
                        {
                            "ok": False,
                            "error": "La tablet se desconectó",
                        }
                    )


async def manejar_control(reader, writer):
    """Recibe una orden local y espera la respuesta de la tablet."""

    respuesta = {
        "ok": False,
        "error": "Comando inválido",
    }
    identificador = None

    try:
        linea = await asyncio.wait_for(
            reader.readline(),
            timeout=5,
        )

        if len(linea) > 4096:
            raise ValueError("Comando demasiado largo")

        solicitud = json.loads(linea)
        accion = solicitud.get("action")

        if accion == "mode_get":
            respuesta = {"ok": True, "mode": estado_modo["value"]}
            return

        if accion == "mode_set":
            respuesta = {"ok": True, "mode": await cambiar_modo(solicitud.get("value"))}
            return

        if accion not in ACCIONES_PERMITIDAS:
            raise ValueError("Acción no admitida")

        if tableta_activa is None:
            raise ValueError("La tablet no está conectada")

        identificador = uuid.uuid4().hex

        respuesta_pendiente = (
            asyncio.get_running_loop().create_future()
        )

        ordenes_pendientes[identificador] = (
            respuesta_pendiente
        )

        await tableta_activa.send(
            json.dumps(
                {
                    "type": "command",
                    "id": identificador,
                    "action": accion,
                }
            )
        )

        respuesta = await asyncio.wait_for(
            respuesta_pendiente,
            timeout=15,
        )

        print(
            "Respuesta de la tablet al PC:",
            accion,
            respuesta.get("ok"),
        )

    except (
        ValueError,
        json.JSONDecodeError,
        asyncio.TimeoutError,
    ) as error:
        respuesta = {
            "ok": False,
            "error": str(error) or "Tablet sin respuesta",
        }

    except Exception as error:
        respuesta = {
            "ok": False,
            "error": str(error),
        }

    finally:
        if identificador is not None:
            ordenes_pendientes.pop(
                identificador,
                None,
            )

        writer.write(
            (
                json.dumps(
                    respuesta,
                    ensure_ascii=False,
                )
                + "\n"
            ).encode()
        )

        try:
            await writer.drain()

        finally:
            writer.close()
            await writer.wait_closed()


async def main():
    global _conversation_bridge_lock
    loop = asyncio.get_running_loop()
    _conversation_bridge_lock = asyncio.Lock()
    publicar_ros("mode", estado_modo["value"])
    publicar_ros("connection", False)
    conversation_server = await asyncio.start_server(
        manejar_puente_tcp, "127.0.0.1", CONVERSATION_TCP_PORT,
        limit=16384)
    try:
        async with serve(
            recibir_mensajes,
            "0.0.0.0",
            8765,
            max_size=10_000_000,
        ):
            control = await asyncio.start_server(
                manejar_control,
                "127.0.0.1",
                8766,
            )

            print("Servidor WebSocket iniciado")
            print("Esperando conexión en puerto 8765...")
            print("Control local disponible en 127.0.0.1:8766")
            print(f"Canal TCP de conversación disponible en 127.0.0.1:{CONVERSATION_TCP_PORT}")

            async with control, conversation_server:
                runner = await jaime_panel.iniciar()
                try:
                    await loop.create_future()
                finally:
                    await runner.cleanup()
    finally:
        conversation_server.close()
        await conversation_server.wait_closed()


if __name__ == "__main__":
    try:
        asyncio.run(main())

    except KeyboardInterrupt:
        print("\nServidor WebSocket detenido")

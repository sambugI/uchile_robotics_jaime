"""Puente local de Jaime: eventos hacia ROS 2 y solicitudes de modo hacia el PC."""

import json
import math
import queue
import socket
import threading
import time

import rclpy
from geometry_msgs.msg import Vector3
from rclpy.node import Node
from std_msgs.msg import Bool, Int32, String

try:
    from voisis_interfaces.msg import LLMResponse, TextRequest
except ImportError:
    LLMResponse = TextRequest = None


HOST = "127.0.0.1"
PORT = 18767
CONVERSATION_TCP_PORT = 18769
CONTROL_PORT = 8766
MODOS = {"STANDBY", "DEMO", "TELEOP"}


def pedir_modo_al_servidor(modo):
    """Consulta el control local; nunca conecta directamente con la tablet."""
    try:
        with socket.create_connection((HOST, CONTROL_PORT), timeout=3) as conexion:
            conexion.settimeout(3)
            solicitud = json.dumps({"action": "mode_set", "value": modo}) + "\n"
            conexion.sendall(solicitud.encode("utf-8"))
            with conexion.makefile("rb") as entrada:
                linea = entrada.readline(4097)
        if not linea or len(linea) > 4096:
            raise ValueError("Respuesta vacía o demasiado larga del servidor")
        respuesta = json.loads(linea.decode("utf-8"))
        if not isinstance(respuesta, dict) or not isinstance(respuesta.get("ok"), bool):
            raise ValueError("Respuesta inválida del servidor")
        if respuesta["ok"]:
            if respuesta.get("mode") != modo:
                raise ValueError("El servidor confirmó un modo diferente")
            return {"requested": modo, "ok": True, "mode": modo}
        return {"requested": modo, "ok": False,
                "error": str(respuesta.get("error", "El servidor rechazó la solicitud"))}
    except (OSError, UnicodeError, ValueError) as error:
        return {"requested": modo, "ok": False, "error": str(error)}


class JaimeROSBridge(Node):
    def __init__(self):
        super().__init__("jaime_ros_bridge")
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024 * 1024)
        self.sock.bind((HOST, PORT))
        self.sock.setblocking(False)

        self.telemetria = self.create_publisher(String, "/jaime/telemetria", 10)
        self.acelerometro = self.create_publisher(Vector3, "/jaime/acelerometro", 10)
        self.giroscopio = self.create_publisher(Vector3, "/jaime/giroscopio", 10)
        self.orientacion = self.create_publisher(Vector3, "/jaime/orientacion_grados", 10)
        self.sensores = self.create_publisher(String, "/jaime/sensores_disponibles", 10)
        self.cargando = self.create_publisher(Bool, "/jaime/cargando", 10)
        self.fuente_carga = self.create_publisher(String, "/jaime/fuente_carga", 10)
        self.modo = self.create_publisher(String, "/jaime/modo", 10)
        self.interaccion = self.create_publisher(String, "/jaime/interaccion", 10)
        self.resultado = self.create_publisher(String, "/jaime/resultado_comando", 10)
        self.conexion = self.create_publisher(Bool, "/jaime/tablet_conectada", 10)

        self.conversacion = None
        self.conversation_id = None
        self.stop_bp = self.create_publisher(String, "Stop_BP", 10)
        self._conversation_counter = int(time.time())
        self._conversation_lock = threading.Lock()
        self._ros_to_source_conversation = {}
        self.suscripcion_respuesta = None
        if TextRequest is not None and LLMResponse is not None and Int32 is not None:
            self.conversacion = self.create_publisher(TextRequest, "BERT_prompt", 10)
            self.conversation_id = self.create_publisher(Int32, "CurrentConversation", 10)
            self.suscripcion_respuesta = self.create_subscription(
                LLMResponse, "BERT_response", self.recibir_respuesta_conversacion, 10)
            self.get_logger().info(
                "Conversación ROS activa con voisis_interfaces: "
                "/BERT_prompt -> /BERT_response; transporte TCP dedicado")
        else:
            self.conversacion = self.create_publisher(String, "BERT_prompt_raw", 10)
            self.conversation_id = self.create_publisher(Int32, "CurrentConversation", 10)
            self.suscripcion_respuesta = self.create_subscription(
                String, "BERT_response_raw", self.recibir_respuesta_conversacion_string, 10)
            self.get_logger().warning(
                "voisis_interfaces no disponible: usando std_msgs/String con JSON en "
                "/BERT_prompt_raw y /BERT_response_raw.")

        self.publicar_stop_bp("Go")

        self.resultado_modo = self.create_publisher(String, "/jaime/resultado_solicitud_modo", 10)
        self.solicitudes = queue.Queue(maxsize=8)
        self.respuestas = queue.Queue()
        self.fin = threading.Event()
        self.eventos_conversacion_tcp = queue.Queue(maxsize=32)
        self.respuestas_conversacion_tcp = queue.Queue(maxsize=32)
        self.tcp_socket = None
        self.tcp_socket_lock = threading.Lock()
        self.suscripcion_modo = self.create_subscription(
            String, "/jaime/solicitar_modo", self.solicitar_modo, 10)
        self.trabajador = threading.Thread(target=self.atender_solicitudes, daemon=True)
        self.trabajador.start()
        self.trabajador_conversacion = threading.Thread(
            target=self.atender_conversacion_tcp, daemon=True)
        self.trabajador_conversacion.start()

        self.create_timer(0.05, self.procesar)
        self.get_logger().info(f"Puente ROS 2 escuchando en {HOST}:{PORT}; modos por {HOST}:{CONTROL_PORT}")

    def solicitar_modo(self, mensaje):
        modo = mensaje.data.strip().upper()
        if modo not in MODOS:
            self.publicar_resultado_modo({"requested": mensaje.data, "ok": False,
                                         "error": "Usa STANDBY, DEMO o TELEOP"})
            return
        try:
            self.solicitudes.put_nowait(modo)
        except queue.Full:
            self.publicar_resultado_modo({"requested": modo, "ok": False,
                                         "error": "Demasiadas solicitudes pendientes"})

    def atender_solicitudes(self):
        # El socket puede esperar hasta 3 segundos; no bloquea el executor ROS.
        while not self.fin.is_set():
            try:
                modo = self.solicitudes.get(timeout=0.2)
            except queue.Empty:
                continue
            self.respuestas.put(pedir_modo_al_servidor(modo))
            self.solicitudes.task_done()

    def publicar_resultado_modo(self, datos):
        self.resultado_modo.publish(String(data=json.dumps(datos, ensure_ascii=False)))

    @staticmethod
    def vector(datos, campos):
        try:
            valores = [float(datos[campo]) for campo in campos]
        except (KeyError, TypeError, ValueError):
            return None
        if not all(math.isfinite(valor) for valor in valores):
            return None
        return Vector3(x=valores[0], y=valores[1], z=valores[2])

    def procesar(self):
        for _ in range(100):
            try:
                paquete, _ = self.sock.recvfrom(8192)
            except BlockingIOError:
                break
            except OSError as error:
                self.get_logger().error(f"Error leyendo eventos locales: {error}")
                break
            try:
                evento = json.loads(paquete)
                if isinstance(evento, dict):
                    self.publicar(evento)
            except (UnicodeError, json.JSONDecodeError, TypeError, ValueError):
                continue
        for _ in range(20):
            try:
                self.publicar_resultado_modo(self.respuestas.get_nowait())
            except queue.Empty:
                break
        for _ in range(20):
            try:
                datos = self.eventos_conversacion_tcp.get_nowait()
            except queue.Empty:
                break
            self.publicar_solicitud_conversacion(datos)
            self.eventos_conversacion_tcp.task_done()

    def publicar(self, evento):
        tipo = evento.get("type")
        datos = evento.get("data")
        if tipo == "telemetry":
            if not isinstance(datos, dict):
                return
            sensor = datos.get("sensor")
            valores = datos.get("data")
            if not isinstance(valores, dict):
                return
            self.telemetria.publish(String(data=json.dumps(datos, ensure_ascii=False)))

            if sensor == "battery":
                self.cargando.publish(Bool(data=bool(valores.get("charging", False))))
                self.fuente_carga.publish(String(data=str(valores.get("power_source", "none"))))
                # El servicio jaime-ros-bateria publica /jaime/bateria (UInt8).
            elif sensor == "accelerometer":
                vector = self.vector(valores, ("x", "y", "z"))
                if vector is not None:
                    self.acelerometro.publish(vector)
            elif sensor == "gyroscope":
                vector = self.vector(valores, ("x", "y", "z"))
                if vector is not None:
                    self.giroscopio.publish(vector)
            elif sensor == "orientation":
                vector = self.vector(valores, ("azimuth", "pitch", "roll"))
                if vector is not None:
                    self.orientacion.publish(vector)
            elif sensor == "sensor_status":
                self.sensores.publish(String(data=json.dumps(valores, ensure_ascii=False)))

        elif tipo == "mode" and isinstance(datos, str):
            self.modo.publish(String(data=datos))
        elif tipo == "interaction" and isinstance(datos, dict):
            self.interaccion.publish(String(data=json.dumps(datos, ensure_ascii=False)))
        elif tipo == "command_result" and isinstance(datos, dict):
            self.resultado.publish(String(data=json.dumps(datos, ensure_ascii=False)))
        elif tipo == "connection" and isinstance(datos, bool):
            self.conexion.publish(Bool(data=datos))

    def publicar_solicitud_conversacion(self, datos):
        if not isinstance(datos, dict) or self.conversacion is None:
            return
        texto = datos.get("texto")
        conversation_id = datos.get("conversation_id")
        if (not isinstance(texto, str) or not texto.strip()
                or isinstance(conversation_id, bool)
                or not isinstance(conversation_id, int)
                or not 0 <= conversation_id <= 2_147_483_647):
            self.encolar_error_conversacion(conversation_id, "Solicitud de conversación inválida.")
            return
        with self._conversation_lock:
            if self._conversation_counter >= 2_147_483_647:
                self.encolar_error_conversacion(conversation_id, "Se agotaron los identificadores de conversación.")
                return
            self._conversation_counter += 1
            source_conversation_id = conversation_id
            conversation_id = self._conversation_counter
            self._ros_to_source_conversation[conversation_id] = source_conversation_id

        self.publicar_stop_bp("Go")
        actual = Int32()
        actual.data = conversation_id
        self.conversation_id.publish(actual)
        if TextRequest is not None and LLMResponse is not None:
            solicitud = TextRequest()
            solicitud.conversation_id = conversation_id
            solicitud.text = texto
        else:
            solicitud = String(data=json.dumps({
                "conversation_id": conversation_id,
                "text": texto,
            }, ensure_ascii=False))
        self.conversacion.publish(solicitud)

    def encolar_error_conversacion(self, conversation_id, error):
        if (isinstance(conversation_id, bool) or not isinstance(conversation_id, int)
                or not 0 <= conversation_id <= 2_147_483_647):
            return
        self.encolar_respuesta_tcp({
            "type": "conversation_error",
            "data": {"conversation_id": conversation_id, "error": error},
        })

    def recibir_respuesta_conversacion(self, mensaje):
        """Encola el texto ROS para enviarlo por el canal TCP persistente."""
        self.publicar_stop_bp("Stop")
        conversation_id = self._id_conversacion_origen(int(mensaje.conversation_id))
        self.encolar_respuesta_tcp({
            "type": "conversation_response",
            "data": {
                "conversation_id": conversation_id,
                "texto": str(mensaje.response),
            },
        })

    def recibir_respuesta_conversacion_string(self, mensaje):
        try:
            datos = json.loads(mensaje.data)
            conversation_id = datos["conversation_id"]
            respuesta = datos["response"]
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            self.get_logger().warning("Respuesta String inválida en /BERT_response.")
            return
        if (isinstance(conversation_id, bool) or not isinstance(conversation_id, int)
                or not isinstance(respuesta, str)):
            self.get_logger().warning("Respuesta String inválida en /BERT_response.")
            return
        self.publicar_stop_bp("Stop")
        source_conversation_id = self._id_conversacion_origen(conversation_id)
        self.encolar_respuesta_tcp({
            "type": "conversation_response",
            "data": {"conversation_id": source_conversation_id, "texto": str(respuesta)},
        })

    def _id_conversacion_origen(self, conversation_id):
        with self._conversation_lock:
            return self._ros_to_source_conversation.get(conversation_id, conversation_id)

    def publicar_stop_bp(self, estado):
        """Controla si BERT acepta el siguiente prompt de conversación."""
        self.stop_bp.publish(String(data=estado))

    def encolar_respuesta_tcp(self, evento):
        try:
            self.respuestas_conversacion_tcp.put_nowait(evento)
        except queue.Full:
            self.get_logger().warning("Cola TCP de respuestas conversacionales llena.")

    def atender_conversacion_tcp(self):
        """Conecta con WebSocket y transporta JSON delimitado por líneas."""
        while not self.fin.is_set():
            conexion = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            conexion.settimeout(1.0)
            try:
                conexion.connect((HOST, CONVERSATION_TCP_PORT))
                conexion.settimeout(0.2)
                with self.tcp_socket_lock:
                    self.tcp_socket = conexion
                self.get_logger().info(
                    f"Canal TCP de conversación conectado a {HOST}:{CONVERSATION_TCP_PORT}.")
                buffer = b""
                while not self.fin.is_set():
                    for _ in range(20):
                        try:
                            evento = self.respuestas_conversacion_tcp.get_nowait()
                        except queue.Empty:
                            break
                        linea = json.dumps(evento, ensure_ascii=False).encode("utf-8") + b"\n"
                        conexion.sendall(linea)
                        self.respuestas_conversacion_tcp.task_done()
                    try:
                        bloque = conexion.recv(8192)
                    except socket.timeout:
                        continue
                    if not bloque:
                        break
                    buffer += bloque
                    if len(buffer) > 16384 and b"\n" not in buffer:
                        raise ValueError("Mensaje TCP de conversación demasiado largo.")
                    while b"\n" in buffer:
                        linea, buffer = buffer.split(b"\n", 1)
                        if not linea or len(linea) > 8192:
                            continue
                        try:
                            evento = json.loads(linea.decode("utf-8"))
                            if (isinstance(evento, dict)
                                    and evento.get("type") == "conversation_turn"
                                    and isinstance(evento.get("data"), dict)):
                                self.eventos_conversacion_tcp.put_nowait(evento["data"])
                        except (UnicodeError, json.JSONDecodeError, queue.Full):
                            continue
            except (OSError, ValueError) as error:
                if not self.fin.is_set():
                    self.get_logger().debug(f"Canal TCP de conversación desconectado: {error}")
            finally:
                with self.tcp_socket_lock:
                    if self.tcp_socket is conexion:
                        self.tcp_socket = None
                try:
                    conexion.close()
                except OSError:
                    pass
            self.fin.wait(1.0)

    def destroy_node(self):
        self.fin.set()
        self.trabajador.join(timeout=0.5)
        self.trabajador_conversacion.join(timeout=1.5)
        self.sock.close()
        with self.tcp_socket_lock:
            if self.tcp_socket is not None:
                try:
                    self.tcp_socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                self.tcp_socket.close()
        return super().destroy_node()


def main():
    rclpy.init()
    nodo = JaimeROSBridge()
    try:
        rclpy.spin(nodo)
    except KeyboardInterrupt:
        pass
    finally:
        nodo.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()

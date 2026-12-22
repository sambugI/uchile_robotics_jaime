"""Nodo de eco para probar el puente de conversación con la tablet."""

import json

import rclpy
from rclpy.node import Node
from std_msgs.msg import String

try:
    from voisis_interfaces.msg import LLMResponse, TextRequest
except ImportError:
    LLMResponse = TextRequest = None


MENSAJE_PRUEBA = "mensaje de prueba existosa, devolviendo auidio"


class NodoPruebaConversacion(Node):
    def __init__(self):
        super().__init__("jaime_nodo_prueba_conversacion")
        if TextRequest is not None and LLMResponse is not None:
            self.publicador = self.create_publisher(LLMResponse, "BERT_response", 10)
            self.suscripcion = self.create_subscription(
                TextRequest, "BERT_prompt", self.recibir_prompt, 10)
            self.get_logger().info(
                "Nodo de prueba listo con voisis_interfaces: "
                "escucha /BERT_prompt y publica /BERT_response.")
        else:
            self.publicador = self.create_publisher(String, "BERT_response", 10)
            self.suscripcion = self.create_subscription(
                String, "BERT_prompt", self.recibir_prompt_string, 10)
            self.get_logger().warning(
                "voisis_interfaces no disponible; usando std_msgs/String con JSON.")

    def recibir_prompt(self, mensaje):
        self.get_logger().info(
            f"Prompt recibido correctamente (conversation_id={mensaje.conversation_id}): "
            f"{mensaje.text}")
        respuesta = LLMResponse()
        respuesta.conversation_id = mensaje.conversation_id
        respuesta.response = MENSAJE_PRUEBA
        self.publicador.publish(respuesta)
        self.get_logger().info(f"Respuesta de prueba publicada: {MENSAJE_PRUEBA}")

    def recibir_prompt_string(self, mensaje):
        try:
            solicitud = json.loads(mensaje.data)
            conversation_id = solicitud["conversation_id"]
            texto = solicitud["text"]
            if (isinstance(conversation_id, bool) or not isinstance(conversation_id, int)
                    or not isinstance(texto, str)):
                raise ValueError("Campos de solicitud inválidos")
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
            self.get_logger().error(f"Prompt String inválido: {error}")
            return

        self.get_logger().info(
            f"Prompt recibido correctamente (conversation_id={conversation_id}): {texto}")
        respuesta = String(data=json.dumps({
            "conversation_id": conversation_id,
            "response": MENSAJE_PRUEBA,
        }, ensure_ascii=False))
        self.publicador.publish(respuesta)
        self.get_logger().info(f"Respuesta de prueba publicada: {MENSAJE_PRUEBA}")


def main(args=None):
    rclpy.init(args=args)
    nodo = NodoPruebaConversacion()
    try:
        rclpy.spin(nodo)
    except KeyboardInterrupt:
        pass
    finally:
        nodo.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()

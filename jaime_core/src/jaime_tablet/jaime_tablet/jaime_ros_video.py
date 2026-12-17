"""Publica el JPEG reciente del visor WebRTC como imagen comprimida ROS 2.

No decodifica ni vuelve a comprimir el video. El receptor WebRTC existente
mantiene su endpoint GET /frame.jpg y rechaza imágenes mayores de 3 segundos.
"""
import os
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

import rclpy
from rclpy.duration import Duration
from rclpy.node import Node
from sensor_msgs.msg import CompressedImage


URL = os.environ.get("JAIME_FRAME_URL", "http://127.0.0.1:8080/frame.jpg")
MAX_BYTES = 2_000_000
MAX_AGE_MS = 750


class JaimeVideoROS(Node):
    def __init__(self):
        super().__init__("jaime_ros_video")
        self.publicador = self.create_publisher(
            CompressedImage, "/jaime/camara/compressed", 2
        )
        self.create_timer(0.2, self.publicar)  # Hasta 5 Hz, sin tocar WebRTC.
        self.get_logger().info("Esperando cuadros JPEG del receptor WebRTC")

    def publicar(self):
        if self.publicador.get_subscription_count() == 0:
            return
        try:
            with urlopen(URL, timeout=0.25) as respuesta:
                if respuesta.headers.get_content_type() != "image/jpeg":
                    return
                edad = int(respuesta.headers.get("X-Frame-Age-Ms", "0"))
                if not 0 <= edad <= MAX_AGE_MS:
                    return
                jpeg = respuesta.read(MAX_BYTES + 1)
        except (HTTPError, URLError, OSError, ValueError, TimeoutError):
            # El receptor devuelve 503 cuando no hay tablet; eso es normal.
            return

        if not (4 <= len(jpeg) <= MAX_BYTES) or (
            jpeg[:2] != b"\xff\xd8" or jpeg[-2:] != b"\xff\xd9"
        ):
            return

        mensaje = CompressedImage()
        mensaje.header.stamp = (
            self.get_clock().now()
            - Duration(nanoseconds=edad * 1_000_000)
        ).to_msg()
        mensaje.header.frame_id = "jaime_tablet_camera"
        mensaje.format = "jpeg"
        mensaje.data = jpeg
        self.publicador.publish(mensaje)


def main():
    rclpy.init()
    nodo = JaimeVideoROS()
    try:
        rclpy.spin(nodo)
    except KeyboardInterrupt:
        pass
    finally:
        nodo.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()

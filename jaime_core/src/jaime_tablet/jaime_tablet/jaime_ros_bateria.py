import json
import time
from pathlib import Path

import rclpy
from rclpy.node import Node
from std_msgs.msg import UInt8


class JaimeBateria(Node):
    def __init__(self):
        super().__init__("jaime_bateria")
        self.archivo = Path("/tmp/jaime_bateria_ros.json")
        self.publicador = self.create_publisher(UInt8, "/jaime/bateria", 10)
        self.create_timer(1.0, self.publicar)

    def publicar(self):
        try:
            datos = json.loads(self.archivo.read_text(encoding="utf-8"))
            nivel = int(datos["level"])
            antiguedad = time.time() - float(datos["timestamp"])
        except (OSError, ValueError, TypeError, KeyError):
            return

        if 0 <= nivel <= 100 and 0 <= antiguedad <= 30:
            self.publicador.publish(UInt8(data=nivel))


def main():
    rclpy.init()
    nodo = JaimeBateria()
    try:
        rclpy.spin(nodo)
    except KeyboardInterrupt:
        pass
    finally:
        nodo.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()

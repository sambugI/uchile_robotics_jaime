#!/usr/bin/env python3

import rclpy
from rclpy.node import Node

from geometry_msgs.msg import Point
from std_msgs.msg import Bool
from yolo_msgs.msg import DetectionArray


class PersonDetector(Node):

    def __init__(self):
        super().__init__('person_detector')

        # Resolución de la cámara
        self.image_width = 1000
        self.image_height = 750

        # Suscriptor de detecciones YOLO
        self.detection_sub = self.create_subscription(
            DetectionArray,
            '/yolo/cam0/detections',
            self.detection_callback,
            10
        )

        # Publicadores
        self.position_pub = self.create_publisher(
            Point,
            '/person_position',
            10
        )

        self.detected_pub = self.create_publisher(
            Bool,
            '/person_detected',
            10
        )

        self.get_logger().info('Person detector ready.')

    def detection_callback(self, msg):

        # Filtrar únicamente las detecciones de personas
        persons = [
            detection
            for detection in msg.detections
            if detection.class_name == 'person'
        ]

        # Si no se detectan personas
        if not persons:
            detected_msg = Bool()
            detected_msg.data = False
            self.detected_pub.publish(detected_msg)
            return

        # Seleccionar la persona con el bounding box de mayor área
        person = max(
            persons,
            key=lambda detection:
                detection.bbox.size.x * detection.bbox.size.y
        )

        # Obtener centro y dimensiones del bounding box
        bbox = person.bbox

        center_x = bbox.center.position.x
        center_y = bbox.center.position.y

        width = bbox.size.x
        height = bbox.size.y

        # Punto objetivo: 3/4 de la altura desde la parte superior
        target_x = center_x
        target_y = center_y + height / 4.0

        print ("Target de x:", center_x)
        print ("Centro actual x:", self.image_width / 2.0)
        print ("Target de y:", target_y)
        print ("Centro actual y:", self.image_height / 2.0)

        # Calcular errores respecto al centro de la imagen
        error_x = - (target_x - self.image_width / 2.0)
        error_y = -(target_y - self.image_height / 2.0)
        print ("Error de x:", error_x)
        print ("Error de y:", error_y)

        # Área del bounding box
        person_area = width * height

        # Publicar posición y tamaño de la persona
        position_msg = Point()
        position_msg.x = float(error_x)
        position_msg.y = float(error_y)
        position_msg.z = float(person_area)

        self.position_pub.publish(position_msg)

        # Indicar que se detectó una persona
        detected_msg = Bool()
        detected_msg.data = True
        self.detected_pub.publish(detected_msg)


def main(args=None):

    rclpy.init(args=args)

    node = PersonDetector()

    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()

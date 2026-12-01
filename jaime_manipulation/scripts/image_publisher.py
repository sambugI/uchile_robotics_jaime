#!/usr/bin/env python3

import cv2
import os

import rclpy
from rclpy.node import Node

from sensor_msgs.msg import Image
from cv_bridge import CvBridge


class ImagePublisher(Node):

    def __init__(self):

        super().__init__("image_publisher")

        self.bridge = CvBridge()

        # ---------------------------------------
        # Cargar imagen
        # ---------------------------------------

        SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

        image_path = os.path.join(
            SCRIPT_DIR,
            "test2.png"
        )

        if not os.path.isfile(image_path):
            raise FileNotFoundError(
                f"No se encontró la imagen: {image_path}"
            )

        self.image = cv2.imread(image_path)

        if self.image is None:
            raise RuntimeError(
                f"No se pudo cargar la imagen: {image_path}"
            )

        # ---------------------------------------
        # Publisher
        # ---------------------------------------

        self.image_pub = self.create_publisher(
            Image,
            "/image_raw",
            10
        )

        # Timer de publicación
        self.timer = self.create_timer(
            0.1,
            self.publish_image
        )

        self.get_logger().info(
            f"Image publisher ready: {image_path}"
        )

    def publish_image(self):

        # Convertir imagen OpenCV a ROS
        msg = self.bridge.cv2_to_imgmsg(
            self.image,
            encoding="bgr8"
        )

        self.image_pub.publish(msg)


def main():

    rclpy.init()

    node = ImagePublisher()

    try:
        rclpy.spin(node)

    except KeyboardInterrupt:
        pass

    finally:
        node.destroy_node()

        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
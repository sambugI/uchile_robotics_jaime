#!/usr/bin/env python3

import cv2
import os
import sys
import numpy as np

import rclpy
from rclpy.node import Node

from sensor_msgs.msg import Image
from std_msgs.msg import Bool
from cv_bridge import CvBridge
from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import Point


class PersonDetector(Node):

    def __init__(self):

        super().__init__("person_detector")

        self.bridge = CvBridge()

        PACKAGE_SHARE_DIR = get_package_share_directory(
            'jaime_manipulation'
        )

        MODELS_DIR = os.path.join(
            PACKAGE_SHARE_DIR,
            'models'
        )

        sys.path.insert(0, MODELS_DIR)

        from mp_persondet import MPPersonDet

        model_path = os.path.join(
            MODELS_DIR,
            "person_detection_mediapipe_2023mar.onnx"
        )

        if not os.path.isfile(model_path):
            raise FileNotFoundError(
                f"No se encontró el modelo: {model_path}"
            )

        self.detector = MPPersonDet(
            modelPath=model_path,
            nmsThreshold=0.3,
            scoreThreshold=0.5,
            topK=5
        )

        # Publishers
        self.detected_pub = self.create_publisher(
            Bool,
            "/person_detected",
            10
        )

        self.person_pub = self.create_publisher(
            Point,
            "/person_position",
            10
        )

        # Subscriber
        self.create_subscription(
            Image,
            "/image_raw",
            self.image_callback,
            10
        )

        self.get_logger().info("Person detector ready.")

    def image_callback(self, msg):

        image = self.bridge.imgmsg_to_cv2(
            msg,
            desired_encoding="bgr8"
        )

        image_h, image_w = image.shape[:2]

        # Person detection
        persons = self.detector.infer(image)

        if persons is None or len(persons) == 0:

            self.detected_pub.publish(
                Bool(data=False)
            )

            return

        # Select the person with the largest bounding box
        person = max(
            persons,
            key=lambda p: (
                (p[2] - p[0]) *
                (p[3] - p[1])
            )
        )

        # Extract landmarks
        person_landmarks = (
            person[4:-1]
            .reshape(4, 2)
            .astype(np.float32)
        )

        hip_point = person_landmarks[0]
        full_body = person_landmarks[1]
        shoulder_point = person_landmarks[2]
        upper_body = person_landmarks[3]

        # Person position based on shoulder center
        cx = float(shoulder_point[0])
        cy = float(shoulder_point[1])

        # Normalize position relative to image center
        error_x = (cx - image_w / 2) / (image_w / 2)
        error_y = (cy - image_h / 2) / (image_h / 2)

        # Relative person size based on upper body landmarks
        size = (
            np.linalg.norm(shoulder_point - upper_body)
            / image_h
        )

        # Publish person position
        pose = Point(
            x=float(error_x),
            y=float(error_y),
            z=float(size)
        )

        self.person_pub.publish(pose)

        self.detected_pub.publish(
            Bool(data=True)
        )

        self.get_logger().info(
            f"Persona detectada | "
            f"Score: {person[12]:.3f} | "
            f"Shoulders: ({cx:.1f}, {cy:.1f}) | "
            f"Error X: {error_x:.3f} | "
            f"Error Y: {error_y:.3f} | "
            f"Size: {size:.3f}"
        )


def main():

    rclpy.init()

    node = PersonDetector()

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
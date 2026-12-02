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

        #################################################
        # Publishers
        #################################################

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

        #################################################
        # Subscriber
        #################################################

        self.create_subscription(
            Image,
            "/image_raw",
            self.image_callback,
            10
        )

        #################################################
        # OpenCV
        #################################################

        self.window_name = "MP-PersonDet - Person Detection"

        cv2.namedWindow(
            self.window_name,
            cv2.WINDOW_NORMAL
        )

        self.get_logger().info("Person detector ready.")

    #################################################
    # Visualización de detecciones
    #################################################

    def visualize(self, image, persons):

        output = image.copy()

        for person in persons:

            score = person[12]

            # Bounding box
            x1, y1, x2, y2 = person[:4].astype(np.int32)

            # Keypoints
            landmarks = (
                person[4:-1]
                .reshape(4, 2)
                .astype(np.int32)
            )

            hip_point = tuple(landmarks[0])
            full_body = tuple(landmarks[1])
            shoulder_point = tuple(landmarks[2])
            upper_body = tuple(landmarks[3])

            #################################################
            # Bounding box
            #################################################

            cv2.rectangle(
                output,
                (x1, y1),
                (x2, y2),
                (0, 255, 0),
                2
            )

            #################################################
            # Full body circle
            #################################################

            radius = int(
                np.linalg.norm(
                    landmarks[0] - landmarks[1]
                )
            )

            cv2.circle(
                output,
                hip_point,
                radius,
                (255, 0, 0),
                2
            )

            #################################################
            # Upper body circle
            #################################################

            radius = int(
                np.linalg.norm(
                    landmarks[2] - landmarks[3]
                )
            )

            cv2.circle(
                output,
                shoulder_point,
                radius,
                (0, 255, 255),
                2
            )

            #################################################
            # Keypoints
            #################################################

            for point in landmarks:

                cv2.circle(
                    output,
                    tuple(point),
                    4,
                    (0, 0, 255),
                    -1
                )

            #################################################
            # Shoulder center
            #################################################

            cv2.circle(
                output,
                shoulder_point,
                6,
                (0, 255, 0),
                -1
            )

            #################################################
            # Detection score
            #################################################

            cv2.putText(
                output,
                f"Score: {score:.3f}",
                (x1, max(y1 - 10, 20)),
                cv2.FONT_HERSHEY_DUPLEX,
                0.5,
                (0, 255, 0),
                1
            )

        #################################################
        # Legend
        #################################################

        cv2.putText(
            output,
            "Yellow: Upper body",
            (10, 25),
            cv2.FONT_HERSHEY_DUPLEX,
            0.5,
            (0, 255, 255),
            1
        )

        cv2.putText(
            output,
            "Blue: Full body",
            (10, 45),
            cv2.FONT_HERSHEY_DUPLEX,
            0.5,
            (255, 0, 0),
            1
        )

        cv2.putText(
            output,
            "Red: Keypoints",
            (10, 65),
            cv2.FONT_HERSHEY_DUPLEX,
            0.5,
            (0, 0, 255),
            1
        )

        cv2.putText(
            output,
            "Green: Shoulder center",
            (10, 85),
            cv2.FONT_HERSHEY_DUPLEX,
            0.5,
            (0, 255, 0),
            1
        )

        return output

    #################################################
    # Image callback
    #################################################

    def image_callback(self, msg):

        image = self.bridge.imgmsg_to_cv2(
            msg,
            desired_encoding="bgr8"
        )

        image_h, image_w = image.shape[:2]

        #################################################
        # Person detection
        #################################################

        persons = self.detector.infer(image)

        if persons is None or len(persons) == 0:

            self.detected_pub.publish(
                Bool(data=False)
            )

            # Mostrar imagen sin detecciones
            cv2.imshow(
                self.window_name,
                image
            )

            cv2.waitKey(1)

            return

        #################################################
        # Select person with largest bounding box
        #################################################

        person = max(
            persons,
            key=lambda p: (
                (p[2] - p[0]) *
                (p[3] - p[1])
            )
        )

        #################################################
        # Extract landmarks
        #################################################

        person_landmarks = (
            person[4:-1]
            .reshape(4, 2)
            .astype(np.float32)
        )

        hip_point = person_landmarks[0]
        full_body = person_landmarks[1]
        shoulder_point = person_landmarks[2]
        upper_body = person_landmarks[3]

        #################################################
        # Person position based on shoulder center
        #################################################

        cx = float(shoulder_point[0])
        cy = float(shoulder_point[1])

        error_x = (cx - image_w / 2) / (image_w / 2)
        error_y = (cy - image_h / 2) / (image_h / 2)

        size = (
            np.linalg.norm(
                shoulder_point - upper_body
            ) / image_h
        )

        #################################################
        # Publish person position
        #################################################

        pose = Point(
            x=float(error_x),
            y=float(error_y),
            z=float(size)
        )

        self.person_pub.publish(pose)

        self.detected_pub.publish(
            Bool(data=True)
        )

        #################################################
        # Visualization
        #################################################

        output = self.visualize(
            image,
            persons
        )

        cv2.imshow(
            self.window_name,
            output
        )

        cv2.waitKey(1)

        #################################################
        # Log
        #################################################

        self.get_logger().info(
            f"Persona detectada | "
            f"Score: {person[12]:.3f} | "
            f"Shoulders: ({cx:.1f}, {cy:.1f}) | "
            f"Error X: {error_x:.3f} | "
            f"Error Y: {error_y:.3f} | "
            f"Size: {size:.3f}"
        )

    #################################################
    # Shutdown
    #################################################

    def destroy_node(self):

        cv2.destroyAllWindows()

        super().destroy_node()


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

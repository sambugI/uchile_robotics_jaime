#!/usr/bin/env python3

import rclpy
from rclpy.node import Node

from geometry_msgs.msg import Point
from std_msgs.msg import Bool, Float64MultiArray


# Por ahora, solo hay tablet.

class PersonFollower(Node):

    def __init__(self):

        super().__init__("person_follower")

        #################################################
        # Estado de la persona
        #################################################

        self.person_detected = False

        self.error_x = 0.0
        self.error_y = 0.0
        self.person_size = 0.0

        #################################################
        # Control de activación
        #################################################

        self.tracking_enabled = True

        #################################################
        # Parámetros controlador P - Cuello
        #################################################

        self.kp = 0.5

        # Saturación de velocidad
        self.max_velocity = 0.5

        # Tolerancia para considerar centrada a la persona
        self.tolerance_y = 0.03

        #################################################
        # Suscripciones
        #################################################

        self.person_position_sub = self.create_subscription(
            Point,
            "/person_position",
            self.person_position_callback,
            10
        )

        self.person_detected_sub = self.create_subscription(
            Bool,
            "/person_detected",
            self.person_detected_callback,
            10
        )

        #################################################
        # Publicación de velocidades del cuello
        #################################################

        self.goal_vel_pub = self.create_publisher(
            Float64MultiArray,
            "/goal_vel",
            100
        )

        #################################################
        # Timer controlador
        #################################################

        self.control_timer = self.create_timer(
            0.01,
            self.control_loop
        )

        self.get_logger().info(
            "Person follower ready - P Neck Control"
        )

    #################################################
    # Recepción posición de la persona
    #################################################

    def person_position_callback(self, msg):

        self.error_x = msg.x
        self.error_y = msg.y
        self.person_size = msg.z

    #################################################
    # Recepción detección de persona
    #################################################

    def person_detected_callback(self, msg):

        self.person_detected = msg.data

    #################################################
    # Loop principal controlador
    #################################################

    def control_loop(self):

        if not self.tracking_enabled:

            self.publish_stop()
            return

        if not self.person_detected:

            self.publish_stop()
            return

        self.compute_p_control()

    #################################################
    # Controlador proporcional del cuello
    #################################################

    def compute_p_control(self):

        #################################################
        # Error vertical
        #################################################

        error_y = self.error_y 

        #################################################
        # Zona de tolerancia
        #################################################

        if abs(error_y) < self.tolerance_y:

            self.publish_stop()
            return

        #################################################
        # Control proporcional
        #################################################

        control_y = self.kp * error_y

        #################################################
        # Saturación
        #################################################

        control_y = max(
            min(control_y, self.max_velocity),
            -self.max_velocity
        )

        #################################################
        # Publicación goal_vel
        #################################################

        msg = Float64MultiArray()

        msg.data = [
            0.0,
            0.0,
            float(control_y)
        ]

        self.goal_vel_pub.publish(msg)

        self.get_logger().info(
            f"P Neck | Error Y: {error_y:.4f} | "
            f"Control Y: {control_y:.4f}"
        )

    #################################################
    # Detener cuello
    #################################################

    def publish_stop(self):

        msg = Float64MultiArray()

        msg.data = [
            0.0,
            0.0,
            0.0
        ]

        self.goal_vel_pub.publish(msg)

    #################################################
    # Shutdown
    #################################################

    def destroy_node(self):

        if rclpy.ok():
            self.publish_stop()

        super().destroy_node()


def main():

    rclpy.init()

    node = PersonFollower()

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

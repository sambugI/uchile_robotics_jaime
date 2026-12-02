import json
import urllib.request

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import BatteryState
from jaime_battery.jbd_translator import BMS

PANEL_URL = "http://127.0.0.1:8767/api/robot_battery"

class JaimeBattery(Node):
    def __init__(self):
        super().__init__("jaime_battery_node")
        self.bms = BMS()
        self.datos_bms = {"present": False}

        self.pub = self.create_publisher(BatteryState, "battery_status", 10)
        self.timer = self.create_timer(1.0, self.publicador)

        self.panel_timer = self.create_timer(2.0, self.enviar_al_panel)
        self.get_logger().info("Monitoreando batería BMS y enviando al panel (:8767)...")

    def publicador(self):
        if not self.bms.read():
            self.get_logger().warning("Trama inválida o timeout leyendo el BMS")
            return
        
        self.bms.write()
        
        voltaje = float(self.bms.voltage)
        corriente = float(self.bms.current)
        porcentaje = float(self.bms.percentage)
        cargando = corriente > 0.0

        msg = BatteryState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = "battery_link"
        msg.power_supply_technology = BatteryState.POWER_SUPPLY_TECHNOLOGY_LION

        msg.voltage = float(self.bms.voltage)
        msg.current = float(self.bms.current)
        msg.temperature = float(self.bms.temp)
        msg.capacity = float(self.bms.residual_capacity)
        msg.design_capacity = float(self.bms.total_capacity)
        msg.percentage = float(self.bms.percentage) / 100.0 
        msg.present = True

        if cargando:
            msg.power_supply_status = BatteryState.POWER_SUPPLY_STATUS_CHARGING
        else:
            msg.power_supply_status = BatteryState.POWER_SUPPLY_STATUS_DISCHARGING

        self.pub.publish(msg)

        self.datos_bms = {
            "present": True,
            "voltage": round(voltaje, 2),
            "current": round(corriente, 2),
            "temperature": round(float(self.bms.temp), 1),
            "percentage": round(porcentaje, 1),
            "charging": cargando,
        }


    def enviar_al_panel(self):
        if not self.datos_bms.get("present"):
            return

        # IMPORTANTE: Ajusta la clave "main" (ej. "bms", "battery", "jaime") según lo que lea jaime_panel.py
        payload = json.dumps({"bms": self.datos_bms}).encode("utf-8")
        req = urllib.request.Request(
            PANEL_URL,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=0.2):
                pass
        except Exception:
            # Si jaime_panel.py aún no está levantado, evita que el nodo falle
            pass

def main(args=None):
    rclpy.init(args=args)
    node = JaimeBattery()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        if node.bms.port and node.bms.port.is_open:
            node.bms.port.close()
        node.destroy_node()
        rclpy.shutdown()

if __name__ == "__main__":
    main()
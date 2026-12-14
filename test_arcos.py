import serial
import time

PORT = "/dev/ttyUSB0"
BAUDRATE = 9600

sync_packets = [
    bytes([250, 251, 3, 0, 0, 0]),
    bytes([250, 251, 3, 1, 0, 1]),
    bytes([250, 251, 3, 2, 0, 2])
]

try:
    ser = serial.Serial(
        PORT,
        BAUDRATE,
        bytesize=serial.EIGHTBITS,
        parity=serial.PARITY_NONE,
        stopbits=serial.STOPBITS_ONE,
        timeout=2
    )

    print(f"Puerto abierto: {PORT}")

    for i, packet in enumerate(sync_packets):
        ser.reset_input_buffer()

        print(f"\nEnviando SYNC{i}: {packet.hex(' ')}")

        ser.write(packet)
        ser.flush()

        response = ser.read(len(packet))

        print(f"Respuesta: {response.hex(' ')}")

        if response != packet:
            print("ERROR: No se recibió el eco esperado.")
            break

        print(f"SYNC{i} correcto")

        time.sleep(0.1)

    if response == sync_packets[-1]:
        time.sleep(0.5)

        # Leer identificación del robot
        identification = ser.read(100)

        print("\nIdentificación recibida:")
        print(repr(identification))

    ser.close()

except Exception as e:
    print(f"Error: {e}")

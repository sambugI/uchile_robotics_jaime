import argparse
import asyncio
import json

ACCIONES = {
    "status": "status",
    "start": "camera_start",
    "stop": "camera_stop",
}


async def enviar_orden(accion):
    lector, escritor = await asyncio.open_connection("127.0.0.1", 8766)

    try:
        mensaje = json.dumps({"action": accion}) + "\n"
        escritor.write(mensaje.encode("utf-8"))
        await escritor.drain()

        respuesta = await asyncio.wait_for(lector.readline(), timeout=18)
        if not respuesta:
            raise RuntimeError("El servidor cerró la conexión sin responder")

        resultado = json.loads(respuesta)
        print(json.dumps(resultado, indent=2, ensure_ascii=False))
        return 0 if resultado.get("ok") else 1

    finally:
        escritor.close()
        await escritor.wait_closed()


def main():
    parser = argparse.ArgumentParser(description="Control de Jaime desde el PC")
    parser.add_argument("accion", choices=ACCIONES)
    argumentos = parser.parse_args()

    try:
        return asyncio.run(enviar_orden(ACCIONES[argumentos.accion]))
    except (OSError, TimeoutError, RuntimeError) as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())

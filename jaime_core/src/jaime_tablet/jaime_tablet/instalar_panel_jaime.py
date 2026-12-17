"""Agrega el panel al servidor actual, dejando respaldo."""

from pathlib import Path

archivo = Path.home() / "jaime_comms/websocket_server.py"
original_bytes = archivo.read_bytes()
original = original_bytes.decode("utf-8").replace("\r\n", "\n")

if "import jaime_panel" in original:
    raise SystemExit("El panel ya está instalado; no se modificó el servidor.")


def cambiar(antes, despues):
    global original
    cantidad = original.count(antes)
    if cantidad != 1:
        raise SystemExit(
            f"No se modificó el servidor: ancla encontrada {cantidad} veces: {antes!r}"
        )
    original = original.replace(antes, despues, 1)


cambiar(
    "from websockets.exceptions import ConnectionClosed\n",
    "from websockets.exceptions import ConnectionClosed\n\nimport jaime_panel\n",
)
cambiar(
    "    tableta_activa = websocket\n",
    "    tableta_activa = websocket\n    jaime_panel.conectada(True)\n",
)
cambiar(
    '                valores = data.get("data") or {}\n',
    '                valores = data.get("data") or {}\n'
    '                jaime_panel.registrar(sensor, valores)\n',
)
cambiar(
    "            tableta_activa = None\n",
    "            tableta_activa = None\n            jaime_panel.conectada(False)\n",
)
cambiar(
    "        async with control:\n            await asyncio.get_running_loop().create_future()\n",
    "        async with control:\n"
    "            runner = await jaime_panel.iniciar()\n"
    "            try:\n"
    "                await asyncio.get_running_loop().create_future()\n"
    "            finally:\n"
    "                await runner.cleanup()\n",
)

compile(original, str(archivo), "exec")
respaldo = archivo.with_name("websocket_server.py.backup_telemetria")
if respaldo.exists():
    raise SystemExit(f"El respaldo ya existe: {respaldo}. No se modificó el servidor.")

respaldo.write_bytes(original_bytes)
temporal = archivo.with_name("websocket_server.py.tmp_telemetria")
temporal.write_text(original, encoding="utf-8")
temporal.replace(archivo)
print(f"Panel instalado. Respaldo: {respaldo}")

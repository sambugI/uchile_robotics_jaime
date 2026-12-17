"""Añade botones de cámara al panel existente con respaldo."""
from pathlib import Path

archivo = Path.home() / "jaime_comms/jaime_panel.py"
original = archivo.read_text(encoding="utf-8")
if "async def controlar_camara" in original:
    raise SystemExit("Los controles ya están instalados.")

ancla = '    app.router.add_get("/api/telemetry", datos)\n'
if original.count(ancla) != 1:
    raise SystemExit("No se modificó el panel: falta la ruta de telemetría.")

codigo = '''


async def controlar_camara(request):
    global estado_cache, ultima_consulta
    if not tablet_conectada:
        return web.json_response({"ok": False, "error": "Tablet desconectada"}, status=503)
    try:
        solicitud = await request.json()
    except (ValueError, UnicodeDecodeError):
        return web.json_response({"ok": False, "error": "JSON inválido"}, status=400)
    accion = solicitud.get("action") if isinstance(solicitud, dict) else None
    if accion not in ("camera_start", "camera_stop"):
        return web.json_response({"ok": False, "error": "Acción inválida"}, status=400)
    escritor = None
    try:
        lector, escritor = await asyncio.open_connection("127.0.0.1", 8766)
        escritor.write((json.dumps({"action": accion}) + "\\n").encode())
        await escritor.drain()
        linea = await asyncio.wait_for(lector.readline(), timeout=18)
        respuesta = json.loads(linea)
        if respuesta.get("ok"):
            estado_cache = respuesta.get("status")
            ultima_consulta = time.monotonic()
        return web.json_response(respuesta, status=200 if respuesta.get("ok") else 502)
    except (OSError, ValueError, asyncio.TimeoutError):
        return web.json_response({"ok": False, "error": "Sin respuesta del control"}, status=502)
    finally:
        if escritor is not None:
            escritor.close()
            try:
                await escritor.wait_closed()
            except OSError:
                pass


estilo = "border:1px solid #4689c6;background:#1d4c77;color:#fff;border-radius:9px;padding:10px 14px;margin:12px 7px 0 0;cursor:pointer"
tarjeta = '<div class="muted" id="webrtc">WebRTC: —</div></article>'
controles = (
    '<div class="muted" id="webrtc">WebRTC: —</div>'
    '<button data-action="camera_start" style="' + estilo + '">Iniciar cámara</button>'
    '<button data-action="camera_stop" style="' + estilo + '">Detener cámara</button>'
    '<div class="muted" id="command-result" aria-live="polite"></div></article>'
)
if HTML.count(tarjeta) != 1:
    raise RuntimeError("No se encontró la tarjeta de cámara.")
HTML = HTML.replace(tarjeta, controles)

js = """
for (const button of document.querySelectorAll('button[data-action]')) {
  button.addEventListener('click', async () => {
    const buttons = document.querySelectorAll('button[data-action]');
    buttons.forEach(b => b.disabled = true);
    el('command-result').textContent = 'Enviando orden…';
    try {
      const response = await fetch('/api/camera', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({action: button.dataset.action})
      });
      const result = await response.json();
      el('command-result').textContent = result.ok
        ? 'Orden confirmada por la tablet'
        : (result.error || 'Error');
      await update();
    } catch (error) {
      el('command-result').textContent = 'Error de conexión';
    } finally {
      buttons.forEach(b => b.disabled = false);
    }
  });
}
"""
HTML = HTML.replace('</script>', js + '</script>')
'''

nuevo = original.replace(
    ancla,
    ancla + '    app.router.add_post("/api/camera", controlar_camara)\n',
    1,
)
nuevo = nuevo.rstrip() + "\n" + codigo
compile(nuevo, str(archivo), "exec")

respaldo = archivo.with_name("jaime_panel.py.backup_controles")
if respaldo.exists():
    raise SystemExit("Ya existe el respaldo; no se modificó el panel.")

respaldo.write_text(original, encoding="utf-8")
archivo.write_text(nuevo, encoding="utf-8")
print("Controles agregados. Respaldo:", respaldo)

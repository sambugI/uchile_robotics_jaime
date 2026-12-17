"""Cliente local del servicio Whisper para el WebSocket de Jaime."""
import asyncio
import json


async def transcribir_para_ws(datos):
    audio = datos.get("audio")
    if (not isinstance(audio, str) or len(audio) > 220000 or
            datos.get("format") != "pcm_s16le" or datos.get("sample_rate") != 16000):
        return {"type": "voice_result", "ok": False, "error": "Audio inválido"}
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection("127.0.0.1", 18768), timeout=2)
        try:
            writer.write((json.dumps({"format": "pcm_s16le", "sample_rate": 16000,
                                      "audio": audio}) + "\n").encode())
            await writer.drain()
            linea = await asyncio.wait_for(reader.readline(), timeout=35)
            if not linea or len(linea) > 2048:
                raise ValueError("Respuesta inválida de Whisper")
            resultado = json.loads(linea)
            return {"type": "voice_result", "ok": resultado.get("ok") is True,
                    "text": str(resultado.get("text", ""))[:300],
                    "error": str(resultado.get("error", ""))[:120]}
        finally:
            writer.close()
            await writer.wait_closed()
    except (OSError, asyncio.TimeoutError, ValueError, TypeError):
        return {"type": "voice_result", "ok": False,
                "error": "Whisper no disponible"}

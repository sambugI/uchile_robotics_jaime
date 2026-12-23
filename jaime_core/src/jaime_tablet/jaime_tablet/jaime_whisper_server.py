"""Transcripción local para Jaime: PCM 16 kHz, mono, 16 bit; sin guardar audio."""
import asyncio
import base64
import binascii
import json

import numpy as np
from faster_whisper import WhisperModel

MODEL = WhisperModel("small", device="cpu", compute_type="int8")
MAX_LINE = 350_000


def transcribir(pcm):
    if len(pcm) < 16_000 or len(pcm) > 160_000 or len(pcm) % 2:
        raise ValueError("Duración de audio inválida")
    audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    segments, _ = MODEL.transcribe(audio, language="es", temperature=0.0, beam_size=5,
                                    vad_filter=True, condition_on_previous_text=False)
    return " ".join(s.text.strip() for s in segments).strip()[:500]


async def atender(reader, writer):
    direccion = writer.get_extra_info("peername")
    print(f"[Whisper] Conexión TCP recibida desde: {direccion}", flush=True)

    try:
        linea = await asyncio.wait_for(reader.readline(), timeout=8)
        print("[Whisper] Mensaje TCP recibido", flush=True)

        if not linea.endswith(b"\n") or len(linea) > MAX_LINE:
            raise ValueError("Solicitud demasiado larga")

        solicitud = json.loads(linea)

        if solicitud.get("sample_rate") != 16000 or solicitud.get("format") != "pcm_s16le":
            raise ValueError("Formato de audio no compatible")

        audio = solicitud.get("audio", "")

        if not isinstance(audio, str) or len(audio) > 220_000:
            raise ValueError("Audio demasiado largo")

        pcm = base64.b64decode(audio, validate=True)

        print(f"[Whisper] Audio recibido: {len(pcm)} bytes", flush=True)

        texto = await asyncio.to_thread(transcribir, pcm)

        print(f"[Whisper] Transcripción: {texto}", flush=True)

        respuesta = {"ok": bool(texto), "text": texto}

        if not texto:
            respuesta["error"] = "No se detectó voz"

    except (ValueError, TypeError, UnicodeError, binascii.Error,
            json.JSONDecodeError, asyncio.TimeoutError) as error:

        print(f"[Whisper] Error: {error}", flush=True)
        respuesta = {"ok": False, "error": str(error)}

    except Exception as error:
        print(f"[Whisper] Error inesperado: {error}", flush=True)
        respuesta = {"ok": False, "error": "Transcripción no disponible"}

    try:
        writer.write((json.dumps(respuesta, ensure_ascii=False) + "\n").encode())
        await writer.drain()
        print("[Whisper] Respuesta enviada al cliente", flush=True)

    finally:
        writer.close()
        await writer.wait_closed()


async def _main():
    servidor = await asyncio.start_server(atender, "127.0.0.1", 18768, limit=MAX_LINE + 1)
    print("Whisper Jaime listo en 127.0.0.1:18768", flush=True)
    async with servidor:
        await servidor.serve_forever()


def main():
    asyncio.run(_main())


if __name__ == "__main__":
    main()

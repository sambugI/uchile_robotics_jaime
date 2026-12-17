from faster_whisper import WhisperModel

print("Iniciando reconocimiento de voz de Jaime...")

modelo = WhisperModel(
    "base",
    device="cpu",
    compute_type="int8"
)

print("Procesando audio...")

segmentos, informacion = modelo.transcribe(
    "prueba_jaime.m4a",
    language="es",
    beam_size=5,
    vad_filter=True
)

print("\nJaime ha escuchado:")

for segmento in segmentos:
    print(segmento.text)

print("\nReconocimiento finalizado.")

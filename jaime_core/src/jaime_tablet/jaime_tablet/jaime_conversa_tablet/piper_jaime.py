"""Síntesis local en un proceso separado del entorno de Whisper."""
import contextlib
import functools
import io
import json
import socket
import struct
import subprocess
import sys
import wave
from pathlib import Path

BASE = Path.home() / '.local/share/jaime-piper'
MODELOS = {'claude': 'es_MX-claude-high', 'ald': 'es_MX-ald-medium'}
MAX_WAV = 8 * 1024 * 1024


def voz_lista(nombre):
    modelo = BASE / 'voces' / (MODELOS[nombre] + '.onnx')
    return (BASE / 'venv/bin/python').is_file() and modelo.is_file() and modelo.with_suffix('.onnx.json').is_file()


class PiperLocal:
    """Se usa bajo el mismo candado que protege el resto de la síntesis."""
    proceso = canal = flujo = None

    def emitir(self, texto, nombre):
        if self.proceso is None or self.proceso.poll() is not None:
            self.cerrar()
            with contextlib.ExitStack() as limpieza:
                a, b = socket.socketpair()
                limpieza.callback(a.close)
                with b:
                    a.settimeout(18)
                    proceso = subprocess.Popen(
                        [str(BASE / 'venv/bin/python'), str(Path(__file__).resolve()), str(b.fileno())],
                        pass_fds=(b.fileno(),),
                    )
                self.proceso, self.canal = proceso, a
                self.flujo = a.makefile('rb')
                limpieza.pop_all()
        try:
            self.canal.sendall(json.dumps([nombre, texto], ensure_ascii=False).encode('utf-8') + b'\n')
            cabecera = self.flujo.read(4)
            if len(cabecera) != 4:
                raise OSError('Se cerró el proceso de Piper.')
            (largo,) = struct.unpack('!I', cabecera)
            if not 44 < largo <= MAX_WAV:
                raise ValueError('Piper no devolvió un audio válido.')
            wav = self.flujo.read(largo)
            if len(wav) != largo or not wav.startswith(b'RIFF') or wav[8:12] != b'WAVE':
                raise ValueError('Piper no devolvió un WAV completo.')
            return wav
        except (OSError, ValueError):
            self.cerrar()
            raise

    def cerrar(self):
        if self.canal is not None:
            with contextlib.suppress(OSError):
                self.canal.shutdown(socket.SHUT_RDWR)
        if self.flujo is not None:
            self.flujo.close()
        if self.canal is not None:
            self.canal.close()
        if self.proceso is not None:
            with contextlib.suppress(ProcessLookupError):
                self.proceso.terminate()
            try:
                self.proceso.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.proceso.kill()
                self.proceso.wait()
        self.proceso = self.canal = self.flujo = None


@functools.lru_cache(maxsize=1)
def cargar(nombre):
    from piper import PiperVoice
    return PiperVoice.load(BASE / 'voces' / (MODELOS[nombre] + '.onnx'))


def servidor(fd):
    from piper import SynthesisConfig
    # Un ritmo levemente pausado, con el timbre propio de cada voz.
    ajuste = SynthesisConfig(length_scale=1.0)
    with socket.socket(fileno=fd) as canal, canal.makefile('rb') as solicitudes:
        for linea in solicitudes:
            try:
                nombre, texto = json.loads(linea)
                buffer = io.BytesIO()
                with wave.open(buffer, 'wb') as salida:
                    cargar(nombre).synthesize_wav(texto, salida, syn_config=ajuste)
                wav = buffer.getvalue()
            except Exception as exc:
                print(f'Piper: {exc}', file=sys.stderr, flush=True)
                wav = b''
            canal.sendall(struct.pack('!I', len(wav)) + wav)


if __name__ == '__main__':
    try:
        servidor(int(sys.argv[1]))
    except (BrokenPipeError, ConnectionResetError, KeyboardInterrupt):
        pass

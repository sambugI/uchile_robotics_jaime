"""Selección de motor en el PC; credenciales privadas, fuera del APK."""

import argparse
import getpass
import http.client
import json
import os
import re
import tempfile
import warnings
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

CONFIG = Path.home() / '.config/jaime/llm.json'
MODELO_OPENAI = 'gpt-4o-mini'
URL_OPENAI = 'https://api.openai.com/v1/responses'
MAX_JSON = 128 * 1024
MOTORES = ('ollama', 'openai')


class ErrorMotor(Exception):
    pass


def leer_config():
    try:
        with CONFIG.open(encoding='utf-8') as archivo:
            if os.fstat(archivo.fileno()).st_mode & 0o077:
                raise ErrorMotor('La configuración de Jaime debe tener permisos 600.')
            datos = json.load(archivo)
    except FileNotFoundError:
        return {'motor': 'ollama'}
    except (OSError, ValueError) as exc:
        raise ErrorMotor('No pude leer la configuración del motor de Jaime.') from exc
    if (not isinstance(datos, dict) or datos.get('motor') not in MOTORES
            or not isinstance(datos.get('clave', ''), str)):
        raise ErrorMotor('La configuración del motor de Jaime no es válida.')
    return datos


def clave_valida(clave):
    return bool(re.fullmatch(r'sk-[A-Za-z0-9_\-]{12,500}', clave))


def guardar_config(datos):
    temporal = None
    try:
        CONFIG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8',
                                         dir=CONFIG.parent, delete=False) as archivo:
            temporal = Path(archivo.name)
            json.dump(datos, archivo)
        temporal.replace(CONFIG)
    except OSError as exc:
        raise ErrorMotor('No pude guardar la configuración del motor de Jaime.') from exc
    finally:
        if temporal is not None:
            temporal.unlink(missing_ok=True)


class SinRedireccion(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def solicitar_openai(mensajes, esquema, config):
    clave = config.get('clave') or os.environ.get('OPENAI_API_KEY', '')
    if not clave_valida(clave):
        raise ErrorMotor('Falta una clave de OpenAI válida. Ejecuta motor_jaime.py openai en Ubuntu.')

    if mensajes[0]['role'] == 'system':
        instrucciones, entrada = mensajes[0]['content'], mensajes[1:]
    else:
        instrucciones, entrada = '', mensajes
    cuerpo = {
        'model': MODELO_OPENAI,
        'instructions': instrucciones,
        'input': entrada,
        'text': {'format': {'type': 'json_schema', 'name': 'respuesta_jaime',
                            'strict': True, 'schema': esquema}},
        'max_output_tokens': 320,
        'temperature': 0.2,
        'store': False,
    }
    req = Request(URL_OPENAI, json.dumps(cuerpo, ensure_ascii=False).encode('utf-8'),
                  {'Content-Type': 'application/json', 'Authorization': f'Bearer {clave}'},
                  method='POST')
    try:
        with build_opener(SinRedireccion()).open(req, timeout=50) as res:
            crudo = res.read(MAX_JSON + 1)
    except HTTPError as exc:
        with exc:
            if exc.code in (401, 403):
                mensaje = 'OpenAI no autorizó la solicitud. Revisa la clave y el acceso al modelo.'
            elif exc.code == 429:
                try:
                    codigo = json.loads(exc.read(8192)).get('error', {}).get('code')
                except (ValueError, AttributeError, OSError):
                    codigo = None
                mensaje = ('La API de OpenAI no tiene cuota o saldo disponible.' if codigo == 'insufficient_quota'
                           else 'OpenAI alcanzó su límite de solicitudes. Intenta de nuevo en un momento.')
            elif exc.code == 404:
                mensaje = 'La API de OpenAI no encontró GPT-4o mini para este proyecto.'
            else:
                mensaje = f'OpenAI devolvió un error HTTP {exc.code}.'
        raise ErrorMotor(mensaje) from exc
    except (URLError, OSError, http.client.HTTPException) as exc:
        raise ErrorMotor('No pude comunicarme con OpenAI. Revisa internet o cambia a Ollama.') from exc

    try:
        if len(crudo) > MAX_JSON:
            raise ValueError('Respuesta demasiado larga.')
        respuesta = json.loads(crudo)
        if respuesta.get('status') != 'completed':
            raise ErrorMotor('OpenAI no terminó la respuesta. Prueba con una pregunta más corta.')
        partes = [p for m in respuesta['output'] if m['type'] == 'message' for p in m['content']]
        if any(p['type'] == 'refusal' for p in partes):
            raise ErrorMotor('No pude responder esa pregunta. Puedes reformularla.')
        texto = ''.join(p['text'] for p in partes if p['type'] == 'output_text')
        generado = json.loads(texto)
        if not isinstance(generado, dict):
            raise ValueError('Formato inesperado.')
        return generado
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ErrorMotor('OpenAI devolvió una respuesta que Jaime no pudo interpretar.') from exc


def main():
    parser = argparse.ArgumentParser(description='Selecciona el motor del LLM en el PC de Jaime.')
    parser.add_argument('motor', choices=(*MOTORES, 'estado'))
    args = parser.parse_args()
    try:
        config = leer_config()
        if args.motor == 'estado':
            print(f"Motor activo: {config['motor']}")
            return
        if args.motor == 'openai':
            print('Esta opción envía a OpenAI el texto y el contexto de conversación relevante.')
            with warnings.catch_warnings():
                warnings.simplefilter('error', getpass.GetPassWarning)
                clave = getpass.getpass('Clave API de OpenAI (Enter para conservar la guardada): ').strip()
            clave = clave or config.get('clave') or os.environ.get('OPENAI_API_KEY', '')
            if not clave_valida(clave):
                raise ErrorMotor('No se guardó el cambio: falta una clave API válida.')
            config['clave'] = clave
        config['motor'] = args.motor
        guardar_config(config)
        print('Motor activo: ' + (MODELO_OPENAI if args.motor == 'openai' else 'Ollama local'))
    except (ErrorMotor, getpass.GetPassWarning, EOFError, KeyboardInterrupt) as exc:
        if isinstance(exc, ErrorMotor):
            parser.exit(1, f'Error: {exc}\n')
        parser.exit(1, 'No se guardó el cambio. Abre una terminal interactiva de Ubuntu.\n')


if __name__ == '__main__':
    main()

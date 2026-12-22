"""Historial local persistente y selección acotada de recuerdos para el LLM."""

import json
import os
import re
import sqlite3
import unicodedata
from contextlib import closing, contextmanager
from pathlib import Path

CARPETA = Path.home() / '.local/share/jaime-memoria'
MAX_RECIENTES = 12
BYTES_RECIENTES = 4900
BYTES_RECUERDOS = 1600
PALABRAS_COMUNES = frozenset("""
    acuerdas alguna ahora anteriores aquello como cual cuales cuando cuanto cuenta
    dame decir desde donde ejemplo ejemplos entonces entre estaba explicar explica
    forma hablar hablame hablamos hace hacer hacia hasta hola mismo misma momento
    mucho nueva nuevo otra otras para parte pero puedes puede puede porque pregunta
    primero primera quiero recuerda recuerdo recuerdas respuesta segundo segun
    sobre sigue siguiente tanto tienes tiene todos ultima ultimo una unas vamos
    veces vuelto vuelve volver
""".split())
RAICES = {
    'rectificadores': 'rectificador', 'motores': 'motor',
    'sensores': 'sensor', 'modulaciones': 'modulacion', 'senales': 'senal',
    'transistores': 'transistor', 'convertidores': 'convertidor',
}

ESQUEMA = """
CREATE TABLE IF NOT EXISTS turnos (
    id INTEGER PRIMARY KEY, texto TEXT NOT NULL, respuesta TEXT NOT NULL,
    expresion TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS palabras (
    palabra TEXT NOT NULL,
    turno_id INTEGER NOT NULL REFERENCES turnos(id) ON DELETE CASCADE,
    PRIMARY KEY (palabra, turno_id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS perfil (
    id INTEGER PRIMARY KEY CHECK(id = 1), datos TEXT NOT NULL
);
"""


class ErrorMemoria(Exception):
    pass


def ruta(sesion):
    if not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}', sesion):
        raise ValueError('Identificador de sesión inválido.')
    return CARPETA / f'{sesion}.sqlite3'


def palabras(texto):
    normal = ''.join(c for c in unicodedata.normalize('NFKD', texto.casefold())
                     if not unicodedata.combining(c))
    claves = []
    for palabra in re.findall(r'[^\W\d_]{3,40}', normal):
        if palabra in PALABRAS_COMUNES:
            continue
        # Hace coincidir rectificador/rectificadores y puente/puentes.
        palabra = RAICES.get(palabra, palabra)
        if len(palabra) > 4 and palabra.endswith('s') and not palabra.endswith(('is', 'us')):
            palabra = palabra[:-1]
        claves.append(palabra)
    return tuple(dict.fromkeys(claves))


def guardar_perfil(db, datos):
    db.execute('INSERT OR REPLACE INTO perfil (id, datos) VALUES (1, ?)',
               (json.dumps(datos, ensure_ascii=False),))


def insertar_turno(db, turno):
    texto, respuesta, expresion = (turno[k] for k in ('texto', 'respuesta', 'expresion'))
    if not all(isinstance(campo, str) for campo in (texto, respuesta, expresion)):
        raise ValueError('Turno inválido.')
    cursor = db.execute('INSERT INTO turnos (texto, respuesta, expresion) VALUES (?, ?, ?)',
                        (texto, respuesta, expresion))
    # Indexar palabras de las dos partes permite recuperar también ejemplos de Jaime.
    db.executemany('INSERT INTO palabras (palabra, turno_id) VALUES (?, ?)',
                   ((k, cursor.lastrowid) for k in palabras(f'{texto} {respuesta}')[:128]))


def importar_json(db, archivo):
    if db.execute('SELECT id FROM perfil WHERE id = 1').fetchone():
        return
    try:
        original = json.loads(archivo.read_text(encoding='utf-8'))
    except FileNotFoundError:
        original = {'datos': {}, 'turnos': []}
    if not isinstance(original, dict) or not isinstance(original.get('datos'), dict) \
            or not isinstance(original.get('turnos'), list):
        raise ValueError('Memoria anterior inválida.')
    for turno in original['turnos']:
        insertar_turno(db, turno)
    # El archivo anterior se conserva para poder volver a la versión previa.
    guardar_perfil(db, original['datos'])


@contextmanager
def abrir(sesion):
    destino = ruta(sesion)
    try:
        CARPETA.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(destino, os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        os.close(fd)
        with closing(sqlite3.connect(destino, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.executescript(ESQUEMA)
            with db:
                db.execute('BEGIN IMMEDIATE')
                importar_json(db, destino.with_suffix('.json'))
                yield db
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError) as exc:
        raise ErrorMemoria('No pude abrir o guardar la conversación local de Jaime.') from exc


def guardar_turno(sesion, turno, datos):
    with abrir(sesion) as db:
        insertar_turno(db, turno)
        guardar_perfil(db, datos)


def borrar(sesion):
    archivo = ruta(sesion)
    try:
        archivo.with_suffix('.json').unlink(missing_ok=True)
        archivo.unlink(missing_ok=True)
        for sufijo in ('-journal', '-wal', '-shm'):
            Path(str(archivo) + sufijo).unlink(missing_ok=True)
    except OSError as exc:
        raise ErrorMemoria('No pude borrar la conversación guardada en este PC.') from exc


def limitar(turnos, presupuesto, *, continuo=False):
    elegidos = []
    for turno in turnos:
        contenido = json.dumps({'respuesta': turno['respuesta'],
                                'expresion': turno['expresion']}, ensure_ascii=False)
        costo = len(turno['texto'].encode('utf-8')) + len(contenido.encode('utf-8')) + 48
        if costo > presupuesto:
            if continuo:
                break
            continue
        elegidos.append((turno['id'], (
            {'role': 'user', 'content': turno['texto']},
            {'role': 'assistant', 'content': contenido},
        )))
        presupuesto -= costo
    return elegidos


def contexto(sesion, pregunta):
    with abrir(sesion) as db:
        datos = json.loads(db.execute('SELECT datos FROM perfil WHERE id = 1').fetchone()['datos'])
        recientes = db.execute('SELECT * FROM turnos ORDER BY id DESC LIMIT ?',
                               (MAX_RECIENTES,)).fetchall()
        elegidos = limitar(recientes, BYTES_RECIENTES, continuo=True)
        claves = palabras(pregunta)[:12]
        if claves and recientes:
            hasta = min((identificador for identificador, _ in elegidos), default=recientes[0]['id'] + 1)
            marcas = ','.join('?' for _ in claves)
            candidatos = db.execute(
                f'''SELECT t.*, COUNT(*) AS coincidencias
                    FROM palabras p JOIN turnos t ON t.id = p.turno_id
                    WHERE p.palabra IN ({marcas}) AND t.id < ?
                    GROUP BY t.id ORDER BY coincidencias DESC, t.id DESC LIMIT 4''',
                (*claves, hasta),
            ).fetchall()
            elegidos += limitar(candidatos, BYTES_RECUERDOS)
    return [m for _, par in sorted(elegidos) for m in par], datos

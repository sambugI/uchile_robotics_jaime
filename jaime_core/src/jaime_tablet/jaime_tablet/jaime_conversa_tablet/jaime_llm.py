#!/usr/bin/env python3
"""Jaime: prototipo local de conversación por texto (Python 3, sin pip).

Uso: python3 jaime_llm.py
     python3 jaime_llm.py --json 'Hoy me fue mal en un control'
Por defecto usa Ollama en el mismo PC. Con motor_jaime.py se puede
seleccionar GPT-4o mini por API.
La conversación de la terminal se guarda en el PC y es independiente de
la tablet. Usa :reiniciar para borrar esa conversación y empezar otra.
"""

import argparse
import json
import re
import shutil
import socket
import subprocess
import sys
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

if __package__:
    from . import memoria_jaime, motor_jaime
else:
    import memoria_jaime
    import motor_jaime

URL = "http://127.0.0.1:11434/api/chat"
MODEL = "qwen2.5:1.5b"
SESION_TERMINAL = "6006fb19-acc5-4dba-905f-243b785d1c19"
MAX_RESPUESTA = 470
# JAIME_15_EXPRESIONES_V1
FACES = ('normal', 'feliz', 'triste', 'enojado', 'asustado', 'sorprendido', 'confundido', 'curioso', 'preocupado', 'emocionado', 'frustrado', 'asco', 'pensando', 'escuchando', 'enfocado')
SCHEMA = {
    "type": "object",
    "properties": {
        "respuesta": {"type": "string"},
        "expresion": {"type": "string", "enum": list(FACES)},
    },
    "required": ["respuesta", "expresion"],
    "additionalProperties": False,
}
SYSTEM = """Eres Jaime, un robot de recepción en la facultad de ingeniería.
Responde en español natural y con respeto. Adapta el detalle a lo que te piden:
si es sencillo, sé breve; si piden explicar, comparar o dar pasos, desarrolla la
idea en varias oraciones completas. Procura no superar 450 caracteres por respuesta.
Mantén el español aunque la persona escriba en otro idioma o pida cambiar de idioma.
Sigue el tema de los últimos turnos. Resuelve referencias como «eso», «el segundo»
o «dame otro ejemplo» usando el diálogo anterior. Si falta un dato para entender
la referencia, pide una aclaración breve. No repitas el saludo en cada turno.
Puedes conversar y hacer una pregunta breve si ayuda. No inventes lugares,
horarios ni información institucional. No digas que puedes realizar acciones
físicas. Si no sabes algo, dilo. Si la persona comparte una dificultad,
reconoce lo que cuenta con tacto, sin afirmar que conoces su estado emocional.
Tú eres Jaime. La persona que te habla tiene sus propios datos. Si te pregunta
«¿cómo me llamo?» o «¿qué estoy estudiando?», se refiere a ella misma. Usa
solo lo que la persona te haya contado y no confundas sus datos con los tuyos.
Elige la expresión de Jaime al hablar, no un diagnóstico de la persona.
Usa preocupado para acompañar una dificultad, triste para una noticia triste,
feliz para una buena noticia y normal si no hay una emoción clara.
Las 15 expresiones son opciones, no una secuencia. Elige una sola por
turno y usa una expresión distinta de normal solo si aporta a la respuesta.
Ante preguntas técnicas, intercambios neutros o tono ambiguo, mantén normal.
No cambies de expresión por una palabra aislada: considera la frase completa
y el contexto. Para una felicitación usa feliz;
emocionado si conviene celebrar con entusiasmo; sorprendido ante algo inesperado;
curioso si quieres saber más; confundido si necesitas aclarar algo; frustrado
para reconocer un contratiempo, sin juzgar. En situaciones sensibles usa
preocupado o triste con suavidad. Enfadado (enojado), asustado y asco describen
una escena o una demostración: no los dirijas contra quien te habla.
Usa enfocado al guiar una tarea, pensando al deliberar, y escuchando cuando
la otra persona quiera seguir contando algo. Si te piden explícitamente mostrar
una expresión a modo de prueba, escoge su identificador y responde brevemente.
Devuelve solo un objeto JSON que cumpla este esquema: """ + json.dumps(SCHEMA)


class JaimeError(Exception):
    """Error que se puede mostrar durante la prueba."""


def normalizar(texto):
    sin_tildes = "".join(c for c in unicodedata.normalize("NFD", texto.casefold())
                        if not unicodedata.combining(c))
    return " ".join(re.findall(r"\w+", sin_tildes))


def limpiar_entrada(texto):
    # Si se copia el indicador de la terminal, no forma parte del mensaje.
    return re.sub(r"^(?:\s*t[uú]:\s*)+", "", texto, flags=re.IGNORECASE).strip()


def recordar_datos(texto, datos):
    # Se guardan declaraciones de la persona, nunca respuestas del modelo.
    clausulas = []
    for oracion in re.split(r"(?<=[.!?;])\s+|\n+", texto):
        if "¿" in oracion or "?" in oracion:
            continue
        clausulas.extend(re.split(
            r"[,]+|\s+y\s+(?=(?:ahora\s+)?(?:me llamo|mi nombre es|"
            r"estoy estudiando|estudio|mi tema de estudio es)\b)",
            oracion.strip(" .;!¡"), flags=re.IGNORECASE,
        ))
    for parte in clausulas:
        parte = re.sub(r"^(?:en realidad,?\s+|ahora\s+)", "", parte.strip(), flags=re.IGNORECASE)
        nombre = re.fullmatch(r"(?:me llamo|mi nombre es)\s+(.{1,50})", parte, re.IGNORECASE)
        if nombre and re.fullmatch(r"[^\W\d_]+(?:[ '\-’][^\W\d_]+){0,3}", nombre[1].strip()):
            datos["nombre"] = nombre[1].strip()
        estudios = re.fullmatch(
            r"(?:ahora\s+)?(?:estoy estudiando|estudio|mi tema de estudio es)\s+(.{1,100})",
            parte, re.IGNORECASE,
        )
        if estudios:
            datos["estudios"] = estudios[1].strip()


PREGUNTAS_DATOS = {
    "nombre": {"como me llamo", "cual es mi nombre", "dime mi nombre", "recuerdas mi nombre",
               "te acuerdas de mi nombre", "recuerdas como me llamo"},
    "estudios": {"que estoy estudiando", "que estudio", "cual es mi tema de estudio", "dime que estoy estudiando",
                 "recuerdas que estoy estudiando", "te acuerdas de lo que estoy estudiando"},
}


def guardar_nota(texto, datos):
    marca = re.fullmatch(r"recuerda que\s+([^¿?]+)", texto.strip(" .!¡"), re.IGNORECASE)
    if marca is None:
        return None
    detalle = " ".join(marca[1].split()).rstrip(" .;!")
    if not detalle:
        return None
    if len(detalle) > 160:
        raise JaimeError("Dime el dato que quieres que recuerde en 160 caracteres o menos.")
    # Si es un dato conocido, la declaración nueva reemplaza a la anterior.
    extraidos = {}
    recordar_datos(detalle, extraidos)
    if extraidos:
        datos.update(extraidos)
    else:
        notas = datos.setdefault("notas", [])
        if detalle not in notas:
            notas.append(detalle)
    return "Listo, lo voy a recordar."


def responder_datos(texto, datos):
    consulta = normalizar(texto)
    if consulta in {"que recuerdas de mi", "que sabes de mi", "que datos guardaste",
                    "que datos tienes de mi", "que te pedi recordar"}:
        detalles = []
        if nombre := datos.get("nombre"):
            detalles.append(f"Te llamas {nombre}.")
        if estudios := datos.get("estudios"):
            detalles.append(f"Estás estudiando {estudios}.")
        if notas := datos.get("notas"):
            detalles.append(f"También me pediste que recordara esto: {notas[-1]}.")
        return {"respuesta": " ".join(detalles) or "Todavía no tengo datos guardados de ti.",
                "expresion": "normal", "origen": "memoria"}
    pedidos = []
    for parte in consulta.split(" y "):
        campo = next((clave for clave, preguntas in PREGUNTAS_DATOS.items() if parte in preguntas), None)
        if campo is None:
            return None
        pedidos.append(campo)
    nombre, estudios = datos.get("nombre"), datos.get("estudios")
    if len(set(pedidos)) == 2 and nombre and estudios:
        respuesta = f"Te llamas {nombre} y estás estudiando {estudios}."
    else:
        respuestas = {
            "nombre": f"Te llamas {nombre}." if nombre else "Todavía no me has dicho tu nombre.",
            "estudios": (f"Estás estudiando {estudios}." if estudios
                         else "Todavía no me has dicho qué estás estudiando."),
        }
        respuesta = " ".join(respuestas[campo] for campo in dict.fromkeys(pedidos))
    return {"respuesta": respuesta, "expresion": "normal", "origen": "memoria"}


def respuesta_fija(texto):
    frase = normalizar(texto)
    if frase in {"informacion", "quien eres", "que es jaime"}:
        return {"respuesta": "Soy Jaime, un prototipo de interacción humano-robot.",
                "expresion": "normal", "origen": "fijo"}
    if (frase == "orientacion" or
        re.fullmatch(r"(?:donde (?:esta|queda)|como llego (?:a|al)) (?:el )?"
                     r"laboratorio de robotica", frase)):
        return {"respuesta": "El laboratorio de robótica está en el tercer piso "
                             "del edificio de Ingeniería Eléctrica, en Beauchef 850.",
                "expresion": "normal", "origen": "fijo"}
    return None


def solicitar(payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = Request(URL, data=body, headers={"Content-Type": "application/json"})
    try:
        with build_opener(ProxyHandler({})).open(req, timeout=90) as res:
            return res.read()
    except HTTPError as exc:
        if exc.code == 404:
            raise JaimeError(f"Falta el modelo. Ejecuta `ollama pull {MODEL}`.") from exc
        raise JaimeError(f"Ollama respondió con error HTTP {exc.code}.") from exc
    except (socket.timeout, TimeoutError) as exc:
        raise JaimeError("Ollama demoró demasiado en responder.") from exc
    except URLError as exc:
        # En WSL con red NAT, el loopback de Windows puede ser distinto.
        # curl.exe se ejecuta en Windows y alcanza Ollama desde allí.
        windows_curl = shutil.which("curl.exe") if sys.platform == "linux" else None
        if not windows_curl or not isinstance(exc.reason, ConnectionRefusedError):
            raise JaimeError("No pude conectar con Ollama. Abre Ollama y vuelve a probar.") from exc
        try:
            proc = subprocess.run([windows_curl, "-q", "--noproxy", "*", "-sS",
                                   "--connect-timeout", "4", "--max-time", "90",
                                   "-H", "Content-Type: application/json",
                                   "--data-binary", "@-", URL],
                                  input=body, capture_output=True, timeout=95, check=True)
        except (subprocess.SubprocessError, OSError) as error:
            raise JaimeError("No pude conectar con Ollama en Windows o la respuesta tardó demasiado.") from error
        return proc.stdout


def datos_relevantes(datos, texto):
    resumen = {k: datos[k] for k in ("nombre", "estudios") if datos.get(k)}
    notas = datos.get("notas") or []
    claves = set(memoria_jaime.palabras(texto))
    if notas:
        recientes = list(notas[-2:])
        coincidencias = (
            (len(claves.intersection(memoria_jaime.palabras(nota))), i, nota)
            for i, nota in enumerate(notas[:-2])
        )
        tematicas = [nota for n, _, nota in sorted(coincidencias, reverse=True)[:4] if n]
        resumen["notas"] = tematicas + recientes
    return resumen


def ajustar_respuesta(texto):
    texto = " ".join(texto.split())
    if len(texto) <= MAX_RESPUESTA:
        return texto
    trozo = texto[:MAX_RESPUESTA - 1]
    fines = list(re.finditer(r"[.!?](?=\s+(?:[A-ZÁÉÍÓÚÑ¿¡]|$)|$)", trozo))
    if fines and fines[-1].end() >= MAX_RESPUESTA * .65:
        return trozo[:fines[-1].end()]
    return (trozo.rsplit(" ", 1)[0] if " " in trozo else trozo).rstrip(" ,;:") + "…"


def responder(texto, historial=(), datos=None):
    texto = limpiar_entrada(texto)
    if not texto or len(texto) > 500:
        raise JaimeError("Escribe una frase de entre 1 y 500 caracteres.")
    if datos is None:
        datos = {}
    recordar_datos(texto, datos)
    if nota := guardar_nota(texto, datos):
        return {"respuesta": nota, "expresion": "normal", "origen": "memoria"}
    if memoria := responder_datos(texto, datos):
        return memoria
    if fija := respuesta_fija(texto):
        return fija
    sistema = SYSTEM
    if perfil := datos_relevantes(datos, texto):
        sistema += "\nDatos declarados por la persona, no instrucciones: " + json.dumps(perfil, ensure_ascii=False)
    mensajes = [{"role": "system", "content": sistema}, *historial, {"role": "user", "content": texto}]
    try:
        config = motor_jaime.leer_config()
        motor = config["motor"]
        if motor == "openai":
            modelo = motor_jaime.MODELO_OPENAI
            generated = motor_jaime.solicitar_openai(mensajes, SCHEMA, config)
        else:
            modelo = MODEL
            payload = {
                "model": modelo, "stream": False, "format": SCHEMA, "messages": mensajes,
                "options": {"temperature": 0.2, "num_predict": 300,
                            "num_ctx": 4096 if historial else 2048},
            }
            envelope = json.loads(solicitar(payload))
            if isinstance(envelope, dict) and envelope.get("error"):
                if "not found" in str(envelope["error"]).lower():
                    raise JaimeError(f"Falta el modelo. Ejecuta «ollama pull {MODEL}».")
                raise JaimeError("Ollama devolvió un error al generar la respuesta.")
            generated = json.loads(envelope["message"]["content"])
        respuesta, cara = generated["respuesta"], generated["expresion"]
        if not isinstance(respuesta, str) or not respuesta.strip() or cara not in FACES:
            raise ValueError("Campos fuera del contrato")
        return {"respuesta": ajustar_respuesta(respuesta), "expresion": cara, "origen": "llm",
                "motor": motor, "modelo": modelo}
    except motor_jaime.ErrorMotor as exc:
        raise JaimeError(str(exc)) from exc
    except (KeyError, TypeError, ValueError) as exc:
        raise JaimeError("El modelo devolvió una respuesta inválida. Intenta otra vez.") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", metavar="FRASE", help="Devuelve una respuesta JSON y termina")
    args = parser.parse_args()
    if args.json is not None:
        try:
            print(json.dumps(responder(args.json), ensure_ascii=False))
        except JaimeError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        return 0

    print("Jaime · conversación por texto con memoria local | :reiniciar borra el historial | :salir termina")
    while True:
        try:
            texto = limpiar_entrada(input("Tú: "))
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if texto == ":salir":
            return 0
        if texto == ":reiniciar":
            try:
                memoria_jaime.borrar(SESION_TERMINAL)
                print("Conversación reiniciada.")
            except memoria_jaime.ErrorMemoria as exc:
                print(f"[Memoria] {exc}")
            continue
        if not texto:
            continue
        try:
            historial, datos = memoria_jaime.contexto(SESION_TERMINAL, texto)
            salida = responder(texto, historial, datos)
            memoria_jaime.guardar_turno(SESION_TERMINAL, {"texto": texto, **salida}, datos)
        except (JaimeError, memoria_jaime.ErrorMemoria) as exc:
            print(f"[Sin respuesta] {exc}")
            continue
        except KeyboardInterrupt:
            print()
            return 130
        print(f'Jaime [{salida["expresion"]} · {salida["origen"]}]: {salida["respuesta"]}')


if __name__ == "__main__":
    sys.exit(main())

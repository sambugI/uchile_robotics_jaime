import asyncio
import time
import cv2

from aiohttp import web
from aiortc import RTCPeerConnection, RTCSessionDescription


# Guardamos las conexiones WebRTC activas
pcs = set()


async def recibir_video(track):

    frames_totales = 0
    frames_intervalo = 0

    inicio_total = time.monotonic()
    inicio_intervalo = inicio_total

    nombre_ventana = "Camara Jaime - WebRTC"

    print("Comenzando a recibir video...")

    try:

        while True:

            frame = await track.recv()

            cola = getattr(track, "_queue", None)

            if cola is not None:

                while not cola.empty():

                    frame_reciente = cola.get_nowait()

                    if frame_reciente is not None:

                        frame = frame_reciente

            frames_totales += 1
            frames_intervalo += 1

            # Convertir el frame WebRTC a una imagen de OpenCV
            imagen = frame.to_ndarray(format="bgr24")

            # Mostrar la cámara en una ventana del computador
            cv2.imshow(nombre_ventana, imagen)
            cv2.waitKey(1)

            ahora = time.monotonic()
            tiempo_intervalo = ahora - inicio_intervalo

            # Mostrar medición cada 2 segundos
            if tiempo_intervalo >= 2:

                fps = frames_intervalo / tiempo_intervalo
                duracion_total = ahora - inicio_total

                print(
                    f"WebRTC OK | "
                    f"FPS: {fps:.1f} | "
                    f"Frames: {frames_totales} | "
                    f"Duración: {duracion_total:.1f} s | "
                    f"Resolución: {frame.width}x{frame.height}"
                )

                frames_intervalo = 0
                inicio_intervalo = ahora

    except Exception as error:

        print("Video finalizado:", error)

    finally:

        cv2.destroyAllWindows()


async def offer(request):

    # Recibimos la oferta WebRTC creada por la tablet
    parametros = await request.json()

    oferta = RTCSessionDescription(
        sdp=parametros["sdp"],
        type=parametros["type"]
    )


    # Creamos una conexión WebRTC nueva
    pc = RTCPeerConnection()

    pcs.add(pc)

    print("Nueva conexión WebRTC")


    # Cuando cambia el estado de la conexión
    @pc.on("connectionstatechange")
    async def on_connectionstatechange():

        print(
            "Estado WebRTC:",
            pc.connectionState
        )

        if pc.connectionState in [
            "failed",
            "closed"
        ]:

            await pc.close()
            pcs.discard(pc)


    # Cuando la tablet comienza a mandar cámara
    @pc.on("track")
    def on_track(track):

        print(
            "Track recibido:",
            track.kind
        )

        if track.kind == "video":

            asyncio.create_task(
                recibir_video(track)
            )


    # Recibimos la descripción de la tablet
    await pc.setRemoteDescription(oferta)


    # Creamos nuestra respuesta
    respuesta = await pc.createAnswer()

    await pc.setLocalDescription(respuesta)


    # Se la devolvemos a la tablet
    return web.json_response(
        {
            "sdp": pc.localDescription.sdp,
            "type": pc.localDescription.type
        },
        headers={
            "Access-Control-Allow-Origin": "*"
        }
    )


# Permite que el WebView haga la petición HTTP
async def options(request):

    return web.Response(
        headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type",
            "Access-Control-Allow-Methods": "POST, OPTIONS"
        }
    )


async def cerrar_conexiones(app):

    await asyncio.gather(
        *[
            pc.close()
            for pc in pcs
        ],
        return_exceptions=True
    )

    pcs.clear()


app = web.Application()

app.router.add_post(
    "/offer",
    offer
)

app.router.add_options(
    "/offer",
    options
)

app.on_shutdown.append(
    cerrar_conexiones
)


print("Servidor WebRTC iniciado")
print("Esperando ofertas en puerto 8080...")


web.run_app(
    app,
    host="0.0.0.0",
    port=8080
)

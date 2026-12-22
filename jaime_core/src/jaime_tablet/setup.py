from setuptools import setup

package_name = 'jaime_tablet'

setup(
    name=package_name,
    version='0.0.0',
    packages=[package_name],
    scripts=[
        'jaime_tablet/webrtc_receiver_headless_con_visor.py',
        'jaime_tablet/websocket_server.py',
    ],
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        ('share/' + package_name, [
            'launch/tablet_launch.py'
        ]),
        ('share/' + package_name + '/imagenes', [
            'imagenes/funciona.gif',
            'imagenes/bumblebee.gif',
            'imagenes/chimuelo1.gif',
            'imagenes/chimuelo2.gif',
            'imagenes/chimuelo3.gif',
            'imagenes/noloent.gif',
            'imagenes/pato.gif',
            'imagenes/pls.gif'
        ]),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='mari',
    description='Tablet media sender',
    license='Apache-2.0',
    entry_points={
    'console_scripts': [
        'iniciar_servidores = jaime_tablet.iniciar_servidores:main',
        'webRTC_cam = jaime_tablet.webRTC_cam:main',

        # Panel: integrado en websocket_server.py

        # Nodos ROS 2
        'jaime_ros_bateria = jaime_tablet.jaime_ros_bateria:main',
        'jaime_ros_bridge = jaime_tablet.jaime_ros_bridge:main',
        'jaime_conversacion_prueba = jaime_tablet.nodo_prueba_conversacion:main',

        # Whisper
        'jaime_whisper_server = jaime_tablet.jaime_whisper_server:main',

        # Herramienta de control manual
        'jaime_control = jaime_tablet.jaime_control:main',
    ],
},

)

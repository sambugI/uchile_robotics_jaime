#la idea es que inicie la camara y el envio de imagenes
#funciona file_publisher
#funciona media_sender_node
#funciona android_cam
#se debe activar IP webcam en la tablet primero

from launch import LaunchDescription
from launch.actions import IncludeLaunchDescription, TimerAction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import PathJoinSubstitution
from launch_ros.substitutions import FindPackageShare
from launch_ros.actions import Node
from launch.substitutions import Command, LaunchConfiguration
from launch.actions import TimerAction

from launch import LaunchDescription
from launch.actions import TimerAction
from launch_ros.actions import Node


def generate_launch_description():

    # 1. Iniciar ADB y los servidores WebSocket/WebRTC
    iniciar_servidores_node = Node(
        package='jaime_tablet',
        executable='iniciar_servidores',
        name='iniciar_servidores',
        output='screen'
    )

    # 2. Cámara WebRTC
    webrtc_cam_node = Node(
        package='jaime_tablet',
        executable='webRTC_cam',
        name='webrtc_camera',
        output='screen'
    )

    bateria_node = Node(
        package='jaime_tablet',
        executable='jaime_ros_bateria',
        name='jaime_ros_bateria',
        output='screen'
    )

    bridge_node = Node(
        package='jaime_tablet',
        executable='jaime_ros_bridge',
        name='jaime_ros_bridge',
        output='screen'
    )

    whisper_server_node = Node(
        package='jaime_tablet',
        executable='jaime_whisper_server',
        name='jaime_whisper_server',
        output='screen'
    )

    control_node = Node(
        package='jaime_tablet',
        executable='jaime_control',
        name='jaime_control',
        output='screen'
    )

    # Esperar 3 segundos antes de iniciar la cámara
    iniciar_camara = TimerAction(
        period=3.0,
        actions=[webrtc_cam_node]
    )

    # Esperar 5 segundos antes de iniciar los nodos ROS adicionales
    iniciar_nodos_ros = TimerAction(
        period=5.0,
        actions=[
            whisper_server_node,
            bateria_node,
            bridge_node,
            control_node
        ]
    )

    return LaunchDescription([
        iniciar_servidores_node,
        iniciar_camara,
        iniciar_nodos_ros
    ])

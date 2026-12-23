#!/bin/bash

set -e

echo "======================================"
echo "Reiniciando servidor ADB del host"
echo "======================================"

adb kill-server || true
adb start-server
adb devices
adb reverse tcp:8765 tcp:8765
adb reverse tcp:8080 tcp:8080

echo "======================================"
echo "Iniciando contenedores Docker"
echo "======================================"

cd /home/jaime/uchile_robotics_jaime/uchile_system/jaime

sudo docker compose up -d --remove-orphans
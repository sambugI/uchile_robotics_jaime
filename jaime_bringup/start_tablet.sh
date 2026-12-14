#!/bin/bash

set -e

echo "======================================"
echo "Reiniciando servidor ADB del host"
echo "======================================"

adb kill-server || true
adb start-server
adb devices

echo "======================================"
echo "Iniciando contenedores Docker"
echo "======================================"

cd /home/jaime/uchile_robotics_jaime/uchile_system/jaime

sudo docker compose up -d --remove-orphans
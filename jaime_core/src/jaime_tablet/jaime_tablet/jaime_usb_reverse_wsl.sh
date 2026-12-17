#!/bin/sh
set -u

adb_win=/mnt/c/Users/negri/AppData/Local/Android/Sdk/platform-tools/adb.exe

while :; do
    serial=$("$adb_win" devices 2>/dev/null |
        tr -d '\r' |
        awk '$2 == "device" {print $1; exit}')

    if [ -n "$serial" ]; then
        tuneles=$("$adb_win" -s "$serial" reverse --list 2>/dev/null) || tuneles=

        for puerto in 8765 8080; do
            if ! printf '%s\n' "$tuneles" |
                grep -Fq "tcp:$puerto tcp:$puerto"; then
                if "$adb_win" -s "$serial" reverse \
                    "tcp:$puerto" "tcp:$puerto" >/dev/null 2>&1; then
                    echo "Túnel recuperado: tcp:$puerto"
                fi
            fi
        done
    fi

    sleep 5
done

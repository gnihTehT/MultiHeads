#!/bin/bash
cd "$(dirname "$0")"
rm -rf build_final
./arduino-cli.exe compile --verbose --fqbn "esp32:esp32:esp32c3:CDCOnBoot=cdc" --build-path build_final discord_epd > compile_final.log 2>&1
echo "EXITCODE=$?" >> compile_final.log

#!/bin/bash
set -u
cd -- "$(dirname -- "$0")" || exit 1
./core-installer --restore "$@"
result=$?
printf '\n按 Enter 关闭窗口。\n'
read -r _
exit "$result"

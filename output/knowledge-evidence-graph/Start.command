#!/bin/zsh
cd -- "${0:A:h}" || exit 1
exec /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 -B serve.py --port 5206

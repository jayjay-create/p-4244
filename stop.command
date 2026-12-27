#!/bin/zsh -l
# Double-click: ends the tool. The data stays.
cd "${0:a:h}" && python3.14 install.py --stop

@echo off
setlocal EnableExtensions
cd /d "%~dp0"
set "SLIMTRACK_API_BASE=http://127.0.0.1:12401"
python slimtrack_mcp.py

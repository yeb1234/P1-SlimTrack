@echo off
cd /d C:\ProjectYeb\P1D
echo ========================================
echo   SlimTrack AI Backend
echo   http://127.0.0.1:8001
echo   Frontend: http://127.0.0.1:8001/
echo ========================================
"C:\Users\yeb12\AppData\Local\Programs\Python\Python311\python.exe" -m uvicorn backend.main:app --host 0.0.0.0 --port 8001
pause

@echo off
cd /d C:\ProjectYeb\P1D
echo ========================================
echo   SlimTrack AI Backend (host dev, port 12401)
echo   API:      http://127.0.0.1:12401
echo   Frontend: http://127.0.0.1:12301/  (slimtrack-web nginx)
echo ========================================
"C:\Users\yeb12\AppData\Local\Programs\Python\Python311\python.exe" -m uvicorn backend.main:app --host 0.0.0.0 --port 12401
pause

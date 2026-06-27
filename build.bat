@echo off
C:
cd \Windows\Temp
D:
cd \soso\projects\Loong-agent
E:\server\Python314\python.exe build.py
if %ERRORLEVEL% NEQ 0 (
    echo BUILD_ERROR=%ERRORLEVEL%
) else (
    echo BUILD_DONE
)
pause

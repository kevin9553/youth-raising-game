@echo off
chcp 65001 >nul
cd /d "%~dp0"
where python >nul 2>nul || (echo 找不到 Python，請先到 https://www.python.org 安裝，安裝時勾選 Add python.exe to PATH & pause & exit /b)
echo 安裝需要的套件（第一次會比較久）...
python -m pip install --upgrade aiortc mss numpy websockets pyautogui
python home_host.py --setup
echo.
echo 現在啟動離家模式主機（之後開機會自動啟動）...
start "" pythonw "%~dp0home_host.py"
pause

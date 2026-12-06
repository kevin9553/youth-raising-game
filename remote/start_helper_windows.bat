@echo off
chcp 65001 >nul
cd /d "%~dp0"
where python >nul 2>nul || (echo 找不到 Python，請先到 https://www.python.org 安裝，安裝時勾選 Add python.exe to PATH & pause & exit /b)
python -c "import pyautogui" 2>nul || python -m pip install pyautogui
python remote_helper.py
pause

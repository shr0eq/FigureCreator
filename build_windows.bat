@echo off
REM Builds a standalone Windows .exe in dist\FigureCreator\FigureCreator.exe
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python이 설치되어 있지 않습니다.
    echo https://python.org 에서 Python 3.10+ 설치 시 "Add python.exe to PATH"를 꼭 체크하세요.
    pause
    exit /b 1
)

if not exist venv (
    echo Creating virtual environment...
    python -m venv venv
)

call venv\Scripts\activate.bat

echo Installing dependencies...
python -m pip install --upgrade pip >nul
pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] 의존성 설치에 실패했습니다.
    pause
    exit /b 1
)

if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

echo Building FigureCreator.exe ...
pyinstaller --windowed --noconfirm --name "FigureCreator" --icon resources\AppIcon.ico main.py
if errorlevel 1 (
    echo [ERROR] 빌드에 실패했습니다.
    pause
    exit /b 1
)

echo.
echo 빌드 완료: dist\FigureCreator\FigureCreator.exe
echo dist\FigureCreator 폴더 전체를 다른 Windows PC로 복사하면 그 PC에서도 실행할 수 있습니다.
pause

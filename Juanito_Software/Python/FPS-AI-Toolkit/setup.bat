@echo off
setlocal
cd /d "%~dp0" || exit /b 1

if not exist venv\Scripts\python.exe (
    echo Creando entorno virtual...
    py -3.11 -m venv venv || exit /b 1
)

set "PYTHON=venv\Scripts\python.exe"
echo Actualizando pip...
rem pip 24.0 incluido en Python 3.11.9 necesita activar los certificados de Windows.
set "CERTIFICADOS="
"%PYTHON%" -c "import pip, sys; sys.exit(tuple(map(int, pip.__version__.split('.')[:2])) >= (24, 2))"
if not errorlevel 1 set "CERTIFICADOS=--use-feature=truststore"
"%PYTHON%" -m pip install %CERTIFICADOS% --upgrade pip || exit /b 1

rem Solo las ruedas CUDA se descargan del indice de PyTorch.
for /f "delims=" %%P in ('findstr /B /L /C:"torch==" /C:"torchvision==" requirements.txt') do (
    "%PYTHON%" -m pip install --no-deps --index-url https://download.pytorch.org/whl/cu126 "%%P" || exit /b 1
)

echo Instalando dependencias...
"%PYTHON%" -m pip install -r requirements.txt || exit /b 1
"%PYTHON%" -m pip check || exit /b 1
echo Listo.

@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "QT_API=pyside6"
set "VENV_PY=.venv\Scripts\python.exe"

if exist "%VENV_PY%" goto :check_venv
goto :create_venv

:check_venv
"%VENV_PY%" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 goto :recreate_venv
goto :install_deps

:recreate_venv
echo Ambiente virtual antigo ou incompativel encontrado. Recriando...
if exist ".venv-incompativel" rmdir /s /q ".venv-incompativel"
move ".venv" ".venv-incompativel" >nul
goto :create_venv

:create_venv
echo Criando ambiente virtual...
py -3.14 -m venv .venv 2>nul || py -3.13 -m venv .venv 2>nul || py -3.12 -m venv .venv 2>nul || py -3.11 -m venv .venv 2>nul || py -3 -m venv .venv 2>nul || python -m venv .venv
if not exist "%VENV_PY%" goto :python_error
"%VENV_PY%" -c "import sys; print('Python do ambiente:', sys.version); raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 goto :python_error
goto :install_deps

:install_deps
echo Instalando dependencias de build. PySide6 e compativel com Python 3.14.
"%VENV_PY%" -m pip install --upgrade pip
"%VENV_PY%" -m pip install -r requirements-build.txt
if errorlevel 1 goto :install_error
"%VENV_PY%" -c "import PySide6, qasync, reportlab, PyInstaller; print('Dependencias OK.')"
if errorlevel 1 goto :install_error
goto :build

:build
"%VENV_PY%" -m unittest discover -s tests -v
if errorlevel 1 (
    echo ERRO: testes falharam. Build cancelado.
    pause
    exit /b 1
)
"%VENV_PY%" -m PyInstaller --noconfirm --clean NOC_Monitor.spec
if errorlevel 1 (
    echo ERRO no PyInstaller.
    pause
    exit /b 1
)
copy /y config.json dist\NOC_Monitor\config.json >nul
if exist settings.json copy /y settings.json dist\NOC_Monitor\settings.json >nul
echo.
echo Build pronto em dist\NOC_Monitor\
echo O config.json foi copiado para ao lado do NOC_Monitor.exe.
echo Para distribuir, envie a pasta dist\NOC_Monitor inteira.
pause
exit /b 0

:python_error
echo.
echo ERRO: nao encontrei um Python 3.10 ou mais novo utilizavel.
echo Instale o Python em https://www.python.org/downloads/ marcando
echo "Add python.exe to PATH" e rode este arquivo de novo.
pause
exit /b 1

:install_error
echo.
echo ERRO ao instalar as dependencias. Copie a mensagem acima e envie
echo para analise. Confira tambem sua conexao com a internet.
pause
exit /b 1

@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "QT_API=pyside6"
set "VENV_PY=.venv\Scripts\python.exe"
set "VENV_PYW=.venv\Scripts\pythonw.exe"
set "STAMP_FILE=.venv\noc-deps-stamp.txt"
set "STAMP=v2.0.6"

rem ============================================================
rem CAMINHO RAPIDO (uso diario): se o ambiente ja foi preparado,
rem abre direto com pythonw (sem console) e este .bat fecha na
rem hora. Nenhuma janela preta, nenhum teste piscando.
rem As janelas que piscavam antes eram os 4 lancamentos de
rem python.exe que este script fazia antes de abrir o programa
rem (versao, imports, check_config e o programa).
rem ============================================================
if not exist "%VENV_PYW%" goto :setup
if not exist "%STAMP_FILE%" goto :setup
set /p CURRENT_STAMP=<"%STAMP_FILE%"
if not "%CURRENT_STAMP%"=="%STAMP%" goto :setup
start "" "%VENV_PYW%" main.py %*
exit /b 0

:setup
echo Preparando o NOC Monitor (so acontece na primeira vez ou ao atualizar)...
if exist "%VENV_PY%" goto :check_venv
goto :create_venv

:check_venv
"%VENV_PY%" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 goto :recreate_venv
"%VENV_PY%" -c "import PySide6, qasync, reportlab" >nul 2>nul
if errorlevel 1 goto :install_deps
goto :finish_setup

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
echo Instalando dependencias. O PySide6 e compativel com o Python 3.14.
"%VENV_PY%" -m pip install --upgrade pip
"%VENV_PY%" -m pip install -r requirements.txt
if errorlevel 1 goto :install_error
"%VENV_PY%" -c "import PySide6, qasync, reportlab; print('Dependencias OK.')"
if errorlevel 1 goto :install_error
goto :finish_setup

:finish_setup
"%VENV_PY%" tools\check_config.py
> "%STAMP_FILE%" echo %STAMP%
rem Atalho na Area de Trabalho: e por ele que voce abre no dia a dia,
rem com o icone do programa. Este .bat vira so instalador/atualizador.
powershell -NoProfile -WindowStyle Hidden -Command "$ws=New-Object -ComObject WScript.Shell; $lnk=$ws.CreateShortcut([Environment]::GetFolderPath('Desktop')+'\NOC Monitor.lnk'); $lnk.TargetPath='%~dp0.venv\Scripts\pythonw.exe'; $lnk.Arguments='\"%~dp0main.py\"'; $lnk.WorkingDirectory='%~dp0'; $lnk.IconLocation='%~dp0assets\icon.ico'; $lnk.Description='NOC Monitor - Scan de Rede'; $lnk.Save()" >nul 2>nul
echo.
echo Pronto. Criei o atalho "NOC Monitor" na sua Area de Trabalho.
echo Daqui pra frente, abra por ele. Este run_windows.bat so e
echo necessario de novo se voce atualizar o programa.
echo Abrindo o NOC Monitor...
start "" "%VENV_PYW%" main.py %*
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
echo para analise. Confira tambem sua conexao com a internet, necessaria
echo apenas nesta primeira instalacao.
pause
exit /b 1

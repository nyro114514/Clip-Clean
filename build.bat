@echo off
setlocal
cd /d "%~dp0"

set "PYTHON=python"
where py >nul 2>nul
if %errorlevel%==0 set "PYTHON=py -3"

if not exist assets mkdir assets
%PYTHON% -c "from PIL import Image; from clipclean.tray import make_icon_image; make_icon_image(256).save('assets/icon.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])"

%PYTHON% -m PyInstaller --noconfirm --clean --noconsole --onefile --icon "assets\icon.ico" --name ClipClean --paths . --add-data "clipclean\rules\ai_guide.md;clipclean\rules" clipclean\main.py
if errorlevel 1 exit /b 1

%PYTHON% -m PyInstaller --noconfirm --clean --console --onefile --name clipclean-cli --paths . --add-data "clipclean\rules\ai_guide.md;clipclean\rules" clipclean\cli.py
if errorlevel 1 exit /b 1

if not exist release mkdir release
copy /Y "dist\ClipClean.exe" "release\ClipClean.exe" >nul
copy /Y "dist\clipclean-cli.exe" "release\clipclean-cli.exe" >nul
echo.
echo Built: release\ClipClean.exe and release\clipclean-cli.exe
echo Data will be stored in release\data on first run.
endlocal

@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo   Building Ojas Desktop Application (.exe)
echo ============================================

echo [1/3] Building frontend production bundle...
pushd frontend
call npm run build
if errorlevel 1 (
    popd
    echo Frontend build failed!
    exit /b 1
)
popd

echo [2/3] Packaging Ojas.exe with PyInstaller...
runtime\venv\Scripts\pyinstaller.exe --noconfirm --clean Ojas.spec
if errorlevel 1 (
    echo PyInstaller packaging failed!
    exit /b 1
)

echo [3/3] Checking for Inno Setup 6 to build OjasSetup.exe...
if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" (
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\ojas_setup.iss
    echo Installer ready at: dist\installer\OjasSetup.exe
) else (
    echo Inno Setup 6 not found. Portable desktop app ready at: dist\Ojas\Ojas.exe
    echo To build OjasSetup.exe, install Inno Setup 6 and run:
    echo   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\ojas_setup.iss
)

echo.
echo Build complete!
echo Note: Place your GGUF model at "dist\Ojas\models\ojas.gguf" or "%%LOCALAPPDATA%%\Ojas\models\ojas.gguf".
endlocal

@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0runtime\pythonw.exe" (
    set "TCL_LIBRARY=%~dp0runtime\tcl\tcl8.6"
    set "TK_LIBRARY=%~dp0runtime\tcl\tk8.6"
    start "" "%~dp0runtime\pythonw.exe" -B -m uniform_modding.team_mock_neck.editor %*
    exit /b
)
if exist "%LOCALAPPDATA%\Programs\Python\Python311\pythonw.exe" (
    start "" "%LOCALAPPDATA%\Programs\Python\Python311\pythonw.exe" -B -m uniform_modding.team_mock_neck.editor %*
    exit /b
)
where pyw.exe >nul 2>nul
if not errorlevel 1 (
    start "" pyw.exe -3 -B -m uniform_modding.team_mock_neck.editor %*
    exit /b
)
echo Start the packaged Team Mock Neck download or install Python 3.11 or later with Tk and Pillow.
pause

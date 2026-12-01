@echo off
rem Usage (from CMD): call activate_csd.bat "D:\path\to\csd-python-api"
rem Or set CSD_API_HOME to that directory before calling this script.
if not "%~1"=="" set "CSD_API_HOME=%~1"
if not defined CSD_API_HOME (
    echo Enter the full csd-python-api installation directory ^(the folder containing miniconda^):
    set /p "CSD_API_HOME=CSD_API_HOME: "
)
if not defined CSD_API_HOME (
    echo ERROR: CSD_API_HOME was not provided. 1>&2
    exit /b 1
)
if not exist "%CSD_API_HOME%\miniconda\python.exe" (
    echo ERROR: Python not found: "%CSD_API_HOME%\miniconda\python.exe" 1>&2
    exit /b 1
)
if not exist "%CSD_API_HOME%\miniconda\Scripts\activate.bat" (
    echo ERROR: Activation script not found: "%CSD_API_HOME%\miniconda\Scripts\activate.bat" 1>&2
    exit /b 1
)
call "%CSD_API_HOME%\miniconda\Scripts\activate.bat"
if errorlevel 1 (
    echo ERROR: Could not activate the CSD Python environment. 1>&2
    exit /b 1
)
cd /d "%~dp0"
echo CSD Python environment ready. Python executable:
python -c "import sys; print(sys.executable)"
if errorlevel 1 exit /b 1

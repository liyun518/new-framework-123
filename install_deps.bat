@echo off
setlocal EnableExtensions EnableDelayedExpansion

REM =============================================================
REM  Install Python dependencies for this project
REM  - Uses requirements.txt in the current directory
REM  - Tries to use python -m pip to avoid PATH issues
REM  - Optionally uses Tsinghua PyPI mirror for faster installs
REM =============================================================

title Install Dependencies

echo [INFO] Working directory: %~dp0
pushd "%~dp0" >nul 2>&1

if not exist "requirements.txt" (
  echo [ERROR] requirements.txt not found in: %~dp0
  echo [HINT] Please put this .bat in the project root directory.
  popd
  exit /b 1
)

REM --- Find python ---
echo [INFO] Checking Python...
where python >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Python not found in PATH.
  echo [HINT] Install Python 3.x and ensure "Add Python to PATH" is enabled.
  popd
  exit /b 1
)

REM --- Ensure pip available ---
echo [INFO] Checking pip...
python -m pip --version >nul 2>&1
if errorlevel 1 (
  echo [WARN] pip not available. Trying to bootstrap with ensurepip...
  python -m ensurepip --upgrade >nul 2>&1
)

python -m pip --version >nul 2>&1
if errorlevel 1 (
  echo [ERROR] pip is still not available.
  echo [HINT] Reinstall Python with pip included.
  popd
  exit /b 1
)

REM --- Upgrade pip tooling (best effort) ---
echo [INFO] Upgrading pip/setuptools/wheel (best effort)...
python -m pip install -U pip setuptools wheel >nul 2>&1

REM --- Optional mirror ---
set "USE_MIRROR=1"
if /I "%USE_MIRROR%"=="1" (
  set "PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple"
  echo [INFO] Using mirror: %PIP_INDEX_URL%
  echo [INFO] Installing from requirements.txt ...
  python -m pip install -r requirements.txt -i %PIP_INDEX_URL% --trusted-host pypi.tuna.tsinghua.edu.cn
) else (
  echo [INFO] Installing from requirements.txt ...
  python -m pip install -r requirements.txt
)

if errorlevel 1 (
  echo.
  echo [ERROR] Dependency installation failed.
  echo [HINT] You can try running this again, or disable mirror by setting USE_MIRROR=0.
  popd
  exit /b 1
)

echo.
echo [OK] All dependencies installed successfully.
echo.
popd
pause
endlocal

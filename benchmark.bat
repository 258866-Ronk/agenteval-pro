@echo off
setlocal
pushd "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
chcp 65001 >nul
py -3 -c "import sys;sys.exit(sys.version_info[:2] < (3,9))" >nul 2>&1
if not errorlevel 1 (
  py -3 bench.py --open
  goto :finish
)
python -c "import sys;sys.exit(sys.version_info[:2] < (3,9))" >nul 2>&1
if not errorlevel 1 (
  python bench.py --open
  goto :finish
)
echo Please install Python 3.9 or newer and add it to PATH.
popd
pause
exit /b 2
:finish
set "code=%ERRORLEVEL%"
echo.
echo Local HTML report: reports\bench\index.html
popd
pause
exit /b %code%

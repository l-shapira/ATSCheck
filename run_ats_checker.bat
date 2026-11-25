@echo off
setlocal
title ATS Resume Checker and Optimizer

echo ============================================================
echo           ATS Resume Review and Optimization Engine
echo ============================================================
echo.
echo Select an option to start:
echo   [1] Launch Graphical User Interface (GUI)
echo   [2] Launch Interactive Console Wizard (Folder / Master Bullets)
echo   [3] Build Standalone Windows Executable (dist\ATSChecker.exe)
echo   [4] Run Automated Test Suite (pytest)
echo   [5] Exit
echo.
set /p choice="Enter choice [1-5] (default 1): "

if "%choice%"=="" set choice=1

if "%choice%"=="1" (
    echo Launching GUI...
    if exist .venv\Scripts\python.exe (
        .venv\Scripts\python.exe ats_checker_gui.py
    ) else (
        python ats_checker_gui.py
    )
    goto end
)

if "%choice%"=="2" (
    echo Launching Interactive Console...
    if exist .venv\Scripts\python.exe (
        .venv\Scripts\python.exe ats_app.py --interactive
    ) else (
        python ats_app.py --interactive
    )
    pause
    goto end
)

if "%choice%"=="3" (
    call build_exe.bat
    goto end
)

if "%choice%"=="4" (
    echo Running tests...
    if exist .venv\Scripts\python.exe (
        .venv\Scripts\python.exe -m pytest
    ) else (
        python -m pytest
    )
    pause
    goto end
)

:end
endlocal

@echo off
setlocal
echo ============================================================
echo          Building Standalone ATSChecker Executable
echo ============================================================
echo.

set PYTHON_CMD=python
if exist .venv\Scripts\python.exe set PYTHON_CMD=.venv\Scripts\python.exe

echo Using Python: %PYTHON_CMD%
echo Installing / verifying build dependencies...
%PYTHON_CMD% -m pip install --quiet pyinstaller requests beautifulsoup4 pdfplumber python-docx rapidfuzz sentence-transformers torch wordfreq pycountry pywin32

echo.
echo Building dist\ATSChecker.exe with PyInstaller...
%PYTHON_CMD% -m PyInstaller --clean --noconfirm ATSChecker.spec

echo.
if exist dist\ATSChecker.exe (
    echo ============================================================
    echo SUCCESS: dist\ATSChecker.exe has been built successfully!
    echo You can distribute dist\ATSChecker.exe to run independently
    echo without requiring Python or AI agents.
    echo ============================================================
) else (
    echo FAILED: Please check the build output above for errors.
)

pause
endlocal

@echo off
echo Installing Agentseeai...
python -m pip install --upgrade pip
python -m pip install -e "%~dp0."
echo.
echo Optional (for OCR): python -m pip install pytesseract
echo Optional (Windows UI tree): python -m pip install uiautomation
echo.
echo Done. Test with: agentseeai doctor
pause

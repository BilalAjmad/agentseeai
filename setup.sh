#!/bin/bash
set -e
cd "$(dirname "$0")"
echo "Installing Agentseeai..."
python3 -m pip install --upgrade pip
python3 -m pip install -e .
echo ""
echo "Optional (for OCR): python3 -m pip install pytesseract"
echo "Optional (Linux UI tree): sudo apt install python3-gi gir1.2-atspi-2.0"
echo "Optional (macOS UI tree): python3 -m pip install atomacos"
echo ""
echo "Done. Test with: agentseeai doctor"

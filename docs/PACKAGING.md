# Optional Windows Executable Packaging (PyInstaller)

Normal usage does **not** require building an executable — `setup.bat` and `run.bat` work out of the box without administrator privileges.

To build an optional standalone Windows folder bundle (`dist/CDSCORegulatoryEngine/CDSCORegulatoryEngine.exe`):

1. Install PyInstaller inside the project virtual environment:
   ```bat
   .venv\Scripts\python.exe -m pip install pyinstaller
   ```
2. Run PyInstaller with the included spec:
   ```bat
   .venv\Scripts\pyinstaller.exe packaging\cdsco_engine.spec
   ```
3. Distribute `dist\CDSCORegulatoryEngine\`.

All mutable SQLite databases, downloaded PDFs, sync packages, and logs remain safely stored in `%LOCALAPPDATA%\CDSCORegulatoryEngine\`, never inside the installed executable directory.

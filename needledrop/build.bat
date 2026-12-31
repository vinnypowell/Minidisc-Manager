@echo off
cd /d "%~dp0"
python tests\test.py . || exit /b 1
python tests\surround_test.py . || exit /b 1
python tests\player_test.py . || exit /b 1
set "MDM=%~dp0..\HiMD-Manager"
set "TTS=%LOCALAPPDATA%\MiniDiscManager\tts-bundle"
set "MODELS=%LOCALAPPDATA%\MiniDiscManager\smart\spleeter"
python -m PyInstaller --noconfirm --clean --windowed --name Needledrop --icon "%~dp0needledrop.ico" --add-data "%~dp0index.html;." --add-data "%~dp0crate.js;." --add-data "%~dp0i18n.js;." --add-data "%~dp0lang.js;." --add-data "%~dp0lang_help.js;." --add-data "%~dp0decks;decks" --add-data "%MDM%\runtime\ffmpeg.exe;runtime" --add-data "%MDM%\runtime\LICENSE-ffmpeg.txt;runtime" --add-data "%MODELS%;models\spleeter" --add-data "%TTS%\piper;tts\piper" --add-data "%TTS%\voices;tts\voices" --collect-all onnxruntime --hidden-import player --hidden-import barcode --hidden-import winput --collect-all sounddevice --collect-all _sounddevice_data --hidden-import cv2 --collect-all zxingcpp --distpath "%TEMP%\needledrop-build\dist" --workpath "%TEMP%\needledrop-build\work" --specpath "%TEMP%\needledrop-build" app.py
if errorlevel 1 exit /b 1
rem PortAudio's ASIO builds are never loaded (the Sony is driven by asio.py): leave them out
del /q "%TEMP%\needledrop-build\dist\Needledrop\_internal\_sounddevice_data\portaudio-binaries\*-asio.dll"

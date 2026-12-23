@echo off
cd /d "%~dp0"
python tests\test.py . || exit /b 1
python tests\surround_test.py . || exit /b 1
python tests\player_test.py . || exit /b 1
set "MDM=%~dp0.."
set "TTS=%LOCALAPPDATA%\MiniDiscManager\tts-bundle"
set "MODELS=%LOCALAPPDATA%\MiniDiscManager\smart\spleeter"
python -m PyInstaller --noconfirm --clean --windowed --name Needledrop --icon "%~dp0needledrop.ico" --add-data "%~dp0index.html;." --add-data "%~dp0crate.js;." --add-data "%~dp0decks;decks" --add-data "%MDM%\runtime\ffmpeg.exe;runtime" --add-data "%MDM%\runtime\LICENSE-ffmpeg.txt;runtime" --add-data "%MODELS%;models\spleeter" --add-data "%TTS%\piper;tts\piper" --add-data "%TTS%\voices\en_GB-jenny_dioco-medium.onnx;tts\voices" --add-data "%TTS%\voices\en_GB-jenny_dioco-medium.onnx.json;tts\voices" --add-data "%TTS%\voices\en_GB-alba-medium.onnx;tts\voices" --add-data "%TTS%\voices\en_GB-alba-medium.onnx.json;tts\voices" --add-data "%TTS%\voices\en_GB-northern_english_male-medium.onnx;tts\voices" --add-data "%TTS%\voices\en_GB-northern_english_male-medium.onnx.json;tts\voices" --collect-all onnxruntime --hidden-import player --hidden-import barcode --hidden-import winput --collect-all sounddevice --collect-all _sounddevice_data --hidden-import cv2 --collect-all zxingcpp --distpath "%TEMP%\needledrop-build\dist" --workpath "%TEMP%\needledrop-build\work" --specpath "%TEMP%\needledrop-build" app.py
if errorlevel 1 exit /b 1
rem PortAudio's ASIO builds are never loaded (the Sony is driven by asio.py): leave them out
del /q "%TEMP%\needledrop-build\dist\Needledrop\_internal\_sounddevice_data\portaudio-binaries\*-asio.dll"

@echo off
chcp 65001 >nul
title 咕咕机 G4 打印助手
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo 没有找到 python。请先安装 Python 3.9 以上版本并勾选 "Add to PATH"。
  pause
  exit /b 1
)
python -c "import serial, PIL" >nul 2>nul
if errorlevel 1 (
  echo 缺少依赖，正在安装 pyserial 和 Pillow ...
  python -m pip install -i https://mirrors.aliyun.com/pypi/simple/ pyserial pillow pypdfium2
)
python -c "import pypdfium2" >nul 2>nul
if errorlevel 1 (
  echo 安装 PDF 支持组件 ...
  python -m pip install -i https://mirrors.aliyun.com/pypi/simple/ pypdfium2
)
if "%~1"=="" (
  python g4gui.py
) else (
  python g4gui.py "%~1"
)
if errorlevel 1 pause

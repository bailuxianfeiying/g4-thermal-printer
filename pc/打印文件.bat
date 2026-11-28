@echo off
chcp 65001 >nul
cd /d "%~dp0"
if "%~1"=="" (
  echo 用法: 把 PDF 或图片拖到本文件上，或在命令行执行
  echo    打印文件.bat "C:\某个文件.pdf"
  pause
  exit /b 0
)
python g4cli.py print %*
echo.
pause

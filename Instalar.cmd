@echo off
setlocal
title Instalar o Clipper
cd /d "%~dp0"
set "FALTA="
for %%P in (uv npm ffmpeg ffprobe) do (
  where %%P >nul 2>nul || (
    echo Falta instalar: %%P
    set "FALTA=1"
  )
)
if defined FALTA (
  echo.
  echo Instale o que falta, seguindo o README.md, feche esta janela e tente de novo.
  pause
  exit /b 1
)
where claude >nul 2>nul || echo Aviso: o Claude Code nao foi encontrado. Sem ele, o Clipper transcreve, mas nao escolhe os cortes.

echo [1/4] Bibliotecas do programa
call uv sync --project backend || goto falhou
echo [2/4] Bibliotecas da tela
call npm ci --prefix frontend || goto falhou
echo [3/4] Montando a tela
call npm run build --prefix frontend || goto falhou
echo [4/4] Icone na Area de Trabalho
call "%~dp0clipper.cmd" atalho || goto falhou
echo.
echo Pronto. Abra o Clipper pelo icone na Area de Trabalho.
pause
exit /b 0

:falhou
echo.
echo A instalacao parou no passo acima. Veja a mensagem de erro.
pause
exit /b 1

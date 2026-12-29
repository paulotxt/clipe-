---
name: ffmpeg-vertical
description: Regras para cortar, enquadrar em 9:16, ajustar áudio e exportar com FFmpeg. Use ao mexer em renderização, prévia, enquadramento, volume ou codificador.
---
# FFmpeg vertical

O código está em `backend/app/editing` e `backend/app/render`. O formato do plano está em `docs/ARCHITECTURE.md`.

## Regras
- Abrir o vídeo só por `frames.open_args` e `frames.grid`. Outro jeito de abrir muda qual é o quadro N.
- Cortar por quadro (`trim=start_frame`) e o áudio por amostra calculada do mesmo quadro. Nunca por segundos.
- Medir o volume depois de cortar. Pico no limitador em -2 dB, para o pico real ficar abaixo de -1 dBTP.
- Recorte em `yuv420p` anda de 2 em 2 pixels e treme. Com movimento: ampliar, converter para 4:4:4, recortar.
- Trocas de câmera são achadas em todos os quadros. A 5 por segundo, o enquadramento mudaria fora da hora.
- HLG e PQ passam por `zscale` + `tonemap` antes do H.264. Marcar BT.709 na saída.
- Escrever em arquivo temporário e renomear no fim. Contar os quadros antes de aceitar.
- `cv2` não abre caminho com acento: usar buffer, ou quadros vindos do FFmpeg.

## Enquadramento
- Um rosto: câmera parada na mediana; só anda se ele sai da zona central.
- Duas pessoas que cabem: centro entre elas. Não cabem, rosto pequeno no canto ou sem rosto: fundo desfocado.
- Tela dividida e jogo com câmera: ainda não existem.

## Antes de dizer pronto
- `uv run pytest tests/test_edicao.py`: clarão e bipe medem a sincronia no arquivo pronto.
- Em vídeo real, extrair quadros e olhar: início, meio, fim, vizinhos de cada troca de câmera e os quadros em que o rosto fica mais longe do centro.
- Medir LUFS e pico do arquivo pronto.

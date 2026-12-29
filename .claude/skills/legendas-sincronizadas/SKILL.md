---
name: legendas-sincronizadas
description: Regras para gerar legendas ASS animadas e sincronizadas por palavra, com estilos e áreas seguras. Use ao mexer em legendas, remoção de silêncios, fontes ou texto na tela.
---
# Legendas sincronizadas

`editing/captions.py`: tempo das palavras e estilos. `render/subtitles.py`: telas, posição, animação e ASS. Testes em `tests/test_legendas.py`.

## Tempo
- O plano guarda quadros do original. O tempo na tela só é calculado ao gerar, descontando as pausas. O teste com clarão e bipe prova isso no vídeo pronto.
- A palavra começa a surgir 0,1 s antes de ser ouvida.
- Corrigir ou traduzir muda só o texto. Não refaz a transcrição.

## ASS no libass
- `Fontsize` mede a altura da linha da fonte, não a letra. As fontes do projeto têm linha de 1,2; `_ass()` converte.
- Cada palavra é um evento com posição própria, calculada por `widths.json`. Fonte nova exige refazer esse arquivo.
- Contorno mais `\blur` desfoca só o contorno: serve de sombra.
- `BorderStyle 4` faz uma caixa só para o texto todo; a folga é o valor de `Shadow`.
- Texto da IA ou da fala passa por `_escape`: `{`, `}` e `\` são comandos.
- Fontes embutidas em `[Fonts]`. O FFmpeg abre na pasta do vídeo e recebe só o nome do arquivo ASS, então caminho com acento, espaço ou apóstrofo não atrapalha.

## Visual
- Nada fora de `safe_areas.json`, nem durante a animação: por isso a palavra forte cresce até o tamanho, sem passar dele.
- Enquanto o gancho está logo acima da legenda, só uma linha de legenda.
- Nenhuma tela passa por cima de pausa ou de fim de frase, e evita terminar em "de" ou "que".
- Sempre extrair quadros e olhar: camisa clara, rosto baixo no quadro, palavra comprida.
- Sem logo, marca d'água, link ou texto promocional na versão do TikTok.

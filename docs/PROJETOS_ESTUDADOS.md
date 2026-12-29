# Projetos abertos estudados

Lista enviada pelo usuário em 28/12/2026, com 14 projetos. O código foi lido, nunca executado. Nada foi copiado: o Clipper usa ideias, com código próprio e sem dependência nova. ViralCutter e operator-clipper são GPL-3.0; com código deles dentro, o Clipper só poderia ser distribuído ou vendido com o código aberto na mesma licença.

"Já tinha" quer dizer que o Clipper fazia aquilo antes desta lista. O que está em "Ficou de fora" não existe no Clipper.

| Projeto | Licença | O que entrou | Já tinha | Ficou de fora, e por quê |
|---|---|---|---|---|
| [autoclip](https://github.com/zhouxiaoka/autoclip) | MIT | Esticar trecho curto com as falas vizinhas (D64) | Encaixe nas frases, remoção de repetidos | "Clone Style" e calendário: essa parte do código não estava na cópia baixada, então não foi estudada. Capa: depois |
| [openshorts](https://github.com/mutonby/openshorts) | MIT | Jogo com câmera (D61); editar clicando nas palavras (D63) | Seguir o rosto, cortar pausas | Duas pessoas empilhadas: falta vídeo real para testar (D28). Publicação por robô: contra as regras |
| [AI-Youtube-Shorts-Generator](https://github.com/Anil-matcha/AI-Youtube-Shorts-Generator) | MIT | Critérios de revelação, conflito, opinião e frase citável (D64) | Blocos com sobreposição, nota com motivo | A divisão em blocos dele parece somar o tempo duas vezes em vídeo longo: não usar |
| [clips-studio](https://github.com/ColinGPT9/clips-studio) | Apache-2.0 | Sinais de som e imagem (D69) | Editor na própria tela | Plugins: complexidade sem uso hoje |
| [opensource-clipping](https://github.com/NaufalRizqullah/opensource-clipping) | MIT | Jogo com câmera (D61) | Gancho na abertura | "Mais assistido" do YouTube: depende de ferramenta que baixa do YouTube, fora das regras |
| [ViralCutter](https://github.com/RafaelGodoyEbert/ViralCutter) | GPL-3.0 | Nada | Legenda traduzida no tempo da fala | Duas pessoas (D28). Exportar para o Premiere: depois |
| [cutawan](https://github.com/JeremySNR/cutawan) | MIT | Busca do desfecho após o trecho (D64), vícios e repetições (D65), conferência do vídeo pronto (D66) | Pausas, volume em -14 LUFS | Linha do tempo para DaVinci e Premiere: depois. Imagens de apoio: criariam conteúdo que não é do vídeo |
| [operator-clipper](https://github.com/theoperatorlogs/operator-clipper) | GPL-3.0 | Nada | Notas por critério | Risada e grito: exige outro modelo. Chat ao vivo: fora do escopo |
| [ai-stream-clipper](https://github.com/arcticloud/ai-stream-clipper) | MIT | Picos de volume (D69) | Câmera em cima do jogo (D61), começo e fim no silêncio | |
| [ClipKaro](https://github.com/allthingsaman/ClipKaro) | MIT | Mostrar à IA a fala que vem depois do corte (D64), achar ação sem fala pelas imagens (D69) | Leitura final separada da primeira escolha | Abrir com a melhor frase: muda a ordem da fala e pode distorcer o sentido |
| [livecut-ai](https://github.com/Teodorox/livecut-ai) | MIT | Nada | Teto de gasto antes de usar a IA | Picos do chat ao vivo: fora do escopo |
| [cortes-skill](https://github.com/viktorkav/cortes-skill) | MIT | Situação, tensão e desfecho; desvios a evitar (D64) | Riscos a conferir em cada corte | Marcadores no DaVinci: depois |
| [autoshorts](https://github.com/divyaprakash0426/autoshorts) | Apache-2.0 | Cálculo de ação, com método mais leve (D69) | Nada equivalente | O método original exige placa de vídeo ou pacote pesado |
| [auto-vertical-reframe](https://github.com/KazKozDev/auto-vertical-reframe) | MIT | Nada | Movimento suave e reinício na troca de cena | Depende do Ultralytics YOLO, com licença AGPL-3.0 ou paga: ruim se o Clipper for vendido |

## Estilos de legenda

Os projetos somam dezenas de estilos prontos, que na maioria repetem as mesmas poucas ideias com outra cor ou letra. Cada ideia que faltava virou um estilo (D68):

| Estilo no Clipper | Ideia | Onde foi vista |
|---|---|---|
| Caixa | Caixa colorida acompanha a palavra falada | cutawan (Hormozi, Pill, Lemon, Bubble), openshorts (Pill, Lime box) |
| Karaokê | Frase inteira na tela, acendendo palavra a palavra | cutawan (Karaoke, Sweep), openshorts, livecut-ai, opensource-clipping |
| Palavra | Uma palavra grande por vez | openshorts (One word) |
| Etiqueta | Faixa escura atrás da frase | autoclip (high contrast), livecut-ai (faixa) |
| Neon | Brilho colorido em volta da letra | cutawan (Neon), openshorts (Neon, Cyber, Gold Glow), livecut-ai (neon) |

"Destaque" já fazia o papel de Beast, Pop e Hormozi amarelo; "Limpo", o de Minimal, Clean e Whisper.

Ficaram de fora: letras como Anton e Poppins, que exigem baixar fontes; escolha livre de cor; emojis; balão de quadrinho.

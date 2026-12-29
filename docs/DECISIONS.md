# Decisões

Formato: decisão, motivo e como mudar. Dependência nova entra na tabela do fim.

## Respostas do usuário (27/12/2026)
- Conteúdo variado: gameplay, podcast e assuntos em alta, em português e em outros idiomas.
- IA: a própria conta do Claude, alternando entre Opus, Sonnet e Haiku.
- Duração típica: de 1h30 a 3 horas.
- Google Cloud e TikTok for Developers: ainda não tem. Quer ajuda pelo Chrome na hora.

## Decisões

**D1. IA pelo Claude Code local (`claude -p`), com o login do usuário.** Pedido do usuário, sem chave de API. Testado em 27/12/2026 com Haiku 5.5: devolveu JSON válido em 4,2 s. Trocar é escrever outro provedor.

**D2. Modelo padrão: Opus 5.6, com troca por vídeo para Sonnet 5.6 ou Haiku 5.5.** A escolha dos trechos é o que define a qualidade. Na comparação da Sprint 2 foi o mais rigoroso. Trocar: `--modelo` ou `CLIPPER_AI_MODEL`.

**D3. Teto padrão: equivalente a US$ 2,50 por análise.** O usuário não definiu valor. Pelo plano não há cobrança por chamada, mas o uso consome o limite do Claude. Se a estimativa passa do teto, nada é gasto. Trocar: `--teto` ou `CLIPPER_AI_BUDGET_USD`.

**D4. ChatGPT, Gemini e venda ficam fora agora.** O pedido prioriza o Claude e exclui múltiplos usuários. Para vender, login do Claude.ai dentro do app é proibido: ver `API-LIMITS.md`.

**D5. Transcrição padrão: `small`, em CPU, `int8`, `beam_size=1`.** Medido em uma narração real em português de 142 s, contra o roteiro: `small` errou 20% das palavras em 0,20x da duração; `medium` errou 14% em 0,51x. O roteiro é difícil (nomes próprios e termos acadêmicos). `beam_size=5` não melhorou. Trocar: variável `CLIPPER_WHISPER_MODEL=medium`. Reavaliar com vídeos típicos na Sprint 2.

**D6. Transcrição gravada por blocos.** Sem isso, matar o worker perde até horas de trabalho.

**D7. Codificação por CPU (`libx264`, `veryfast`, crf 18).** Medido em 15 s reais de podcast: 7,7 s, com qualidade igual à dos modos lentos. A GPU Intel levou 4,4 s, ao contrário do teste sintético da Sprint 0, mas exigiria um segundo caminho para quando faltar. Trocar se a exportação incomodar.

**D8. Python 3.12 em `backend/.venv`, criado com `uv`.** `faster-whisper` 1.2.1 falha ao abrir arquivos com o `av` atual. O Clipper decodifica com FFmpeg e entrega o áudio pronto, então a falha não o afeta. O Python global não foi alterado.

**D9. Projeto separado do `OS STREAMER CLIP`.** O objetivo é parecido, mas aquele monitora lives e várias contas. Nada foi copiado nem alterado.

**D10. TikTok: exportação manual é a entrega principal.** A revisão recusa apps de uso pessoal.

**D11. Sem Docker, Redis ou Celery.** SQLite e um worker bastam para um usuário.

**D15. Aprovação em dois registros: corte e arquivo final.** O usuário aprova pela prévia, mas o arquivo enviado é a exportação final, com outro hash. A confirmação de publicação, que já existia no pedido, passa a guardar o hash do final. A alternativa é exportar em qualidade final antes de aprovar, o que gasta mais tempo.

**D14. O vídeo local é usado onde está, sem cópia.** Economiza de 11 a 67 GB por vídeo. Se ele mudar ou sumir, a tarefa para com aviso. Só vídeo de link é guardado em `data/`.

**D17. Um worker por vez, por trava do sistema operacional.** Ela some se o processo morrer, então ao ligar o worker recupera tudo que ficou em andamento, sem esperar prazo. Após 3 quedas seguidas na mesma tarefa, ela falha com aviso.

**D18. Cada trecho de fala é transcrito separado.** O filtro de silêncio da biblioteca colocou uma palavra 27 segundos antes da hora no vídeo de teste. Separado, o erro sumiu.

**D19. Vídeo sem áudio é recusado.** A seleção depende da fala.

**D20. `sqlite3` da biblioteca padrão, com migrações em SQL numerado.** Sem ORM: são poucas tabelas.

**D21. Duas leituras: uma procura, outra julga.** A segunda recebe só o texto de cada trecho, sem o resto do vídeo, porque o aceite é o trecho se entender sozinho. Ela pode apertar o trecho e reprovar.

**D22. A IA trabalha com frases, não com os segmentos da transcrição.** Os segmentos quebram no meio da frase. As frases vêm da pontuação e das pausas.

**D23. Legenda, gancho, títulos e textos sempre em português.** Resposta do usuário em 27/12/2026; resolve também a D12. O áudio fica no original.

**D24. O corte é um plano em JSON, e prévia e final saem dele.** Mudou o plano, nasce uma versão nova. A antiga fica guardada.

**D25. Tudo na grade de quadros, em FPS constante.** O áudio é cortado pela contagem de quadros, não por segundos. Sem isso, cada pausa removida somaria um atraso.

**D26. Pausa só sai com o áudio baixo e sem palavra na transcrição.** Mínimo de 0,6 s, com folga de 0,2 s depois da fala e 0,12 s antes. Com música ou jogo ao fundo, nada é removido. Preferi deixar pausa sobrando a cortar sílaba.

**D27. Câmera parada por tomada.** Ela só anda se a pessoa sai da zona central, em um movimento suave. Volta ao zero em cada troca de câmera.

**D28. Fundo desfocado quando não há um rosto claro.** Vale para vídeo sem rosto (ou com rosto em menos da metade do corte, para não ficar alternando), duas pessoas que não cabem juntas e rosto pequeno no canto. Tela dividida para duas pessoas fica indisponível até haver um vídeo real para testar; "jogo com câmera" veio na D61.

**D29. HDR vira cor comum (BT.709).** YouTube e TikTok aceitam HDR, mas a conversão deles é imprevisível.

**D30. Legenda animada no estilo do usuário.** Pedido em 27/12/2026. As referências foram legendas já aprovadas por ele em trabalhos anteriores. As palavras entram com a fala, começando 0,1 s antes; a mais importante ganha uma linha própria, grande e em ciano; frases sem palavra forte ficam simples. Movimento curto, sem quicar. São 3 estilos: `cascata`, `limpo` e `destaque`.

**D31. Fontes DM Sans SemiBold e Black.** É a fonte das legendas do usuário e tem licença livre (OFL). A Integral CF e a Future History, da Cascata original, são do catálogo do CapCut e não podem ir no projeto. As cópias foram reduzidas ao alfabeto latino e renomeadas "Clipper Texto" e "Clipper Forte"; larguras das letras em `fonts/widths.json`.

**D32. Área segura única, com a margem mais apertada das duas redes.** Em 1080×1920: 288 em cima, 672 embaixo, 120 à esquerda, 192 à direita, em `render/safe_areas.json`. As redes não publicam números para vídeo comum; são medidas de terceiros sobre os modelos de anúncio ([YouTube](https://adwave.com/tools/safe-zones), [TikTok](https://www.manypixels.co/blog/social-media-design/tiktok-ad-specs)).

**D33. Ouvir de novo só os trechos escolhidos.** O `small` erra palavras que aparecem na legenda. Usar o `medium` no vídeo inteiro triplicaria a espera; nos trechos escolhidos custa cerca de meio minuto por minuto de corte. Os tempos das palavras na legenda também vêm dessa escuta, porque o `small` estica a palavra que segue uma pausa. Se o `medium` não estiver no computador, o Clipper não baixa: segue sem a segunda escuta e avisa.

**D34. Texto revisado mantém o tempo da palavra ouvida.** Se a revisão ficar muito diferente do que foi ouvido, vale o que foi ouvido. Na tradução, o tempo da frase é repartido pelo tamanho das palavras.

**D35. A trava da aprovação mora no banco.** Gatilhos do SQLite, além da conferência no código. Assim um erro futuro em outra parte do programa não aprova nada sozinho.

**D36. A correção do usuário sempre vale.** A regra D34 (texto muito diferente do ouvido é descartado) é só para a revisão da IA.

**D37. Esticar um corte traz as falas novas da transcrição.** Em vídeo estrangeiro elas ficam marcadas como sem tradução, e sem legenda, até o usuário escrever.

**D38. Vídeo final pela tela só de corte aprovado.** O comando `exportar --final` continua gerando sem aprovação, a pedido, mas esse arquivo não poderá ser publicado pelo Clipper.

**D39. Plataforma sugerida por regra fixa.** Até 1 minuto, as duas; acima disso, "TikTok primeiro". Aparece como sugestão. Sem dados de desempenho, não há base para mais.

**D40. "Escolher arquivo" abre a janela do Windows.** O navegador não revela o caminho do arquivo, e enviar uma cópia de vários GB seria desperdício. Usa o `tkinter`, que já vem com o Python.

**D41. Prévias entram na fila logo após a escolha dos cortes.** Assim a galeria já abre com vídeo.

**D42. Tokens protegidos pelo Windows (resolve D16).** A proteção de dados do Windows (DPAPI) cifra os tokens com a conta do usuário, sem chave para guardar nem biblioteca nova. Uma cópia do banco em outro computador não abre a conta: basta conectar de novo.

**D43. A credencial do Google entra por arquivo.** A janela do Windows escolhe o JSON baixado, e o programa copia só o ID e o segredo para o `.env`. Nada passa pelo navegador nem pelo chat.

**D44. Envio em uma linha de trabalho separada.** Transcrever um vídeo longo não atrasa uma publicação. Um envio por vez.

**D45. O mesmo vídeo final não vai duas vezes ao mesmo canal.** O banco recusa, exceto se o envio anterior falhou, foi cancelado ou o vídeo saiu do YouTube.

**D46. Na dúvida, não reenviar.** Se a conexão cai depois da última parte e o Google não responde sobre ela, o envio fica "Incerto". O programa procura no canal, e só o usuário libera outro envio.

**D47. Sem biblioteca do Google.** São poucas chamadas HTTP, e controlar cada parte do envio é o que garante D46.

**D48. TikTok fica na postagem manual (confirma D10; decidido pelo usuário em 27/12/2026).** Rascunho e publicação direta em público dependem de aprovação do TikTok, que recusa app de uso pessoal. Sem ela, a documentação só mostra vídeo visível para o próprio usuário, com a conta privada; rascunho no sandbox não está confirmado. Mesmo aprovado, o rascunho de vídeo não leva o texto, que continuaria sendo colado à mão. Nenhum código de conexão foi escrito.

**D49. "Já postei" é anotação do usuário.** Fica em tabela própria, longe de `publications`, que é lida por quem envia ao YouTube. A tela diz "você marcou como postado", nunca "publicado".

**D50. Limites do TikTok avisam, não bloqueiam.** Quem posta é o usuário, e os números vêm da API (2.200 caracteres) ou da imprensa (5 hashtags), não da tela que ele vai usar.

**D51. O desempenho é digitado pelo usuário.** Vale para as duas redes e não depende de conexão. As [regras da API do YouTube](https://developers.google.com/youtube/terms/developer-policies-guide) restringem criar métricas novas com os dados dela e misturá-los com classificações de fora, que é justamente comparar por tipo, duração e estilo. Trocar exigiria pedir permissão ao Google.

**D52. Recomendação é conta simples, sem IA.** Mediana de um grupo contra a dos demais, na mesma rede. Só entra vídeo anotado com 7 dias ou mais no ar; exige 8 vídeos na rede, 3 em cada lado e diferença de 1,5 vez. São limites escolhidos por bom senso, não por estatística; abaixo deles a tela diz que há poucos dados.

**D53. Referências em `data/referencias.json`.** Nasce de um modelo do projeto e depois é do usuário: atualizar o programa não mexe nela. Passou de 180 dias, aparece como desatualizada. Sem fonte, link ou data, fica de fora com aviso.

**D54. A limpeza só oferece o que dá para refazer.** Vídeos de versão substituída, e o áudio quando o original continua no lugar e não há corte em revisão. A tela mostra a lista, e o programa recusa se ela mudou.

**D55. Apagar projeto tira os arquivos, não a linha do banco.** O histórico de envios e a trava contra vídeo repetido dependem dela.

**D56. Restaurar uma cópia não faz nada andar sozinho.** Envio que estava na fila vira "Incerto", aprovações caem e tarefas param. O banco trocado é guardado. Só pelo terminal, com o Clipper fechado: é raro e precisa de atenção.

**D57. No fundo desfocado, a imagem sobe e a legenda fica embaixo dela.** Com a imagem no meio, o espaço livre abaixo já é dos botões das redes. A imagem termina em 992 de 1920 e a tela de legenda tem no máximo duas linhas. Imagem alta demais (4:3) continua no meio. A posição fica no plano: corte já aprovado sai como foi visto. Custo aceito: gancho de duas linhas cobre a borda de cima da imagem nos 4 s iniciais.

**D58. Sem enquadramento cropado: o jogo aparece inteiro.** Um "Cropado" em 4:3 foi feito e retirado no mesmo dia, porque o usuário preferiu a imagem em 16:9, sem cortar as laterais. É o "Imagem inteira", com a legenda embaixo (D57). A migração 009 continua no projeto porque já rodou no banco dele; o valor `zoom` é aceito ali, mas a tela, a API e o terminal não o oferecem. Para podcast, o usuário viu as duas versões e preferiu a cropada em tela cheia: o automático, que recorta no rosto, continua como padrão.

**D59. Link de compartilhar do Google Drive e do Dropbox, sem API.** O usuário quer só colar o link. O Clipper troca o link da página pelo do arquivo, que funciona para quem compartilhou com "qualquer pessoa com o link". Usar a API do Drive pediria login e mais uma permissão no Google. Custo aceito: esse endereço do Drive não é documentado e pode mudar; se mudar, aparece um aviso e resta baixar pelo navegador. Download do YouTube continua fora: a API oficial não entrega o arquivo e os Termos não permitem.

**D60. Programa com janela própria pelo Edge, sem dependência nova.** O Edge já vem no Windows e abre a tela sem abas, com um perfil só do Clipper em `data/janela`. O atalho liga tudo com o terminal escondido, e fechar a janela desliga quando não houver corte nem envio em andamento, por escolha do usuário. Electron ou Tauri dariam o mesmo resultado com muito mais peso. O `Abrir Clipper.cmd` continua como reserva.

**D61. "Jogo com câmera": quem joga em cima, o jogo embaixo.** Ideia vista em projetos abertos parecidos com o Clipper: `mutonby/openshorts`, `NaufalRizqullah/opensource-clipping` e `JeremySNR/cutawan`, os três com licença MIT. Só a ideia veio de lá; o código é próprio e não há dependência nova. A câmera é achada pela moldura, que fica parada enquanto o jogo se mexe. Sem moldura clara, a imagem aparece inteira. É uma opção a escolher, e não o automático, porque corta as laterais do jogo e o usuário prefere a imagem inteira (D58). Limite: supõe a câmera no mesmo lugar durante o corte todo.

**D62. A IA recebe o nome do vídeo ao escolher.** No primeiro gameplay real, os trechos foram reprovados principalmente por não se saber qual era o jogo. Agora o nome do projeto vai junto, para o gancho ou o título explicarem. Usar o volume do som como pista, como outros projetos fazem, ficou de fora: não resolveria essa reprovação. Custo aceito: trocar o nome do projeto refaz a análise.

**D63. Tirar fala clicando nas palavras.** Ideia do openshorts. O som e a imagem saem do silêncio ao silêncio. Fica junto das legendas, então as travas do banco já valem: tirar ou devolver uma palavra derruba a aprovação e pede prévia nova. Em legenda traduzida, o usuário ajusta o texto da linha: não há como saber qual palavra da tradução corresponde à que saiu.

**D64. Escolha: trecho curto cresce, e a leitura final vê o que vem depois.** Trecho abaixo do mínimo ganha as falas vizinhas, sem atravessar pausa de mais de 3 s, em vez de ser descartado sem avaliação. A leitura final recebe os 15 s seguintes e pode esticar o fim até o desfecho. Os critérios ganharam ideias de AI-Youtube-Shorts-Generator e cortes-skill.

**D65. Vícios e repetições são só sugestão.** Nada sai sozinho: "que que" pode ser vício ou estilo. "Um" fica fora da lista em português porque é artigo. A transcrição costuma omitir hesitações, então a lista não é completa.

**D66. O vídeo pronto é conferido.** Tela preta de 0,5 s, silêncio de 2 s e som mais de 4 LUFS abaixo do alvo viram aviso na revisão, sem bloquear: o original pode ser assim de propósito. Imagem parada não é conferida: slide, pausa de jogo e tela estática dariam alarme falso.

**D67. Os 14 projetos estudados** estão em `docs/PROJETOS_ESTUDADOS.md`, com o que entrou, o que ficou de fora e as licenças.

**D68. Cinco estilos de legenda novos.** Caixa, Karaokê, Palavra, Etiqueta e Neon, a pedido do usuário, com ideias dos projetos estudados e as duas letras que o Clipper já tem. Em legenda traduzida não há tempo exato por palavra, então a cor ou a caixa fica na palavra importante, como no Destaque. A tela mostra uma amostra de cada estilo, feita pelo mesmo código dos vídeos (`backend/tools/amostras.py`). "Cascata" continua como padrão.

**D69. Jogadas sem fala, só quando o usuário pede.** O som acima do minuto em volta e a mudança entre quadros-chave apontam até 20 momentos com pouca fala. Cada um vira uma folha com 24 quadros, um a cada 2 segundos, e a IA aprova só ação com começo, tensão e desfecho visíveis. Entram no máximo 4 por vídeo, no lugar das últimas falas se a lista passar de 10, e as pausas delas não são tiradas. Fica desligado por padrão porque envia imagens do vídeo para a conta do Claude do usuário (antes só ia texto) e gasta mais. Medido no gameplay real: som ou movimento sozinho perdia jogadas boas, por isso valem os dois. No enquadramento automático, a jogada usa "Jogo com câmera", para o jogo nunca ficar fora da tela. A fala dentro dela não passa pela segunda escuta. Em vídeo de 3 horas com o Opus a estimativa (cerca de US$ 3,04) passa do teto padrão: o Clipper avisa antes de gastar, e o teto pode ser aumentado em "Escolher os cortes de novo".

**D70. Cinco estilos com mais movimento.** Pesquisa de 28/12/2026 sobre legendas em alta. O ponto comum das fontes: letra grossa, palavra a palavra, com a palavra da vez em destaque. Depois vêm palavra-chave colorida, forma atrás do texto, salto na entrada e uma palavra enorme com sombra dura, para jogos. Quase tudo é opinião de quem vende ferramenta de legenda, sem prova de retenção. Entraram Impacto, Pulo, Pílula, Marca-texto e Editorial. A máquina de escrever ficou de fora: as fontes a limitam a títulos. Em legenda traduzida, o movimento vem da entrada de cada palavra. Os oito anteriores saem idênticos, conferido no arquivo de legenda. Por escolha do usuário, "Pulo" é o padrão nos projetos novos; escolher os cortes de novo mantém a legenda que o projeto já usava. Fontes: [Blitzcut](https://blitzcutai.com/blog/tiktok-caption-trends-2026), [OpusClip](https://www.opus.pro/research/best-caption-strategy-short-form), [Shortzly](https://shortzly.com/blog/animated-captions-style-guide-short-form-video), [Zella](https://zellahq.com/blog/best-caption-styles-for-short-form-video/), [RareConnections](https://www.rareconnections.io/best-caption-fonts-and-styles).

**D71. Fonte Fraunces SemiBold para o Editorial.** Licença livre (OFL), já estava no computador. Reduzida ao alfabeto latino e renomeada "Clipper Serifa". Nenhuma dependência nova.

**D72. Amostras de legenda em movimento.** WebP animado, feito pelo mesmo código dos vídeos. Quem pede menos movimento no Windows vê a imagem parada.

**D73. O automático divide a tela quando há câmera de quem joga.** Pedido do usuário em 28/12/2026, depois de testar um gameplay real; muda a D61, em que era só uma opção. A busca pela moldura também falhava ali: jogo escuro, com pouco contraste. O limite da borda baixou de 14 para 4 e o da parte coberta, de 0,75 para 0,7. Medido em 24 quadros por trecho: câmera achada em 10 cortes de 2 gameplays reais; nenhuma falsa em 6 trechos de podcast e 6 depoimentos, que continuam no rosto. O vídeo é lido uma vez só. A versão do plano não mudou: prévias já feitas ficam como estão até serem geradas de novo.

**D74. O vídeo começa só com a legenda.** Pedido do usuário em 29/12/2026: a caixa com o gancho, nos primeiros 4 segundos, saiu do padrão. A IA ainda escreve o gancho, porque ele ajuda a avaliar o trecho, mas ele não vai para o vídeo. Quem quiser escreve um em "Frase na tela", na revisão.

**D75. YouTube também à mão, e um cronograma que só lembra.** Pedido do usuário em 29/12/2026. O corte pronto ganhou os botões "Postar no YouTube" e "Postar no TikTok". Sem conexão, a tela do YouTube virou um passo a passo como o do TikTok: vídeo, textos para copiar, botão que abre o site e "Já postei". O site não aceita receber os textos por link, então colar é com o usuário. O cronograma guarda a data em `post_plans`, longe de `publications`, que é lida por quem envia: nada sai por causa dele. "Agendado" só aparece para o que o YouTube confirmou; o resto é "Planejado". Com o YouTube conectado, a data planejada já vem no agendamento, e quem envia é o usuário.

**D76. Aviso de tela preta só a partir de meio segundo, e com limiar baixo.** Corrige a D66. O FFmpeg marca todo quadro preto nos metadados; a duração mínima dele só vale para o log, então um único quadro virava aviso. O Clipper agora mede a duração. O limiar do ponto preto (`pix_th`) baixou de 0,1 para 0,03: medido em imagem lisa, o antigo chamava de preto até o brilho 36 de 255, e o novo, até 22 (preto puro é 16). Os avisos já gravados ficam: só são refeitos quando sai um arquivo novo, ou seja, uma versão nova do corte ou o vídeo final.

**D77. Encerrar a tarefa insiste, e o que se perdeu volta para a fila.** Com o banco ocupado no fim, a tarefa ficava "em andamento" até reabrir o Clipper. São 5 tentativas; se todas falharem, o próprio worker devolve a tarefa à fila e aproveita o que já estava pronto. Encerrar a escolha e pedir as prévias acontece junto ou não acontece. Pasta do projeto sem gravação falha só aquela tarefa.

**D78. Logs com limite: 2 MB e um arquivo anterior.** Vale para `worker.log` e `pipeline.log`. No Windows, a troca do arquivo falha se outro programa o tiver aberto. Por isso só o worker que está com a trava abre o `worker.log`; o que encontra outro ligado sai sem registrar.

**D79. A tela só carrega o que é do próprio Clipper.** A política de conteúdo (CSP) usa `default-src 'self'`, sem script ou estilo solto na página; `data:` vale só para imagem, por causa do ícone da aba. Vão também `nosniff` e `no-referrer`, inclusive nos pedidos recusados por virem de outro site. As páginas `/docs`, `/redoc` e `/openapi.json` foram desligadas: ninguém as usa e elas carregam script de fora.

**D80. As transcrições vão dentro da cópia de segurança.** Comprimidas, em uma tabela que só existe no arquivo `.db` da cópia; o banco em uso não muda. Ao restaurar, volta só a transcrição que falta no disco: a que existe nunca é trocada. Cópias antigas continuam valendo. Compressão da biblioteca padrão, sem dependência nova.

**D81. Segunda cópia diária em pasta escolhida.** Usa a subpasta "Copias do Clipper", criada só na hora da escolha. Se ela não aparece, o HD está desligado: a tela avisa e a cópia sai na próxima abertura. O Clipper não recria a pasta, porque a letra pode ser de outro disco. Guarda 10 e só apaga arquivo com o nome exato das próprias cópias. A escolha fica em `data/segunda_copia.json`, fora do banco, para não mudar ao restaurar.

**D82. Cache da janela limpo ao abrir.** Só pastas de cache, e só com a janela fechada; preferências e dados ficam. O Edge recebe um limite de 50 MB para o cache de páginas e vídeos. Os componentes que o Edge instala no perfil, como `ProvenanceData` (169 MB), não são cache e ficam.

**D83. Conferência do Claude Code sem gastar IA.** `claude --version`, `claude --help` e `claude auth status --json`, em 0,2 s, ao abrir Configurações e Novo projeto. Procura na ajuda cada opção que o Clipper usa; um teste garante que a lista acompanha o código. Opção que falta é aviso, não certeza: a documentação diz que a ajuda não lista todas. O e-mail e a organização que o comando devolve não saem do backend. O aviso não impede criar o projeto.

**D84. Acesso recusado com login válido aponta para uma atualização.** A [documentação](https://code.claude.com/docs/en/headless) avisa que `--bare`, que ignora o login do plano, será o padrão do `-p`, sem data nem opção para evitar (lida em 29/12/2026). Quando a chamada falha por acesso, o Clipper pergunta o estado do login; se ele vale, a mensagem explica isso em vez de mandar entrar de novo. As variáveis `ANTHROPIC*` e `CLAUDE*` continuam fora, então uma mudança dessas para a análise, mas não gera cobrança.

**D85. Revisão com o essencial aberto.** Legenda e textos para postar ficam abertos. Frase na tela, Início e fim, Visual e Por que este trecho ficam recolhidos, com o valor atual no título, usando `<details>` do navegador. O que a IA pediu para conferir saiu de "Por que este trecho" e fica na coluna do vídeo, que acompanha a rolagem.

**D86. Novo projeto lembra as escolhas no navegador.** Idioma, modelo, teto, legenda e enquadramento ficam no `localStorage` da janela, gravados quando o projeto é criado. São preferência de tela, não dado do projeto, por isso não vão para o banco nem para a cópia de segurança. Valor desconhecido volta ao padrão. A declaração de direitos e as jogadas sem fala nunca são gravadas. Se o estilo lembrado não é um dos 4 à mostra, ele aparece junto.

**D87. Testes automáticos no GitHub, em Windows.** `testes.yml` roda a cada envio: Ruff, formatação, mypy, pytest, montagem da tela e o fluxo no Edge, que já vem na máquina. As auditorias (`npm audit` e `pip-audit`, pelo `uvx`) ficam em uma tarefa separada, para um aviso novo não esconder os testes. As ações são presas ao código exato (SHA) e o FFmpeg 9.1 tem o SHA-256 conferido. O fluxo só lê o repositório e não usa segredo nenhum. A máquina não tem Claude Code nem modelo de transcrição: os testes usam simulações.

**D88. Licença MIT no código.** Escolha do usuário em 29/12/2026. Vale só para o código do Clipper; as fontes (OFL) e o detector de rosto (YuNet) mantêm as deles.

**D89. Zoom com Shift e a roda do mouse.** Pedido do usuário. Com Ctrl, o Edge já faz o zoom da página e reorganiza as colunas; uma página não consegue acionar esse zoom. Por isso o Shift usa o `zoom` do CSS, de 50% a 200%, lembrado na janela, e Ctrl continua com o Edge. Os dois somam, e Ctrl+0 zera ambos. Shift com a roda deixa de rolar para o lado, o que nenhuma tela usa.

## Em aberto

**D13. Origem dos direitos sobre conteúdo de terceiros.** "Conteúdo gringo" e "em alta" só entram com autorização. Precisa do usuário.

## Dependências
| Pacote | Motivo |
|---|---|
| `fastapi`, `uvicorn` | API local, definida no pedido |
| `faster-whisper` | Transcrição com tempo por palavra, definida no pedido |
| `numpy` | Já vem com o anterior; usada para achar silêncios e polaridade |
| `tzdata` | A cota do YouTube vira à meia-noite do Pacífico, e o Python no Windows vem sem a tabela de fusos |
| `opencv-python-headless` | Achar rostos; a versão sem janelas é a menor |
| `pytest`, `httpx` | Testes; o `httpx` é exigido pelo cliente de teste do FastAPI |
| `ruff`, `mypy` | Lint e checagem de tipos |
| `react`, `react-dom` | Telas, definido no pedido |
| `vite`, `@vitejs/plugin-react` | Montam a tela, definido no pedido |
| `typescript`, `@types/*` | Checagem de tipos, definido no pedido |
| `tailwindcss`, `@tailwindcss/vite` | Estilo, definido no pedido |
| `@playwright/test` | Teste do fluxo no Edge já instalado, sem baixar navegador |

Versões exatas em `backend/uv.lock` e `frontend/package-lock.json`. Sem biblioteca de rotas nem de estado: são poucas telas.

Modelo incluído: `backend/app/render/models/yunet.onnx` (232 KB), do OpenCV Zoo, licença MIT na mesma pasta. SHA-256 `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`.

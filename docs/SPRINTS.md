# Sprints

Uma por vez. A próxima só começa com o "ok" do usuário, registrado aqui.

| Sprint | Tema | Estado | Aprovação do usuário |
|---|---|---|---|
| 0 | Viabilidade e fundação | concluída | aprovada em 27/12/2026 |
| 1 | Ingestão, fila e transcrição | concluída | aprovada em 27/12/2026 |
| 2 | Seleção inteligente | concluída | aprovada em 27/12/2026 |
| 3 | Cortes, vertical e áudio | concluída | aprovada em 27/12/2026 |
| 4 | Legendas, ganchos e estilos (Marco 1) | concluída | aprovada em 27/12/2026 |
| 5 | Interface e revisão (Marco 2) | concluída | aprovada em 27/12/2026 |
| 6 | YouTube | pendente: falta conectar o canal e fazer o primeiro envio privado | |
| 7 | TikTok | concluída, só postagem manual | aprovada em 27/12/2026 |
| 8 | Recomendações e acabamento | concluída | aprovada em 28/12/2026 |

**Marco 1:** de um vídeo de cerca de 1 hora, até 10 cortes verticais, legendados e com contexto. Se só houver 6 bons, entregar 6 e explicar.

## Sprint 0: viabilidade e fundação

**Aceite:** documentos criados; agentes e skills reconhecidos pelo Claude Code; riscos por gravidade; `git init` e primeiro commit.

### Medições (27/12/2026)

| Teste | Resultado |
|---|---|
| Transcrição `small`, fala sintética em português de 145 s | 33,9 s (0,23x da duração) |
| Transcrição `medium`, mesmo áudio | 113,7 s (0,78x) |
| `libx264`, 8 s de imagem sintética em 1080×1920 | 10,5 s |
| `h264_qsv`, mesmo conteúdo | 38,4 s |
| `claude -p` com Haiku 5.5 e JSON por schema | válido, 4,2 s |

### Estimativas

Transcrição projeta o teste acima, feito com voz sintética limpa e repetida: áudio real deve ser mais lento. Os demais valores são cálculo, não medição.

| Item | 1 hora | 3 horas |
|---|---|---|
| Transcrição `small` | 14 min | 42 min |
| Transcrição `medium` | 47 min | 2h20 |
| Exportar 10 cortes de 45 s | 10 a 20 min | 10 a 20 min |
| IA, Opus 5.6 (equivalente) | US$ 0,60 a 0,75 | US$ 1,70 a 2,20 |
| IA, Sonnet 5.6 (equivalente) | US$ 0,30 a 0,40 | US$ 0,85 a 1,10 |
| IA, Haiku 5.5 (equivalente) | cerca de US$ 0,02 | cerca de US$ 0,05 |
| Disco: vídeo de origem, 8 a 20 Mb/s | 3,6 a 9 GB | 11 a 27 GB |
| Disco: áudio, prévias e 10 exportações | cerca de 0,8 GB | cerca de 1 GB |

Base da IA: 9.500 palavras por hora, 40 mil tokens de entrada e 20 mil de saída por hora de vídeo, a [preço de API](https://platform.claude.com/docs/en/about-claude/pricing) por milhão de tokens (entrada/saída): Opus 5.6 US$ 4/20, Sonnet 5.6 US$ 2/10, Haiku 5.5 US$ 0,10/0,50 até 100 mil tokens por chamada. Preços de uma tabela de 10/12/2026. O valor maior de cada faixa considera a gravação em cache, que dobra a entrada. O teto de US$ 2,50 deixa pouca folga para o Opus em 3 horas.

Gameplay a 50 Mb/s ocupa cerca de 22 GB por hora, ou 67 GB em 3 horas.

### Riscos

| Gravidade | Risco | Resposta |
|---|---|---|
| Alta | Usar vídeo de terceiros sem autorização: remoção, strike ou perda da conta | Declaração obrigatória na Sprint 1; origem dos direitos em aberto (D13) |
| Alta | Publicação acidental em público no YouTube | `privacyStatus` explícito e recusa de data passada, com teste |
| Alta | TikTok recusar a API para uso pessoal | Exportação manual como entrega principal |
| Alta | Seleção fraca em gameplay, onde a fala diz pouco | Avaliar com vídeos reais na Sprint 2 antes de seguir |
| Média | Vídeo de 3 horas lento em CPU | Modelo `small`, blocos retomáveis, uma tarefa por vez |
| Média | `claude -p` mudar para `--bare` por padrão, ou limite do plano acabar no meio | Provedor trocável, pausa com retomada |
| Média | Precisão do `small` em gíria, música e ruído | Comparar modelos na Sprint 1 com áudio real |
| Média | Escolha irreversível do projeto Google | Decidir na Sprint 6 com a conta do canal definida |
| Média | Disco encher | Decidir cópia ou referência (D14); limpeza na Sprint 8 |
| Baixa | Python global com biblioteca incompatível | Ambiente próprio do projeto |

### Evidências

| Critério | Teste | Resultado |
|---|---|---|
| Agentes e skills reconhecidos | `claude -p` na pasta do projeto, leitura do evento `init` | passou: 6 agentes, 7 skills e `/sprint` |
| `.env` bloqueado | `.env` fictício na raiz e em `backend/`, com Read e `cat` | passou: negado. `.env.example` continua legível |
| Documentos, configuração, `.gitignore`, contas e segredos | `revisor-qa` executado na pasta | passou, com 1 falha grave de desenho e 6 menores. A grave (qual arquivo a aprovação cobre) foi corrigida em D15; as demais foram corrigidas ou registradas (D16) |
| Testes, lint e tipos | | não se aplica: ainda não há código |

O bloqueio cobre a ferramenta de leitura e comandos reconhecidos, como `cat`. Um programa que abra o arquivo por conta própria não é barrado por essa regra.

## Sprint 1: ingestão, fila e transcrição
**Agentes:** `engenheiro-backend`, `engenheiro-video`

- Backend, banco, migrações, worker e logs.
- Entrada por arquivo local e por URL direta, com interface `SourceAdapter`.
- URL: só http e https, bloquear rede interna (também após redirecionamentos), limitar tamanho e tempo, validar com ffprobe.
- Declaração de direitos obrigatória.
- Extração de áudio e transcrição com progresso. Modelo conforme o hardware.

**Aceite:** vídeo de 10 minutos gera transcrição com tempo por palavra; matar o worker no meio e religar retoma a tarefa; repetir o mesmo vídeo não transcreve de novo; link do YouTube mostra a orientação correta.

### Evidências (27/12/2026)
Vídeo de teste: 10 minutos do "Engole", do próprio usuário, com narração real. Lido, nunca alterado. Dados de teste fora da pasta `data/`.

| Critério | Resultado |
|---|---|
| 10 minutos com tempo por palavra | passou: 1.060 palavras, em ordem. Na versão medida sem interrupção, 134 s (0,22x da duração) |
| Tempos corretos no início, meio, fim e emendas | passou: 6 trechos comparados com o modelo `medium`; diferença mediana de 0,12 a 0,16 s, constante, máxima de 1,1 s em uma palavra. Nenhuma fala perdida nas emendas conferidas |
| Matar o worker e religar | passou: morto com 2 blocos prontos; os blocos ficaram intactos e a tarefa terminou |
| Repetir o vídeo | passou: mesmo arquivo e cópia com outro nome, em 1 a 2 s, sem transcrever |
| Link do YouTube | passou: 11 formatos, inclusive sem `https://` e com letras disfarçadas |
| Testes, lint e tipos | passou: 66 testes, `ruff` e `mypy` sem erros |
| `revisor-qa` | achou 9 problemas (2 graves). Todos corrigidos; 8 com teste automatizado ou execução real. O cancelamento durante a checagem de canais foi corrigido sem teste próprio |

**Não testado:** download de um site real da internet (só servidor local simulado); vídeo de 1h30 a 3 horas; gameplay; áudio em outro idioma; GPU NVIDIA.

**Conhecido:** um arquivo cortado cujo formato não informa a duração do som passa sem aviso.

## Sprint 2: seleção inteligente
**Agentes:** `curador-ia`, `engenheiro-backend`

- Interface de provedor de IA, com um real e um simulado.
- Análise conforme `selecao-de-cortes`, validação do JSON e nova tentativa em erro de formato.
- Custo estimado antes e depois. Respeitar o teto.
- Conjunto de avaliação: vídeos do usuário, com os trechos que ele escolheria. Sem eles, pedir.

**Aceite:** nenhum corte começa ou termina no meio de uma palavra; sem duplicados; cada um com justificativa; o usuário avalia os 10 primeiros e pelo menos 6 fazem sentido sozinhos. Se não atingir, melhorar antes de seguir.

### Evidências (27/12/2026)
Vídeo de teste: podcast de 42 minutos em português que já estava no computador do usuário (projeto `Edição com IA`). Só leitura, em pasta temporária. O usuário ainda precisa confirmar os direitos antes de qualquer uso real. Os 6 cortes do Opus estão em `data/avaliacao`, fora do Git.

| Critério | Resultado |
|---|---|
| Nenhum corte no meio de palavra | passou: 25 bordas de cortes reais, ouvidas de novo pelo modelo `medium`. 20 iguais; em 4 só a grafia mudou; 1 ficou em dúvida, porque a fala é confusa (34:59) |
| Sem duplicados | passou: o mesmo podcast repetido 4 vezes (170 min) devolveu 10 cortes de assuntos diferentes |
| Justificativa em cada um | passou: resposta sem motivo é recusada |
| O usuário avalia, e pelo menos 6 fazem sentido sozinhos | passou: o usuário avaliou e aprovou os 6 cortes do podcast |
| Resposta fora do formato, limite do plano, teto, recusa | passou com IA simulada. O limite real do plano não foi atingido |
| Queda durante uma chamada | passou com IA real: o Claude foi encerrado junto, o bloco pronto foi reaproveitado e o gasto da chamada perdida ficou contado |
| Ordem maliciosa na transcrição | passou em Opus e Haiku: ignorada |
| Testes, lint e tipos | passou: 100 testes, `ruff` e `mypy` sem erros |
| `revisor-qa` | nenhuma falha grave. Corrigidos: registro da chamada cancelada, vídeo sem fala, vídeo curto demais e ajuste inválido |

Comparação no mesmo podcast, uma rodada por modelo, com blocos de 20 minutos (a versão final usa 30):

| Modelo | Tempo | Equivalente em API | Escolhidos | Leitura do Claude, não do usuário |
|---|---|---|---|---|
| Opus 5.6 | 40 a 50 s | US$ 0,35 a 0,40 | 5 a 7 | mais rigoroso, trechos mais limpos |
| Sonnet 5.6 | 1 min 30 s | US$ 0,27 | 10 | mais trechos, alguns com cara de propaganda |
| Haiku 5.5 | 2 min 30 s | US$ 0,02 | 10 | trechos longos e soltos |

A escolha varia de uma rodada para outra. A transcrição desse vídeo levou 7 min 22 s (0,17x).

**Não testado:** gameplay, vídeo em outro idioma, limite real do plano, 3 horas com Opus (só com Haiku e podcast repetido).

## Sprint 3: cortes, vertical e áudio
**Agente:** `engenheiro-video`

- Plano de edição em JSON com schema e versão.
- Corte preciso, remoção de silêncios sem engolir sílabas, enquadramento 9:16, volume.
- Prévia leve e exportação final.

**Aceite:** sincronia no início, meio e fim; rosto enquadrado sem tremor; funciona com vídeo horizontal, vertical e sem rosto. Extrair quadros e olhar antes de declarar pronto.

### Evidências (27/12/2026)
Os mesmos 6 cortes aprovados na Sprint 2, agora verticais em 1080×1920, estão em `data/avaliacao/verticais`, fora do Git. Outros vídeos do usuário foram só lidos.

| Critério | Resultado |
|---|---|
| Sincronia no início, meio e fim | passou: clarão e bipe em 7 pontos, com pausas removidas, a 23,976, 30 e 60 FPS, FPS variável e som atrasado; diferença medida de no máximo 24 ms. Nos 6 cortes reais, a imagem ficou a no máximo 1 quadro da original, igual no início, meio e fim |
| Rosto enquadrado, sem tremor | passou: nos 6 cortes o rosto nunca foi cortado nas amostras (5 por segundo), nem nos quadros mais extremos, olhados um a um. A câmera ficou parada em todos. A caixa mede o rosto: em alguns momentos a parte de trás da cabeça encosta ou sai da borda. Em movimento, medido em vídeo sintético com 200 pontos: a imagem segue o plano com erro menor que 1,5 pixel, sem tranco. Em vídeo real com movimento, só quadros soltos foram olhados |
| Troca de câmera | passou: 4 trocas do podcast, olhadas nos quadros vizinhos. O enquadramento muda no quadro certo |
| Horizontal, vertical e sem rosto | passou, com quadros olhados: podcast 16:9, 4K do iPhone girado em HDR (sem rosto), 4:3 com rosto, vertical pronto, câmera de ação a 50 FPS. O comando `cortes` inteiro, com IA real (Haiku), rodou em uma narração de 10 min com imagens variadas |
| Pausas sem engolir sílaba | passou: 12 pausas tiradas de 100 s de narração, ouvidas de novo pelo `medium`. Em 148 palavras, 5 diferenças: 4 de grafia de nomes e palavras difíceis e 1 na abertura com música, onde não houve corte. No podcast quase não há pausa: 1 removida em 6 cortes |
| Volume | passou: -14,0 a -14,1 LUFS nas prévias; pico de até -1,7 dB nos finais |
| Queda no meio | passou: retomou sem refazer os 2 vídeos prontos |
| Testes, lint e tipos | passou: 129 testes, `ruff` e `mypy` sem erros |
| `revisor-qa` | nenhuma falha grave. Corrigidos: pasta sem gravação, corte que passa do fim do vídeo e plano reaproveitado com outro intervalo. Ao testar o que ele não testou, apareceu mais um, também corrigido: vídeo original trocado depois da escolha. Na conferência final: câmera com muitos movimentos quebrava a exportação, e vídeo com pouco rosto alternava de formato. Corrigidos |

Tempo: 3 min 53 s para os 6 finais (308 s de vídeo); as prévias levam perto da metade.

**Não testado:** gameplay; duas pessoas no mesmo quadro em vídeo real (só simulado); podcast com mais de duas câmeras.

**Vídeos deitados:** em 3 gravações da câmera do usuário (`A001_...`), a imagem está em pé, mas o arquivo manda girar 90°. O Clipper obedece, como os tocadores fazem, e o corte sai deitado. Ainda não há opção para ignorar o giro.

**Limites:** legenda já gravada no vídeo é cortada quando o recorte segue um rosto (`--enquadramento desfocado` evita). tela dividida para duas pessoas ainda não existe. A câmera segue o rosto, não quem está falando. Se a pessoa sai de cena no meio da tomada, o recorte fica onde ela estava.

## Sprint 4: legendas, ganchos e estilos
**Agentes:** `engenheiro-video`, `curador-ia`

- Legendas sincronizadas, com destaque e 3 estilos limpos.
- Gancho na tela, título, descrição e hashtags por plataforma.
- Comando único: vídeo de entrada, cortes prontos na saída.

**Aceite:** legendas corretas após remoção de silêncios; acentos corretos; nada fora da área segura. **Marco 1:** entregar os cortes de um vídeo do usuário e pedir avaliação sincera.

### Evidências (27/12/2026)
Os 6 cortes do podcast, com legenda e gancho, estão em `data/avaliacao/legendados`, fora do Git, com os textos de cada rede ao lado. O corte 02 está também nos outros dois estilos.

| Critério | Resultado |
|---|---|
| Legenda certa depois de tirar pausas | passou no teste com bipes sintéticos, que confere a conta das pausas: texto até 0,13 s antes do bipe e no máximo 0,05 s depois |
| Legenda junto com a voz real | melhorou, com resto. O modelo rápido adiantava a palavra que vem depois de uma pausa, em até 1 s ou mais. As legendas passaram a usar os tempos da segunda escuta: de 896 palavras, 87 mudaram mais de 0,3 s. Em 19 voltas de voz depois de silêncio, as que saíam mais de 0,3 s antes caíram de 6 para 4. Olhadas uma a uma, 2 são palavras adiantadas (0,3 e 0,4 s); nas outras 2 há som sem palavra legendada na hora |
| Texto correto | melhorou, não é perfeito. A segunda escuta e a revisão da IA tiraram erros como "cittonário" e "assinchaula". "Titulados, doutores" não conta como prova: o caso virou exemplo na instrução da IA. Ficaram: "fundo da rede" (corte 01, talvez "fundo do poço") e o nome de uma empresa (corte 05), a confirmar |
| Acentos | passou: conferidos nos quadros e na tabela das fontes |
| Área segura | passou: medida pixel a pixel nos 3 estilos, com palavras enormes, durante a animação |
| Outro idioma | passou com voz sintética em inglês: legenda, gancho e textos em português. Falta vídeo real |
| Estilo do usuário | animação e hierarquia tiradas das legendas dele (D30), olhadas quadro a quadro |
| Comando único | passou: `cortes ... --final` com Opus levou 11 min 12 s nos 6 cortes, com o revisor rodando junto e a transcrição já pronta |
| Custo | textos de 6 cortes: equivalente a US$ 0,18 |
| Volume | -14,0 a -14,1 LUFS, pico de até -1,7 dB, medido nos 6 vídeos entregues |
| Testes, lint e tipos | passou: 148 testes, `ruff` e `mypy` sem erros |
| `revisor-qa` | nenhuma falha grave. Corrigidos: download do `medium` sem avisar, gancho que podia cobrir o rosto e palavra de antes do corte |

**Não testado:** vídeo real em outro idioma; gameplay; queda no meio da etapa de textos.

**Limites:** na tradução, o tempo de cada palavra é aproximado. Se o vídeo já tem legenda gravada, é preciso pedir `--estilo sem`, que também tira o gancho. A palavra em destaque é escolha da IA.

## Sprint 5: interface e revisão
**Agentes:** `engenheiro-frontend`, `engenheiro-backend`

- Telas: Início, Novo projeto, Processamento, Cortes e revisão, Publicações, Contas, Configurações.
- Galeria com player, duração, título, legenda, plataforma sugerida e motivo da escolha.
- Aprovar, rejeitar, ajustar início e fim, corrigir legenda, trocar estilo, mudar enquadramento e refazer.
- Aprovação ligada à versão, com regra no backend. Servidor só em `127.0.0.1`, por padrão.

**Aceite:** fluxo inteiro sem terminal; corrigir uma palavra não refaz a transcrição; editar corte aprovado derruba a aprovação; exportar o arquivo e copiar os textos; teste automatizado do fluxo principal. **Marco 2:** ferramenta útil com postagem manual.

### Evidências (27/12/2026)

| Critério | Resultado |
|---|---|
| Fluxo inteiro sem terminal | passou no Edge, do arquivo ao vídeo final, com vídeo sintético e com IA e transcrição simuladas (`npm test`). O atalho foi executado: abre o navegador, e um segundo clique não liga outro programa |
| Projeto novo com transcrição e IA reais | passou pelo atalho e pela tela, com 3 min do "Engole" e Haiku: 2 cortes com prévia em 2 min 47 s, equivalente a US$ 0,01 |
| Corrigir palavra sem transcrever de novo | passou. No podcast real, corrigir o nome de uma empresa chegou à legenda; outra correção pequena levou 7,7 s até a nova prévia. No teste, qualquer transcrição faria falhar |
| Ajustar o início | passou no podcast real: 10,7 s até a nova prévia, com a fala nova na legenda |
| Editar derruba a aprovação | passou para início, fim, enquadramento, estilo, gancho e textos das duas redes; a trava também resistiu a pedidos diretos e a escrita direta no banco |
| Exportar e copiar | passou. Final real de 36 s em 1080×1920, -14,1 LUFS, pico de -2,0 dB. Os textos vão para a área de transferência |
| Teclado, rótulos e largura | a tela Novo projeto foi percorrida com Tab, com foco visível; a revisão não tem controle sem nome e cabe em 390 px |
| Escolher arquivo | a janela do Windows abre na frente e cancelar não dá erro; a escolha de um arquivo por ela não foi feita |
| Testes, lint e tipos | passou: 169 testes, mais o do navegador; `ruff`, `mypy` e `tsc` sem erros |
| `revisor-qa` | nenhuma forma de aprovar sem ver, fora alterar o banco de propósito. Corrigido: o vídeo final antigo ainda podia ser baixado pelo endereço direto depois que a aprovação caía |

Também corrigidos: erro ocasional quando a tela fazia vários pedidos juntos e processo de trabalho que sobrava ligado se o programa fosse encerrado à força.

**Não testado:** vídeo longo (1h30 a 3h) pela tela; leitor de tela; vídeo real em outro idioma; gameplay.

**Limites:** com o mesmo corte aberto em duas abas, a última que salvar vale. Editar um corte rejeitado o traz de volta para revisão.

## Sprint 6: YouTube
**Agentes:** `pesquisador-apis`, `engenheiro-backend`, `engenheiro-frontend`, `revisor-qa`

- Guia em `docs/SETUP.md` para criar as credenciais. O usuário pediu ajuda pelo Chrome: ele faz login, senhas e segredos, e confirma criação de conta, termos e permissões.
- Conectar, mostrar o canal, desconectar e revogar.
- Envio retomável, privacidade explícita, `publishAt`, declarações de conteúdo infantil e sintético.
- Confirmação final com canal, título, privacidade e horário. Status, link, histórico e cota usada.

**Aceite:** a API recusa publicar corte não aprovado, mesmo em chamada direta; clique duplo gera um só envio; token expirado pede reconexão. **O usuário** faz o primeiro envio real, em privado.

### Evidências (27/12/2026)
Tudo com um Google simulado neste computador (`tests/fake_google.py`). **Nenhuma chamada ao Google real foi feita.**

| Critério | Resultado |
|---|---|
| Recusa corte não aprovado | passou: pedido direto à API, escrita direta no banco, edição com o envio na fila e no meio do envio |
| Clique duplo gera um só envio | passou: 12 pedidos ao mesmo tempo, com 3 códigos diferentes, um vídeo. O duplo clique na tela também |
| Token expirado pede reconexão | passou: renova sozinho; se o acesso foi retirado, para e pede para conectar de novo |
| Conectar, canal, desconectar e revogar | passou, com `state`, PKCE, permissão faltando, conta sem canal e volta forjada |
| Quedas | passou: antes, durante e depois da última parte, programa fechado no meio, sessão vencida, conexão que cai a cada pedaço. Nenhum caso gerou vídeo duplicado |
| Agendamento | passou: hora passada, sem fuso, a menos de 15 min ou com privacidade diferente de privado é recusada; se a hora chega durante o envio, ele para antes de criar o vídeo |
| Segredos | passou: ausentes do banco em texto puro, dos logs e das respostas da API |
| Fluxo na tela | passou no Edge: escolher credencial, conectar, confirmar, enviar em privado, ver o resultado e desconectar |
| Testes, lint e tipos | passou: 205 testes, mais o do navegador; `ruff`, `mypy` e `tsc` sem erros |
| `revisor-qa` | uma falha grave: se o arquivo final sumisse logo depois de o vídeo chegar, o envio aparecia como "Falhou" e liberava uma cópia. Corrigida, com teste. Também corrigidos: cancelamento tarde demais sem aviso, erro falso ao reabrir o endereço do login e conferências paradas após reconectar |

**Pendente:** a credencial do Google não chegou ao Clipper, então falta conectar o canal e fazer o primeiro envio. Em 27/12/2026 o usuário pediu para seguir com a Sprint 7; a Sprint 6 continua aberta.

**Não testado:** credencial, login, canal e envio reais; canal de marca (Brand Account); arquivo grande em internet lenta; se a procura de um envio incerto enxerga vídeo privado.

## Sprint 7: TikTok
**Agentes:** os mesmos da Sprint 6

- Reconfirmar as regras, dizer qual modo é viável e **esperar a decisão do usuário**.
- Exportação manual bem acabada, em qualquer cenário.
- Se viável, rascunho, com "Rascunho enviado: finalize no TikTok".
- Publicação direta só com auditoria aprovada e a experiência exigida: dados do criador atualizados, privacidade sem opção pré-marcada, interações desmarcadas, declaração comercial e texto de consentimento.

**Aceite:** a tela mostra o modo real em uso e suas limitações; os limites geram mensagens claras.

### Evidências (27/12/2026)
Modo viável: **postagem manual**. Para postar em público, o TikTok exige aprovação e recusa app de uso pessoal; o guia do rascunho também pede aprovação (`docs/API-LIMITS.md`). Nada de conexão foi construído. Em 27/12/2026 o usuário escolheu ficar na postagem manual; o YouTube segue pendente.

| Critério | Resultado |
|---|---|
| Regras reconfirmadas | passou: páginas oficiais para desenvolvedores e de ajuda, lidas no dia |
| Modo real na tela | passou: Contas mostra "Postagem manual" e por que o envio automático está indisponível |
| Postagem manual guiada | passou no Edge: vídeo, texto copiado, link do TikTok, lembretes e "Já postei" |
| Só corte aprovado | passou: sem aprovação, com aprovação caída, com outro vídeo ou sem o arquivo, recusa |
| Mensagens dos limites | passou: texto longo, contando emoji como o TikTok conta, e mais de 5 hashtags |
| Anotação não envia nada | passou: nenhum registro na fila de envio |
| "Abrir pasta" | passou no Windows: abre com o arquivo selecionado, com espaço, vírgula e acento no nome |
| Testes, lint e tipos | passou: 222 testes, mais o do navegador; `ruff`, `mypy` e `tsc` sem erros |
| Revisão independente | sem falha grave. Corrigidos: anotação de versão antiga que não podia ser desfeita e não aparecia na lista, e textos mais categóricos que as fontes |

**Não testado:** postagem real; a tela de envio do TikTok por dentro, que pede login; se ela aceita mais de 5 hashtags ou texto maior.

## Sprint 8: recomendações e acabamento
**Agentes:** `curador-ia`, `engenheiro-frontend`, `revisor-qa`

- Recomendações vindas do desempenho próprio e de um arquivo de referências editável, com fonte e data.
- Cada uma mostra origem, data e "estimativa". Referência antiga aparece como desatualizada. Não inventar tendência nem coletar páginas sem autorização.
- Com poucos dados próprios, dizer isso.
- Limpeza com confirmação, uso de disco, cópia de segurança do banco e inicialização com um comando.
- Teste com vídeo de 2 horas, medindo memória, tempo e custo.

**Aceite:** instalação do zero seguindo só o `docs/SETUP.md`; revisão de segurança sem falhas graves.

### Evidências da Sprint 8 (27/12/2026)
- 257 testes do backend e o fluxo completo no navegador passam; `ruff`, `mypy` e `tsc` sem avisos.
- Vídeo de 2h02 (1080p, 3,78 GB, montado com material repetido de duas fontes): 30 min 10 s até as 10 prévias. Transcrição 21 min 11 s, escolha 2 min 7 s, segunda escuta 3 min 19 s, textos 1 min 4 s, prévias 2 min 15 s. Outros programas estavam em uso, e parte dos testes do Clipper rodou durante a etapa de IA.
- Memória no pico: 1,5 GB somando os processos, com 5,9 GB ainda livres. IA (Opus): equivalente a US$ 1,31, estimativa de US$ 1,69. Disco do projeto: cerca de 290 MB.
- Limpeza real nesse projeto: 267 MB liberados, original e transcrição intactos. Restauração real: recusada com o Clipper aberto, feita com ele fechado.
- Instalação do zero em pasta com espaço e acento, só com os comandos do `SETUP.md`: vídeo de 3 min virou 2 prévias em 179 s e a tela abriu. Mesma máquina: os programas da lista e os modelos de transcrição já estavam nela.
- Revisão de segurança independente: nenhuma falha grave. Dois achados médios corrigidos (volta atrás se a troca do banco falhar; aviso de que apagar projeto de link leva o vídeo baixado), e quase todos os baixos. Ficaram: pastas de projetos criados depois de uma cópia restaurada continuam no disco sem aparecer, e a comparação aceita números muito baixos (2 contra 0).
- Defeito achado no teste longo e corrigido: com o Clipper aberto, um comando no terminal terminava com erro, apesar de o trabalho sair certo.

### Depois da aprovação (28/12/2026)
- Gameplay: a única gravação achada no computador do usuário (Roblox, 24 s, praticamente sem som) foi lida em pasta temporária. O Clipper avisou "Não há fala suficiente neste vídeo para um corte", sem gastar IA e sem alterar o original. Gameplay com fala continua sem teste.
- Vídeo estrangeiro: nenhum do próprio usuário identificado pelos nomes. Havia um vídeo do YouTube com legenda original em inglês, guardado por outra ferramenta; não foi usado, por falta de autorização. Continua sem teste.
- Gameplay montado para teste: a gravação de Roblox repetida por 4 min, com a narração do "Engole" por cima. Com Haiku, saíram 2 prévias em 3 min 54 s, a -14,2 LUFS (picos de -1,7 e -0,9 dB). Nos quadros olhados, a tela do jogo aparece inteira, sobre fundo desfocado. A legenda cobre a parte de baixo do jogo, com o espaço desfocado logo abaixo livre. A imagem quase não se move e a fala não é de jogo: isto não avalia a escolha de trechos em gameplay real.
- Legenda abaixo da imagem no fundo desfocado (D57), a pedido do usuário: medida nos 3 estilos e olhada em 10 quadros de uma prévia real. 260 testes do backend, `ruff` e `mypy` passam. O teste do navegador não foi repetido: a tela não mudou.
- Enquadramento "Cropado" em 4:3: feito, visto em prévia real e retirado a pedido do usuário, que preferiu o jogo inteiro em 16:9 (D58).
- Exemplo no formato escolhido: trecho 27:20 a 28:16 de um podcast, imagem inteira em 16:9 dentro do 9:16, estilo limpo, em 1080x1920 a -14,1 LUFS. Olhado em 9 quadros. Sem o Cropado, passam 261 testes do backend e o fluxo do navegador.
- Links do Google Drive e do Dropbox (D59), a pedido do usuário. Troca de link, pasta, falta de compartilhamento e download testados com site simulado; os dois sites reais responderam a um link inventado e o aviso certo apareceu. **Não testado:** baixar um vídeo real compartilhado.
- Clipper como programa (D60), a pedido do usuário: ícone, janela própria e desligamento ao fechar, testados com o Edge real em porta e pasta de teste; segundo clique abre outra janela sem duplicar o servidor.
- Fechar a janela não interrompe mais os cortes: o Clipper termina e só então desliga. Testado com janela simulada e com o Edge real, em porta e pasta de teste, com um corte marcado como em andamento.
- Corrigido: em uso real, a janela foi fechada com um vídeo aberto na tela e o Clipper ficou ligado escondido, sem responder. O servidor agora espera no máximo 5 s por conexões abertas; o teste novo reproduz a espera.
- "Jogo com câmera" (D61): a câmera foi achada em 4 trechos do gameplay real do usuário (1080p, 60 FPS, em inglês), todos do mesmo vídeo. Uma prévia foi gerada e olhada em 4 quadros. **Não testado** em outro vídeo real.
- Nome do vídeo na escolha (D62), nesse mesmo gameplay, uma rodada por modelo: Opus passou de 0 para 2 cortes e Haiku, de 2 para 1. A resposta da IA varia, então isto não mede a qualidade.
- Melhorias dos 14 projetos (D63 a D67): 302 testes do backend, `ruff`, `mypy` e o fluxo do navegador passam. O fluxo tira uma linha de fala e recebe a prévia nova.
- Tirar fala, em cópia temporária do gameplay real: a linha "I mean for a top game" saiu, o vídeo foi de 36,1 para 34,1 s, e uma nova transcrição do resultado não traz a frase. A sugestão achou uma repetição real ("in the fucking in the fucking").
- Nessa cópia, as duas prévias saíram com a câmera em cima, olhadas em 11 quadros. Planos feitos pela versão antiga do programa são refeitos. As prévias do projeto real ainda são as antigas.
- Escolha com Opus no mesmo gameplay, uma rodada, US$ 0,10 equivalentes: 2 cortes, como antes. O trecho de 14 s que era descartado chegou à leitura final e foi reprovado com motivo. Isto não mostra melhora na escolha.
- **Não testado:** as sugestões de vícios em português com vídeo real; o esticar do fim em uso real.
- Sugestão de vícios usada na tela real, em cópia temporária: "Marcar para tirar" marcou as três palavras repetidas e, depois de salvar, saiu uma prévia nova. O aviso "Confira antes de aprovar" foi visto com um texto de teste posto no banco da cópia.
- Cinco estilos de legenda novos (D68), a pedido do usuário: 5 prévias de um corte traduzido do gameplay real, em cópia temporária, olhadas em 4 quadros cada. Os 8 estilos ficam na área segura nos testes. 321 testes do backend, `ruff`, `mypy` e o fluxo do navegador passam.
- **Não testado:** Caixa e Karaokê seguindo a fala em vídeo real em português; na prévia traduzida, a cor fica fixa na palavra importante.
- Jogadas sem fala (D69), em cópia temporária do gameplay real (21 min): 18 momentos olhados pelo Opus, 4 aprovados e 14 recusados com motivo. As 4 prévias foram olhadas em 10 quadros cada: ovo pego, fuga e chegada à base. As imagens custaram US$ 0,34 por resposta; naquela rodada houve duas, porque a primeira veio fora das regras. 340 testes do backend, `ruff`, `mypy` e o fluxo do navegador passam. Os cortes de jogada ganharam depois 1 s a mais no fim. A do tigre foi gerada de novo no enquadramento automático e saiu com a câmera em cima; a tela de revisão dela foi olhada. Aprovar e gerar o final de uma jogada com e sem fala: testado de forma automática.
- **Não testado:** jogadas sem fala em outro jogo, em vídeo de 2 a 3 horas ou sem câmera na tela.
- Cinco estilos novos de legenda (D70), em cópia do gameplay real: trecho de 7 s gerado nos cinco com legenda traduzida e em três (Impacto, Pulo e Pílula) palavra a palavra, com a fala em inglês. Quadros olhados sobre fundo escuro e claro; a Pílula era branca e sumia no fundo claro, então ficou roxa. Teste quadro a quadro confirma que nada sai da área segura no auge do movimento.
- **Não testado:** os cinco em vídeo real falado em português e em celular.
- Automático com câmera (D73): os 8 cortes de um gameplay real (4K, jogo escuro) gerados de novo e um quadro de cada olhado: rosto em cima, jogo embaixo, tela cheia. Foram pedidos como "Jogo com câmera", que usa a mesma busca; o caminho automático foi conferido por teste.
- **Não testado:** automático em live com a câmera mudando de lugar no meio do corte, ou sem moldura (fundo recortado).
- Postar à mão no YouTube e cronograma (D75): passou nos testes do backend e no fluxo do navegador, com textos copiados, link do site, montar o cronograma, "Já postei" e data vinda do cronograma no agendamento.
- **Não testado:** a tela de envio do YouTube com login e uma postagem real, nas duas redes.

## Melhorias da auditoria de 29/12/2026
Uma etapa por vez, no ramo `melhorias-auditoria`, com o "ok" do usuário entre elas.

| Etapa | Tema | Estado |
|---|---|---|
| 1 | Erros e confiabilidade (D76 a D79) | concluída, ok do usuário em 29/12/2026 |
| 2 | Cópia de segurança e disco (D80 a D82) | concluída, ok do usuário em 29/12/2026 |
| 3 | Claude Code (D83 e D84) | concluída, ok do usuário em 29/12/2026 |
| 4 | Telas (D85 e D86) | concluída, ok do usuário em 29/12/2026 |
| 5 | Testes no GitHub e documentos (D87) | pronta no computador em 29/12/2026; licença MIT (D88); falta comprovar no GitHub |
| 6 | Auditorias | a fazer |

### Evidências da Etapa 1
- As quatro causas foram confirmadas no código. Antes da correção, falharam os testes de preto curto, jogo escuro, trava do log e proteção da API. Os de banco ocupado, pasta sem gravação e tamanho do log também falharam, mas em parte porque usam funções que ainda não existiam. Preto de verdade, com ou sem legenda, já passava e ficou como proteção.
- 398 testes do backend (20 novos), `ruff`, `mypy`, `npm run build` e o fluxo do navegador no Edge passam. O fluxo agora também falha se a política de conteúdo bloquear algo.
- Tela preta: 1 quadro, 0,2 s e 0,4 s não avisam; 0,5 s e 2 s avisam; jogo escuro não avisa. Com letra grande nos 13 estilos de legenda, o preto continua sendo avisado.
- **Não testado:** gameplay escuro real; banco ocupado de verdade por mais de 15 s e disco cheio (só simulados).

### Evidências da Etapa 2
- 409 testes do backend (11 novos), `ruff`, `mypy`, `npm run build` e o fluxo do navegador passam. Os testes novos falharam antes, porque os recursos não existiam.
- Restauração em pasta temporária: a transcrição que faltava voltou igual, byte a byte, mesmo com a pasta de dados em outro lugar; a que existia não foi trocada; cópia sem a tabela nova foi aceita.
- HD desligado, simulado renomeando a pasta: avisou, não criou nada e copiou quando ela voltou. Arquivos do usuário na mesma pasta ficaram intactos.
- Cache, com o Edge real em perfil de teste: aberto, nada saiu; fechado, o cache saiu, as preferências e o dado gravado pela página ficaram, e a janela abriu de novo.
- **Não testado:** HD externo de verdade, a janela do Windows para escolher a pasta e a limpeza no perfil real, que acontece na próxima abertura.

### Evidências da Etapa 3
- 420 testes do backend (11 novos), `ruff`, `mypy`, `npm run build` e o fluxo do navegador passam. Os 11 falharam com o código antigo.
- Conferência no Claude Code real (2.1.340): conectado, todas as opções achadas, 0,2 s, sem chamada de IA.
- Modo `--bare` forçado no Claude Code real, sem chave: ele respondeu "Not logged in", custo zero, e o Clipper mostrou a mensagem da atualização.
- **Não testado:** a mudança real de padrão, que ainda não aconteceu, e uma escolha de cortes com IA real depois desta etapa, para não gastar.

### Evidências da Etapa 4
- O teste do Playwright foi atualizado antes da tela e parou no primeiro ponto novo (14 estilos em vez de 4). Os pontos seguintes não chegaram a falhar um a um. A vírgula nas mensagens do backend foi testada junto com a correção.
- Depois da mudança, o fluxo no Edge passa: 4 estilos e "Ver todos", escolhas lembradas, direitos e jogadas desmarcados, seções recolhidas com o valor no título, aviso da IA ao lado do vídeo com a página rolada (1280 x 800) e a mensagem do ícone.
- 420 testes do backend, `ruff`, `mypy` e `npm run build` passam.
- **Não testado:** a revisão com cortes reais, o Narrador e as larguras de 390 e 768 px, que são da Etapa 6.

### Evidências da Etapa 5
- Cópia limpa do projeto em pasta temporária, com bibliotecas instaladas do zero, sem Claude Code, sem modelos de transcrição e sem a tela montada: 420 testes, `ruff`, `mypy`, `npm run build`, o fluxo no Edge, `npm audit` e `pip-audit` passam. O pytest rodou em fuso UTC, como no GitHub. Os passos da tela e das auditorias foram lidos do próprio `testes.yml`.
- As entidades de `ARCHITECTURE.md` batem com as tabelas de um banco novo.
- **Não testado:** o fluxo na máquina do GitHub, inclusive o download do FFmpeg e a validação do arquivo pelo próprio GitHub. Só dá para comprovar depois de um envio.

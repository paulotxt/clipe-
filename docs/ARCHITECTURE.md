# Arquitetura

Aplicação local, um usuário. Interface React fala com FastAPI em `127.0.0.1`. O trabalho pesado roda em um processo worker separado. SQLite em modo WAL guarda estado e fila. Vídeos ficam em `data/projects/<id>/`.

Estado: ingestão, áudio, transcrição, fila e API prontos na Sprint 1; análise na Sprint 2; plano e exportação na Sprint 3; legendas e textos na Sprint 4; telas, revisão e aprovação do corte na Sprint 5; YouTube na Sprint 6; TikTok, só postagem manual, na Sprint 7; desempenho, limpeza e cópia de segurança na Sprint 8.

## Pipeline
`ingestão → áudio → transcrição → análise → plano → prévia → exportação`

Cada etapa grava um artefato e o hash das entradas. Hash igual reaproveita. Exportação final só para corte aprovado ou a pedido.

| Pasta em `backend/app` | Papel |
|---|---|
| `api` | Rotas HTTP e validação de entrada |
| `core` | Configuração, logs e erros |
| `db` | Modelos, migrações e acesso |
| `sources` | Origens de vídeo (`SourceAdapter`) |
| `transcription` | faster-whisper com tempo por palavra |
| `analysis` | Provedor de IA e seleção |
| `editing` | Plano de edição |
| `render` | FFmpeg, enquadramento e legendas |
| `publishing` | YouTube e TikTok |
| `insights` | Comparação dos números do usuário e referências |
| `worker` | Fila, progresso, cancelar e retomar |

## Fila
Uma tarefa por projeto e uma por vez. O worker segura uma trava do sistema; ao ligar, devolve à fila o que estava em andamento. Cancelar encerra o FFmpeg. Se o worker for morto, o Windows encerra os processos filhos dele (Job Object). Se o banco estiver ocupado na hora de encerrar uma tarefa, o worker insiste e, no limite, a devolve à fila (D77).

## Transcrição
Contrato de `transcript/transcript.json`, usado pela Sprint 2:

```json
{"version": 1, "language": "pt", "model": "small", "duration": 600.0, "cache_key": "...",
 "segments": [{"id": 1, "start": 27.2, "end": 30.8, "text": "...",
   "words": [{"text": "A", "start": 27.2, "end": 27.4, "probability": 0.86}]}]}
```

- Tempos em segundos do vídeo original. IDs em sequência a partir de 1.
- Blocos de cerca de 2 minutos, cortados no ponto mais silencioso e gravados um a um.
- Idioma detectado uma vez, por até 3 amostras com fala, ou informado pelo usuário.
- Chave de cache: conteúdo do vídeo, modelo, parâmetros e versão da etapa. Nome e projeto não entram.

## Seleção
1. As palavras viram frases numeradas. A IA recebe número, minuto e texto, e devolve só números.
2. Blocos de 30 minutos com 4 de sobreposição propõem até 12 trechos cada.
3. O código confere números, duração (15 a 180 s) e repetidos.
4. Uma leitura final, sem o contexto, aprova, aperta, dá notas e ordena. Ficam até 10; o resto é guardado com o motivo.
5. O corte cai no ponto mais silencioso perto da borda, medido no áudio, sem invadir a palavra vizinha.

Resposta inválida volta para a IA com o motivo, até 3 tentativas. Cada resposta boa fica em `data/ia/respostas`, com chave do conteúdo enviado, modelo e formato: retomar ou repetir não gasta de novo. Cada chamada é registrada em `ai_calls` antes de começar, com o custo estimado, e corrigida no fim. Cada análise cria uma linha em `selections` e suas linhas em `clips`; a anterior não é apagada.

## Legendas e textos
Depois de escolher os cortes, cada trecho é ouvido de novo pelo modelo `medium` (só os trechos; o vídeo inteiro usa o `small`). A IA recebe as duas versões, em grupos de 4 cortes, e devolve cada linha de fala revisada, ou traduzida para português se o vídeo for de outro idioma, mais gancho, títulos, descrição e hashtags. Tudo fica em `clips.texts_json`. Exportar nunca chama a IA.

`editing/captions.py` põe esse texto no tempo das palavras ouvidas. `render/subtitles.py` monta as telas e a animação em ASS. As fontes vão dentro do próprio arquivo ASS.

## Plano de edição
O corte é um dado, não um arquivo. Prévia (540×960) e final (1080×1920) saem do mesmo plano:

```json
{"version": 3, "source_sha256": "...", "start": 2272.65, "end": 2332.39,
 "fps": "30", "frames": 1792,
 "removed": [[15.66, 15.97]], "keep": [[0, 470], [479, 1792]], "layout": "auto", "loudness_lufs": -14,
 "shots": [{"from": 0, "to": 1792, "mode": "crop", "path": [[0, 0.4798]]}],
 "style": "cascata", "language": "pt",
 "captions": {"style": "cascata", "look": {}, "safe": {}, "hook": "...", "translated": false,
              "words": [["nunca", 312, 325, false]]}}
```

- Quadros contados a partir de `start`, no FPS do plano. `keep` é o que fica, sem o último.
- `removed`: falas que o usuário tirou, em segundos contados de `start`. Já descontadas de `keep`.
- `shots`: uma por tomada. `crop` tem o centro horizontal, de 0 a 1, em um ou mais pontos; `blur` mostra o quadro inteiro; `camera` divide a tela, com `panel` (altura da câmera), `camera` (esquerda, topo, direita, base) e `game` (esquerda, direita), tudo de 0 a 1.
- `layout` pedido: `auto`, `center`, `blur` ou `camera`.
- `captions.words`: texto, primeiro e último quadro (do original, contados de `start`) e se é a palavra forte. O tempo na tela é calculado ao gerar o vídeo, descontando as pausas de `keep`. `look` e `safe` guardam o estilo e as margens já resolvidos: mudar o arquivo de estilos não altera um plano pronto. Estilo `sem`: `captions` é nulo.
- Trocar só o estilo cria versão nova e aproveita cortes e enquadramento.

Ordem: abrir em FPS constante → achar trocas de câmera e rostos → cortar pausas → enquadrar → juntar → ajustar cor → volume em -14 LUFS, medido depois de editar. Análise e exportação abrem o vídeo com os mesmos argumentos, para o quadro N ser o mesmo.

Cada linha de `clip_versions` guarda o plano, os hashes dele e da origem, e o caminho e o hash de cada vídeo gerado. Vídeo pronto e com hash igual não é refeito.

## Entidades
`projects`, `jobs`, `transcripts`, `ai_calls`, `selections`, `clips`, `clip_versions`, `approvals`, `accounts`, `publications`, `youtube_marks`, `tiktok_marks`, `post_plans`, `post_results`, `api_usage`, `worker_status`.

- `youtube_marks` e `tiktok_marks`: "já postei à mão", presos ao hash do vídeo final.
- `post_plans`: datas do cronograma. Só lembrete; nada ali envia.
- `post_results`: visualizações digitadas pelo usuário.
- `worker_status`: sinal de vida do worker, para a tela.

Não há tabela de configurações: elas vêm do `.env`, e a segunda pasta das cópias fica em `data/segunda_copia.json`.

## Estados
- Corte: `rascunho → prévia pronta → aprovado | rejeitado`, e só `aprovado → exportado`. Editar um corte derruba a aprovação na hora; se a mudança aparece no vídeo, ele volta a `rascunho` até a nova prévia ficar pronta. Mudar só título, descrição ou hashtags pede nova aprovação, sem gerar o vídeo de novo. O estado é calculado a partir das tabelas, não gravado
- Publicação: `pending → sending → processing → sent`, ou `failed`, `cancelled`, `uncertain` e `removed`. `sent` quer dizer "está no YouTube"; se é público, vem de `remote_privacy`, que só o YouTube preenche. O TikTok não usa esta tabela

## Aprovação
A prévia e a exportação final são arquivos diferentes, por isso há dois registros:

1. **Aprovar o corte** guarda os hashes da prévia assistida, do plano de edição, da origem e dos textos. Libera a exportação final a partir desse mesmo plano.
2. **Confirmar a publicação** mostra o arquivo final e guarda o hash dele e dos textos daquela plataforma.

O envio recalcula tudo e recusa se algo mudou ou se faltar um dos dois, mesmo em chamada direta à API. Exportação feita a pedido, sem aprovação, não pode ser publicada.

O registro 1 é `approvals`; o 2 é `publications`. A regra do primeiro está em gatilhos do SQLite (`005_revisao.sql`), então vale também para quem escreve direto no banco: não se aprova versão que não é a atual, aprovação só cai e nunca volta, e mudar o corte ou a versão a derruba. `db/review.py` confere os hashes de novo ao aprovar, ao gerar o final e ao entregar o arquivo. O banco não calcula o hash dos textos: quem precisar saber se há aprovação chama `review.approval`, nunca lê a tabela direto.

## Publicação
`publishing/publications.py` recebe o pedido, `publishing/sender.py` envia, `publishing/accounts.py` cuida da conta e `publishing/google.py` faz as chamadas.

- O pedido é uma cópia imutável do que a tela mostrou: arquivo, textos, canal, privacidade, horário e declarações. Os gatilhos de `006_publicacao.sql` recusam pedido ou envio sem aprovação vigente e cancelam o que está na fila quando ela cai.
- Clique duplo devolve o mesmo registro. Um índice único impede o mesmo final de ir duas vezes ao mesmo canal.
- O envio roda em uma linha própria do worker, em partes de 8 MB. O endereço da sessão é cifrado e gravado antes do primeiro byte, então religar o programa continua de onde parou.
- Antes de cada parte, inclusive a última, confere aprovação, cancelamento, canal e horário. O vídeo só passa a existir com a última parte.
- `last_part_sent` é gravado antes da última parte. Com ele ligado, uma queda nunca leva a reenvio: ou o Google responde sobre a sessão, ou o estado vira `uncertain`.
- Depois do envio, pergunta ao YouTube até o processamento acabar e, se agendado, de novo após o horário.
- `api_usage` conta só o que o Clipper usou.
- TikTok: `publishing/tiktok.py` só lê o corte aprovado, avisa sobre limites e guarda a anotação do usuário em `tiktok_marks`, presa ao hash do vídeo final. Não faz chamada de rede.

## Telas
React em `frontend/src`, servido pelo próprio FastAPI a partir de `frontend/dist`. Endereço por `#/...`, sem biblioteca de rotas. A tela pergunta o andamento de tempos em tempos.

| Rota | Papel |
|---|---|
| `GET /api/projects/{id}/clips`, `GET /api/clips/{id}` | Galeria e revisão |
| `PATCH /api/clips/{id}` | Grava as edições e pede nova prévia |
| `POST /api/clips/{id}/approve` | Exige a versão e os hashes que a tela mostrou |
| `POST /api/clips/{id}/reject`, `/reopen` | Rejeita, volta atrás ou retira a aprovação |
| `POST /api/clips/{id}/export`, `POST /api/projects/{id}/export` | Vídeo final, só de corte aprovado |
| `GET /api/ready` | Finais prontos para postar à mão |
| `GET` e `POST /api/schedule` | Cronograma: datas planejadas pelo usuário. Só lembrete |
| `GET /api/accounts` | Situação do YouTube e do TikTok, canal e cota usada |
| `POST /api/accounts/youtube/credentials`, `/connect`, `/disconnect` | Lê o arquivo do Google, começa o login, revoga |
| `GET /` com `state` | Volta do login do Google; redireciona para Contas |
| `GET`, `POST /api/clips/{id}/publish` | O que será publicado, e a confirmação |
| `GET`, `POST /api/clips/{id}/tiktok` | O que levar para o TikTok, e a anotação "já postei" |
| `POST /api/clips/{id}/youtube` | A anotação "já postei" do YouTube |
| `GET /api/publications`, `POST /api/publications/{id}/cancel`, `/check`, `/release` | Histórico, cancelar, conferir e liberar um envio incerto |
| `GET`, `PUT`, `DELETE /api/performance` | Números digitados, comparações e referências |
| `GET /api/storage`, `POST /api/storage/clean` | Espaço usado e limpeza da lista mostrada |
| `DELETE /api/projects/{id}` | Apaga os arquivos do projeto |
| `POST /api/backup` | Cópia avulsa em uma pasta escolhida |
| `GET /api/backup`; `POST`, `DELETE /api/backup/second` | Situação das cópias; escolher ou parar a segunda pasta |
| `GET /api/versions/{id}/preview`, `/final` | Os vídeos |

Enquanto a prévia nova é gerada, a tela mostra a anterior, sem permitir aprovar.

## Limpeza e cópia
- `db/storage.py` nunca oferece: vídeo original, transcrição, versão atual, prévia em exibição, final aprovado ou final de envio em andamento. Só apaga caminho dentro da pasta do projeto, com o banco travado para nenhuma tarefa começar no meio.
- Ao limpar, muda só o caminho na versão. Mexer no hash derrubaria a aprovação.
- Projeto apagado tem `deleted_at`. Gatilhos em `008_acabamento.sql` impedem tarefa nova nele.
- `db/backup.py` copia o banco em `data/copias` ao abrir, uma vez por dia e antes de mudar de formato, e guarda 10. Leva também as transcrições (D80). A segunda pasta, se escolhida, segue a mesma regra (D81).

## IA
Interface pequena com dois provedores: Claude Code local e simulado.

- Executa `claude -p` com o login do usuário. O Clipper não lê, guarda nem pede credencial do Claude.
- Transcrição entra por stdin em UTF-8. Saída por `--output-format json` e `--json-schema`; validar de novo no código.
- Sem ferramentas (`--tools ""`), sem configurações (`--setting-sources ""`), sem MCP (`--strict-mcp-config`), sem skills e sem sessão salva.
- Não usar `--bare`: ignora o login do plano. Se ele virar o padrão, a falha aparece como `ai_access_changed` (D84).
- `GET /api/ai` confere versão, opções e login, sem chamar a IA (D83).
- Remover do ambiente do processo todas as variáveis `ANTHROPIC*` e `CLAUDE*`, menos `CLAUDE_CONFIG_DIR`, para não cobrar na API sem o usuário saber.
- `--max-budget-usd` aplica o teto. `total_cost_usd` é estimativa e aparece como "equivalente estimado".
- Limite do plano atingido: a tarefa para como falha `ai_limit`, com mensagem clara, e pode ser retomada.

## Segurança
- Servidor só em `127.0.0.1`. Pedido vindo de outro site aberto no navegador é recusado, e a tela não abre dentro de outra página nem carrega nada de fora (D79). A documentação automática da API está desligada.
- URL de vídeo: só http e https, sem rede interna, inclusive após redirecionamento, com limite de tamanho e tempo.
- Transcrição, títulos e nomes de arquivo são dados não confiáveis.
- Tokens e endereço da sessão de envio cifrados pelo Windows (D42). Segredos fora do Git, dos logs e das respostas da API. As chamadas só vão para os endereços do Google, sem seguir redirecionamento.
- Login com `state`, PKCE e validade de 10 minutos, de uso único.

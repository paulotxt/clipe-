# Instalação

Depois de instalado, o uso é pela tela. O terminal continua valendo para quem preferir.

## Antes de instalar
O computador precisa ter estes programas. Para conferir, rode cada comando em um terminal; se aparecer um número de versão, está pronto.

| Programa | Conferir | Onde conseguir |
|---|---|---|
| Windows 10 ou 11, 64 bits | | |
| uv, que também traz o Python certo | `uv --version` | https://docs.astral.sh/uv/getting-started/installation/ |
| Node 22.12 ou mais novo, com npm | `node --version` | https://nodejs.org |
| FFmpeg completo ("full") | `ffmpeg -version` | https://www.gyan.dev/ffmpeg/builds/ |
| Claude Code, já com login feito | `claude --version` | https://code.claude.com/docs/en/setup |

## Instalar
Dê dois cliques em `Instalar.cmd`, ou rode na pasta do projeto, uma vez só. Baixa as bibliotecas para dentro do projeto:

```powershell
uv sync --project backend
```

```powershell
npm ci --prefix frontend
```

```powershell
npm run build --prefix frontend
```

O modelo de transcrição é baixado no primeiro uso (`small`, cerca de 0,5 GB), se ainda não estiver no computador.

A segunda escuta, que melhora as legendas, usa o modelo `medium` (cerca de 1,5 GB). O Clipper não baixa esse sozinho: sem ele, funciona e avisa. Para baixar, uma vez:

```powershell
uv run --project backend python -c "from faster_whisper import download_model; download_model('medium')"
```

## Usar pela tela
Crie o ícone na Área de Trabalho, uma vez:

```powershell
.\clipper.cmd atalho
```

Depois é só abrir o **Clipper** por ele. Se você fechar a janela durante os cortes ou um envio, ele termina o trabalho sem janela e só então desliga. Para voltar a ver, abra pelo ícone de novo. O computador precisa ficar ligado e sem dormir.

Se o ícone não funcionar, use `Abrir Clipper.cmd`. Uma janela preta liga o programa e o navegador abre sozinho. Deixe a janela aberta enquanto usa; fechá-la desliga tudo, e a tarefa interrompida continua na próxima vez.

1. **Novo projeto:** escolha o vídeo, declare os direitos e clique em "Encontrar cortes".
2. **Revisar:** assista, corrija o que quiser, salve e aprove. Em "Tirar fala", clique nas palavras que devem sair do vídeo.
3. **Gerar vídeo final** e, em **Publicações**, baixe o vídeo e copie os textos.
4. **Postar:** no corte pronto ou em Publicações, use "Postar no YouTube" ou "Postar no TikTok". A tela traz o vídeo, os textos para copiar e o botão que abre o site. Quem posta é você; depois, clique em "Já postei". Com o YouTube conectado, o Clipper envia por você. Na primeira vez, os sites pedem login: a janela do Clipper não usa os logins do seu navegador.
5. **Cronograma:** distribui os cortes prontos por dia e mostra quando é hora de postar. É um lembrete, não envia nada.

**Zoom:** segure Shift ou Ctrl e gire a roda do mouse. Para cima aumenta, para baixo diminui, e Ctrl+0 volta ao normal.

## Usar pelo terminal
Transcrever, escolher os melhores trechos e gerar uma prévia vertical de cada um. Usa o seu Claude Code, que precisa estar conectado:

```powershell
.\clipper.cmd cortes "C:\Videos\entrevista.mp4"
```

Opções: `--modelo opus`, `sonnet` ou `haiku`; `--teto 4` muda o limite de gasto estimado; `--idioma en`.

Também: `--final` gera em 1080×1920, `--enquadramento centro`, `desfocado` ou `camera` (quem joga em cima, o jogo embaixo) troca o automático, `--so-lista` não gera vídeo.

Jogos: `--jogadas` procura também jogadas sem fala. Envia imagens do vídeo à sua conta do Claude. Na tela, é a opção "Procurar também jogadas sem fala".

Estilo da legenda: `--estilo pulo` (padrão em projeto novo), `cascata`, `impacto`, `pilula`, `marcador`, `editorial`, `limpo`, `destaque`, `caixa`, `karaoke`, `palavra`, `etiqueta`, `neon` ou `sem`. Use `sem` se o vídeo já tem legenda gravada. Também vale em `exportar`, que troca o estilo sem gastar IA.

Ao lado de cada vídeo sai um arquivo `textos.txt` com título, descrição e hashtags para YouTube e TikTok.

Vídeo em outro idioma sai com legenda e textos em português. O áudio não muda.

Gerar de novo os vídeos de um projeto, sem gastar IA. O código aparece no fim do comando anterior:

```powershell
.\clipper.cmd exportar CODIGO --final
```

Com `--corte 3`, só o corte 3.

Só transcrever, sem IA do Claude:

```powershell
.\clipper.cmd transcrever "C:\Videos\entrevista.mp4"
```

O programa pergunta sobre os direitos do vídeo, mostra o progresso e, no fim, o caminho do texto. Ctrl+C cancela. Rodar de novo o mesmo vídeo aproveita o que já foi feito.

Para ligar a tela sem abrir o navegador:

```powershell
.\clipper.cmd servir
```

Abra http://127.0.0.1:8000.

## Desempenho
Em **Desempenho**, anote a data e as visualizações de cada vídeo. Com 8 vídeos na mesma rede, cada um com pelo menos 7 dias no ar, o Clipper começa a comparar. As referências de fora ficam em `data/referencias.json`; o botão da tela abre o arquivo.

## Espaço em disco
Em **Configurações**, "Limpar" apaga só o que dá para refazer e mostra antes o que vai sair. Para apagar um projeto inteiro, abra o projeto. Nada disso vai para a Lixeira. O arquivo que você escolheu no computador nunca é tocado; já o vídeo baixado de um link sai junto com o projeto.

## Cópia de segurança
O Clipper faz uma cópia por dia, ao abrir, em `data/copias`, e guarda as 10 últimas. Em **Configurações**, "Escolher segunda pasta" faz o mesmo em outro lugar, como um HD externo. Se o HD estiver desligado, a tela avisa e a cópia sai na próxima vez que você abrir. "Salvar cópia em outra pasta" faz uma avulsa. Toda cópia nova tem projetos, textos, aprovações, envios, números e transcrições, mas não os vídeos.

Para voltar a uma cópia, feche o Clipper e rode, com o caminho do arquivo:

```powershell
.\clipper.cmd restaurar "D:\clipper-2026-12-27-100000.db"
```

Os cortes voltam sem aprovação, e o que estava na fila de envio vira "Incerto". Envios feitos depois da cópia não aparecem no histórico: confira no YouTube antes de enviar de novo. Vídeo que a limpeza apagou depois da cópia não volta: edite o corte e salve para refazer. Projeto apagado depois da cópia volta à lista, com a transcrição, mas sem os vídeos: apague de novo. Transcrição que falta no computador volta; a que existe não é trocada. O banco anterior fica guardado em `data/copias`.

## Ajustes opcionais
Variáveis de ambiente: `CLIPPER_WHISPER_MODEL`, `CLIPPER_AI_MODEL`, `CLIPPER_AI_BUDGET_USD`, `CLIPPER_DATA_DIR`, `CLIPPER_PORT`, `CLIPPER_MAX_DOWNLOAD_GB`, `CLIPPER_MAX_DOWNLOAD_MINUTES`.

## Testar o código
Dentro de `backend`:

```powershell
uv run pytest
```

Também: `uv run ruff check .` e `uv run mypy`.

Dentro de `frontend`, o fluxo completo no Edge, com IA e transcrição simuladas:

```powershell
npm test
```

## Verificado em 27/12/2026

| Item | Encontrado | Situação |
|---|---|---|
| Sistema | Windows 10 Pro, 64 bits | ok |
| Processador e memória | i7-1165G7 (4 núcleos), 16 GB | ok, uma tarefa pesada por vez |
| Vídeo | Intel Iris Xe, sem NVIDIA | transcrição em CPU |
| Disco C: | 321 GB livres | ok |
| Python | 3.12.10 | ok |
| uv | presente | ok |
| Node e npm | 26.14.0 e 12.2.3 | ok |
| FFmpeg e ffprobe | 9.1 full, com libass, loudnorm e zscale | ok |
| Git | 2.56.1 | ok |
| Claude Code | 2.1.340, conectado | ok |
| Modelos de transcrição | `small` e `medium` já baixados | ok |

Nada precisa ser instalado no sistema. As bibliotecas ficam dentro do projeto.

## Conectar o YouTube
Uma vez só. Só o Google pode dar a permissão de envio, e ela precisa de uma credencial sua, gratuita. Login, termos e permissões são sempre com você. Nunca cole o ID, o segredo ou o arquivo no chat.

Antes: saiba qual conta Google é dona do canal. O nome dos botões pode mudar; vale o sentido.

1. Escolha o tipo de acesso. Não dá para trocar depois no mesmo projeto:

| Tipo | Vantagem | Cuidado |
|---|---|---|
| **Pessoal** | A conexão não vence em 7 dias e não há verificação | Só a conta que criou o app conecta. O Google não diz se funciona com canal de marca (Brand Account) |
| **Externo, em teste** | Aceita outras contas, incluídas como usuários de teste | Pede para conectar de novo **a cada 7 dias** |

2. Crie o acesso com a conta do canal:
   - **Pessoal:** abra https://console.cloud.google.com/auth/overview/personal. Escolha "Criar um novo projeto" e **App para computador**, aceite a política e clique em "Continuar". Esta página cria um projeto próprio (`personal-mode-app`); não é preciso criar outro antes. O cadastro comum do Google não mostra a opção Pessoal.
   - **Externo:** crie um projeto em https://console.cloud.google.com, preencha "Google Auth Platform", escolha "Externo", inclua sua conta como usuário de teste e, em "Clientes", crie um do tipo **App para computador**.
3. Na janela do cliente criado, baixe o arquivo JSON. O segredo **não aparece de novo** depois que ela fecha.
4. Confira no topo se o projeto certo está selecionado. Em "APIs e serviços", "Biblioteca", procure **YouTube Data API v3** e clique em "Ativar".
5. Não ligue o teste grátis nem cadastre cartão: não é necessário.
6. No Clipper, em **Contas**, clique em "Escolher arquivo do Google". O programa copia o ID e o segredo para o `.env` deste computador. Depois, apague o arquivo baixado.
7. Clique em "Conectar", escolha a conta e o canal e aceite as **duas** permissões: enviar vídeos e ver dados do canal.
8. Confira o nome do canal que aparece.

Para publicar: aprove o corte, gere o vídeo final e, em **Publicações**, clique em "Publicar no YouTube". Faça o primeiro em privado. O envio só anda com o Clipper aberto; se fechar no meio, ele continua depois. O agendamento é feito pelo próprio YouTube: depois de enviado, o computador pode ficar desligado.

"Desconectar" cancela o acesso no Google. Também dá para remover em https://myaccount.google.com/permissions.

## Segredos
Só o YouTube precisa de segredo, e a tela Contas preenche o `.env`. A alternativa é copiar `.env.example` para `.env` e preencher você mesmo.

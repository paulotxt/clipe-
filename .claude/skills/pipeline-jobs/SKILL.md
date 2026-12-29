---
name: pipeline-jobs
description: Regras da fila, do worker e das etapas retomáveis. Use ao criar ou alterar etapas do pipeline, tarefas, progresso, cancelamento, retomada ou logs.
---
# Pipeline e tarefas

- Etapas: ingestão, áudio, transcrição, análise, plano, prévia, exportação.
- Cada etapa é idempotente e grava artefato mais hash das entradas (arquivo, parâmetros e versão da etapa). Hash igual reaproveita.
- Escrever em arquivo temporário na mesma pasta e renomear ao terminar.
- Pegar tarefa em transação, para dois workers nunca executarem a mesma.
- Um worker por pasta de dados, por trava do sistema (`worker/lock.py`). Com a trava, toda tarefa `running` é órfã e volta à fila na hora. O sinal de vida serve só para a tela.
- Progresso real, não simulado. Cancelar encerra também o FFmpeg e processos filhos.
- Transcrição grava resultado parcial por bloco. Sem isso, uma queda em vídeo de 3 horas perde até horas de trabalho.
- Uma tarefa pesada por vez, por padrão.
- Logs por projeto, sem segredos. Não registrar links completos: podem ter chave de acesso.

## Como fazer aqui
- Etapa nova entra em `worker/pipeline.py`. Use `ctx.stage`, `ctx.progress` e `ctx.check_cancel`.
- FFmpeg sempre por `core/process.run`, com `check_cancel`. Entrada sempre com `media.SAFE_INPUT`.
- Arquivo final por `core/files.atomic_path`. Mudança de tabela é um novo `db/migrations/NNN_nome.sql`; não edite os antigos.
- Mudou o resultado de uma etapa? Aumente a versão dela, para invalidar o cache.
- Erro previsto é `ClipperError` com mensagem que diz o que fazer.
- Teste de queda: matar pelo `pid` gravado em `worker_status`. No Windows, o `python.exe` do ambiente é um lançador com outro pid.

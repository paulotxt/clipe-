---
name: publicacao-segura
description: Regras de aprovação, OAuth, envio e repetição segura no YouTube e no TikTok. Use em qualquer mudança que toque aprovação, contas, tokens ou publicações.
---
# Publicação segura

> Aprovação pronta na Sprint 5 e YouTube na Sprint 6. TikTok é só postagem manual (D48).

## Trava
- Aprovação do corte: gatilhos em `005_revisao.sql` e `backend/app/db/review.py`. Não contorne nem apague gatilho em migração nova; mudou coluna de `clips` ou `clip_versions`, revise quais mudanças derrubam a aprovação.
- Aprovar exige a versão e os hashes que a tela mostrou, nunca "a mais nova".
- Publicação: gatilhos em `006_publicacao.sql`; pedido em `publishing/publications.py`; envio em `publishing/sender.py`. O registro é imutável: mudou algo, é outro pedido.
- Checar a aprovação no momento do envio, recalculando os hashes. São dois registros: corte aprovado e arquivo final confirmado (`docs/ARCHITECTURE.md`, Aprovação).
- Chave de idempotência única no banco. Clique duplo gera um só envio.
- Conexão caiu após o envio: marcar `incerto` e consultar a plataforma antes de repetir. Nunca reenviar às cegas. No código, `last_part_sent` é gravado antes de mandar a última parte e só volta a zero se o Google disser que falta algo.
- Agentes e testes usam `tests/fake_google.py`. O `conftest.py` barra conexões para fora do computador. Publicação real só por clique do usuário.

## Contas
- OAuth com `state` e PKCE. Google usa desafio em base64url; TikTok usa hexadecimal.
- Escopos mínimos, tokens criptografados pelo Windows (`core/secrets.py`), renovação e revogação. O TikTok troca o refresh token a cada renovação: gravar o novo antes de usar.
- Validade vem da resposta da API, não de valor fixo.

## YouTube
- `privacyStatus` sempre explícito, com `private` como padrão. Omitido, o vídeo sai público.
- `publishAt` exige `private`. Recusar data no passado: a plataforma publica na hora.
- Declarar conteúdo infantil, conteúdo sintético e promoção paga.

## TikTok
- Hoje: `publishing/tiktok.py` prepara e anota, sem rede. "Você marcou como postado", nunca "Publicado". Não use a tabela `publications`: o worker envia o que está nela.
- Não construir conexão sem decisão nova do usuário. Se um dia houver, `SEND_TO_USER_INBOX` é "Rascunho enviado: finalize no TikTok", nunca "Publicado".

Limites e links: `docs/API-LIMITS.md`.

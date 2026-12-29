# Limites das plataformas

Consulta em **27/12/2026**, só em documentação oficial. "s/d" = página sem data visível.
TikTok reconferido no mesmo dia, no início da Sprint 7. Se algo mudou, vale a documentação.

Conferido duas vezes, por agente e pela sessão principal: modo Personal do Google, entradas de 02/11 e 16/11/2026 do YouTube e a recusa de apps pessoais pelo TikTok. O restante foi conferido só pelo agente de pesquisa.

## YouTube

| Tema | Regra | Fonte (data da página) |
|---|---|---|
| Cota de envio | `videos.insert`: 100 por dia por projeto, em cota própria | [custos](https://developers.google.com/youtube/v3/determine_quota_cost) (03/12/2026) |
| Demais chamadas | 10.000 unidades por dia. Leituras custam 1; `videos.update` 50; `captions.insert` 400. Vira à meia-noite do Pacífico | mesma |
| Privacidade | Desde 02/11/2026, projeto não verificado não fica preso em privado. `privacyStatus` omitido sai **público** | [histórico](https://developers.google.com/youtube/v3/revision_history) (21/12/2026) |
| Promoção paga | Desde 16/11/2026, `hasPaidProductPlacement` omitido não equivale mais a `false`. Declarar | mesma |
| Agendamento | `publishAt` exige `private` e vídeo nunca publicado. Data passada publica na hora | [videos](https://developers.google.com/youtube/v3/docs/videos) (03/12/2026) |
| Conteúdo sintético | `containsSyntheticMedia` é gravável, mas não volta na leitura. Guardar localmente | mesma |
| Textos | Título até 100 caracteres; tags até 500 no total; sem `<` e `>`. Descrição: uma página diz 5.000 caracteres, outra 5.000 bytes. Validar por bytes | mesma e [RMF](https://developers.google.com/youtube/terms/required-minimum-functionality) (s/d) |
| Envio retomável | Blocos múltiplos de 256 KB. 308 continua; 404 é sessão vencida; 5xx espera e tenta. Perguntar o andamento: PUT vazio com `Content-Range: bytes */TOTAL`; se já terminou, devolve a resposta original | [guia](https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol) (03/12/2026) |
| Permissões | `youtube.upload` envia; `youtube.readonly` mostra o canal e confere o vídeo. Revogar derruba todas as permissões do projeto | [escopos](https://developers.google.com/youtube/v3/guides/auth/installed-apps) (s/d) |
| Shorts | Até 3 min, quadrado ou vertical. Acima de 1 min com reivindicação de direitos ativa: bloqueio global | [ajuda](https://support.google.com/youtube/answer/15424877) (s/d) |
| OAuth no computador | PKCE S256 em base64url e `http://127.0.0.1:porta` | [guia](https://developers.google.com/identity/protocols/oauth2/native-app) (10/12/2026) |
| Download | Termos proíbem baixar sem autorização. O dono baixa no Studio só em 720p ou 360p | [termos](https://www.youtube.com/static?template=terms) (05/01/2022), [ajuda](https://support.google.com/youtube/answer/56100) (s/d) |
| Dados guardados | Visualizações podem ficar, conferindo a cada 30 dias o acesso e se o vídeo existe. Títulos e nomes: apagar ou renovar em 30 dias | [políticas](https://developers.google.com/youtube/terms/developer-policies) (s/d) |
| Métricas próprias | Só contas simples com dados do YouTube. Notas, classificações próprias e mistura com outras fontes pedem permissão. A página não cita ferramenta pessoal | [guia](https://developers.google.com/youtube/terms/developer-policies-guide) (s/d) |

### Tipo de projeto no Google
Fonte: [ajuda do Google Cloud](https://support.google.com/cloud/answer/15549945) (s/d).

| Tipo | Quem conecta | Refresh token expira em 7 dias? |
|---|---|---|
| Personal | Só a conta que criou o app | Não. Sem verificação e sem aviso |
| External em Testing | Até 100 usuários de teste | **Sim** |
| External em produção, sem verificação | Qualquer conta, teto de 100 usuários novos | A regra é descrita só para Testing |

**Personal é uma escolha irreversível.** Decidir com o usuário, depois de saber qual conta é dona do canal e se é Brand Account.

## TikTok

| Tema | Regra | Fonte (data da página) |
|---|---|---|
| Publicação direta sem auditoria | Só `SELF_ONLY`, conta privada, até 5 usuários em 24 h | [diretrizes](https://developers.tiktok.com/doc/content-sharing-guidelines) (30/11/2026) |
| Uso próprio | Utilitário para enviar às contas do desenvolvedor ou da equipe não é aceito | mesma |
| Revisão do app | "Apps must not be for private or personal use" | [revisão](https://developers.tiktok.com/doc/app-review-guidelines) (30/11/2026) |
| Rascunho | Exige app aprovado para `video.upload` ([guia](https://developers.tiktok.com/doc/content-posting-api-get-started-upload-content), 16/12/2026). 5 pendentes em 24 h; 6 requisições por minuto. O pedido de vídeo não tem campo de texto | [referência](https://developers.tiktok.com/doc/content-posting-api-reference-upload-video) (16/12/2026) |
| Envio à revisão | Site próprio completo, política de privacidade, termos e vídeo de demonstração | [revisão](https://developers.tiktok.com/doc/app-review-guidelines) (30/11/2026) |
| Sandbox | Não dá acesso à API de postagem para vídeos públicos. Até 10 contas de teste | [sandbox](https://developers.tiktok.com/doc/add-a-sandbox) (30/11/2026) |
| Texto | Até 2.200 em unidades UTF-16 na publicação direta: um emoji vale 2 ou mais | [referência](https://developers.tiktok.com/doc/content-posting-api-reference-direct-post) (22/12/2026) |
| Conteúdo visual | Sem logo, marca d'água, link ou texto promocional | diretrizes |
| OAuth no computador | `localhost` ou `127.0.0.1` com porta. PKCE S256 em **hexadecimal** | [login](https://developers.tiktok.com/doc/login-kit-desktop) (26/11/2026) |
| Tokens | Refresh token muda a cada renovação. Usar a validade da resposta | [tokens](https://developers.tiktok.com/docs/en/oauth-refresh-a-user-access-token) (30/11/2026) |
| Mídia | MP4, MOV ou WebM; 23 a 60 fps; até 4 GB e 10 min. O limite da conta vem de `creator_info` | [mídia](https://developers.tiktok.com/doc/content-posting-api-media-requirements) (16/12/2026) |
| Estado do rascunho | `SEND_TO_USER_INBOX` não é publicado | [status](https://developers.tiktok.com/doc/content-posting-api-reference-get-video-status) (16/12/2026) |

### Postagem à mão
Páginas de ajuda do TikTok, sem data, lidas no navegador.

| Tema | Regra | Fonte |
|---|---|---|
| Privacidade | A postagem nova herda a escolha da anterior | [criar publicação](https://www.tiktok.com/support/faq_detail?id=7581826684085606968) |
| Agendar | Só no site; conta empresarial ou com mais de 10 mil seguidores; de 15 minutos a 10 dias | [vídeo programado](https://www.tiktok.com/support/faq_detail?id=7078299678101477893) |
| IA | Rótulo obrigatório em imagem, áudio ou vídeo realista gerado por IA; pequenas correções não contam como edição significativa | [conteúdo de IA](https://www.tiktok.com/support/faq_detail?id=7636670084747893268) |
| Comercial | Divulgação obrigatória ao promover marca, produto ou serviço, inclusive o próprio | [promover](https://www.tiktok.com/support/faq_detail?id=7636670088170904085) |
| Hashtags | Máximo de 5 por postagem, segundo a imprensa. Sem página oficial | [Social Media Today](https://www.socialmediatoday.com/news/tiktok-implements-five-hashtag-limit-per-post/757857/) |

O endereço `tiktok.com/tiktokstudio/upload` existe e pede login. A tela de envio em si não foi vista.

**Conclusão:** para postar em público, só a postagem manual é viável. O rascunho pede aprovação, e a revisão recusa ferramenta pessoal. Sem auditoria, a publicação direta só gera vídeo visível para o próprio usuário, com a conta privada. Rascunho no sandbox não foi confirmado nem descartado.

## Claude

| Tema | Regra | Fonte |
|---|---|---|
| Uso por script | `claude -p` roda com o login do próprio usuário, exceto com `--bare`, que exige chave de API. A página avisa que `--bare` virará padrão do `-p` | [modo programático](https://code.claude.com/docs/en/headless) (s/d) |
| Produto para terceiros | Proibido oferecer login do Claude.ai no app ou usar o plano dos usuários em nome deles. Usar chave de API, ou cada pessoa entrar no próprio Claude Code sem modificações | [termos](https://code.claude.com/docs/en/legal-and-compliance) (s/d) |

## Sem confirmação
- Se a lista de envios do canal inclui vídeos privados. O Clipper usa essa lista só para procurar um envio incerto.
- Se o modo Personal funciona com canal em Brand Account.
- Se o rascunho do TikTok funciona no sandbox: a página não diz.
- Duração real dos tokens do TikTok: a mesma página mostra valores diferentes.
- Limite diário de envios por canal do YouTube, separado da cota da API.

---
name: interface-clipper
description: Padrões visuais, textos e acessibilidade das telas do Clipper. Use ao criar ou alterar qualquer tela, componente, mensagem ou fluxo do frontend.
---
# Interface do Clipper

- Visual minimalista. Textos em português do Brasil, simples e diretos.
- Telas em `frontend/src/pages`; peças comuns em `ui.tsx`; pedidos e tipos em `api.ts`; cores em `index.css`. Use as cores do tema, que já passam no contraste AA.
- Todas com estados de vazio, carregando e erro. O erro mostra a mensagem do backend, que diz o que houve e o que fazer.
- A tela não decide regra. Botão desligado é só ajuda: quem recusa é o backend.
- Nunca esconda a prévia enquanto a nova é gerada: mostre a anterior e bloqueie o "Aprovar".
- Edição não salva avisa antes de sair da página.
- Teclado, foco visível e rótulo em todo controle. O nome lido precisa dizer de qual corte ou linha é.
- Notas e sugestões com o selo "estimativa". Integração sem credencial aparece como "não configurado".
- Confirmação final de publicação mostra canal, título, privacidade e horário (Sprint 6).

Depois de mudar: `npm run build` e `npm test` em `frontend`, e olhar a tela com um corte real. O vídeo sintético não mostra texto longo nem lista comprida.

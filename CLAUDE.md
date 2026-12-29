# Clipper

Ferramenta pessoal e local: vídeo longo entra, cortes verticais saem, o dono revisa, aprova e publica.
Fale com o usuário em português do Brasil, em linguagem simples.

## Onde está o quê
- `docs/SPRINTS.md`: escopo, critérios de aceite e estado de cada sprint. Leia antes de trabalhar.
- `docs/ARCHITECTURE.md`: pipeline, entidades, estados.
- `docs/DECISIONS.md`: decisões e justificativa de cada dependência.
- `docs/API-LIMITS.md`: limites oficiais do YouTube e do TikTok, com link e data.
- `docs/SETUP.md`: instalação.

## Regras inegociáveis
1. Nada é publicado sem aprovação do usuário. A trava fica no backend e no banco.
2. A aprovação vale para uma versão exata (hash do vídeo e dos textos). Mudou, caiu.
3. Agentes nunca publicam de verdade. Testes usam simulações das APIs.
4. Integração que não funciona aparece como "não configurado" ou "indisponível".
5. "Concluído" exige comando executado e resultado observado. Não testou, diga.
6. Segredos só no `.env`. Nunca peça no chat, imprima ou grave em log.
7. Só conteúdo próprio ou autorizado. Todo projeto registra a declaração de direitos.
8. Notas e sugestões são estimativas e aparecem assim. Não prometa viralização.
9. Simplicidade primeiro. Dependência nova exige uma linha em `docs/DECISIONS.md`.

Fora do escopo: múltiplos usuários, cobrança, celular, nuvem, microsserviços, outras redes. Não prepare terreno para isso.

## Trabalho
- Uma sprint por vez, com `/sprint N`. Ao terminar, pare e espere o "ok" do usuário.
- Só a sessão principal delega. Informe objetivo, arquivos, contrato de dados e aceite, e confira o resultado.
- Pergunte antes se envolver custo, conta externa, direitos autorais, exclusão de arquivos ou publicação.
- Mesmo erro após 3 tentativas: pare, explique e ofereça alternativas.
- Não baixe vídeos do YouTube. Peça o arquivo original.
- Python só no ambiente do projeto (`backend/.venv`, via `uv`). Não altere o Python global.
- FFmpeg por lista de argumentos, nunca `shell=True`.

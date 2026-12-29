---
name: sprint
description: Executa uma sprint do Clipper do plano ao relatório.
argument-hint: "[número]"
disable-model-invocation: true
---
# Sprint $ARGUMENTS

1. Leia `docs/SPRINTS.md`, `docs/DECISIONS.md` e o estado do Git. Sem número válido de 1 a 8, pergunte qual é e pare.
2. Confirme em `docs/SPRINTS.md` que a sprint anterior consta como **aprovada pelo usuário**. Se não constar, pergunte e pare. Não deduza aprovação.
3. Apresente um plano curto: entregas, agentes, contratos de dados e riscos. Peça o que depender do usuário.
4. Execute. Defina o contrato da API antes de separar backend e frontend. Não paralelize trabalho nos mesmos arquivos.
5. Confira você mesmo o resultado dos agentes.
6. Chame o `revisor-qa` com os critérios de aceite. Corrija as falhas graves e repita a verificação do que mudou.
7. Atualize `docs/SPRINTS.md` com as evidências, `docs/DECISIONS.md` e as skills usadas.
8. Confirme que não há segredos e faça o commit da sprint.
9. Entregue o relatório no formato de `criterios-de-pronto`.
10. **Pare e espere o "ok".** Não inicie a próxima sprint.

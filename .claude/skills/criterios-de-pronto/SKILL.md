---
name: criterios-de-pronto
description: Lista que uma sprint precisa cumprir para ser considerada pronta. Use ao verificar uma entrega, antes do commit da sprint e antes do relatório ao usuário.
---
# Critérios de pronto

Uma sprint só termina quando:

- [ ] Todos os critérios de aceite de `docs/SPRINTS.md` foram executados, com resultado registrado
- [ ] Testes automatizados, lint e checagem de tipos passam
- [ ] O `revisor-qa` verificou e as falhas graves foram corrigidas
- [ ] Erros previsíveis têm mensagem clara na interface
- [ ] Nenhum segredo no código, nos logs ou no Git
- [ ] `docs/SPRINTS.md` e `docs/DECISIONS.md` estão atualizados
- [ ] Há um commit da sprint

## Como registrar
Para cada item: comando, resultado observado e veredito (`passou`, `falhou`, `não testado` ou `não se aplica`, com o motivo). Ler o código não conta como teste. O commit é o último passo: antes dele, esse item fica pendente.

## Relatório ao usuário
Curto, nesta ordem:
1. **Funciona:** o que dá para usar e como testar em até 3 passos.
2. **Não funciona ou não foi testado:** sem suavizar.
3. **Decisões tomadas** que o usuário talvez queira mudar.
4. **Preciso de você:** contas, chaves ou escolhas.
5. **Próxima sprint** em uma frase.

Depois, parar e esperar o "ok".

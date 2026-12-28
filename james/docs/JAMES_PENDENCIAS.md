# JAMES: o que falta fazer

Atualizado em 28/12/2026. Arquitetura e regras em `JAMES_MASTER_BLUEPRINT.md`.

## Validar em uso real

Agenda iCal, OCR de tela, notificações, interrupção da fala e recusa de ação do modelo: testados em 28/12/2026.

- [ ] Memória (validade, sensível, projetos) e perguntas pessoais novas.
- [ ] Tarefas (falha, retomada, cancelamento) e rotinas agendadas.
- [ ] `status`, `diagnostics` e controle de serviços com o systemd real.

## Limites conhecidos

- Contexto da conversa: só as 4 últimas trocas, apenas na memória; frases sensíveis ficam de fora.
- Sensibilidade e categoria são deduzidas por palavras-chave, podem errar.
- Rotinas só rodam com o James aberto, com 10 minutos de tolerância.
- A detecção de comando privilegiado olha nomes; isolamento de verdade exigiria uma sandbox.
- Testes de segurança ainda sem injeção de prompt e fuzz do shell e do JSON.

## Testes de segurança

- [ ] Injeção de prompt (página ou tela maliciosa nunca vira plano) e fuzz do shell e do JSON do planejador.

## Conversação, resiliência e observabilidade

- [ ] Reduzir a latência da voz.
- [ ] Retry com backoff, timeouts configuráveis, streaming e erros padronizados.
- [ ] Métricas de latência, sucesso, falhas e recursos.

## Ecossistema e futuro

- [ ] Plugin Manager, catálogo de ferramentas e agentes especializados.
- [ ] CalDAV, GeoClue e AT-SPI (confirmar se continuam).
- [ ] Suporte a Windows, a ser reintroduzido futuramente.

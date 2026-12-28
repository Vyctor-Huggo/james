# JAMES: o que falta fazer

Atualizado em 27/12/2026. Arquitetura e regras em `JAMES_MASTER_BLUEPRINT.md`.

## Validar em uso real

- [ ] Agenda iCal, OCR de tela e notificações.
- [ ] Interrupção da fala com o seu microfone.
- [ ] Recusar ("não") uma ação proposta pelo Ollama.

## Limites conhecidos

- A detecção de comando privilegiado olha nomes; isolamento de verdade exigiria uma sandbox.
- Testes de segurança ainda sem injeção de prompt e fuzz do shell e do JSON.

## Testes de segurança

- [ ] Injeção de prompt (página ou tela maliciosa nunca vira plano) e fuzz do shell e do JSON do planejador.

## Contexto e memória

- [ ] Modelo de memória com categorias e metadados (origem, confiança, validade, sensibilidade).
- [ ] Recuperação contextual e continuidade da conversa.
- [ ] Memória de projetos.
- [ ] Reconhecer mais formas de pergunta pessoal.

## Agent Engine

- [ ] Tarefas com identificador, estados, verificação, cancelamento e retomada.

## Inteligência operacional

- [ ] Diagnóstico Linux, controle de serviços e ferramentas de desenvolvimento.
- [ ] Rotinas agendadas autorizadas.
- [ ] Comandos `james status`, `memory`, `tasks`, `permissions`, `providers`, `skills`, `diagnostics`.

## Conversação, resiliência e observabilidade

- [ ] Reduzir a latência da voz.
- [ ] Retry com backoff, timeouts configuráveis, streaming e erros padronizados.
- [ ] Métricas de latência, sucesso, falhas e recursos.

## Ecossistema e futuro

- [ ] Plugin Manager, catálogo de ferramentas e agentes especializados.
- [ ] CalDAV, GeoClue e AT-SPI (confirmar se continuam).
- [ ] Suporte a Windows, a ser reintroduzido futuramente.

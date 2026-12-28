# JAMES: Blueprint de Arquitetura

**Versão:** 1.1 (revisão enxuta da 1.0)
**Produto:** assistente pessoal de terminal, extensível, com texto e voz
**Plataforma prioritária:** Linux
**Linguagem:** Python 3.11+, sem dependências obrigatórias
**Modelo de operação:** Supervised Intelligence (inteligência supervisionada)

Este documento diz **o que o James é, como está montado e quais regras não mudam**. O trabalho a fazer fica em `JAMES_PENDENCIAS.md`.

## 1. Visão

James conecta o usuário ao seu ambiente digital: compreende linguagem natural, lembra, planeja, executa e informa o resultado, mantendo o usuário no controle. Deve evoluir de assistente de comandos para agente pessoal contextual.

Princípios:

1. Compreender o objetivo antes de agir.
2. Considerar contexto e memória antes de responder.
3. Avaliar risco e permissão antes de executar.
4. Executar o que foi autorizado sem exigir supervisão desnecessária.
5. Ganhar capacidades sem comprometer o núcleo.

Operações sensíveis, irreversíveis, privilegiadas ou externas exigem autorização. O usuário sempre pode interromper.

## 2. Arquitetura atual

```
frase → Parser (regras PT/EN, várias etapas) → [Intent, ...] → Assistant.execute → Skill → SystemAdapter
           └ não entendeu? → Planner LLM (opcional, Ollama local)
Context: config · memória (SQLite) · eventos · estado de curto prazo
```

| Módulo (`src/james/`) | Responsabilidade |
|---|---|
| `bootstrap.py` | monta o assistente |
| `core/` | orquestração, confirmações, contexto, agendador |
| `nlu/` | normalização, divisão em etapas, parser, datas e horas |
| `llm/` | backend `LLMBackend` (Ollama) e planejador com JSON validado |
| `memory/` | fatos, procedimentos, histórico, lembretes, agenda e busca semântica |
| `skills/` | 39 skills registradas com `@skill`, mais as do usuário em `~/.config/james/skills/` |
| `security/` | Policy Engine: risco, confirmação, bloqueio e auditoria |
| `system/` | `SystemAdapter` e a implementação Linux (único sistema suportado) |
| `voice/` | captura, VAD, wake word própria (NumPy), STT, TTS e loop de voz |
| `web/`, `agenda/` | busca de fontes (Wikipédia, DuckDuckGo, SearXNG) e calendário ICS |
| `spotify.py`, `launcher.py` | integração Spotify e inicializador `james-up` |

Comandos: `james`, `james-voice`, `james-setup`, `james-up`.

Guias: `README.md`, `docs/RECURSOS.md`, `docs/VOZ.md`, `docs/INICIALIZADOR.md`, `docs/CHANGELOG.md`.

## 3. Regras permanentes

**Inteligência**
- O LLM raciocina, mas não tem autoridade operacional: só escolhe skills registradas, e o plano inteiro é validado antes de executar.
- O parser determinístico permanece; o LLM o complementa.
- Cumprimentos e conversa não viram ações; o modo de conversa não executa nada.
- Pesquisa na web só quando o usuário pede.
- O provedor ativo é o Ollama local. Novos provedores dependem de aprovação e não podem criar dependência obrigatória.

**Segurança e privacidade**
- A decisão de segurança é do software, nunca do LLM.
- Páginas, arquivos, OCR e resultados de ferramentas são dados não confiáveis e não concedem permissões.
- Comandos rodam com `shell=False` e timeout; `shell=True` só em exceção justificada.
- Segredos não vão para o código nem para os logs; chaves e tokens ficam protegidos.
- Configuração, dados e logs ficam separados, com acesso restrito e permissões mínimas.
- Os fluxos de dados são documentados.
- Dados que saem do computador devem ser identificados; compartilhamento sensível exige autorização.
- Preferir processamento local quando houver dado privado.

**Engenharia**
- Validar entradas e saídas.
- Não reescrever módulos inteiros sem justificativa documentada.
- Não remover funcionalidade sem autorização.
- Skills acessam o sistema pelo `SystemAdapter` (hoje `skills/shell.py` é a exceção).
- O `core/` não contém lógica de ferramentas ou integrações.
- Novas ferramentas entram sem alterar o núcleo.
- Funcionalidade nova vem com testes, regressão e documentação; dependência nova é informada.
- Teste simulado não vale como validação em hardware ou serviço real.
- Nada é declarado concluído sem evidência.

**Como desenvolver (vale para pessoas e IAs)**
- Antes: ler o código e os testes relacionados, avaliar impactos, preservar interfaces e só criar módulo novo se for necessário.
- Depois: rodar os testes e a regressão e informar arquivos alterados, decisões, dependências novas, limitações, resultados reais e o que ficou pendente.
- Todo pedido traz objetivo, contexto, estado atual, resultado esperado, restrições e critérios de aceitação.
- Testes: unitários, integração, segurança, regressão, contratos de ferramentas, planejamento com LLM simulado, integrações e hardware real.

**Personalidade**
Inteligente, natural, objetivo e educado; proativo sem ser invasivo; igual no texto e na voz. Distingue o que sabe, inferiu, recomenda, pretende executar e executou. Nunca afirma que fez algo antes de confirmar o resultado.

## 4. Direção futura

### 4.1 Níveis de risco

| Nível | Tipo | Exemplos | Regra |
|---|---|---|---|
| 0 | Consulta | horário, leitura autorizada | sem confirmação |
| 1 | Baixo risco | abrir app, listar pasta | automático se permitido |
| 2 | Modificação reversível | criar arquivo ou pasta | autorização inicial ou política de confiança |
| 3 | Sensível | excluir, instalar, mexer em serviços, enviar dados | confirmação descrevendo os efeitos |
| 4 | Crítico | privilégios, autenticação, destruição em massa | confirmação reforçada ou bloqueio |

### 4.2 Componentes planejados

- **Policy Engine** (`security/policy.py`, primeira versão pronta): evoluir permissões e escopo.
- **Agent Engine:** tarefas com identificador e estado (`CREATED`, `PLANNING`, `WAITING_APPROVAL`, `RUNNING`, `VERIFYING`, `COMPLETED`, `FAILED`, `CANCELLED`), com dependências, verificação, cancelamento e retomada. Sempre passa pela política.
- **Memória:** categorias episódica, semântica, procedural, de projetos e operacional, com origem, datas, confiança, validade, sensibilidade e retenção. Esquecer apaga também índices e derivados.
- **Contexto:** só o relevante, com limites de tamanho e validade.
- **Ferramentas:** cada uma declara tipos, obrigatórios, dependências, permissões, risco, simulação, reversão e critério de sucesso.
- **Sistema:** diagnóstico de processos, serviços, rede, logs e dispositivos no Linux.
- **Ecossistema:** plugins, catálogo, agentes especializados e rotinas proativas.
- **Provedores:** escolha do modelo por tipo de operação.

### 4.3 Fluxo-alvo de um pedido

Receber → contexto e memória → interpretar → planejar → validar o plano → verificar permissões → pedir autorização se preciso → executar → verificar o resultado → registrar o relevante → responder.

O contexto reúne histórico recente, estado da conversa, projeto atual, tarefas pendentes, preferências, memória recuperada, estado do sistema e resultados anteriores.

### 4.4 Experiência esperada

Estado e provedor visíveis, planos e progresso acompanháveis, confirmações claras, erros compreensíveis, ajuda e cancelamento. A fala é interrompida pela wake word. Conversa full-duplex depende de validar áudio e cancelamento de eco.

## 5. Governança

- Este documento descreve arquitetura e regras; o estado das tarefas fica em `JAMES_PENDENCIAS.md`.
- Mudança arquitetural relevante é documentada com justificativa.
- Ao concluir um item: removê-lo das pendências, registrar no `CHANGELOG.md` e atualizar este blueprint se a arquitetura mudou.
- Versões: 1.x para refinamentos compatíveis; 2.0 para revisão arquitetural significativa.

**Think. Understand. Plan. Execute. Learn.**

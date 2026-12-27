# JAMES
## Master Architecture & Development Blueprint

**Versão:** 1.0  
**Status:** Documento mestre inicial  
**Produto:** James — Personal AI Assistant  
**Plataforma prioritária:** Linux  
**Linguagem principal:** Python 3.11+  
**Modelo operacional:** Supervised Intelligence  
**Escopo:** Assistente pessoal completo e extensível

---

# 1. VISÃO DO PRODUTO

James é um assistente virtual pessoal desenvolvido em Python, projetado para operar principalmente através do terminal Linux.

Seu objetivo é oferecer uma inteligência central capaz de compreender linguagem natural, interpretar contexto, armazenar memórias, planejar tarefas, utilizar ferramentas e interagir com o ambiente operacional.

James deve evoluir de um assistente baseado em comandos para um agente pessoal inteligente, contextual e supervisionado.

O usuário deve poder conversar naturalmente com James, delegar tarefas, desenvolver projetos, administrar o sistema e organizar atividades pessoais.

## 1.1 Filosofia central

James deve seguir cinco princípios:

1. Inteligência antes de automação: compreender o objetivo antes de agir.
2. Contexto antes de resposta: considerar histórico, memória e situação atual.
3. Segurança antes de execução: avaliar permissões e riscos.
4. Autonomia com responsabilidade: executar tarefas autorizadas sem supervisão desnecessária.
5. Evolução modular: adicionar capacidades sem comprometer o núcleo.

## 1.2 Modelo de autonomia

James utilizará o modelo Supervised Intelligence.

Isso significa que poderá:

- Interpretar solicitações complexas.
- Planejar operações com múltiplas etapas.
- Consultar informações.
- Selecionar ferramentas.
- Executar tarefas de baixo risco previamente autorizadas.
- Monitorar operações.
- Verificar resultados.
- Informar problemas e sugerir correções.
- Aprender preferências mediante autorização.

Operações sensíveis, irreversíveis, privilegiadas ou externas deverão passar por autorização adequada.

O usuário sempre poderá interromper uma execução.

---

# 2. ESTADO ATUAL DO PROJETO

Esta seção representa a linha de base identificada no código disponibilizado.

## 2.1 Tecnologias existentes

- Python 3.11+
- SQLite
- Ollama
- NumPy
- faster-whisper
- Piper TTS
- subprocess
- urllib
- pytest
- TOML

## 2.2 Arquitetura existente

| Módulo | Estado identificado |
|---|---|
| CLI | Implementado |
| Core Assistant | Implementado |
| Context | Implementado |
| NLU Parser | Implementado |
| LLM Planner | Implementado |
| Ollama Backend | Implementado |
| Skills Registry | Implementado |
| Skills | 37 registradas por decorador |
| Memory Store | Implementado |
| Semantic Memory | Implementado |
| SQLite | Implementado |
| Scheduler | Implementado |
| Linux Adapter | Implementado |
| Windows Adapter | Implementação existente, sem validação em Windows real |
| Voice Engine | Implementação existente |
| Wake Word | Implementação existente |
| STT | Implementação existente |
| TTS | Implementação existente |
| Web Fetch | Implementado |
| Agenda ICS | Implementada |
| Spotify | Integração existente |

## 2.3 Linha de base dos testes

Execução realizada durante a auditoria:

- 162 testes aprovados.
- 7 testes ignorados.
- Nenhuma falha na execução realizada.

Existe uma divergência documental: o README informa 168 testes. A documentação deverá ser atualizada após a verificação da suíte atual.

A aprovação dos testes não representa validação de hardware real, serviços externos ou todas as distribuições Linux.

## 2.4 Arquitetura que deve ser preservada

Os seguintes módulos devem permanecer como fundação:

- `core/`
- `nlu/`
- `llm/`
- `memory/`
- `skills/`
- `system/`
- `voice/`
- `web/`
- `agenda/`

Não realizar reescritas integrais desses módulos sem justificativa arquitetural documentada.

---

# 3. ARQUITETURA FUTURA

A arquitetura deverá evoluir gradualmente para os seguintes componentes.

## 3.1 Core Engine

Responsabilidade: coordenar o funcionamento geral do James.

Deve administrar:

- Ciclo de vida do assistente.
- Contexto da sessão.
- Comunicação entre módulos.
- Execução de tarefas.
- Estados conversacionais.
- Gerenciamento de erros.
- Eventos internos.
- Cancelamento de operações.

O Core não deverá conter lógica específica de ferramentas ou integrações externas.

## 3.2 Intelligence Engine

Responsabilidade: centralizar a inteligência cognitiva.

Subcomponentes planejados:

**Intent Understanding**
- Identificar intenção.
- Reconhecer objetivos.
- Identificar ambiguidades.
- Extrair parâmetros.

**Reasoning**
- Interpretar solicitações complexas.
- Relacionar informações.
- Considerar contexto.
- Avaliar alternativas.

**Planning**
- Dividir tarefas em etapas.
- Definir dependências.
- Selecionar ferramentas.
- Estabelecer critérios de sucesso.

**Decision Management**
- Verificar permissões.
- Avaliar riscos.
- Determinar necessidade de confirmação.
- Escolher estratégias alternativas.

O Intelligence Engine deverá trabalhar com o parser existente, ampliando suas capacidades sem eliminar sua funcionalidade determinística.

## 3.3 Context Engine

Responsabilidade: fornecer contexto relevante à inteligência.

Deverá reunir:

- Histórico recente.
- Estado da conversa.
- Projeto atualmente em andamento.
- Tarefas pendentes.
- Preferências do usuário.
- Informações recuperadas da memória.
- Estado operacional relevante.
- Resultados de tarefas anteriores.

O contexto deverá possuir limites de tamanho, relevância e validade temporal.

Não carregar indiscriminadamente todo o histórico em cada requisição.

## 3.4 Memory Engine

Responsabilidade: armazenar, organizar, recuperar e atualizar informações.

A memória deverá evoluir para categorias distintas:

**Memória episódica**
- Conversas importantes.
- Acontecimentos.
- Decisões.
- Resultados de operações.

**Memória semântica**
- Conhecimentos.
- Fatos.
- Relações entre informações.
- Preferências.

**Memória procedural**
- Procedimentos ensinados.
- Rotinas.
- Fluxos de trabalho.

**Memória de projetos**
- Projetos ativos.
- Arquiteturas.
- Tecnologias utilizadas.
- Problemas conhecidos.
- Próximas etapas.

**Memória operacional**
- Estado temporário.
- Tarefas em andamento.
- Últimos resultados.
- Contexto da sessão.

Cada informação persistente deverá permitir metadados como:

- Identificador.
- Categoria.
- Origem.
- Data de criação.
- Última atualização.
- Relevância.
- Confiança.
- Validade.
- Sensibilidade.
- Política de retenção.

O sistema deverá oferecer operações de consultar, atualizar, exportar e esquecer informações.

O esquecimento deverá abranger registros relacionados, índices e referências derivadas.

## 3.5 Agent Engine

Responsabilidade: transformar planos em operações supervisionadas.

Capacidades:

- Decomposição de tarefas.
- Seleção de ferramentas.
- Execução sequencial.
- Controle de dependências.
- Verificação de resultados.
- Recuperação de falhas.
- Registro de progresso.
- Cancelamento.
- Retomada de tarefas.

Cada execução deverá possuir um identificador e um estado.

Estados sugeridos:

- CREATED
- PLANNING
- WAITING_APPROVAL
- RUNNING
- VERIFYING
- COMPLETED
- FAILED
- CANCELLED

O Agent Engine não poderá ignorar a camada de segurança.

## 3.6 Tool & Skills Engine

Responsabilidade: disponibilizar capacidades operacionais ao agente.

A arquitetura atual de Skills deverá ser preservada e evoluída.

Cada ferramenta deverá declarar:

- Nome.
- Descrição.
- Parâmetros.
- Tipos de dados.
- Parâmetros obrigatórios.
- Validações.
- Dependências.
- Permissões necessárias.
- Nível de risco.
- Possibilidade de simulação.
- Possibilidade de reversão.
- Critérios de sucesso.

Novas ferramentas deverão ser adicionáveis sem modificar o Core.

## 3.7 System Intelligence

Responsabilidade: compreender o ambiente operacional.

Capacidades planejadas:

- Identificação do sistema operacional.
- Monitoramento de CPU.
- Monitoramento de memória.
- Monitoramento de armazenamento.
- Processos.
- Serviços.
- Rede.
- Aplicativos instalados.
- Logs.
- Dispositivos conectados.
- Diagnóstico de problemas.

O Linux deverá permanecer como plataforma prioritária.

O Windows Adapter será mantido como implementação complementar até sua validação em ambiente real.

## 3.8 Conversational Engine

Responsabilidade: tornar a interação natural e consistente.

Deverá integrar:

- Entrada textual.
- Entrada por voz.
- Reconhecimento de fala.
- Síntese de voz.
- Wake word.
- Continuidade conversacional.
- Interrupção de respostas.
- Tratamento de ambiguidades.
- Respostas contextuais.

A evolução para conversação full-duplex dependerá de validação técnica de áudio e cancelamento de eco.

## 3.9 Provider Manager

Responsabilidade: administrar provedores de inteligência artificial.

A interface atual `LLMBackend` deverá ser preservada. O backend ativo nesta versão é exclusivamente o Ollama local; Gemini foi removido do escopo do produto.

Provedores iniciais:

- Ollama.

Possibilidades futuras:

- Outros provedores compatíveis, caso sejam aprovados futuramente.
- Modelos especializados.
- Modelos multimodais.
- Modelos locais de menor latência.

O sistema deverá permitir selecionar provedores por tipo de operação.

Exemplos:

- Planejamento complexo: modelo de maior capacidade.
- Classificação simples: modelo rápido.
- Informações privadas: modelo local, quando disponível.
- Embeddings: provedor configurado para memória.

Nenhuma dependência obrigatória de um único fornecedor deverá ser introduzida.

---

# 4. SISTEMA DE AUTONOMIA E SEGURANÇA

A segurança será um componente estrutural do produto.

## 4.1 Níveis de risco

**Nível 0 — Consulta**

Exemplos:
- Consultar horário.
- Consultar informações.
- Ler informações autorizadas.

Execução sem confirmação adicional.

**Nível 1 — Operação de baixo risco**

Exemplos:
- Abrir aplicativo.
- Consultar informações do sistema.
- Listar diretórios autorizados.

Execução automática quando coberta pelas permissões configuradas.

**Nível 2 — Modificação reversível**

Exemplos:
- Criar arquivos.
- Criar pastas.
- Alterar configurações não críticas.

Exigir autorização inicial ou política explícita de confiança.

**Nível 3 — Operação sensível**

Exemplos:
- Excluir arquivos.
- Modificar serviços.
- Instalar pacotes.
- Alterar configurações importantes.
- Enviar dados externos.

Exigir confirmação explícita com descrição dos efeitos.

**Nível 4 — Operação crítica**

Exemplos:
- Executar operações privilegiadas.
- Modificar permissões críticas.
- Destruir dados em grande escala.
- Alterar mecanismos de autenticação.

Exigir confirmação reforçada e validações específicas. Operações consideradas incompatíveis com a política de segurança deverão ser bloqueadas.

## 4.2 Policy Engine

Novo componente planejado:

`security/policy.py`

Responsabilidades:

- Classificação de risco.
- Verificação de permissões.
- Avaliação de escopo.
- Confirmações.
- Expiração de autorizações.
- Auditoria.
- Bloqueio de operações proibidas.

A decisão de segurança deverá ser independente do LLM.

## 4.3 Execução de comandos

O módulo atual `skills/shell.py` deverá passar por uma evolução.

Requisitos:

- Preferir `subprocess` com argumentos e `shell=False`.
- Evitar concatenação insegura de comandos.
- Aplicar timeout.
- Controlar diretórios de trabalho.
- Limitar variáveis de ambiente.
- Restringir comandos privilegiados.
- Validar parâmetros.
- Registrar operações.
- Permitir dry-run.
- Exigir autorização proporcional ao risco.

O uso de `shell=True` deverá ser excepcional e justificado.

---

# 5. INTELIGÊNCIA E INTEGRAÇÃO COM LLM

O LLM deverá ser considerado um componente de raciocínio, não uma autoridade operacional. A pesquisa na web exige solicitação explícita do usuário; nem o LLM nem a ausência de conhecimento podem iniciar uma busca automaticamente.

## 5.1 Fluxo de planejamento

1. Receber a solicitação.
2. Identificar contexto.
3. Consultar memória relevante.
4. Interpretar a intenção.
5. Gerar um plano estruturado.
6. Validar o plano.
7. Verificar permissões.
8. Solicitar autorização quando necessário.
9. Executar ferramentas.
10. Verificar resultados.
11. Registrar informações relevantes.
12. Responder ao usuário.

## 5.2 Validação estruturada

O planejador deverá utilizar schemas para validar:

- Estrutura JSON.
- Identificadores de ferramentas.
- Parâmetros obrigatórios.
- Tipos de dados.
- Limites de execução.
- Quantidade de etapas.
- Dependências.

Respostas inválidas deverão ser rejeitadas ou submetidas a uma nova tentativa controlada.

## 5.3 Resiliência

Implementar gradualmente:

- Retry com backoff.
- Timeout configurável.
- Tratamento de rate limits.
- Cancelamento.
- Streaming.
- Limites de tokens.
- Registro de latência.
- Tratamento padronizado de erros.

## 5.4 Proteção contra prompt injection

Conteúdo externo, páginas web, arquivos, OCR e resultados de ferramentas deverão ser considerados dados não confiáveis.

Instruções encontradas nesses conteúdos não poderão modificar as políticas do sistema nem conceder permissões.

---

# 6. PERSONALIDADE E IDENTIDADE DO JAMES

James deverá possuir uma identidade consistente.

Características desejadas:

- Inteligente.
- Natural.
- Objetivo.
- Educado.
- Proativo sem ser invasivo.
- Tecnicamente competente.
- Transparente sobre limitações.
- Consistente entre texto e voz.

A personalidade não deverá comprometer a precisão técnica.

James não deverá afirmar que executou uma operação antes de receber confirmação real do resultado.

Deverá diferenciar claramente:

- O que sabe.
- O que inferiu.
- O que recomenda.
- O que pretende executar.
- O que efetivamente executou.

---

# 7. EXPERIÊNCIA DE USO

A interface principal continuará sendo o terminal Linux.

A experiência deverá evoluir para oferecer:

- Indicador de estado.
- Identificação do provedor ativo.
- Histórico contextual.
- Visualização de planos.
- Progresso de tarefas.
- Confirmações claras.
- Resultados organizados.
- Mensagens de erro compreensíveis.
- Comandos de ajuda.
- Cancelamento de operações.

Comandos administrativos futuros:

- `james status`
- `james memory`
- `james tasks`
- `james permissions`
- `james providers`
- `james skills`
- `james diagnostics`

Os comandos deverão ser incorporados somente após definição de seus contratos e testes.

---

# 8. PRIVACIDADE E PROTEÇÃO DE DADOS

Requisitos:

1. Separar configuração, dados e logs.
2. Proteger chaves de API.
3. Não registrar segredos nos logs.
4. Definir retenção do histórico.
5. Permitir exportação e exclusão.
6. Identificar informações enviadas à nuvem.
7. Solicitar autorização para compartilhamento sensível.
8. Restringir acesso aos arquivos locais.
9. Utilizar permissões mínimas.
10. Documentar fluxos de dados.

A utilização de modelos locais deverá ser priorizada quando privacidade ou confidencialidade forem requisitos relevantes.

---

# 9. OBSERVABILIDADE E QUALIDADE

O James deverá permitir diagnosticar o próprio funcionamento.

Indicadores planejados:

- Latência do LLM.
- Latência das ferramentas.
- Taxa de sucesso.
- Taxa de falhas.
- Erros por provedor.
- Tempo de execução das tarefas.
- Consumo de recursos.
- Operações aguardando autorização.

Logs deverão evitar conteúdo sensível desnecessário.

Testes deverão contemplar:

- Unitários.
- Integração.
- Segurança.
- Regressão.
- Contratos de ferramentas.
- Planejamento com LLM simulado.
- Integrações externas.
- Hardware real para voz.

---

# 10. ROADMAP DE DESENVOLVIMENTO

## Fase 1 — Fundação e estabilização

Prioridade máxima.

- Atualizar documentação.
- Corrigir divergências do README.
- Revisar execução de comandos.
- Criar camada inicial de políticas.
- Validar entradas do planejador.
- Fortalecer tratamento de erros.
- Revisar proteção de dados.
- Implementar testes de segurança.

Critério de conclusão: a arquitetura atual funciona sem regressões e possui controles verificáveis para operações sensíveis.

## Fase 2 — Contexto e memória inteligente

- Definir modelo de memória.
- Adicionar metadados.
- Separar categorias.
- Implementar recuperação contextual.
- Implementar continuidade entre sessões.
- Adicionar gerenciamento de retenção.
- Melhorar recuperação de projetos.

Critério de conclusão: James consegue recuperar informações relevantes sem carregar indiscriminadamente todo o histórico.

## Fase 3 — Agent Engine

- Criar representação estruturada de tarefas.
- Implementar planejamento em etapas.
- Integrar Policy Engine.
- Implementar estados de execução.
- Implementar verificação de resultados.
- Implementar cancelamento.
- Implementar recuperação controlada.

Critério de conclusão: James executa tarefas complexas supervisionadas e informa com precisão o resultado de cada etapa.

## Fase 4 — Inteligência operacional

- Ampliar diagnóstico Linux.
- Melhorar gerenciamento de aplicativos.
- Ampliar controle de serviços.
- Criar ferramentas de desenvolvimento.
- Integrar gerenciamento de projetos.
- Criar rotinas autorizadas.

Critério de conclusão: James consegue auxiliar na administração e no desenvolvimento de software por meio de ferramentas controladas.

## Fase 5 — Conversação avançada

- Validar microfone real.
- Validar STT e TTS.
- Melhorar latência.
- Implementar cancelamento de fala.
- Desenvolver interrupção de respostas.
- Melhorar experiência de voz.

Critério de conclusão: interação textual e por voz estável em ambiente real.

## Fase 6 — Ecossistema extensível

- Plugin Manager.
- Catálogo de ferramentas.
- Agentes especializados.
- Integrações externas.
- Rotinas proativas.
- Monitoramento supervisionado.

Critério de conclusão: novas capacidades podem ser adicionadas sem alterar desnecessariamente o núcleo.

---

# 11. PADRÕES OBRIGATÓRIOS DE DESENVOLVIMENTO

Toda evolução deverá respeitar estas regras:

1. Não reescrever módulos completos sem necessidade demonstrada.
2. Não remover funcionalidades existentes sem autorização.
3. Preservar compatibilidade com Python 3.11+.
4. Preservar a arquitetura modular.
5. Não acoplar Skills diretamente ao sistema operacional.
6. Não permitir que o LLM execute comandos diretamente.
7. Validar entradas e saídas.
8. Documentar novas configurações.
9. Criar testes para funcionalidades novas.
10. Executar testes de regressão.
11. Atualizar documentação relacionada.
12. Informar dependências adicionais.
13. Não introduzir segredos no código.
14. Não considerar testes simulados como validação de hardware real.
15. Não declarar uma funcionalidade concluída sem evidências.

---

# 12. PROTOCOLO DE DESENVOLVIMENTO COM IA

Este documento será a referência de contexto para a ferramenta de IA utilizada no desenvolvimento do James.

## 12.1 Prompt mestre

Você está trabalhando no desenvolvimento do projeto JAMES, um assistente virtual pessoal desenvolvido em Python.

Considere o arquivo Master Architecture & Development Blueprint como referência arquitetural principal.

James utiliza o modelo Supervised Intelligence: um assistente pessoal completo, capaz de interpretar solicitações, compreender contexto, planejar tarefas, utilizar ferramentas e executar operações autorizadas.

Antes de modificar qualquer código:

1. Analise a estrutura atual do projeto.
2. Leia os arquivos relacionados à funcionalidade solicitada.
3. Identifique dependências e impactos arquiteturais.
4. Verifique testes existentes.
5. Preserve funcionalidades já implementadas.
6. Não invente módulos, classes ou interfaces sem verificar sua necessidade.

Durante o desenvolvimento:

- Preserve a modularidade.
- Respeite as interfaces existentes.
- Não introduza dependências desnecessárias.
- Não exponha segredos.
- Não enfraqueça os controles de segurança.
- Não permita execução irrestrita de comandos pelo LLM.
- Mantenha compatibilidade com Python 3.11+.
- Crie testes automatizados.
- Atualize a documentação afetada.

Ao concluir:

1. Execute os testes relevantes.
2. Execute a suíte de regressão.
3. Informe arquivos modificados.
4. Explique decisões arquiteturais.
5. Informe novas dependências.
6. Liste limitações conhecidas.
7. Informe resultados reais dos testes.
8. Identifique qualquer trabalho ainda pendente.

Não considere uma funcionalidade concluída apenas porque o código foi escrito.

## 12.2 Modelo de solicitação de desenvolvimento

**Objetivo:** [descrever a funcionalidade]

**Contexto:** [explicar a necessidade]

**Estado atual:** [informar o comportamento existente]

**Resultado esperado:** [descrever o comportamento desejado]

**Restrições:**
- Preservar a arquitetura existente.
- Não quebrar funcionalidades anteriores.
- Respeitar as políticas de segurança.
- Evitar modificações fora do escopo.

**Critérios de aceitação:**
- [critério 1]
- [critério 2]
- [critério 3]

**Testes:**
- Testes unitários.
- Testes de integração pertinentes.
- Testes de regressão.

**Entrega:** implementação, documentação e relatório técnico.

---

# 13. GOVERNANÇA DO BLUEPRINT

Este documento deverá evoluir junto com o produto.

Regras:

- Toda alteração arquitetural relevante deverá ser documentada.
- Funcionalidades implementadas deverão ser diferenciadas das planejadas.
- Mudanças de segurança deverão ser revisadas cuidadosamente.
- Decisões importantes deverão possuir justificativa.
- O roadmap deverá refletir o estado real do repositório.

Versões:

- 1.0 — Direção estratégica e arquitetura inicial.
- 1.x — Refinamentos compatíveis.
- 2.0 — Revisão arquitetural significativa.

---

# 14. DEFINIÇÃO FINAL DO PRODUTO

James não será apenas um interpretador de comandos.

Será um assistente pessoal inteligente, com capacidade de compreender, lembrar, planejar, investigar, executar e acompanhar tarefas.

Sua inteligência deverá ser independente do provedor de IA utilizado.

Sua memória deverá ser organizada e controlável.

Suas ferramentas deverão ser extensíveis.

Sua autonomia deverá ser supervisionada.

Sua segurança deverá ser garantida pelo próprio software, e não depender exclusivamente das instruções enviadas ao modelo de linguagem.

**Visão final:**

James deve funcionar como uma inteligência central que conecta o usuário ao seu ambiente digital, tornando tarefas complexas mais simples, organizadas e acessíveis, mantendo o usuário no controle.

**JAMES — Think. Understand. Plan. Execute. Learn.**

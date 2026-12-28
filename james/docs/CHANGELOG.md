# Histórico de alterações

## 28/12/2026

- Agenda por mês e ano; "me diga o que tenho..." e "e amanhã?".
- Confirmação mostra o compromisso entendido; "na minha agenda" sai do título.
- Memória com categorias e metadados, projetos e contexto da conversa.
- Tarefas, rotinas agendadas, diagnóstico, serviços e comandos de operação.

## 2026-12-27: fim da Prioridade 1, revisão de código e remoção do Windows
- **Removido:** `WindowsAdapter`, áudio por `sounddevice`/`winsound`, extra `win` e testes do Windows.
- Autorização opcional para comandos próprios de nível 2 (`security.confirm_level2`).
- Retenção de lembretes concluídos, áudios não entendidos e histórico do terminal.
- Agenda conferida a cada 30 s; recorrências antigas voltam a aparecer; uso de procedimento contado só na execução.
- Funções grandes divididas e código sem uso removido.

## 2026-12-27: Prioridade 1 (fundação e segurança)
- Policy Engine (`security/policy.py`): risco por skill, confirmação de ações do LLM, bloqueios, expiração e auditoria no log.
- Histórico sem texto do usuário, retenção de 90 dias, `james-setup data export|delete`; rastros de erro sem mensagens.
- Planejador: obrigatórios, valores aceitos, dependência de `move_item` e uma nova tentativa (`llm.plan_retries`).
- Shell: `cwd` e ambiente controlados, confirmação reforçada para privilegiados, skill `simulate_shell`.
- Comando único (`james "..."`) agora permite responder confirmações em terminal interativo.

**Mudanças de comportamento:** ações do LLM pedem "sim"; comandos privilegiados pedem "confirmo"; programas não recebem
todas as variáveis de ambiente.

## 2026-12-27: inicializador `james-up`

Pedido do usuário: um comando que componha tudo (LLM, SearXNG, James) na `.venv`, na fase de testes.

### Adicionado
- `src/james/launcher.py` + `./james-up` (script bash que cria/usa a `.venv`) + entrada `james-up` no `pyproject.toml` (nenhuma dependência nova).
  Verifica/inicia Ollama (via `systemctl` quando for serviço do sistema; `ollama serve` filho caso contrário), confirma o modelo (download só com
  consentimento), pré-carrega o modelo, sobe o SearXNG com `docker compose`, abre o James (texto ou `--voice`) e, ao sair, para só o que ele iniciou.
- `docs/INICIALIZADOR.md`: contrato do comando administrativo (Blueprint §7).

### Decisões
- Nunca subir um segundo `ollama serve` quando há serviço systemd (os modelos ficam em diretórios diferentes: causaria novo download).
- Falha de serviço não impede o James de abrir (modo suave); `--strict` aborta. `sudo` só com confirmação ou `--yes`.

### Testes
39 novos em `tests/test_launcher.py`, com ambiente falso (Ollama/Docker/systemctl/sudo simulados). Teste de mutação: 7 de 7 quebras deliberadas detectadas
(uma escapou na 1ª versão porque um teste passava por coincidência; corrigido). O teste no ambiente real sem os serviços achou dois defeitos
(banner "tudo pronto" com serviço falhando; causa perdida no `--status`), ambos corrigidos com testes.

### Não verificado
Execução contra Ollama e Docker reais; microfone no modo `--voice`.

## 2026-12-24: provedor de pesquisa SearXNG

Motivo: o DuckDuckGo responde HTTP 202 com desafio anti-robô; a pesquisa só funcionava quando a Wikipédia tinha artigo relevante.
Decisão do usuário: SearXNG próprio. O DuckDuckGo continua sendo o padrão (nenhuma mudança para quem não configurar).

### Adicionado
- `answer.provider = "searxng"` e `answer.searxng_url` (`web/sources.py`: `searxng()`, `is_local_url()`; `gather()` escolhe o provedor).
  Falhas viram mensagens que dizem o que corrigir: 403 (JSON desligado), 429, não-JSON, URL inválida, mecanismos de busca sem resposta e
  serviço fora do ar (tipo `provider`, nunca "sem internet"). Resultados externos são tratados como dados: só texto simples e links http(s).
- `james-setup searxng init|check` (`searxng_setup.py`): gera `docker-compose.yml` (porta só em 127.0.0.1) e `config/settings.yml`
  (`json` em `search.formats`, `limiter: false`, `secret_key` aleatório; não sobrescreve sem `--force`) e verifica a API.

### Testes
32 novos em `tests/test_searxng.py` (231 no total). Teste de mutação: removendo `json` do settings gerado ou fazendo o `gather` ignorar o provedor,
os testes falham como esperado.

### Não verificado
Nenhuma execução contra um SearXNG real nem com Docker (ambiente de desenvolvimento sem ambos). Permissão do `settings.yml` para o usuário
do contêiner e comportamento do Docker via snap com pastas ocultas continuam a confirmar.
Confirmado em 2026-12-24: `docker.io` e `docker-compose-v2` existem no Ubuntu 24.04 (Compose 2.24.6) e conflitam com o `docker-ce` oficial.

## 2026-12-22: ajustes após validação real (Ollama llama3.1, Ubuntu)

Validado no computador do usuário: `ls -la` sem aspas, confirmação do `ls` falso por caminho, logs sem o comando, bloqueio
`planner.web_search_blocked` exercitado por uma tentativa real do Llama 3.1. A pesquisa falhava com "Está sem internet?": a sonda
mostrou Wikipédia HTTP 200 e DuckDuckGo HTTP 202 com página de desafio (sem resultados).

### Corrigido
- **Pesquisa (`web/sources.py`, `skills/answer.py`):** página de desafio do DuckDuckGo deixou de ser tratada como "lista vazia".
  Falhas são classificadas (`network`, `blocked`, `other`) e a mensagem diz o que houve (sem internet / bloqueio / nenhuma fonte
  relevante). Em bloqueio ou ausência de fontes, o James **pergunta** se deve abrir a busca no navegador; sem `sim`, nada abre.
- **Shell (`skills/shell.py`):** `~` e `~/pasta` no início de um argumento são expandidos (antes chegavam literais). `$VAR`, globs e
  `$(...)` continuam literais: não há shell.
- **Respostas sem fonte (`skills/answer.py`):** a resposta do modelo local, quando o usuário não pediu pesquisa, termina com um aviso
  de que não tem fonte e pode conter erros; o aviso não é lido em voz alta.
- **Teste:** `test_ask_personal...` dependia de uma coincidência de roteamento; agora usa uma frase que realmente aciona a memória.

### Testes
199 no total (+7): bloqueio do DuckDuckGo, oferta do navegador com e sem consentimento, "nenhuma fonte relevante", falha só de
rede, expansão de `~`, aviso de resposta sem fonte.

### Observações (não alteradas)
- Um `run_shell` planejado pelo LLM com comando da lista `safe` roda sem confirmação; a camada de políticas deve exigir confirmação
  para toda ação originada no LLM.
- `ask_personal` só reconhece "meu/minha" logo após o artigo ("quem é o meu chefe"); "qual é o nome do meu chefe" cai na resposta
  genérica. Ampliar o padrão arrisca capturar perguntas gerais; fica para decisão.
- A resposta do Llama 3.1 sobre Santos Dumont continha fatos inventados (ex.: "helicópteros"): é limitação do modelo sem fonte.

## 2026-12-21: correções da auditoria da Fase 1

Escopo: somente defeitos reproduzidos na auditoria. Nenhuma funcionalidade nova; a Fase 2 e a camada de políticas
(Blueprint §4.1) continuam planejadas.

### Corrigido
- **Execução de comandos (`skills/shell.py`):** a lista `shell.safe` comparava só o *nome* do executável, então
  `/tmp/qualquer/ls` rodava sem confirmação. Agora um comando só dispensa confirmação se for um nome simples da lista que
  resolva para um executável de sistema (`shell.trusted_dirs`, dono root, sem escrita para grupo/outros), e é executado pelo
  caminho absoluto verificado. Valor malformado em `shell.safe` não torna nada "seguro".
- **Linha de comando (`cli.py`):** `james execute o comando ls -la` falhava (`-la` era lido como opção). Tudo depois das opções
  do James é o comando; `--` marca o início explicitamente. Abreviações de opções (`--no-col`) deixaram de ser aceitas.
- **Wikipédia (`web/sources.py`):** pegava só o 1º resultado, sem validar relevância ("python 3.14" devolvia o Visual Studio).
  Agora busca 5 candidatos, descarta os que não cobrem a pergunta (título + trecho), pula desambiguação e devolve `None` se
  nada for relevante, caso em que o James lista outras fontes.
- **Logs (`core/assistant.py`):** `skill.executed` não grava mais os valores dos parâmetros (só nomes e tamanho) e
  `intent.unknown` grava só o tamanho do texto.
- **Teste de agenda:** `test_import_ics_and_recurrence_in_agenda` falhava aos domingos ("esta semana" termina hoje).

### Mudanças de comportamento
- Comandos `safe` em diretórios fora de `shell.trusted_dirs` (Nix, Homebrew, `~/.local/bin`) agora pedem confirmação.
- Opções do James devem vir antes do comando: `james --dry-run texto` (antes `james texto --dry-run` também funcionava).

### Testes
21 novos (192 no total): regressões de segurança, CLI, relevância da Wikipédia e `day_range` em todos os dias da semana.

### Pendências conhecidas (não tratadas aqui)
- Camada de políticas e níveis de risco por skill; controle de diretório de trabalho e de ambiente do shell; `dry-run` do shell.
- Parâmetros obrigatórios no schema do Planner; bloqueio determinístico além de `search_web` (ex.: `play_music` com site).
- `memory.history` ainda guarda o texto bruto dos comandos (retenção/exportação não implementadas).
- Rastros de exceção (`skill.crashed`) podem conter texto da exceção.
- Contexto da conversa (última mensagem) e planejamento natural: Fases 2 a 4.

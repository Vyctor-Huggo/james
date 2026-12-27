# Inicializador (`james-up`)

Contrato do comando administrativo `james-up` (Blueprint §7: comandos administrativos só entram com contrato e testes).
Fase de testes: roda dentro da `.venv` do projeto.

## O que faz
Um comando verifica e, se preciso, **inicia** o que o James usa e abre o James:

| Passo | Condição | Ação |
|---|---|---|
| Ollama | `llm.enabled = true` e `llm.backend = "ollama"` | Se a API responde, nada a fazer. Se for serviço do sistema (systemd) e estiver parado, pergunta e roda `sudo systemctl start ollama`. Se não houver serviço, inicia `ollama serve` como processo filho. |
| Modelo | idem | Se `llm.model` não está instalado, **pergunta** antes de baixar (`ollama pull`). Depois pré-carrega o modelo na memória em segundo plano (`keep_alive` 30 min). |
| SearXNG | `answer.provider = "searxng"` | Se a API JSON responde, nada a fazer. Senão cria os arquivos (se faltarem), roda `docker compose up -d` e espera ficar pronto. |
| James | sempre | Abre o James (texto), ou a voz com `--voice`. O agendador de lembretes e agenda já sobe junto. |

Falha de um serviço **não impede** o James de abrir (ele avisa o que ficou indisponível); `--strict` aborta.
Ao sair, para **somente o que o inicializador iniciou** (`--keep` mantém tudo ligado).

## Uso
```bash
./james-up                    # cria a .venv na 1ª vez, sobe o necessário e abre o James
./james-up --status           # só mostra o estado (não inicia nada)
./james-up --yes              # aceita as confirmações (sudo e download do modelo)
./james-up --voice            # abre o assistente por voz (precisa dos pré-requisitos de voz)
./james-up --keep             # não para os serviços ao sair
./james-up --strict           # aborta se algum serviço falhar
./james-up --down             # para o SearXNG (docker compose stop) e sai
./james-up --no-llm --no-search
./james-up -- --speak         # tudo depois de -- vai para o james
```
Alternativas equivalentes: `python -m james.launcher ...`, ou `james-up` (após `pip install -e .`, que registra o comando).
Códigos de saída: o do James quando ele abre; `1` se `--status` achou problema, `--strict` abortou ou a voz não tem pré-requisitos.

## Contrato de segurança (verificado por testes)
- Só comandos fixos, como lista de argumentos e **sem shell**. Valores do config (ex.: o nome do modelo) nunca passam por um shell.
- `sudo` só para `systemctl start ollama` e `docker compose`, **apenas com a sua confirmação** (ou `--yes`). Sem terminal interativo, a resposta é "não".
- Nada disso passa pelo LLM nem é acessível por frases para o James; é uma ferramenta do operador.
- Não instala pacotes do sistema, não baixa nada sem confirmação e nunca para um serviço do sistema nem um serviço que já rodava.

## Por que não sobe um segundo servidor Ollama
O serviço systemd do Ollama roda com outro usuário e guarda os modelos num diretório diferente do de um `ollama serve` iniciado por você. Um segundo
servidor não enxergaria o modelo e tentaria baixá-lo de novo (vários GB). Por isso, havendo o serviço, só o `systemctl` é usado.

## Limitações conhecidas
- Testado com ambiente simulado (Ollama, Docker, systemctl e sudo falsos) e com o ambiente real **sem** esses serviços (relata a falha corretamente).
  Não foi executado contra um Ollama e um Docker reais; valide com `./james-up --status` e depois `./james-up`.
- `--voice` só confere os pré-requisitos (modelo da wake word, faster-whisper, numpy); não testa o microfone.
- Script em bash: Linux/macOS. Não há equivalente para Windows ainda.
- O pré-carregamento do modelo roda em segundo plano; o primeiro pedido ainda pode esperar se o carregamento não terminou.

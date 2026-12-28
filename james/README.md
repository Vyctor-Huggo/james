# James

Assistente virtual de terminal, feito do zero em Python. Entende português e inglês,
executa ações no Linux, aprende procedimentos que você ensina e guarda memória de longo prazo.
A voz (wake word "Hey James" treinada na sua voz, reconhecimento e fala, tudo em CPU) está em `docs/VOZ.md`: `james-voice doctor` para começar.

## Arquitetura e direção do projeto

O blueprint mestre e o roadmap do James estão em `docs/JAMES_MASTER_BLUEPRINT.md`.

## Rodando

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

james                                  # modo interativo (REPL)
james "abra o youtube"                 # one-shot
james --dry-run "crie uma pasta e coloque a pasta Esquia 2.0 dentro"   # só mostra o plano
james execute o comando ls -la        # opções do James vêm ANTES; tudo depois delas é o comando (use `--` para separar)
james --lang en "open the browser"
pytest                                 # execute a suíte completa (use -m 'not slow' para pular testes lentos)
james-setup config                     # cria o config.toml comentado (veja docs/RECURSOS.md)
```

Dependências opcionais do sistema (o James avisa quando faltar alguma):
`xclip` ou `wl-clipboard` (área de transferência), `playerctl` (mídia), `espeak-ng` (`--speak`), `xdg-utils`.

## Exemplos que já funcionam

| Você diz | O que acontece |
|---|---|
| `abra o youtube` | abre o site no navegador padrão |
| `abra o spotify` | abre o app instalado (app vence site) |
| `crie uma pasta e coloque a pasta Esquia 2.0 dentro` | cria a pasta, procura "Esquia 2.0" e move para dentro dela |
| `crie um arquivo de texto e abra no libreoffice` | cria, e abre no LibreOffice (prefere o módulo que suporta o tipo do arquivo) |
| `copie esse texto` | copia o texto que você **selecionou** na tela (seleção PRIMARY do Linux) |
| `quero ouvir Linkin Park` | abre a busca no Spotify (autoplay: veja roadmap) |
| `quando eu disser modo foco, faça: abra o spotify; abra o vscode` | aprende o procedimento |
| `ensine modo foco` → passos → `fim` | ensino interativo |
| `lembre que meu aniversário é 3 de maio` / `o que você lembra sobre aniversário` | memória |
| `execute o comando ls -la` | pede confirmação (exceto comandos seguros da config) |

Prefixo "Hey James," é ignorado, então o mesmo parser servirá para voz.

## Inicializador (`./james-up`)

Um comando liga o que o James usa (Ollama, SearXNG, conforme o `config.toml`) e abre o James, usando a `.venv` do projeto (criada na 1ª vez):
`./james-up` (`--status` mostra o estado sem iniciar nada; `--yes`, `--voice`, `--keep`, `--strict`, `--down`). Só para o que ele mesmo iniciou e só
usa `sudo` com a sua confirmação. Contrato e limites em `docs/INICIALIZADOR.md`.

## Recursos (guia completo em `docs/RECURSOS.md`)

| Quero... | Diga |
|---|---|
| Timers, alarmes, lembretes | `timer de 10 minutos` · `me lembre amanhã às 9 de ligar para o João` |
| Agenda (com Google Agenda via iCal) | `marque dentista dia 20 às 9h` · `o que tenho amanhã` |
| Ver a tela (OCR + LLM com visão) | `o que significa esse erro` · `leia minha tela` · `copie esse texto` |
| Respostas sem pesquisa automática | `quem foi Santos Dumont` (conhecimento do modelo local) · `pesquise ...` (consulta a web somente quando solicitada) |
| Tocar de verdade no Spotify | `quero ouvir Linkin Park` (`james-setup spotify`) |
| Memória com validade e projetos | `lembre por 3 dias que ...` · `anote no projeto James que ...` |
| Tarefas e rotinas | `minhas tarefas` · `retome a tarefa 2` · `agende a rotina modo foco todo dia às 8h` |
| Operação | `status` · `diagnóstico` · `status do serviço docker` · `status do git` |
| Memória semântica | `qual é o meu café favorito` · `escreva um e-mail pedindo férias` |

## Arquitetura

```
frase ──► Parser (regras PT/EN, divide em passos) ──► [Intent, Intent, ...]
              │ não entendeu?                              │
              └─► Planner LLM (opcional, Ollama local)     ▼
                                                  Assistant.execute ──► Skill ──► SystemAdapter (Linux)
Context: config · memória (SQLite) · barramento de eventos · estado de curto prazo ("ele", "dentro")
```

- `nlu/`: normalização sem acento (preserva índices), divisão em passos (só antes de verbos conhecidos), parser.
- `skills/`: cada skill é uma função com `@skill(...)` declarando padrões, parâmetros e exemplos.
- `system/`: `SystemAdapter` abstrato + `LinuxAdapter`. O James suporta apenas Linux.
- `memory/`: fatos, procedimentos ensinados e histórico em SQLite (`~/.local/share/james/memory.db`).
- `llm/`: planejador opcional. O Ollama local responde sem pesquisa automática; a web só é consultada quando o usuário pede explicitamente. O LLM só pode escolher entre skills registradas (JSON validado);
  ações perigosas continuam pedindo confirmação.
- `voice/`: captura, reamostragem, log-mel/MFCC, VAD, wake word (CNN em NumPy), STT, TTS e o loop de voz, atrás de interfaces.
- Logs estruturados (JSON Lines) em `~/.local/state/james/james.log`.

## Criando uma skill

Coloque um arquivo em `~/.config/james/skills/minha_skill.py` (carregado automaticamente):

```python
from james.skills.base import skill, Result

@skill("dizer_oi", description="Cumprimenta", category="diversão",
       params={"nome": "quem cumprimentar"}, patterns=[r"diga oi para (?P<nome>.+)"],
       examples=["diga oi para Maria"])
def dizer_oi(ctx, nome):
    return Result.success(ctx.t(f"Oi, {nome}!", f"Hi, {nome}!"))
```

Regras dos padrões: regex sobre o texto **sem acento e minúsculo**; grupos nomeados viram parâmetros
(o valor devolvido preserva acentos e maiúsculas). Use `ctx.state` para contexto de curto prazo e
`ctx.adapter` para tudo que depende do sistema.

## Configuração (`~/.config/james/config.toml`)

```toml
language = "auto"            # auto | pt | en
[paths]
workspace = "~/Documentos"   # onde criar pastas e arquivos
[aliases]
vscode = "visual studio code"
[shell]
safe = ["ls", "pwd", "date"] # rodam sem confirmação
[llm]
enabled = true               # requer Ollama rodando
model = "llama3.1"
```

## Roadmap

- [x] CLI, parser PT/EN, multi-etapas, contexto, procedimentos, memória, logs, plugins de skills
- [x] Voz: wake word própria, STT (faster-whisper), TTS (Piper), loop `james-voice run`, interrupção por "Hey James"
- [x] Timers, alarmes, lembretes e agenda ICS
- [x] Ver a tela (seleção e OCR), Spotify pela Web API, memória semântica
- [x] Modo de conversa com o modelo local e gravação de pesquisas em arquivo
- [x] Segurança: política por nível de risco, confirmações e retenção de dados
- [x] Memória com categorias, validade, sensibilidade e projetos; continuidade da conversa
- [x] Tarefas com estados, cancelamento e retomada; rotinas agendadas autorizadas
- [x] Diagnóstico, serviços, git e comandos `status`, `memory`, `tasks`, `permissions`, `providers`, `skills`, `diagnostics`

O que falta está em `docs/JAMES_PENDENCIAS.md`.

## Execução de comandos e segurança

A skill `run_shell` executa programas diretamente, sem interpretar a linha por um shell (`shell=False`).
Comandos fora da lista `shell.safe` exigem confirmação. Um comando da lista só dispensa a confirmação se for um
nome simples (`ls`, nunca `/tmp/x/ls` nem `./ls`) que resolva para um executável de sistema: diretório em
`shell.trusted_dirs` (padrão `/bin`, `/usr/bin`, `/sbin`, `/usr/sbin`), dono root e sem escrita para grupo/outros;
o James então executa exatamente esse binário, pelo caminho absoluto. Um `ls` em `~/.local/bin`, por exemplo, sempre
pede confirmação. Em sistemas com binários fora dessas pastas (Nix, Homebrew), ajuste `shell.trusted_dirs`.
Como não há shell, só o `~` inicial de um argumento (`~` ou `~/pasta`) é expandido; `$VAR`, `*.txt` e `$(...)` chegam literais ao programa.
Redirecionamento simples de saída (`> arquivo` ou
`>> arquivo`) é tratado pelo próprio James e também exige confirmação. Pipes, encadeamento de comandos
e outras construções de shell não são aceitos nessa skill. O timeout configurado é limitado a 120 segundos.

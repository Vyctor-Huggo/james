# Recursos extras: como ativar cada um

Tudo abaixo é opcional e vem desligado. Dois comandos ajudam em tudo:

```bash
james-setup config          # cria ~/.config/james/config.toml (modelo comentado) e mostra onde ele está
james-voice doctor          # confere dependências e dados de voz
```

O arquivo `config.toml` **não existe até você rodar `james-setup config`** (por isso você não o achava). No Linux ele fica em
`~/.config/james/` (pasta oculta: use Ctrl+H no gerenciador de arquivos ou `ls -a ~/.config/james`). No Windows, em `%APPDATA%\james\`.
Para editar: `james-setup config --edit`.

## 1. Whisper mais rápido
O Whisper processa sempre uma janela fixa de 30 s, então até um comando curto tem um piso de tempo na CPU. O que mudou: mais threads
(≈ núcleos físicos), aquecimento ao iniciar, sem marcação de tempo, limite de tokens e viés para os seus comandos.
O ganho grande vem do tamanho do modelo, e o melhor para o seu microfone se mede, não se adivinha:

```bash
james-voice record commands         # se ainda não gravou os 24 comandos
james-voice bench-stt --models tiny base small
```
Ele mostra segundos por frase e erro de palavras (WER) de cada modelo nas SUAS gravações. Se um download falhar com erro 429 (limite
temporário do Hugging Face), o James pula esse modelo e explica; espere uns minutos ou crie um token gratuito em
https://huggingface.co/settings/tokens e rode `export HF_TOKEN='seu_token'`. Escolha o mais rápido com erro aceitável e
ponha em `[voice.stt] model = "..."`.

## 2. Timers, alarmes e lembretes
`timer de 10 minutos` · `me lembre em 20 minutos de tirar a roupa` · `me lembre amanhã às 9 de ligar para o João` ·
`defina um alarme para as 7h` · `quais são meus lembretes` · `cancele o timer` · `remind me in 5 minutes to call mom`.
Ficam salvos no banco; o James avisa por notificação do sistema e falando (no `james-voice run`).
**O James precisa estar rodando para avisar.** Para avisar mesmo sem o terminal aberto, rode `james --daemon` ou crie um serviço
(`~/.config/systemd/user/james.service`):
```ini
[Unit]
Description=James (lembretes e agenda)
[Service]
ExecStart=%h/CAMINHO/DO/PROJETO/.venv/bin/james --daemon
Restart=on-failure
[Install]
WantedBy=default.target
```
`systemctl --user enable --now james`. Avisos perdidos (PC desligado) disparam ao iniciar, marcados "era para HH:MM".

## 3. Agenda
`marque dentista dia 20 às 9h` · `agende reunião sexta às 15h` · `o que tenho amanhã` · `minha agenda da semana` ·
`qual meu próximo compromisso` · `cancele o compromisso dentista`. O James avisa `notify_minutes` (padrão 10) antes de cada evento.

**Google Agenda (leitura):** no Google Agenda → Configurações → sua agenda → "Integrar agenda" → copie o *Endereço secreto no formato iCal*
→ coloque em `[calendar] ics_urls = ["..."]` → `james-setup calendar sync` (e ele ressincroniza sozinho a cada hora com o James aberto).
Eventos recorrentes e exceções são tratados. Trate esse endereço como senha. Eventos criados pelo James ficam locais; para levá-los ao
Google: `james-setup calendar export meus.ics` e importe lá. Escrever direto no Google exigiria OAuth do Google Calendar (não incluído).
Também há `james-setup calendar import arquivo.ics`.

## 4. Ver a tela
```bash
sudo apt install tesseract-ocr tesseract-ocr-por tesseract-ocr-eng gnome-screenshot   # (ou spectacle/grim/maim/scrot)
james-setup screen        # testa captura + OCR
```
- `copie esse texto`: copia o que você **selecionou** (seleção do sistema; instantâneo).
- `leia minha tela` / `copie o texto da tela`: captura + OCR local.
- `o que tem na minha tela`, `o que significa esse erro`, `explique minha tela`: com LLM ativo, o James usa a imagem. Com **Ollama** (modelo com visão, ex. llava), a imagem é processada localmente.

## 5. Perguntas e pesquisas
Perguntas comuns ("quem foi…", "como funciona…", "what is…") são respondidas com o conhecimento disponível no modelo local, sem iniciar buscas na internet.
Se o modelo não souber ou não estiver ativo, James informa a limitação e sugere que você peça uma pesquisa. **Não saber uma resposta não autoriza uma busca automática.**

A pesquisa na web só acontece quando você pedir explicitamente, por exemplo `pesquise X` ou `busque X`. Nesse caso, James consulta a Wikipédia e resultados do DuckDuckGo e apresenta uma fonte ou uma lista para você escolher. `pesquise X no youtube` continua abrindo a busca no YouTube. Modos em `[answer] mode`:
- `auto` (padrão): apresenta diretamente um resultado da Wikipédia quando houver um artigo **relevante** (o título e o trecho
  precisam cobrir as palavras da pergunta; a Wikipédia devolve até 5 candidatos e o James escolhe o melhor); caso contrário, lista fontes.
- `ask`: sempre lista as fontes e você escolhe falando o número, o nome do site ou `abrir 2` (para o navegador).
- `browser`: abre a pesquisa no navegador.

**Ollama (local):** instale o Ollama, baixe um modelo (por exemplo `ollama pull llama3.1`) e configure `[llm] enabled = true` e `backend = "ollama"`. Perguntas e memória permanecem no computador; pesquisas explícitas acessam a internet.
Se você usava uma configuração antiga com `backend = "gemini"`, altere para `backend = "ollama"` e remova a seção `[gemini]`; `GEMINI_API_KEY` não é mais utilizada.
Aviso sobre scraping: o DuckDuckGo em HTML e as páginas mudam; se uma fonte falhar, o James avisa e as outras continuam. A Wikipédia usa a API oficial.
**Quando nenhuma fonte serve:** o DuckDuckGo costuma bloquear consultas automáticas (responde HTTP 202 com uma página de desafio, sem resultados). O James distingue três casos e diz qual é: *sem internet* (nenhuma fonte respondeu), *bloqueio/nenhum resultado utilizável* e *nenhuma fonte relevante*. Nos dois últimos ele pergunta se deve abrir a busca no navegador; só abre se você responder `sim`. Respostas dadas só pelo modelo local (sem `pesquise`) vêm com um aviso de que não têm fonte.

### Pesquisa com SearXNG próprio (recomendado)
O DuckDuckGo bloqueia consultas automáticas. O SearXNG é um meta-buscador de código aberto que você roda no seu computador: ele consulta
vários mecanismos de busca por você e devolve JSON, sem chave de API e sem cadastro. O James o usa só quando você pede `pesquise ...`.

```bash
james-setup searxng init                       # gera docker-compose.yml e config/settings.yml (secret_key aleatório)
cd ~/.local/share/james/searxng && docker compose up -d      # ou com sudo, se o seu usuário não estiver no grupo docker
james-setup searxng check                      # confirma que a API JSON responde
james-setup config --edit                      # e ative:  [answer]  provider = "searxng"  searxng_url = "http://127.0.0.1:8080"
```
**Instalar o Docker no Ubuntu 24.04** (pacotes confirmados no repositório do Ubuntu; o Compose de lá é a versão 2.24):
```bash
sudo apt update && sudo apt install docker.io docker-compose-v2
sudo docker compose version
```
Não use a versão snap (pode não acessar pastas ocultas do seu diretório pessoal; não verificado) e não misture esses pacotes com o `docker-ce`
oficial, que conflita com eles. Rode o Docker com `sudo`; adicionar seu usuário ao grupo `docker` evita o `sudo`, mas equivale a dar acesso de root.
O primeiro `up -d` baixa a imagem; o `check` pode falhar por alguns segundos até o serviço iniciar.

O que o `init` configura e por quê: `search.formats` com `json` (sem isso a API responde 403), `server.limiter: false` (uso pessoal, um só
cliente), `secret_key` aleatório e a porta publicada só em `127.0.0.1` (nada na sua rede local). Os arquivos não são sobrescritos numa segunda
execução (use `--force` para recriar; isso troca a chave). O `check` diagnostica cada falha: contêiner parado, JSON desligado (403), mecanismos
de busca sem responder e instância que não é do seu computador (neste caso quem a administra vê tudo o que você pesquisa).

Limites, ditos com franqueza: (1) eu não testei com um SearXNG real, só com respostas simuladas, então valide com `check` e uma pesquisa de
verdade; (2) o SearXNG consulta Google, Bing e outros a partir do seu IP, e esses mecanismos podem pedir captcha ou limitar; ele costuma
compensar com os demais, e o `check` avisa quando nenhum respondeu; (3) o `settings.yml` fica com permissão de leitura aberta de propósito, porque
o contêiner roda com outro usuário; se `docker compose logs` mostrar erro de permissão nele, ajuste o dono ou a permissão da pasta `config`;
(4) a imagem é `searxng/searxng:latest`: atualize com `docker compose pull && docker compose up -d`. Sem Docker, veja a documentação oficial do SearXNG.

## 6. Spotify (tocar de verdade)
Veja o passo a passo com `james-setup spotify`. Resumo: conta **Premium** → app em developer.spotify.com/dashboard → Redirect URI
`http://127.0.0.1:8888/callback` (não `localhost`) → `james-setup spotify --client-id SEU_ID` → autorize no navegador. Depois,
`quero ouvir Linkin Park` toca o artista (faixas populares) no app aberto; `toque Numb` toca a música; `pause`, `próxima`, `continue`
funcionam pela API se o `playerctl` não existir. Sem Premium ou sem dispositivo, o James avisa e cai na busca no app.
Regras vigentes em dez/2026: o modo pessoal do Spotify permite 1 app por desenvolvedor e até 5 usuários, a busca devolve no máximo 10
itens e o endpoint "top tracks do artista" foi removido (por isso tocamos o artista pelo contexto). O login é PKCE: nenhum segredo fica
no computador; só o token, em arquivo com permissão 600.

## 7. Memória semântica
`lembre que meu café favorito é coado` · `qual é o meu café favorito` · `o que você lembra sobre minha mãe` · `esqueça o aniversário` ·
`escreva um e-mail pedindo férias para o meu chefe` (usa o que o James sabe de você; precisa de LLM).

| `[memory] embedder` | Entende | Privacidade |
|---|---|---|
| `hash` (padrão) | palavras e variações ("aniversários"), erros de digitação; **não** sinônimos | 100% local, sem instalar nada |
| `ollama` | sentido ("bebida preferida" → "café favorito") | local |

Se o servidor de embeddings cair, o James volta sozinho ao `hash`. Fatos antigos são indexados automaticamente.

## 8. Windows
**Adapter** é a camada que traduz o que o James quer ("abrir app", "ler área de transferência", "tocar mídia") para as ferramentas de
cada sistema. As skills nunca falam com o Linux ou o Windows diretamente, só com o adapter. Por isso portar foi escrever o
`WindowsAdapter` (apps pelo Menu Iniciar, `os.startfile`, PowerShell para clipboard/captura/avisos, teclas de mídia e estatísticas via
`ctypes`), um `Player` com `winsound` e pastas em `%APPDATA%`/`%LOCALAPPDATA%`.
```powershell
py -3 -m venv .venv ; .venv\Scripts\activate ; pip install -e ".[win]"
```
Instale o tesseract (OCR) à parte e deixe-o no PATH. **Não testei em um Windows real** (só a lógica pura: varredura do Menu Iniciar,
seleção do adapter, caminhos, WAV); se algo falhar, a mensagem indica a função. Detalhe: o Windows não tem "texto selecionado" como o
Linux; `copie esse texto` simula Ctrl+C.

## 9. O que sai do seu computador
| Recurso | Envia para fora? |
|---|---|
| Wake word, VAD, Whisper, Piper, OCR, memória `hash`, agenda local, timers | Não |
| Pergunta direta sem LLM | Não: James informa que não tem informação suficiente e oferece pesquisar se você pedir |
| Pesquisa explícita (`pesquise ...`) | Sim: consulta a Wikipédia e o provedor escolhido (DuckDuckGo, ou o seu SearXNG local, que por sua vez consulta mecanismos externos) e baixa as páginas |
| LLM Ollama | Não |
| Spotify | Sim: o que você quer ouvir, ao Spotify |
| Agenda por URL iCal | Sim: baixa o seu calendário do Google |

## 10. Segurança e privacidade
- **Ações do modelo (LLM)** com risco 1 ou maior pedem confirmação; consultas não. Comandos propostos pelo modelo sempre
  pedem, e os privilegiados ou destrutivos são recusados. Ajustes em `[security]` no `config.toml`.
- **Seus comandos privilegiados** (`sudo`, `chmod`, `rm -r`...) exigem digitar `confirmo`. A detecção olha nomes na linha:
  é uma proteção contra descuido, não uma sandbox.
- **Shell:** `shell.cwd` define a pasta; só variáveis básicas são repassadas (acrescente outras em `shell.env_pass`).
  `simule o comando ...` mostra o que seria feito sem executar.
- **Histórico:** o banco guarda só data, skill e sucesso, por `privacy.history_days` (90). Frases gravadas por versões
  anteriores continuam lá até vencer: apague com `james-setup data delete history --yes`.
- **O que ainda guarda frases:** o histórico do terminal (seta para cima, até 1000 linhas) e, no modo voz, o áudio e a
  transcrição do que não foi entendido.
- **Exportar e apagar:** `james-setup data export dados.json` (só o banco) e
  `james-setup data delete history|facts|procedures|reminders|events|voice-commands|all --yes`. O `all` apaga o banco,
  o histórico do terminal, os logs e os comandos de voz; não apaga a configuração, o token do Spotify nem as gravações de treino.

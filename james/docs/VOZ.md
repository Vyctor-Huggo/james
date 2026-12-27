# Voz do James (CPU apenas)

Tudo roda em CPU comum (pensado para um Ryzen sem placa de vídeo). O pedaço pesado (reconhecimento de fala)
só roda **depois** que a wake word dispara; escutando, o James gasta quase nada.

| Etapa | Implementação | Custo |
|---|---|---|
| V0 gravação guiada | `james-voice record` (parecord/arecord, sem dependências) | ~25 min de gravação |
| V1 áudio | reamostrador, log-mel, MFCC, VAD e endpointer **escritos do zero** (NumPy) | desprezível |
| V2 wake word "Hey James" | CNN de ~38 mil parâmetros, **treino e inferência em NumPy puro** | treino de minutos; ~1 ms/janela |
| V4 reconhecimento | faster-whisper (modelo `small`, int8) com viés para comandos | só após a wake word |
| V5 (versão leve) | viés por prompt/hotwords + nomes dos seus apps + coleta de erros + medição de WER | sem treino |
| V6 loop | `james-voice run`: mic → wake → comando → James → fala | meio-duplex |
| Fala | Piper (voz neural pt-BR/en-US) com fallback espeak-ng | tempo real em CPU |

Sobre o V5: treinar um modelo de reconhecimento próprio em CPU não compensa agora. O que dá resultado é
(1) medir o erro na SUA voz e microfone (`record commands` + `stt-eval`), (2) enviesar o Whisper para seus
comandos, (3) guardar o áudio dos comandos que o James não entendeu (`voice/cmd/`) e só então decidir se vale
ajustar um modelo com esses dados.

## Instalação
```bash
sudo apt install pulseaudio-utils alsa-utils espeak-ng      # captura, reprodução, voz sintética de apoio
pip install -e ".[voice,stt,tts]"
james-voice setup-tts                                       # baixa as vozes do Piper (~130 MB)
james-voice doctor                                          # confere tudo
james-voice devices                                         # escolha a webcam: voice.device no config.toml
james-voice say "Olá, eu sou o James"                       # ouça a voz
```

## Sessão de gravação (≈ 25 min, uma vez só)
```bash
james-voice record wake          # 100 x "Hey James" em 5 condições (~6 min)
james-voice record hard          # frases parecidas que NÃO devem ativar (~3 min)
james-voice record speech        # 5 min lendo qualquer coisa em PT/EN
james-voice record noise         # 5 ambientes x 30 s (silêncio, teclado, música, TV, casa)
james-voice record commands      # 24 comandos, para medir o reconhecimento (~3 min)
james-voice synth                # complementa com voz sintética (peso menor no treino)
```
Dicas para a webcam: deixe-a a ~50 cm; se aparecer "estourou", afaste ou abaixe o ganho; grave com o mesmo
ruído de fundo que você usa no dia a dia. Quanto mais variada a sessão, melhor o detector.

## Treinar e testar
```bash
james-voice train                # ~2–5 min; imprime acerto e falsos acionamentos/hora
james-voice listen               # barra de probabilidade ao vivo: teste perto, longe, frases parecidas
james-voice transcribe           # fala um comando e vê a transcrição + tempo
james-voice stt-eval             # WER nas suas gravações de comandos
```
`train` escolhe sozinho o limiar e o nº de janelas seguidas para ficar abaixo de `--target-fa` (padrão 1 falso
acionamento por hora) com o maior acerto possível. Se a meta não for batida, o relatório avisa: grave mais fala,
ruído e frases parecidas e treine de novo (os dados antigos são reaproveitados).

## Usar
```bash
james-voice run                  # "Hey James, abra o youtube"
james-voice run --mute           # sem falar as respostas
james-voice run --file teste.wav # simula o microfone com um arquivo
```
Confirmações ("executar comando? sim/não") e o modo de ensino continuam sem precisar repetir a wake word.
Se o James não entender um comando, o áudio vai para `~/.local/share/james/voice/cmd/` para você revisar.

## Limites conhecidos
- Enquanto fala, o James só escuta a wake word: diga "Hey James" para interromper (`voice.barge_in`). Não há
  cancelamento de eco, então com caixas de som altas pode ser preciso falar mais perto do microfone ou usar fone.
- O modelo de wake word aprende a SUA voz porque treina com ela; não há verificação de locutor (V3 dispensada).
- Não consegui testar aqui microfone real, Piper e Whisper (o ambiente de desenvolvimento não tem áudio nem acesso
  aos modelos). Foram testados com áudio sintético: front-end, VAD, treino de ponta a ponta e o loop com fontes falsas.
- Piper (`piper-tts`) usa licença GPL; é uma dependência opcional separada do James.
- Se a voz do Piper ainda parecer artificial, vale testar depois modelos neurais maiores (ex.: Kokoro).

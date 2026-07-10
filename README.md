# cortar_clips.py

Corta um vídeo longo em clipes verticais (9:16) prontos para Shorts / Reels / TikTok,
detectando automaticamente onde está o seu rosto para centralizar o crop — em vez de
cortar sempre no centro geométrico do frame.

---

## Pré-requisitos

- Python 3.9 ou superior
- ffmpeg instalado e disponível no PATH

### 1. Verificar se o Python está instalado

```bash
python3 --version
```

Se não tiver, instale via [python.org](https://www.python.org/downloads/) ou, no macOS, via Homebrew:

```bash
brew install python
```

### 2. Instalar o ffmpeg (se ainda não tiver)

```bash
brew install ffmpeg
```

Confirme que funcionou:

```bash
ffmpeg -version
```

---

## Instalação

### 1. Criar um ambiente virtual (recomendado)

Isso evita conflito com outras bibliotecas Python que você já tenha instaladas no
sistema:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

No Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

Você vai saber que o ambiente está ativo porque o terminal passa a mostrar `(.venv)`
no início da linha.

### 2. Instalar as dependências

Com o ambiente virtual ativado:

```bash
pip install --upgrade pip
pip install opencv-python mediapipe
```

Isso instala:
- **opencv-python**: leitura/escrita de vídeo frame a frame
- **mediapipe**: modelo de detecção de rosto usado para posicionar o crop

### 3. Confirmar que tudo foi instalado corretamente

```bash
python3 -c "import cv2, mediapipe; print('cv2:', cv2.__version__); print('mediapipe OK')"
```

Se aparecer a versão do OpenCV e "mediapipe OK" sem nenhum erro, está tudo certo.

> **Nota (Apple Silicon / M1-M2-M3):** se o `pip install mediapipe` falhar, tente
> atualizar o pip primeiro (`pip install --upgrade pip`) e garanta que está usando
> Python 64-bit nativo (não Python via Rosetta). Na grande maioria dos casos o
> `pip install mediapipe` funciona direto.

---

## Preparando o arquivo de cortes

Crie um arquivo de texto (ex: `cortes.txt`) com uma linha por corte, no formato:

```
INICIO FIM titulo_sem_espaco
```

Exemplo:

```
00:02:15 00:03:40 historia_demissao
00:08:20 00:09:10 frase_ceos
01:15:00 01:15:45 conclusao
```

Regras:
- Timestamps podem ser `HH:MM:SS` ou `MM:SS`
- O título vira o nome do arquivo final — evite espaços e acentos
- Linhas em branco ou começando com `#` são ignoradas (útil para comentários)

---

## Como rodar

Com o ambiente virtual ativado (`source .venv/bin/activate`):

```bash
python3 cortar_clips.py video.mp4 cortes.txt saida/
```

Onde:
- `video.mp4` → o vídeo original (horizontal)
- `cortes.txt` → o arquivo com os trechos a cortar
- `saida/` → pasta onde os clipes finais serão salvos (opcional; padrão é `clips_saida/`)

O script vai, para cada corte:
1. Ler os frames do trecho
2. Detectar o rosto com MediaPipe e suavizar a posição entre frames
3. Cropar em 9:16 centralizado no rosto
4. Remontar o vídeo com o áudio original via ffmpeg
5. Salvar em `saida/1_historia_demissao.mp4`, `saida/2_frase_ceos.mp4`, etc.

---

## Ajustes finos (opcional)

No topo do arquivo `cortar_clips.py` existem algumas constantes que você pode alterar
conforme o resultado:

| Constante | O que faz | Quando ajustar |
|---|---|---|
| `DETECT_EVERY_N_FRAMES` | A cada quantos frames roda a detecção de rosto | Aumente (ex: 5) se o processamento estiver lento |
| `SMOOTHING_ALPHA` | Suavização do movimento do crop (0 a 1) | Diminua se o crop estiver "tremendo"; aumente se estiver reagindo devagar |
| `TARGET_W`, `TARGET_H` | Resolução final do vídeo | Normalmente não precisa mexer (1080x1920 é o padrão) |

---

## Encerrando o ambiente virtual

Quando terminar de usar:

```bash
deactivate
```

Da próxima vez que for rodar o script, basta reativar com `source .venv/bin/activate`
— não precisa reinstalar as dependências.

---

## Problemas comuns

**`ffmpeg: command not found`**
→ Instale o ffmpeg (`brew install ffmpeg`) e confirme que está no PATH.

**Vídeo final sem áudio**
→ Confirme que o vídeo original tem trilha de áudio. Rode `ffmpeg -i video.mp4` e
verifique se aparece uma linha `Stream #0:1: Audio`.

**Crop "perdendo" o rosto em cenas com movimento rápido**
→ Diminua `DETECT_EVERY_N_FRAMES` para 1 (detecta todo frame, mais lento porém mais preciso).

**Processamento muito lento**
→ Aumente `DETECT_EVERY_N_FRAMES` para 3-5. A suavização (`SMOOTHING_ALPHA`) compensa
a perda de granularidade entre detecções.

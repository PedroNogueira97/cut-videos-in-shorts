#!/usr/bin/env python3
"""
=============================================================
cortar_clips.py
Corta um vídeo longo em vários clipes verticais (9:16) prontos
para Shorts / Reels / TikTok, com base num arquivo de cortes.

Diferença para a versão em bash: em vez de cortar sempre no
centro geométrico do frame, este script usa MediaPipe (detecção
de rosto) para descobrir onde está o seu rosto em cada trecho e
posiciona o crop em cima dele, com suavização para evitar
tremedeira entre frames.

USO:
    python cortar_clips.py video.mp4 cortes.txt saida/

Formato do arquivo cortes.txt (uma linha por corte):
    INICIO FIM titulo_sem_espaco
Exemplo:
    00:02:15 00:03:40 historia_demissao
    00:08:20 00:09:10 frase_ceos

- Aceita timestamps em HH:MM:SS ou MM:SS
- Título vira o nome do arquivo (sem espaços, sem acentos ideal)
- Linhas vazias ou começando com # são ignoradas

DEPENDÊNCIAS:
    pip install opencv-python mediapipe

    (ffmpeg precisa estar instalado e no PATH, igual na versão
    em bash: brew install ffmpeg)
=============================================================
"""

import sys
import os
import re
import subprocess
import shutil
import tempfile
from dataclasses import dataclass

import cv2
import mediapipe as mp


# --------------------------------------------------------------
# Configurações de suavização / detecção — ajuste se necessário
# --------------------------------------------------------------
DETECT_EVERY_N_FRAMES = 2      # roda a detecção a cada N frames (economiza CPU)
SMOOTHING_ALPHA = 0.15         # 0 = suavização máxima (lento p/ reagir), 1 = sem suavização
MIN_DETECTION_CONFIDENCE = 0.5
TARGET_W, TARGET_H = 1080, 1920  # resolução final padrão Shorts/Reels/TikTok


# --------------------------------------------------------------
# Utilitários de parsing (equivalentes ao bash original)
# --------------------------------------------------------------
def parse_timestamp(ts: str) -> float:
    """Aceita HH:MM:SS, MM:SS ou SS e devolve segundos (float)."""
    parts = ts.strip().split(":")
    parts = [float(p) for p in parts]
    if len(parts) == 3:
        h, m, s = parts
    elif len(parts) == 2:
        h = 0
        m, s = parts
    elif len(parts) == 1:
        h, m = 0, 0
        s = parts[0]
    else:
        raise ValueError(f"Timestamp inválido: {ts}")
    return h * 3600 + m * 60 + s


def format_timestamp(seconds: float) -> str:
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}"


@dataclass
class Corte:
    inicio: float
    fim: float
    titulo: str


def parse_cortes(path: str) -> list:
    cortes = []
    with open(path, "r", encoding="utf-8") as f:
        for line_num, raw_line in enumerate(f, 1):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            campos = line.split()
            if len(campos) < 2:
                print(f"  Aviso: linha {line_num} ignorada (formato inválido): {line}")
                continue
            start_raw, end_raw = campos[0], campos[1]
            titulo = "_".join(campos[2:]) if len(campos) > 2 else "clip"
            try:
                inicio = parse_timestamp(start_raw)
                fim = parse_timestamp(end_raw)
            except ValueError as e:
                print(f"  Aviso: linha {line_num} ignorada ({e})")
                continue
            cortes.append(Corte(inicio, fim, titulo))
    return cortes


# --------------------------------------------------------------
# Rastreamento de rosto com suavização (EMA)
# --------------------------------------------------------------
class FaceTracker:
    """
    Detecta o rosto quadro a quadro com MediaPipe e mantém uma
    posição suavizada (média móvel exponencial) do centro do
    rosto em X, para evitar que o crop "tremedeire" entre frames
    quando a detecção varia ligeiramente.
    """

    def __init__(self, frame_w: int, frame_h: int):
        self.frame_w = frame_w
        self.frame_h = frame_h
        self.smoothed_cx = frame_w / 2  # começa no centro (fallback)
        self.smoothed_cy = frame_h / 2
        self.has_detection_ever = False
        self._detector = mp.solutions.face_detection.FaceDetection(
            model_selection=0,  # modelo "close range" — ideal p/ talking head
            min_detection_confidence=MIN_DETECTION_CONFIDENCE,
        )

    def update(self, frame_bgr) -> tuple:
        """Roda a detecção no frame e atualiza o centro suavizado."""
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        results = self._detector.process(rgb)

        if results.detections:
            # Pega a detecção com maior score (caso mais de um rosto apareça)
            best = max(results.detections, key=lambda d: d.score[0])
            bbox = best.location_data.relative_bounding_box
            cx = (bbox.xmin + bbox.width / 2) * self.frame_w
            cy = (bbox.ymin + bbox.height / 2) * self.frame_h

            if not self.has_detection_ever:
                # primeira detecção: pula direto pro lugar certo, sem suavizar
                self.smoothed_cx = cx
                self.smoothed_cy = cy
                self.has_detection_ever = True
            else:
                self.smoothed_cx += SMOOTHING_ALPHA * (cx - self.smoothed_cx)
                self.smoothed_cy += SMOOTHING_ALPHA * (cy - self.smoothed_cy)

        return self.smoothed_cx, self.smoothed_cy

    def close(self):
        self._detector.close()


def compute_crop_box(cx: float, cy: float, frame_w: int, frame_h: int) -> tuple:
    """
    Dado o centro (cx, cy) desejado, calcula o retângulo de crop
    9:16 baseado na altura total do frame, centralizado no rosto
    e limitado (clamped) às bordas do vídeo.
    """
    crop_h = frame_h
    crop_w = int(round(crop_h * 9 / 16))

    if crop_w > frame_w:
        # vídeo já é mais estreito que 9:16 -> usa a largura toda
        crop_w = frame_w

    x = int(round(cx - crop_w / 2))
    x = max(0, min(x, frame_w - crop_w))
    y = 0  # mantemos a altura inteira; ajuste aqui se quiser seguir cy também

    return x, y, crop_w, crop_h


# --------------------------------------------------------------
# Processamento de um clipe
# --------------------------------------------------------------
def process_clip(input_path: str, corte: Corte, outfile: str, index: int, total: int):
    print(f"[{index}/{total}] Cortando {format_timestamp(corte.inicio)} -> "
          f"{format_timestamp(corte.fim)}  =>  {outfile}")

    cap = cv2.VideoCapture(input_path)
    if not cap.isOpened():
        print(f"   ✗ Erro: não foi possível abrir '{input_path}'")
        cap.release()
        return

    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    frame_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    frame_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    start_frame = int(corte.inicio * fps)
    end_frame = int(corte.fim * fps)
    cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)

    tracker = FaceTracker(frame_w, frame_h)

    # Vídeo intermediário (sem áudio) gerado pelo OpenCV
    tmp_dir = tempfile.mkdtemp(prefix="cortar_clips_")
    tmp_video = os.path.join(tmp_dir, "video_sem_audio.mp4")
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(tmp_video, fourcc, fps, (TARGET_W, TARGET_H))

    frame_idx = start_frame
    last_box = None

    while frame_idx < end_frame:
        ok, frame = cap.read()
        if not ok:
            break

        if (frame_idx - start_frame) % DETECT_EVERY_N_FRAMES == 0:
            cx, cy = tracker.update(frame)
            last_box = compute_crop_box(cx, cy, frame_w, frame_h)
        # nos frames "pulados" reaproveita o último box calculado
        x, y, cw, ch = last_box if last_box else compute_crop_box(
            frame_w / 2, frame_h / 2, frame_w, frame_h
        )

        cropped = frame[y:y + ch, x:x + cw]
        resized = cv2.resize(cropped, (TARGET_W, TARGET_H), interpolation=cv2.INTER_LANCZOS4)
        writer.write(resized)

        frame_idx += 1

    cap.release()
    writer.release()
    tracker.close()

    # Mux: pega o áudio original do trecho + o vídeo já cropado, recodifica
    cmd = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-i", tmp_video,
        "-ss", format_timestamp(corte.inicio), "-to", format_timestamp(corte.fim),
        "-i", input_path,
        "-map", "0:v:0", "-map", "1:a:0?",
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k",
        "-shortest",
        outfile,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    shutil.rmtree(tmp_dir, ignore_errors=True)

    if result.returncode != 0:
        print(f"   ✗ Erro no ffmpeg:\n{result.stderr}")
    else:
        print("   ✓ Concluído")
    print()


# --------------------------------------------------------------
# Main
# --------------------------------------------------------------
def main():
    if len(sys.argv) < 3:
        print("Uso: python cortar_clips.py video.mp4 cortes.txt [pasta_saida]")
        sys.exit(1)

    input_path = sys.argv[1]
    cortes_path = sys.argv[2]
    outdir = sys.argv[3] if len(sys.argv) > 3 else "clips_saida"

    if not os.path.isfile(input_path):
        print(f"Erro: vídeo '{input_path}' não encontrado.")
        sys.exit(1)
    if not os.path.isfile(cortes_path):
        print(f"Erro: arquivo de cortes '{cortes_path}' não encontrado.")
        sys.exit(1)
    if shutil.which("ffmpeg") is None:
        print("Erro: ffmpeg não encontrado no PATH. Instale com 'brew install ffmpeg'.")
        sys.exit(1)

    os.makedirs(outdir, exist_ok=True)

    cortes = parse_cortes(cortes_path)
    total = len(cortes)
    print(f"Encontrados {total} cortes. Iniciando...\n")

    for i, corte in enumerate(cortes, start=1):
        safe_title = corte.titulo or "clip"
        outfile = os.path.join(outdir, f"{i}_{safe_title}.mp4")
        process_clip(input_path, corte, outfile, i, total)

    print(f"Tudo pronto! {total} clipes gerados em: {outdir}/")


if __name__ == "__main__":
    main()

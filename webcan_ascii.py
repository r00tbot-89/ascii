import argparse
import os
import re
import select
import shutil
import subprocess
import sys
import time
import cv2
import numpy as np

try:
    from PIL import Image, ImageDraw, ImageFont
    PIL_DISPONIVEL = True
except ImportError:
    PIL_DISPONIVEL = False

try:
    import pyvirtualcam
    PYVIRTUALCAM_DISPONIVEL = True
except ImportError:
    PYVIRTUALCAM_DISPONIVEL = False

if os.name == "nt":
    import msvcrt
else:
    import termios
    import tty

# Paletas de caracteres (do mais escuro para o mais claro)
PALETAS = {
    "padrao": "@%#*+=-:. ",
    "denso": "$@B%8&WM#*oahkbdpqwmZO0QLCJUYXzcvunxrjft/\\|()1{}[]?-_+~<>i!lI;:,\"^`'. ",
    "blocos": "█▓▒░ ",
    "braille": None,  # Gerado dinamicamente via blocos 2x4 (U+2800..U+28FF)
}

# Mapeamento (linha_subpixel, coluna_subpixel) -> bit Braille
BRAILLE_BITS = {
    (0, 0): 0x01,
    (1, 0): 0x02,
    (2, 0): 0x04,
    (0, 1): 0x08,
    (1, 1): 0x10,
    (2, 1): 0x20,
    (3, 0): 0x40,
    (3, 1): 0x80,
}

CORES_NOMEADAS = {
    "verde": (0, 255, 70),
    "ciano": (0, 255, 255),
    "ambar": (255, 176, 0),
}

FONTES_MONO_LINUX = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansMono-Regular.ttf",
]


def _escapar_html(texto):
    return (
        texto.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def carregar_fonte_mono(tamanho=14):
    if not PIL_DISPONIVEL:
        return None
    for caminho in FONTES_MONO_LINUX:
        if os.path.exists(caminho):
            try:
                return ImageFont.truetype(caminho, tamanho)
            except OSError:
                continue
    return ImageFont.load_default()


def ler_tecla_nao_bloqueante(fd_stdin=None):
    if os.name == "nt":
        if msvcrt.kbhit():
            return msvcrt.getwch()
        return None

    if fd_stdin is None:
        return None
    pronto, _, _ = select.select([fd_stdin], [], [], 0)
    if pronto:
        return sys.stdin.read(1)
    return None


def ansi_para_html(arte_ansi, titulo="ASCII Art", fundo="#0d1117", cor_padrao="#e6edf3"):
    partes = arte_ansi.split("\033[38;2;")
    corpo_html = [_escapar_html(partes[0].replace("\033[0m", ""))]

    for bloco in partes[1:]:
        if "m" not in bloco:
            continue
        rgb_str, resto = bloco.split("m", 1)
        texto_limpo = resto.replace("\033[0m", "")
        try:
            r, g, b = [int(v) for v in rgb_str.split(";")]
            span = f'<span style="color:rgb({r},{g},{b})">{_escapar_html(texto_limpo)}</span>'
            corpo_html.append(span)
        except ValueError:
            corpo_html.append(_escapar_html(texto_limpo))

    html = f"""<!DOCTYPE html>
<html lang="pt">
<head>
<meta charset="utf-8">
<title>{_escapar_html(titulo)}</title>
<style>
  body {{
    background: {fundo};
    color: {cor_padrao};
    display: flex;
    justify-content: center;
    align-items: center;
    min-height: 100vh;
    margin: 0;
    padding: 24px;
    box-sizing: border-box;
  }}
  pre {{
    font-family: "Cascadia Code", "Fira Code", "Consolas", "Courier New", monospace;
    font-size: 12px;
    line-height: 1.0;
    letter-spacing: 0px;
    margin: 0;
    white-space: pre;
  }}
</style>
</head>
<body>
<pre>{"".join(corpo_html)}</pre>
</body>
</html>
"""
    return html


def salvar_arte_png(arte_ansi, caminho_saida, fundo=(13, 17, 23), cor_padrao=(230, 237, 243)):
    if not PIL_DISPONIVEL:
        raise RuntimeError("Instala o Pillow para exportar PNG: pip install pillow")

    linhas = arte_ansi.splitlines() or [""]
    fonte = carregar_fonte_mono(14)

    if hasattr(fonte, "getlength"):
        largura_char = max(1, int(round(fonte.getlength("M"))))
    else:
        bbox = fonte.getbbox("M")
        largura_char = max(1, bbox[2] - bbox[0])

    bbox_alt = fonte.getbbox("Mg")
    altura_char = max(1, (bbox_alt[3] - bbox_alt[1]) + 4)

    ansi_re = re.compile(r"\033\[[0-9;]*m")
    max_cols = max((len(ansi_re.sub("", l)) for l in linhas), default=1)
    max_cols = max(1, max_cols)

    margem = 16
    img_w = max_cols * largura_char + margem * 2
    img_h = len(linhas) * altura_char + margem * 2

    imagem = Image.new("RGB", (img_w, img_h), color=fundo)
    draw = ImageDraw.Draw(imagem)

    y = margem
    for linha in linhas:
        x = margem
        linha_limpa = linha.replace("\033[0m", "")

        matches = list(re.finditer(r"\033\[38;2;(\d+);(\d+);(\d+)m(.)", linha_limpa))

        if matches:
            for m in matches:
                r, g, b = int(m.group(1)), int(m.group(2)), int(m.group(3))
                char = m.group(4)
                draw.text((x, y), char, font=fonte, fill=(r, g, b))
                x += largura_char
        else:
            match_unico = re.match(r"^\033\[38;2;(\d+);(\d+);(\d+)m(.*)$", linha_limpa)
            if match_unico:
                r, g, b = int(match_unico.group(1)), int(match_unico.group(2)), int(match_unico.group(3))
                texto_puro = match_unico.group(4)
                draw.text((x, y), texto_puro, font=fonte, fill=(r, g, b))
            else:
                draw.text((x, y), linha_limpa, font=fonte, fill=cor_padrao)

        y += altura_char

    imagem.save(caminho_saida, format="PNG")


def renderizar_grade_para_rgb(
    array_chars,
    img_cor_celulas,
    largura_img=1280,
    altura_img=720,
    colorido=False,
    cor_unica=None,
    fundo=(13, 17, 23),
    cor_padrao=(230, 237, 243),
):
    if not PIL_DISPONIVEL:
        raise RuntimeError("Instala o Pillow para usar a câmera virtual: pip install pillow")

    linhas_totais, cols_totais = array_chars.shape
    imagem = Image.new("RGB", (largura_img, altura_img), color=fundo)
    draw = ImageDraw.Draw(imagem)

    # Ajusta o tamanho da fonte de acordo com a resolução alvo e a grade ASCII
    tam_fonte_estimado = max(6, int(min(largura_img / max(1, cols_totais * 0.62), altura_img / max(1, linhas_totais))))
    fonte = carregar_fonte_mono(tam_fonte_estimado)

    if hasattr(fonte, "getlength"):
        char_w = max(1.0, float(fonte.getlength("M")))
    else:
        bbox = fonte.getbbox("M")
        char_w = max(1.0, float(bbox[2] - bbox[0]))

    bbox_alt = fonte.getbbox("Mg")
    char_h = max(1.0, float(bbox_alt[3] - bbox_alt[1]))

    bloco_w = cols_totais * char_w
    bloco_h = linhas_totais * char_h
    offset_x = max(0, int((largura_img - bloco_w) / 2))
    offset_y = max(0, int((altura_img - bloco_h) / 2))

    rgb_fixo = parse_cor_hex(cor_unica)

    if colorido:
        rgb = cv2.cvtColor(img_cor_celulas, cv2.COLOR_BGR2RGB)
        for idx_y in range(linhas_totais):
            y = offset_y + int(idx_y * char_h)
            if y >= altura_img:
                break
            linha_chars = array_chars[idx_y]
            linha_cores = rgb[idx_y]
            for idx_x, ch in enumerate(linha_chars):
                if ch == " ":
                    continue
                x = offset_x + int(idx_x * char_w)
                if x >= largura_img:
                    break
                r, g, b = int(linha_cores[idx_x, 0]), int(linha_cores[idx_x, 1]), int(linha_cores[idx_x, 2])
                draw.text((x, y), ch, font=fonte, fill=(r, g, b))
    else:
        cor_texto = rgb_fixo if rgb_fixo is not None else cor_padrao
        for idx_y in range(linhas_totais):
            y = offset_y + int(idx_y * char_h)
            if y >= altura_img:
                break
            draw.text((offset_x, y), "".join(array_chars[idx_y]), font=fonte, fill=cor_texto)

    return np.array(imagem, dtype=np.uint8)


def exportar_arte(arte, caminho_saida):
    caminho_limpo = caminho_saida.strip()
    ext = os.path.splitext(caminho_limpo)[1].lower()

    if ext == ".html":
        with open(caminho_limpo, "w", encoding="utf-8") as f:
            f.write(ansi_para_html(arte))
    elif ext == ".png":
        salvar_arte_png(arte, caminho_limpo)
    else:
        with open(caminho_limpo, "w", encoding="utf-8") as f:
            f.write(arte)


def obter_dimensoes_ascii(frame, largura_arg, auto_tamanho):
    altura_orig, largura_orig, _ = frame.shape
    proporcao = altura_orig / largura_orig

    if auto_tamanho:
        colunas, linhas = shutil.get_terminal_size(fallback=(100, 30))
        max_linhas = max(1, linhas - 1)
        largura_por_colunas = max(1, colunas)
        largura_por_linhas = max(1, int(max_linhas / (proporcao * 0.5)))
        largura = min(largura_por_colunas, largura_por_linhas)
        nova_altura = max(1, int(largura * proporcao * 0.5))
        return largura, nova_altura

    largura = max(1, largura_arg)
    nova_altura = max(1, int(largura * proporcao * 0.5))
    return largura, nova_altura


def parse_cor_hex(cor_str):
    if not cor_str:
        return None
    chave = cor_str.strip().lower()
    if chave in CORES_NOMEADAS:
        return CORES_NOMEADAS[chave]
    hex_limpo = chave.lstrip("#")
    if len(hex_limpo) == 6:
        try:
            r = int(hex_limpo[0:2], 16)
            g = int(hex_limpo[2:4], 16)
            b = int(hex_limpo[4:6], 16)
            return (r, g, b)
        except ValueError:
            return None
    return None


def aplicar_filtros_frame(frame, brilho=0, contraste=1.0, bordas=False):
    processado = frame
    if brilho != 0 or contraste != 1.0:
        processado = cv2.convertScaleAbs(processado, alpha=contraste, beta=brilho)

    if bordas:
        cinza_bordas = cv2.cvtColor(processado, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(cinza_bordas, 60, 150)
        processado = cv2.cvtColor(edges, cv2.COLOR_GRAY2BGR)

    return processado


def gerar_matriz_braille(cinza_subpixels, largura, nova_altura, inverter=False):
    acesos = (cinza_subpixels < 128) if inverter else (cinza_subpixels >= 128)
    codigos = np.full((nova_altura, largura), 0x2800, dtype=np.int32)

    for (dy, dx), bit in BRAILLE_BITS.items():
        fatia = acesos[dy : nova_altura * 4 : 4, dx : largura * 2 : 2]
        codigos += np.where(fatia, bit, 0)

    return np.array([chr(c) for c in codigos.ravel()], dtype="<U1").reshape((nova_altura, largura))


def formatar_com_cor(array_chars, img_cor_celulas, colorido=False, cor_unica=None):
    rgb_fixo = parse_cor_hex(cor_unica)

    if colorido:
        rgb = cv2.cvtColor(img_cor_celulas, cv2.COLOR_BGR2RGB)
        r = rgb[:, :, 0]
        g = rgb[:, :, 1]
        b = rgb[:, :, 2]

        celulas = np.char.add(
            np.char.add(
                np.char.add("\033[38;2;", r.astype(str)),
                np.char.add(
                    np.char.add(";", g.astype(str)),
                    np.char.add(np.char.add(";", b.astype(str)), "m"),
                ),
            ),
            array_chars,
        )
        return "\n".join("".join(linha) for linha in celulas) + "\033[0m"

    if rgb_fixo is not None:
        r, g, b = rgb_fixo
        prefixo = f"\033[38;2;{r};{g};{b}m"
        linhas = [prefixo + "".join(linha) for linha in array_chars]
        return "\n".join(linhas) + "\033[0m"

    return "\n".join("".join(linha) for linha in array_chars)


def gerar_grade_ascii(
    frame,
    largura=100,
    paleta="padrao",
    inverter=False,
    auto_tamanho=False,
    brilho=0,
    contraste=1.0,
    bordas=False,
):
    largura, nova_altura = obter_dimensoes_ascii(frame, largura, auto_tamanho)
    frame_filtrado = aplicar_filtros_frame(frame, brilho, contraste, bordas)
    img_celulas = cv2.resize(frame_filtrado, (largura, nova_altura), interpolation=cv2.INTER_AREA)

    if paleta == "braille":
        sub_img = cv2.resize(
            frame_filtrado, (largura * 2, nova_altura * 4), interpolation=cv2.INTER_AREA
        )
        cinza_sub = cv2.cvtColor(sub_img, cv2.COLOR_BGR2GRAY)
        array_chars = gerar_matriz_braille(cinza_sub, largura, nova_altura, inverter=inverter)
    else:
        chars = PALETAS[paleta]
        if inverter:
            chars = chars[::-1]
        cinza = cv2.cvtColor(img_celulas, cv2.COLOR_BGR2GRAY)
        indices = np.clip((cinza.astype(np.float32) / 256.0) * len(chars), 0, len(chars) - 1).astype(
            np.int32
        )
        array_chars = np.array(list(chars))[indices]

    return array_chars, img_celulas


def frame_para_ascii(
    frame,
    largura=100,
    paleta="padrao",
    inverter=False,
    colorido=False,
    auto_tamanho=False,
    brilho=0,
    contraste=1.0,
    bordas=False,
    cor_unica=None,
):
    array_chars, img_celulas = gerar_grade_ascii(
        frame,
        largura=largura,
        paleta=paleta,
        inverter=inverter,
        auto_tamanho=auto_tamanho,
        brilho=brilho,
        contraste=contraste,
        bordas=bordas,
    )
    return formatar_com_cor(array_chars, img_celulas, colorido=colorido, cor_unica=cor_unica)


def resolver_fonte_entrada(entrada, indice_camera=None):
    if indice_camera is not None:
        return indice_camera, True

    texto = entrada.strip()
    baixa = texto.lower()

    if baixa == "webcam":
        return 0, True

    if baixa.startswith("webcam:"):
        try:
            return int(baixa.split(":", 1)[1]), True
        except ValueError:
            return 0, True

    if baixa.startswith(("http://", "https://")):
        if shutil.which("yt-dlp") is None:
            raise RuntimeError(
                "Para reproduzir URLs (como youtube), instala o 'yt-dlp' (pip install yt-dlp)."
            )
        comando = ["yt-dlp", "-f", "best[height<=480]/best", "-g", texto]
        proc = subprocess.run(comando, capture_output=True, text=True, check=True)
        url_stream = proc.stdout.strip().splitlines()[0]
        return url_stream, False

    return texto, False


def reabrir_captura(fonte, eh_webcam=False):
    if eh_webcam:
        if os.name == "posix" and sys.platform.startswith("linux"):
            cap = cv2.VideoCapture(int(fonte), cv2.CAP_V4L2)
        else:
            cap = cv2.VideoCapture(int(fonte))
    else:
        cap = cv2.VideoCapture(fonte)

    if not cap.isOpened():
        return None
    return cap


def parse_resolucao(res_str):
    try:
        partes = res_str.lower().split("x")
        return int(partes[0]), int(partes[1])
    except (ValueError, IndexError):
        raise argparse.ArgumentTypeError("Resolução inválida. Use o formato LARGURAxALTURA, ex: 1280x720")


def main():
    parser = argparse.ArgumentParser(
        description="Conversor de Vídeo, Imagem e Webcam para ASCII Art no Terminal e Câmera Virtual."
    )
    parser.add_argument(
        "entrada",
        nargs="?",
        default="webcam",
        help="Caminho do vídeo/imagem ou 'webcam' (padrão: webcam)",
    )
    parser.add_argument(
        "-l", "--largura", type=int, default=100, help="Largura em colunas (padrão: 100)"
    )
    parser.add_argument(
        "-a",
        "--auto",
        action="store_true",
        help="Ajusta automaticamente o tamanho ao terminal atual",
    )
    parser.add_argument(
        "-p",
        "--paleta",
        choices=PALETAS.keys(),
        default="padrao",
        help="Estilo dos caracteres: padrao, denso, blocos ou braille",
    )
    parser.add_argument(
        "-c", "--cor", action="store_true", help="Ativa cores reais (ANSI TrueColor)"
    )
    parser.add_argument(
        "-i",
        "--inverter",
        action="store_true",
        help="Inverte o brilho (útil para terminais com fundo branco)",
    )
    parser.add_argument(
        "-s", "--salvar", type=str, help="Salva o frame (ou primeiro frame) em um arquivo (.txt, .html ou .png)"
    )
    parser.add_argument(
        "--brilho", type=int, default=0, help="Ajusta o brilho (-100 a 100, padrão: 0)"
    )
    parser.add_argument(
        "--contraste",
        type=float,
        default=1.0,
        help="Ajusta o contraste (ex: 0.5 a 3.0, padrão: 1.0)",
    )
    parser.add_argument(
        "--cor-unica",
        type=str,
        default=None,
        help="Cor fixa em HEX (ex: #00ff00 para verde Matrix) ou 'verde', 'ciano', 'ambar'",
    )
    parser.add_argument(
        "--bordas",
        action="store_true",
        help="Aplica deteção de bordas (Canny) antes de converter para ASCII",
    )
    parser.add_argument(
        "--camera",
        type=int,
        default=None,
        help="Índice da câmara física (ex: 0, 1, 2) quando não usas caminho de ficheiro",
    )
    parser.add_argument(
        "--loop",
        action="store_true",
        help="Repete o vídeo ou GIF em loop quando terminar",
    )
    parser.add_argument(
        "--cam-virtual",
        action="store_true",
        help="Envia o vídeo ASCII para uma câmera virtual (v4l2loopback no Linux)",
    )
    parser.add_argument(
        "--cam-device",
        type=str,
        default="/dev/video10",
        help="Dispositivo da câmera virtual (padrão: /dev/video10)",
    )
    parser.add_argument(
        "--cam-res",
        type=parse_resolucao,
        default=(1280, 720),
        help="Resolução da câmera virtual LARGURAxALTURA (padrão: 1280x720)",
    )
    parser.add_argument(
        "--cam-fps",
        type=int,
        default=24,
        help="FPS da câmera virtual (padrão: 24)",
    )
    parser.add_argument(
        "--sem-terminal",
        action="store_true",
        help="Não desenha o ASCII no terminal (útil ao usar --cam-virtual para poupar CPU)",
    )

    args = parser.parse_args()

    if args.cam_virtual:
        if not PYVIRTUALCAM_DISPONIVEL:
            print("Erro: Instala o pyvirtualcam primeiro: pip install pyvirtualcam")
            return
        if not PIL_DISPONIVEL:
            print("Erro: Instala o Pillow primeiro: pip install pillow")
            return

    extensoes_img = (".jpg", ".jpeg", ".png", ".bmp", ".webp")
    if args.camera is None and args.entrada.lower().endswith(extensoes_img):
        img = cv2.imread(args.entrada)
        if img is None:
            print(f"Erro: Não foi possível abrir a imagem '{args.entrada}'.")
            return
        arte = frame_para_ascii(
            img,
            largura=args.largura,
            paleta=args.paleta,
            inverter=args.inverter,
            colorido=args.cor,
            auto_tamanho=args.auto,
            brilho=args.brilho,
            contraste=args.contraste,
            bordas=args.bordas,
            cor_unica=args.cor_unica,
        )
        print(arte)
        if args.salvar:
            exportar_arte(arte, args.salvar)
        return

    try:
        fonte, eh_webcam = resolver_fonte_entrada(args.entrada, args.camera)
    except Exception as exc:
        print(f"Erro ao resolver fonte '{args.entrada}': {exc}")
        return

    cap = reabrir_captura(fonte, eh_webcam=eh_webcam)
    if cap is None:
        print(f"Erro: Não foi possível abrir '{args.entrada}'.")
        return

    fps = cap.get(cv2.CAP_PROP_FPS)
    delay = (1 / fps) if fps and fps > 0 and not eh_webcam else 0
    eh_gif = isinstance(fonte, str) and fonte.lower().endswith(".gif")
    repetir = args.loop or eh_gif

    largura_atual = args.largura
    paleta_atual = args.paleta
    inverter_atual = args.inverter
    colorido_atual = args.cor
    bordas_atual = args.bordas
    brilho_atual = args.brilho
    contraste_atual = args.contraste
    pausado = False

    nomes_paletas = list(PALETAS.keys())
    idx_paleta = nomes_paletas.index(paleta_atual)

    fd_stdin = sys.stdin.fileno() if (os.name != "nt" and sys.stdin.isatty()) else None
    config_terminal_antiga = termios.tcgetattr(fd_stdin) if fd_stdin is not None else None

    if not args.sem_terminal:
        os.system("cls" if os.name == "nt" else "clear")
    else:
        print(f"Transmitindo para {args.cam_device} ({args.cam_res[0]}x{args.cam_res[1]} @ {args.cam_fps}fps). Ctrl+C ou 'q' para sair.")

    salvou = False
    ultimo_frame = None
    cam_virtual = None

    try:
        if args.cam_virtual:
            cam_w, cam_h = args.cam_res
            cam_virtual = pyvirtualcam.Camera(
                width=cam_w,
                height=cam_h,
                fps=args.cam_fps,
                device=args.cam_device,
            )

        if fd_stdin is not None:
            tty.setcbreak(fd_stdin)

        while True:
            inicio = time.time()

            if not pausado or ultimo_frame is None:
                ret, frame = cap.read()
                if not ret:
                    if repetir and not eh_webcam:
                        cap.release()
                        cap = reabrir_captura(fonte, eh_webcam=False)
                        if cap is None:
                            break
                        continue
                    break

                if eh_webcam:
                    frame = cv2.flip(frame, 1)
                ultimo_frame = frame
            else:
                frame = ultimo_frame

            tecla = ler_tecla_nao_bloqueante(fd_stdin)
            if tecla:
                t = tecla.lower()
                if t == "q":
                    break
                elif tecla == " ":
                    pausado = not pausado
                elif t == "c":
                    colorido_atual = not colorido_atual
                elif t == "i":
                    inverter_atual = not inverter_atual
                elif t == "b":
                    bordas_atual = not bordas_atual
                elif t == "p":
                    idx_paleta = (idx_paleta + 1) % len(nomes_paletas)
                    paleta_atual = nomes_paletas[idx_paleta]
                elif tecla in ("+", "="):
                    largura_atual = min(300, largura_atual + 5)
                elif tecla == "-":
                    largura_atual = max(20, largura_atual - 5)
                elif tecla == "]":
                    brilho_atual = min(100, brilho_atual + 10)
                elif tecla == "[":
                    brilho_atual = max(-100, brilho_atual - 10)
                elif tecla == ".":
                    contraste_atual = round(min(4.0, contraste_atual + 0.2), 1)
                elif tecla == ",":
                    contraste_atual = round(max(0.2, contraste_atual - 0.2), 1)
                elif t == "s":
                    arte_snap = frame_para_ascii(
                        frame,
                        largura=largura_atual,
                        paleta=paleta_atual,
                        inverter=inverter_atual,
                        colorido=colorido_atual,
                        auto_tamanho=args.auto,
                        brilho=brilho_atual,
                        contraste=contraste_atual,
                        bordas=bordas_atual,
                        cor_unica=args.cor_unica,
                    )
                    destino_snap = args.salvar or "snapshot.png"
                    exportar_arte(arte_snap, destino_snap)

            usar_auto = args.auto and not args.cam_virtual
            array_chars, img_celulas = gerar_grade_ascii(
                frame,
                largura=largura_atual,
                paleta=paleta_atual,
                inverter=inverter_atual,
                auto_tamanho=usar_auto,
                brilho=brilho_atual,
                contraste=contraste_atual,
                bordas=bordas_atual,
            )

            if cam_virtual is not None:
                cam_w, cam_h = args.cam_res
                fundo_cam = (245, 247, 250) if inverter_atual else (13, 17, 23)
                cor_padrao_cam = (20, 24, 31) if inverter_atual else (230, 237, 243)
                frame_vcam = renderizar_grade_para_rgb(
                    array_chars,
                    img_celulas,
                    largura_img=cam_w,
                    altura_img=cam_h,
                    colorido=colorido_atual,
                    cor_unica=args.cor_unica,
                    fundo=fundo_cam,
                    cor_padrao=cor_padrao_cam,
                )
                cam_virtual.send(frame_vcam)

            if not args.sem_terminal or (args.salvar and not salvou):
                ultima_arte = formatar_com_cor(
                    array_chars,
                    img_celulas,
                    colorido=colorido_atual,
                    cor_unica=args.cor_unica,
                )

                if not args.sem_terminal:
                    status_pausa = "PAUSADO" if pausado else "AO VIVO"
                    status_bordas = "on" if bordas_atual else "off"
                    barra = (
                        f"[{status_pausa} | esp:pausa | c:cor | p:{paleta_atual} | b:bordas({status_bordas}) "
                        f"| i:inv | +/-:larg({largura_atual}) | [/]:brilho({brilho_atual}) "
                        f"| ,/.:contr({contraste_atual}) | s:snap | q:sair]\033[0m"
                    )
                    print("\033[H" + ultima_arte + "\n" + barra, end="")

                if args.salvar and not salvou:
                    exportar_arte(ultima_arte, args.salvar)
                    salvou = True

            if cam_virtual is not None:
                cam_virtual.sleep_until_next_frame()
            elif delay > 0 and not pausado:
                tempo_gasto = time.time() - inicio
                if tempo_gasto < delay:
                    time.sleep(delay - tempo_gasto)
            elif pausado:
                time.sleep(0.03)

    except KeyboardInterrupt:
        pass
    finally:
        if cam_virtual is not None:
            cam_virtual.close()
        if fd_stdin is not None and config_terminal_antiga is not None:
            termios.tcsetattr(fd_stdin, termios.TCSADRAIN, config_terminal_antiga)
        cap.release()
        print("\033[0m")


if __name__ == "__main__":
    main()

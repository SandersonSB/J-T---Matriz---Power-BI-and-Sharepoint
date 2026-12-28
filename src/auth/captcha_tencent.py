"""Captcha Tencent (quebra-cabeça): mede peça/vazio e arrasta o slider uma vez."""

from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING, Callable

import cv2
import numpy as np
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

if TYPE_CHECKING:
    from src.core.logger import RunLogger


def _ler_imagem(path: Path, flags: int = cv2.IMREAD_COLOR):
    """Lê PNG sem cv2.imread.

    OpenCV 5 no Windows não abre caminho com acento (Área de Trabalho).
    """
    data = np.frombuffer(Path(path).read_bytes(), dtype=np.uint8)
    return cv2.imdecode(data, flags)


def _gravar_imagem(path: Path, img: np.ndarray) -> None:
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise RuntimeError(f"Falha ao gravar imagem {path.name}")
    Path(path).write_bytes(buf.tobytes())


class CaptchaTencent:
    """Completa a imagem: mede VAZIO e PEÇA e acerta num único arraste.

    Fluxo:
      1. Lê geometria real da tela (CSS + DPR)
      2. Mede PEÇA pelo DOM
      3. Mede VAZIO no print com JANELA = tamanho da peça
      4. Converte distância imagem → trilho do slider
      5. Arrasta de uma vez (sem pausa no meio)
      6. Se falhar: refresh → remede do zero
    """

    SELECTOR_SLIDER = ".tencent-captcha-dy__slider-block"
    SELECTOR_AREA = ".tencent-captcha-dy__image-area"
    SELECTOR_BG = ".tencent-captcha-dy__verify-bg-img, .tencent-captcha-dy__bg-img"
    SELECTOR_FG = ".tencent-captcha-dy__fg-item"
    SELECTOR_REFRESH = (
        'img[alt="刷新验证"], img[aria-label="刷新验证"], [title="刷新验证"], '
        'img[alt*="刷新"], [title*="刷新"], '
        'img[alt="Tentar outro captcha"], img[title="Tentar outro captcha"], '
        'img[aria-label="Tentar outro captcha"], '
        'img[alt*="outro captcha" i], img[title*="outro captcha" i], '
        'img[alt*="Tentar" i], [aria-label*="refresh" i]'
    )
    SELECTOR_POPUP = "#tcaptcha_transform_dy, .tencent-captcha-dy__content"

    def __init__(
        self,
        driver: WebDriver,
        *,
        logger: RunLogger | None = None,
        debug_dir: Path | str | None = None,
        max_tentativas: int = 3,
        log_fn: Callable[..., None] | None = None,
        ajuste_px: int = 0,
    ) -> None:
        self.driver = driver
        self.logger = logger
        self.max_tentativas = max_tentativas
        self.ajuste_px = ajuste_px
        self.debug_dir = Path(debug_dir) if debug_dir else Path("logs") / "captcha"
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        self._log_fn = log_fn

    def _log(self, step: str, status: str, message: str = "", **extra) -> None:
        if self._log_fn:
            self._log_fn(step, status, message, **extra)
            return
        if self.logger:
            self.logger.log(
                report="captcha_tencent",
                step=step,
                status=status,
                message=message,
                extra=extra or None,
            )
            return
        print(f"[CaptchaTencent] {step}={status} {message}".strip())

    def esta_visivel(self) -> bool:
        for selector in (self.SELECTOR_SLIDER, self.SELECTOR_POPUP, self.SELECTOR_REFRESH):
            for el in self.driver.find_elements(By.CSS_SELECTOR, selector):
                try:
                    if el.is_displayed():
                        return True
                except Exception:  # noqa: BLE001
                    continue
        return False

    def _aguardar_carregamento(self, timeout_s: float = 15.0) -> None:
        fim = time.time() + timeout_s
        while time.time() < fim:
            bgs = self.driver.find_elements(By.CSS_SELECTOR, self.SELECTOR_BG)
            fgs = self.driver.find_elements(By.CSS_SELECTOR, self.SELECTOR_FG)
            sliders = self.driver.find_elements(By.CSS_SELECTOR, self.SELECTOR_SLIDER)
            if (
                bgs
                and fgs
                and sliders
                and bgs[0].is_displayed()
                and bgs[0].size.get("width", 0) > 80
            ):
                time.sleep(1.0)
                return
            time.sleep(0.2)
        raise TimeoutError("Captcha Tencent não carregou a tempo")

    def _area(self):
        return self.driver.find_element(By.CSS_SELECTOR, self.SELECTOR_AREA)

    def _fg(self):
        return self.driver.find_element(By.CSS_SELECTOR, self.SELECTOR_FG)

    def _bg(self):
        return self.driver.find_element(By.CSS_SELECTOR, self.SELECTOR_BG)

    def _geometria(self) -> dict:
        """Posições reais na tela (CSS + DPR), tudo relativo à área da imagem."""
        geo = self.driver.execute_script(
            """
            const q = (s) => document.querySelector(s);
            const area = q(arguments[0]);
            const fg = q(arguments[1]);
            const bg = q(arguments[2]) || q(arguments[3]);
            const slider = q(arguments[4]);
            const groove = q('.tencent-captcha-dy__slider-groove')
              || q('.tencent-captcha-dy__verify-slider-area');
            if (!area || !fg || !bg || !slider) {
              return null;
            }
            const ar = area.getBoundingClientRect();
            const fr = fg.getBoundingClientRect();
            const br = bg.getBoundingClientRect();
            const sr = slider.getBoundingClientRect();
            const gr = groove ? groove.getBoundingClientRect() : null;
            return {
              dpr: window.devicePixelRatio || 1,
              area_w: ar.width,
              area_h: ar.height,
              peca: {
                x0: fr.left - ar.left,
                y0: fr.top - ar.top,
                w: fr.width,
                h: fr.height,
              },
              bg: {
                x0: br.left - ar.left,
                y0: br.top - ar.top,
                w: br.width,
                h: br.height,
              },
              slider_w: sr.width,
              trilho_w: gr ? gr.width : null,
            };
            """,
            self.SELECTOR_AREA,
            self.SELECTOR_FG,
            ".tencent-captcha-dy__verify-bg-img",
            ".tencent-captcha-dy__bg-img",
            self.SELECTOR_SLIDER,
        )
        if not geo:
            raise RuntimeError("Não consegui ler a geometria do captcha na tela")
        return geo

    def _peca_horizontal_css(self) -> tuple[float, float, float]:
        geo = self._geometria()
        p = geo["peca"]
        return float(p["x0"]), float(p["x0"]) + float(p["w"]), float(p["w"])

    @staticmethod
    def _mascara_formato_peca(piece_gray: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Extrai máscara do formato da peça (interior) + bordas Canny."""
        ph, pw = piece_gray.shape[:2]
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        edges = cv2.Canny(piece_gray, 40, 120)
        edges = cv2.dilate(edges, kernel, iterations=1)
        flood = edges.copy()
        ff_mask = np.zeros((ph + 2, pw + 2), np.uint8)
        for pt in ((0, 0), (pw - 1, 0), (0, ph - 1), (pw - 1, ph - 1)):
            cv2.floodFill(flood, ff_mask, pt, 255)
        interior = (flood != 255).astype(np.uint8) * 255
        interior = cv2.morphologyEx(interior, cv2.MORPH_CLOSE, kernel, iterations=2)
        if int(np.count_nonzero(interior)) < 80:
            interior = np.zeros_like(piece_gray, dtype=np.uint8)
            interior[2 : ph - 2, 2 : pw - 2] = 255
        return interior, edges

    def _medir_vazio_no_fundo(
        self,
        tag: str,
        *,
        peca_w_css: float,
        peca_h_css: float,
        peca_x0_css: float,
        peca_x1_css: float,
        peca_y0_css: float,
        area_w_css: float,
    ) -> tuple[float, float, float]:
        """Acha o buraco pelo FORMATO da peça (máscara), não pela mancha mais escura."""
        area = self._area()
        path = self.debug_dir / f"bg_{tag}.png"
        area.screenshot(str(path))
        img = _ler_imagem(path)
        if img is None:
            raise RuntimeError("Falha ao capturar área do captcha")

        fg_path = self.debug_dir / f"peca_{tag}.png"
        try:
            self._fg().screenshot(str(fg_path))
        except Exception:  # noqa: BLE001
            fg_path = None

        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape
        css_w = float(area_w_css) or float(area.size["width"]) or 1.0
        escala = css_w / float(w)
        dpr = float(w) / css_w

        pw = max(24, int(round(peca_w_css / escala)))
        ph = max(24, int(round(peca_h_css / escala)))
        px0 = int(round(peca_x0_css / escala))
        py0 = int(round(peca_y0_css / escala))
        px0 = max(0, min(px0, w - pw))
        py0 = max(0, min(py0, h - ph))

        piece_gray = None
        mask = None
        piece_edges = None
        if fg_path and Path(fg_path).exists():
            fg_img = _ler_imagem(fg_path, cv2.IMREAD_UNCHANGED)
            if fg_img is not None:
                if fg_img.ndim == 3 and fg_img.shape[2] == 4:
                    alpha = fg_img[:, :, 3]
                    bgr = fg_img[:, :, :3]
                    piece_gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
                    if int(np.count_nonzero(alpha > 20)) > 80:
                        mask = cv2.resize(alpha, (pw, ph), interpolation=cv2.INTER_AREA)
                        mask = (mask > 20).astype(np.uint8) * 255
                        piece_gray = cv2.resize(
                            piece_gray, (pw, ph), interpolation=cv2.INTER_AREA
                        )
                        piece_edges = cv2.Canny(piece_gray, 40, 120)
                    else:
                        piece_gray = cv2.resize(
                            piece_gray, (pw, ph), interpolation=cv2.INTER_AREA
                        )
                        mask, piece_edges = self._mascara_formato_peca(piece_gray)
                else:
                    piece_gray = cv2.cvtColor(fg_img, cv2.COLOR_BGR2GRAY)
                    piece_gray = cv2.resize(
                        piece_gray, (pw, ph), interpolation=cv2.INTER_AREA
                    )
                    mask, piece_edges = self._mascara_formato_peca(piece_gray)

        if piece_gray is None or mask is None or piece_edges is None:
            piece_gray = gray[py0 : py0 + ph, px0 : px0 + pw].copy()
            mask, piece_edges = self._mascara_formato_peca(piece_gray)

        _gravar_imagem(self.debug_dir / f"mask_{tag}.png", mask)
        bin_mask = mask > 127
        if int(np.count_nonzero(bin_mask)) < 80:
            raise RuntimeError("Máscara da peça ficou vazia")

        x_ini = min(w - pw - 1, max(px0 + pw + 8, int(w * 0.12)))
        y_lo = max(0, py0 - 12)
        y_hi = min(h - ph, py0 + 12)
        full_edges = cv2.Canny(gray, 40, 120)

        best = None  # score, x, y, mean_in, contrast, corr
        for y in range(y_lo, y_hi + 1):
            for x in range(x_ini, w - pw):
                roi = gray[y : y + ph, x : x + pw].astype(np.float32)
                inside = roi[bin_mask]
                outside = roi[~bin_mask]
                mean_in = float(inside.mean())
                mean_out = float(outside.mean()) if outside.size else mean_in
                contrast = mean_out - mean_in  # buraco: dentro mais escuro
                if contrast < 4 and mean_in > 150:
                    continue
                re = full_edges[y : y + ph, x : x + pw]
                corr = float(np.sum((re > 0) & (piece_edges > 0))) / (
                    float(np.sum(piece_edges > 0)) + 1.0
                )
                score = contrast * 2.5 + (180.0 - mean_in) * 0.45 + corr * 90.0
                if best is None or score > best[0]:
                    best = (score, x, y, mean_in, contrast, corr)

        if best is None:
            best_fb = None
            for y in range(y_lo, y_hi + 1):
                for x in range(x_ini, w - pw):
                    mean = float(gray[y : y + ph, x : x + pw].mean())
                    if best_fb is None or mean < best_fb[0]:
                        best_fb = (mean, x, y)
            if best_fb is None:
                raise RuntimeError("Não achei o buraco da peça")
            best = (0.0, best_fb[1], best_fb[2], best_fb[0], 0.0, 0.0)

        x0_shot, y0 = best[1], best[2]
        x1_shot, y1 = x0_shot + pw, y0 + ph

        annotated = img.copy()
        cv2.rectangle(annotated, (px0, py0), (px0 + pw, py0 + ph), (0, 255, 0), 2)
        cv2.rectangle(annotated, (x0_shot, y0), (x1_shot, y1), (0, 0, 255), 2)
        cv2.putText(
            annotated,
            f"VAZIO {x0_shot}-{x1_shot} dpr={dpr:.2f}",
            (max(0, x0_shot - 4), max(15, y0 - 6)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.4,
            (0, 0, 255),
            1,
        )
        _gravar_imagem(self.debug_dir / f"vazio_{tag}.png", annotated)

        x0_css = x0_shot * escala
        x1_css = x1_shot * escala
        self._log(
            "vazio",
            "ok",
            f"vazio início={x0_css:.1f} fim={x1_css:.1f} | formato da peça | "
            f"contraste={best[4]:.1f} corr={best[5]:.2f}",
        )
        return x0_css, x1_css, x1_css - x0_css

    def _distancia_no_trilho(self, dist_imagem_css: float, geo: dict) -> int:
        peca_w = float(geo["peca"]["w"])
        bg_w = float(geo["bg"]["w"])
        max_img = max(1.0, bg_w - peca_w)
        trilho_w = geo.get("trilho_w")
        slider_w = float(geo.get("slider_w") or 0)
        if trilho_w and slider_w > 0:
            max_trilho = max(1.0, float(trilho_w) - slider_w)
            dist = dist_imagem_css * (max_trilho / max_img)
            ratio = max_trilho / max_img
        else:
            dist = dist_imagem_css
            ratio = 1.0
        dist += float(self.ajuste_px)
        self._log(
            "escala_trilho",
            "ok",
            f"img={dist_imagem_css:.1f}px → trilho={dist:.1f}px (ratio={ratio:.4f})",
        )
        return int(round(dist))

    def _salvar_medida_completa(
        self,
        tag: str,
        peca_x0: float,
        peca_x1: float,
        vazio_x0: float,
        vazio_x1: float,
    ) -> None:
        path = self.debug_dir / f"medida_{tag}.png"
        try:
            self._area().screenshot(str(path))
            img = _ler_imagem(path)
            if img is None:
                return
            h, w = img.shape[:2]
            area_w = float(self._area().size["width"]) or 1.0
            s = w / area_w

            def sx(v: float) -> int:
                return int(round(v * s))

            y_mid = h // 2
            cv2.rectangle(
                img, (sx(peca_x0), y_mid - 30), (sx(peca_x1), y_mid + 30), (0, 255, 0), 2
            )
            cv2.rectangle(
                img, (sx(vazio_x0), y_mid - 30), (sx(vazio_x1), y_mid + 30), (0, 0, 255), 2
            )
            _gravar_imagem(path, img)
        except Exception:  # noqa: BLE001
            pass

    def _avaliar_progresso(
        self, peca_x0: float, vazio_x0: float, vazio_x1: float
    ) -> tuple[str, float]:
        erro = peca_x0 - vazio_x0
        abs_erro = abs(erro)
        if abs_erro <= 4:
            status = "NO_ALVO"
        elif abs_erro <= 18:
            status = "MUITO_PERTO"
        elif abs_erro <= 40:
            status = "PERTO"
        elif erro > 0:
            status = "PASSOU"
        else:
            status = "LONGE"
        if vazio_x0 <= peca_x0 <= vazio_x1 and abs_erro <= 12:
            status = "ENCAIXANDO"
        return status, erro

    def _arrastar_slider(self, distancia: int) -> None:
        if distancia == 0:
            return
        slider = self.driver.find_element(By.CSS_SELECTOR, self.SELECTOR_SLIDER)
        trilhos = self.driver.find_elements(
            By.CSS_SELECTOR,
            ".tencent-captcha-dy__slider-groove, .tencent-captcha-dy__verify-slider-area",
        )
        if trilhos:
            max_move = max(20, trilhos[0].size["width"] - slider.size["width"] - 2)
            if distancia > 0:
                distancia = min(distancia, max_move)
            else:
                distancia = max(distancia, -max_move)

        self._log("arrastar", "running", f"Arrastar {distancia}px de uma vez (sem parar)")

        sentido = 1 if distancia >= 0 else -1
        total = abs(int(distancia))
        sub = max(10, min(28, total // 6 or 1))

        actions = ActionChains(self.driver)
        actions.click_and_hold(slider).pause(0.12)
        movido = 0
        for i in range(sub):
            t = (i + 1) / sub
            alvo = int(total * (1 - (1 - t) ** 3))
            delta = (alvo - movido) * sentido
            if delta:
                actions.move_by_offset(delta, 0)
                actions.pause(0.006)
                movido = alvo
        resto = (total - movido) * sentido
        if resto:
            actions.move_by_offset(resto, 0)
        actions.pause(0.1).release().perform()
        time.sleep(0.8)

    def _sucesso(self) -> bool:
        time.sleep(0.5)
        if "/login" not in self.driver.current_url:
            return True
        if not self.esta_visivel():
            return True
        for el in self.driver.find_elements(
            By.CSS_SELECTOR, ".tencent-captcha-dy__verify-status-img--success"
        ):
            try:
                if el.is_displayed():
                    return True
            except Exception:  # noqa: BLE001
                pass
        for el in self.driver.find_elements(By.CSS_SELECTOR, self.SELECTOR_SLIDER):
            cls = (el.get_attribute("class") or "").lower()
            if "fail" in cls or "error" in cls:
                return False
        return not self.esta_visivel()

    def _clicar_refresh(self) -> None:
        self._log("refresh", "running", "Nova imagem (刷新验证)")
        for botao in self.driver.find_elements(By.CSS_SELECTOR, self.SELECTOR_REFRESH):
            try:
                if botao.is_displayed():
                    botao.click()
                    time.sleep(1.8)
                    return
            except Exception:  # noqa: BLE001
                continue
        raise RuntimeError("Botão refresh do captcha não encontrado")

    def _resolver_uma_vez(self, tag: str) -> bool:
        self._log("imagem", "ok", f"Nova medição precisa para imagem atual ({tag})")
        geo = self._geometria()
        peca = geo["peca"]
        peca_x0 = float(peca["x0"])
        peca_w = float(peca["w"])
        peca_h = float(peca["h"])
        peca_x1 = peca_x0 + peca_w
        self._log(
            "peca",
            "ok",
            f"peça início={peca_x0:.1f} fim={peca_x1:.1f} ({peca_w:.0f}x{peca_h:.0f}) | dpr={geo['dpr']}",
        )

        vazio_x0, vazio_x1, vazio_w = self._medir_vazio_no_fundo(
            tag,
            peca_w_css=peca_w,
            peca_h_css=peca_h,
            peca_x0_css=peca_x0,
            peca_x1_css=peca_x1,
            peca_y0_css=float(peca["y0"]),
            area_w_css=float(geo["area_w"]),
        )

        dist_img = vazio_x0 - peca_x0
        distancia = self._distancia_no_trilho(dist_img, geo)
        self._salvar_medida_completa(tag, peca_x0, peca_x1, vazio_x0, vazio_x1)
        status0, erro0 = self._avaliar_progresso(peca_x0, vazio_x0, vazio_x1)
        self._log(
            "calculo",
            "ok",
            f"img {dist_img:.1f}px → arraste {distancia}px | "
            f"vazio_w={vazio_w:.1f} peca_w={peca_w:.1f} | {status0}",
        )

        if abs(distancia) < 2:
            return self._sucesso()

        self._arrastar_slider(distancia)
        ok = self._sucesso()
        try:
            self._area().screenshot(str(self.debug_dir / f"{tag}_depois.png"))
            peca_f0, peca_f1, _ = self._peca_horizontal_css()
            status_f, erro_f = self._avaliar_progresso(peca_f0, vazio_x0, vazio_x1)
            self._salvar_medida_completa(f"{tag}_depois", peca_f0, peca_f1, vazio_x0, vazio_x1)
            self._log(
                "final",
                "ok" if ok else "error",
                f"Após arraste: status={status_f} erro={erro_f:.1f}px "
                f"peça={peca_f0:.1f} alvo={vazio_x0:.1f}",
            )
        except Exception:  # noqa: BLE001
            pass
        return ok

    def tentar_resolver(self) -> bool:
        self._aguardar_carregamento()

        for tentativa in range(1, self.max_tentativas + 1):
            self._log(
                "tentativa",
                "running",
                f"Tentativa {tentativa}/{self.max_tentativas}: medir preciso → arrastar 1x",
            )
            try:
                if self._resolver_uma_vez(tag=f"t{tentativa}"):
                    self._log("tentativa", "ok", f"Peça encaixada na tentativa {tentativa}")
                    return True
                self._log("tentativa", "error", f"Tentativa {tentativa} não encaixou")
            except Exception as exc:  # noqa: BLE001
                self._log("tentativa", "error", f"Erro na tentativa {tentativa}: {exc}")

            if "过于频繁" in (self.driver.page_source or ""):
                self._log("rate_limit", "waiting", "Site pediu espera — 8s")
                time.sleep(8)

            if tentativa < self.max_tentativas:
                try:
                    time.sleep(2.5)
                    self._log("refresh", "ok", "Refresh: nova imagem e recálculo do zero")
                    self._clicar_refresh()
                    self._aguardar_carregamento()
                except Exception as exc:  # noqa: BLE001
                    self._log("refresh", "error", str(exc))
                    break
        return False

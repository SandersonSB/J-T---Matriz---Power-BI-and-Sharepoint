from __future__ import annotations

import os
import socket
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING

from dotenv import load_dotenv
from selenium import webdriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager

if TYPE_CHECKING:
    from src.core.logger import RunLogger


class LoginJms:
    """Login no JMS Brasil com ChromeDriver.

    Fluxo:
      1. Abre o driver do Chrome
      2. Acessa a tela de login
      3. Digita usuário (código do funcionário)
      4. Digita senha
      5. Clica em 登录 (Login)
      6. Confirma que saiu da tela de login
    """

    LOGIN_URL = "https://jmsbr.jtjms-br.com/login"

    # Site alterou placeholder CN → PT; mantemos os dois.
    SELECTOR_USUARIO = (
        'input[placeholder="请输入员工编号"], '
        'input[placeholder*="identificação do funcionário"], '
        'input[placeholder*="identificacao do funcionario"], '
        'input[placeholder*="funcionário"], '
        'input[placeholder*="funcionario"]'
    )
    SELECTOR_SENHA = (
        'input[placeholder="请输密码"], '
        'input[placeholder="Digite senha"], '
        'input[placeholder*="senha"], '
        'input[type="password"]'
    )
    # lg-btn / login-btn / primary / texto Entrar
    SELECTOR_BOTAO_LOGIN = (
        "button.login-btn, button.lg-btn, button.el-button--primary, "
        "button[type='submit']"
    )

    SUCCESS_URL = "https://jmsbr.jtjms-br.com/index"

    def __init__(
        self,
        *,
        usuario: str | None = None,
        senha: str | None = None,
        headless: bool | None = None,
        chrome_real: bool | None = None,
        timeout_s: int = 60,
        logger: RunLogger | None = None,
        env_path: Path | str | None = None,
    ) -> None:
        # override=True: .env do projeto vence variáveis velhas do shell (ex.: SLA_FILTRO_IDS)
        load_dotenv(dotenv_path=env_path, override=True)

        self.usuario = usuario or os.getenv("JMS_USUARIO", "").strip()
        self.senha = senha or os.getenv("JMS_SENHA", "").strip()
        if headless is None:
            headless = os.getenv("JMS_HEADLESS", "false").lower() in {
                "1",
                "true",
                "yes",
                "sim",
            }
        self.headless = headless
        if chrome_real is None:
            chrome_real = os.getenv("JMS_CHROME_REAL", "true").lower() in {
                "1",
                "true",
                "yes",
                "sim",
            }
        self.chrome_real = bool(chrome_real)
        self.chrome_debugger = os.getenv("JMS_CHROME_DEBUGGER", "127.0.0.1:9222").strip()
        self.timeout_s = timeout_s
        self.logger = logger
        self.driver: WebDriver | None = None
        self._chrome_externo = False
        self._lancamos_chrome = False
        self._perfil_chrome_debug = (
            Path(__file__).resolve().parents[2] / "data" / "chrome_debug_attach"
        )
        try:
            self.captcha_tentativas = max(
                1, int(os.getenv("JMS_CAPTCHA_TENTATIVAS", "3") or "3")
            )
        except ValueError:
            self.captcha_tentativas = 3
        try:
            self.captcha_ajuste_px = int(os.getenv("JMS_CAPTCHA_AJUSTE_PX", "0") or "0")
        except ValueError:
            self.captcha_ajuste_px = 0
        self._captcha_auto_tentado = False

    @property
    def page(self) -> WebDriver:
        """Compatível com BaseReport.set_sessao (usa o driver como sessão)."""
        return self.obter_driver()

    def obter_driver(self) -> WebDriver:
        if self.driver is None:
            raise RuntimeError("Driver ainda não foi aberto. Chame entrar() primeiro.")
        return self.driver

    def _log(self, step: str, status: str, message: str = "", **extra) -> None:
        if self.logger is None:
            print(f"[LoginJms] {step}={status} {message}".strip())
            return
        self.logger.log(
            report="login_jms",
            step=step,
            status=status,
            message=message,
            extra=extra or None,
        )

    def _wait(self) -> WebDriverWait:
        return WebDriverWait(self.obter_driver(), self.timeout_s)

    def _validar_credenciais(self) -> None:
        if not self.usuario or not self.senha:
            raise ValueError(
                "Credenciais JMS ausentes. Defina JMS_USUARIO e JMS_SENHA no arquivo .env"
            )

    def abrir_driver(self) -> WebDriver:
        """Abre/conecta Chrome e garante tela útil (login ou sessão)."""
        if self.chrome_real:
            return self._abrir_chrome_real()
        return self._abrir_chrome_selenium()

    @staticmethod
    def _caminho_chrome() -> Path | None:
        candidatos = [
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
            / "Google"
            / "Chrome"
            / "Application"
            / "chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
            / "Google"
            / "Chrome"
            / "Application"
            / "chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", ""))
            / "Google"
            / "Chrome"
            / "Application"
            / "chrome.exe",
        ]
        for c in candidatos:
            if c.is_file():
                return c
        return None

    def _porta_debugger(self) -> int:
        try:
            return int(self.chrome_debugger.rsplit(":", 1)[-1])
        except ValueError:
            return 9222

    def _debugger_ativo(self) -> bool:
        porta = self._porta_debugger()
        try:
            with socket.create_connection(("127.0.0.1", porta), timeout=0.3):
                return True
        except OSError:
            return False

    def _preparar_chrome_da_barra(self) -> None:
        """Abre chrome.exe real com porta 9222 (perfil data/chrome_debug_attach)."""
        chrome = self._caminho_chrome()
        if chrome is None:
            raise RuntimeError("Não achei o chrome.exe do seu PC.")

        porta = self._porta_debugger()
        if self._debugger_ativo():
            self._log("abrir_driver", "ok", f"Porta {porta} já estava aberta")
            return

        perfil = self._perfil_chrome_debug
        perfil.mkdir(parents=True, exist_ok=True)
        self._log(
            "abrir_driver",
            "running",
            f"Abrindo chrome.exe real com depuracao :{porta} (perfil do projeto)…",
        )

        args = [
            str(chrome),
            f"--remote-debugging-port={porta}",
            "--remote-allow-origins=*",
            f"--user-data-dir={perfil}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-popup-blocking",
            "--start-maximized",
        ]
        subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=str(perfil),
        )
        self._lancamos_chrome = True

        for i in range(40):  # ~10s
            if self._debugger_ativo():
                self._log(
                    "abrir_driver",
                    "ok",
                    f"Depuracao ok (:{porta}) em {i * 0.25:.1f}s",
                )
                time.sleep(0.8)
                return
            time.sleep(0.25)

        raise RuntimeError(
            f"Não consegui ativar a porta {porta} no chrome.exe.\n"
            "Feche janelas extras do Chrome abertas pelo script e tente de novo."
        )

    def _conectar_debugger(self) -> WebDriver:
        options = Options()
        options.add_experimental_option("debuggerAddress", self.chrome_debugger)
        service = Service(ChromeDriverManager().install())
        return webdriver.Chrome(service=service, options=options)

    def _garantir_tela_util(self) -> None:
        assert self.driver is not None
        self.driver.set_page_load_timeout(self.timeout_s)
        # Evita script timeout longo/travado em telas Element UI lentas
        try:
            self.driver.set_script_timeout(max(30, int(self.timeout_s)))
        except Exception:  # noqa: BLE001
            pass
        url = (self.driver.current_url or "").lower()
        if "/login" in url or "jtjms" not in url:
            self._log("abrir_pagina", "running", f"Acessando {self.LOGIN_URL}")
            self.driver.get(self.LOGIN_URL)
            try:
                self._wait().until(
                    EC.visibility_of_element_located(
                        (By.CSS_SELECTOR, self.SELECTOR_USUARIO)
                    )
                )
            except Exception:  # noqa: BLE001
                pass
            self._tratar_dialogos()
        self._log("abrir_driver", "ok", f"URL={self.driver.current_url}")

    def _abrir_chrome_real(self) -> WebDriver:
        """Conecta no Chrome real (sem faixa de automação)."""
        self._log(
            "abrir_driver",
            "running",
            f"Conectando no Chrome real em {self.chrome_debugger}",
        )

        if not self._debugger_ativo():
            self._preparar_chrome_da_barra()

        ultimo_erro: Exception | None = None
        for tentativa in range(1, 4):
            try:
                self.driver = self._conectar_debugger()
                self._chrome_externo = True
                ultimo_erro = None
                break
            except Exception as exc:  # noqa: BLE001
                ultimo_erro = exc
                self._log(
                    "abrir_driver",
                    "error",
                    f"Falha ao conectar (tentativa {tentativa}/3): {exc}",
                )
                if tentativa < 3:
                    if not self._debugger_ativo():
                        self._preparar_chrome_da_barra()
                    else:
                        time.sleep(1.5)

        if self.driver is None:
            raise RuntimeError(
                "Chrome abriu, mas o script não conseguiu conectar na porta 9222.\n"
                "Feche o Chrome, rode abrir_chrome_real.bat e rode o main.py de novo.\n"
                f"Detalhe: {ultimo_erro}"
            ) from ultimo_erro

        self._garantir_tela_util()
        return self.driver

    def _abrir_chrome_selenium(self) -> WebDriver:
        """Fallback: Chrome controlado pelo Selenium (mostra automação)."""
        self._log("abrir_driver", "running", "Abrindo ChromeDriver próprio")
        options = Options()
        options.add_argument("--start-maximized")
        options.add_argument("--disable-notifications")
        options.add_argument("--lang=pt-BR")
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option("useAutomationExtension", False)
        if self.headless:
            options.add_argument("--headless=new")
            options.add_argument("--window-size=1920,1080")
        service = Service(ChromeDriverManager().install())
        self.driver = webdriver.Chrome(service=service, options=options)
        self._chrome_externo = False
        try:
            self.driver.execute_cdp_cmd(
                "Page.addScriptToEvaluateOnNewDocument",
                {
                    "source": (
                        "Object.defineProperty(navigator, 'webdriver', "
                        "{ get: () => undefined });"
                    )
                },
            )
        except Exception:  # noqa: BLE001
            pass
        self._garantir_tela_util()
        return self.driver

    def _afastar_captcha_para_digitar(self) -> None:
        """O quebra-cabeça cobre a senha e o clique não chega no campo."""
        if not self._tem_captcha():
            return
        self._log(
            "captcha",
            "running",
            "Captcha cobrindo o formulário — fechando para digitar usuário e senha",
        )
        driver = self.obter_driver()
        driver.execute_script(
            """
            const popup = document.querySelector(
              '#tcaptcha_transform_dy, .tencent-captcha-dy__content, .tencent-captcha-dy__wrapper'
            );
            const raiz = popup || document;
            const btn = raiz.querySelector(
              '[class*="close"], [aria-label*="fechar" i], [aria-label*="close" i], [title*="关闭"]'
            );
            if (btn) btn.click();
            """
        )
        time.sleep(0.4)
        if self._tem_captcha():
            from selenium.webdriver.common.keys import Keys

            try:
                driver.switch_to.active_element.send_keys(Keys.ESCAPE)
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.3)

    def _campo_visivel(self, selector: str):
        driver = self.obter_driver()
        fim = time.time() + min(self.timeout_s, 20)
        while time.time() < fim:
            for el in driver.find_elements(By.CSS_SELECTOR, selector):
                try:
                    if el.is_displayed() and el.is_enabled():
                        return el
                except Exception:  # noqa: BLE001
                    continue
            time.sleep(0.2)
        raise TimeoutException(f"Campo não visível: {selector}")

    def _definir_valor_vue(self, campo, valor: str) -> None:
        self.obter_driver().execute_script(
            """
            const el = arguments[0];
            const value = arguments[1];
            el.removeAttribute('readonly');
            el.focus();
            const proto = window.HTMLInputElement.prototype;
            const descriptor = Object.getOwnPropertyDescriptor(proto, 'value');
            if (descriptor && descriptor.set) {
              descriptor.set.call(el, value);
            } else {
              el.value = value;
            }
            el.dispatchEvent(new InputEvent('input', { bubbles: true, data: value }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
            el.dispatchEvent(new KeyboardEvent('keyup', { bubbles: true }));
            """,
            campo,
            valor,
        )

    def _preencher_campo(self, selector: str, valor: str) -> None:
        """Preenche input do Element UI/Vue mesmo com o captcha por cima."""
        from selenium.webdriver.common.action_chains import ActionChains
        from selenium.webdriver.common.keys import Keys

        self._afastar_captcha_para_digitar()
        driver = self.obter_driver()
        campo = self._campo_visivel(selector)
        driver.execute_script(
            "arguments[0].scrollIntoView({block: 'center'}); arguments[0].focus();",
            campo,
        )
        try:
            ActionChains(driver).move_to_element(campo).click().perform()
            campo.send_keys(Keys.CONTROL, "a")
            campo.send_keys(Keys.BACKSPACE)
            for char in valor:
                campo.send_keys(char)
                time.sleep(0.02)
        except Exception:  # noqa: BLE001
            pass

        self._definir_valor_vue(campo, valor)
        atual = campo.get_attribute("value") or ""
        if len(atual) != len(valor):
            self._definir_valor_vue(campo, valor)
            atual = campo.get_attribute("value") or ""
        if len(atual) != len(valor):
            raise TimeoutException(
                f"Campo não ficou com {len(valor)} caracteres (ficou {len(atual)})"
            )

    def digitar_usuario(self) -> None:
        """Localiza o campo de usuário e digita o código do funcionário."""
        self._validar_credenciais()
        self._log("digitar_usuario", "running", "Digitando usuário")
        self._preencher_campo(self.SELECTOR_USUARIO, self.usuario)
        self._log("digitar_usuario", "ok", "Usuário preenchido")

    def digitar_senha(self) -> None:
        """Localiza o campo de senha e digita a senha."""
        self._validar_credenciais()
        self._log("digitar_senha", "running", "Digitando senha")
        self._preencher_campo(self.SELECTOR_SENHA, self.senha)
        self._log("digitar_senha", "ok", f"Senha preenchida ({len(self.senha)} caracteres)")

    def clicar_login(self) -> None:
        """Clica no botão Entrar / 登录."""
        self._log("clicar_login", "running", "Clicando no botão Login")
        driver = self.obter_driver()
        botao = None
        try:
            botao = self._wait().until(
                EC.presence_of_element_located((By.CSS_SELECTOR, self.SELECTOR_BOTAO_LOGIN))
            )
        except Exception:  # noqa: BLE001
            botao = None
        if botao is None:
            # Fallback por texto (PT/CN)
            achado = driver.execute_script(
                """
                const alvos = ['entrar', 'login', '登录', '登錄'];
                const limpar = (s) => (s||'').replace(/\\s+/g,' ').trim().toLowerCase();
                for (const b of document.querySelectorAll('button, a.el-button')) {
                  const st = getComputedStyle(b);
                  if (st.display === 'none' || st.visibility === 'hidden') continue;
                  const t = limpar(b.innerText || '');
                  if (alvos.some(a => t === a || t.includes(a))) return b;
                }
                return null;
                """
            )
            if achado is None:
                raise TimeoutException("Botão Entrar/Login não encontrado")
            botao = achado
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", botao)
        time.sleep(0.3)
        try:
            botao.click()
        except Exception:  # noqa: BLE001
            driver.execute_script("arguments[0].click();", botao)
        self._log("clicar_login", "ok", "Botão Login clicado")

    def _tratar_dialogos(self) -> None:
        """Confirma diálogos pós-login (termos / avisos), se aparecerem."""
        driver = self.obter_driver()
        textos = ("同 意", "同意", "确 定", "同意无异议")
        for texto in textos:
            try:
                botoes = driver.find_elements(By.XPATH, f"//button[contains(., '{texto}')]")
                for botao in botoes:
                    if botao.is_displayed() and botao.is_enabled():
                        botao.click()
                        self._log("dialogo", "ok", f"Diálogo confirmado: {texto}")
                        time.sleep(0.5)
            except Exception:  # noqa: BLE001
                continue

    def _tem_captcha(self) -> bool:
        driver = self.obter_driver()
        # Preferência: DOM do Tencent (mais confiável)
        try:
            from src.auth.captcha_tencent import CaptchaTencent

            if CaptchaTencent(driver).esta_visivel():
                return True
        except Exception:  # noqa: BLE001
            pass
        textos = (
            "拖动下方滑块",
            "完成拼图",
            "验证",
            "slider",
            "captcha",
            "tencent-captcha",
            "arraste",
            "quebra-cabeça",
            "quebra-cabeca",
        )
        page = driver.page_source.lower()
        if any(t.lower() in page for t in textos):
            for css in (
                ".tencent-captcha-dy__slider-block",
                ".tencent-captcha-dy__content",
                "#tcaptcha_transform_dy",
                "[class*='captcha']",
            ):
                for el in driver.find_elements(By.CSS_SELECTOR, css):
                    try:
                        if el.is_displayed():
                            return True
                    except Exception:  # noqa: BLE001
                        continue
        return False

    def _texto_visivel(self) -> str:
        try:
            texto = self.obter_driver().execute_script(
                "return (document.body && document.body.innerText) || ''"
            )
        except Exception:  # noqa: BLE001
            return ""
        return texto or ""

    def _tem_verificacao_email(self) -> bool:
        """Tela do link de e-mail que abre depois do captcha.

        Hoje esse passo é manual. Não confundir com o quebra-cabeça.
        """
        if self._tem_captcha():
            return False
        try:
            url = (self.obter_driver().current_url or "").lower()
        except Exception:  # noqa: BLE001
            url = ""
        texto = self._texto_visivel().lower()
        fortes = (
            "verificação de e-mail",
            "verificacao de e-mail",
            "verifique seu e-mail",
            "verifique o e-mail",
            "verifique seu email",
            "link de verificação",
            "link de verificacao",
            "邮箱验证",
            "验证邮箱",
            "邮件验证",
            "邮箱链接",
            "email verification",
            "verify your email",
            "verify your e-mail",
        )
        if any(marca in texto or marca in url for marca in fortes):
            return True
        # Só depois do captcha: a tela de login também pode citar e-mail no rodapé.
        if not self._captcha_auto_tentado:
            return False
        tem_email = any(marca in texto for marca in ("e-mail", "email", "邮箱", "邮件"))
        tem_acao = any(
            marca in texto for marca in ("link", "链接", "clique", "点击", "verifique", "verif")
        )
        return tem_email and tem_acao

    def _aguardar_email_manual(self) -> bool | None:
        """Espera a pessoa concluir o e-mail. Não recarrega a página.

        True: entrou no sistema. False: a tela sumiu e ainda está no login.
        None: o tempo acabou e a tela de e-mail continua aberta.
        """
        self._log(
            "email",
            "running",
            "Verificação de e-mail na tela. Hoje é manual: conclua no Chrome. "
            "O programa espera sem recarregar o login.",
        )
        print(
            "\n>>> Verificação de e-mail aberta.\n"
            ">>> Conclua no Chrome (abra o link do e-mail). Hoje esse passo é manual.\n"
            ">>> O programa espera e segue sozinho quando essa tela sair.\n"
        )
        fim = time.time() + 600
        while time.time() < fim:
            self._tratar_dialogos()
            if self._tem_verificacao_email():
                time.sleep(1.0)
                continue
            url = self.obter_driver().current_url or ""
            if "/login" not in url:
                self._log("email", "ok", f"Verificação de e-mail concluída. URL: {url}")
                return True
            self._log(
                "email",
                "running",
                "A tela de e-mail fechou e o login ainda não entrou",
            )
            return False
        self._log(
            "email",
            "error",
            "Tempo esgotado na verificação de e-mail. A página não foi recarregada.",
        )
        return None

    def _resolver_captcha_automatico(self) -> bool:
        """Tenta encaixar a peça do Tencent sozinho."""
        from src.auth.captcha_tencent import CaptchaTencent

        debug_dir = Path("logs") / "captcha"
        if self.logger is not None and getattr(self.logger, "file_path", None):
            debug_dir = Path(self.logger.file_path).parent / "captcha"

        captcha = CaptchaTencent(
            self.obter_driver(),
            logger=self.logger,
            debug_dir=debug_dir,
            max_tentativas=self.captcha_tentativas,
            ajuste_px=self.captcha_ajuste_px,
            log_fn=lambda step, status, message="", **extra: self._log(
                f"captcha_{step}", status, message, **extra
            ),
        )
        self._log(
            "captcha",
            "running",
            f"Captcha detectado — resolvendo automaticamente "
            f"({self.captcha_tentativas} tentativas)",
        )
        ok = captcha.tentar_resolver()
        if ok:
            self._log("captcha", "ok", "Captcha resolvido automaticamente")
        else:
            self._log(
                "captcha",
                "error",
                "Captcha automático falhou — o login vai recomeçar do zero",
            )
        return ok

    def _esperar_sair_do_login(self, segundos: float) -> bool | None:
        """True se entrou. False se o captcha falhou ou a rodada acabou.

        None se a verificação de e-mail continua na tela (não recarregar).
        """
        fim = time.time() + segundos
        while time.time() < fim:
            self._tratar_dialogos()
            if self._tem_verificacao_email():
                return self._aguardar_email_manual()

            url = self.obter_driver().current_url or ""
            if "/login" not in url:
                self._log("aguardar_login", "ok", f"Login confirmado. URL: {url}")
                return True

            if self._tem_captcha() and not self._captcha_auto_tentado:
                self._captcha_auto_tentado = True
                ok = self._resolver_captcha_automatico()
                time.sleep(1.0)
                if not ok:
                    return False
                continue

            time.sleep(0.5)
        return False

    def _voltar_login_do_comeco(self) -> bool:
        """Recarrega a tela de login. True se a sessão já estiver válida."""
        self._log(
            "relogin",
            "running",
            "Página não carregou — voltando ao login do começo para tentar o captcha de novo",
        )
        self._captcha_auto_tentado = False
        driver = self.obter_driver()
        driver.get(self.LOGIN_URL)
        time.sleep(1.5)
        return self.esta_logado()

    def aguardar_login(self) -> None:
        """Espera sair de /login. Se travar, reabre o login e tenta o captcha de novo."""
        rodadas = 3
        espera_rodada_s = 40
        for rodada in range(1, rodadas + 1):
            self._captcha_auto_tentado = False
            self._log(
                "aguardar_login",
                "running",
                f"Aguardando autenticação ({rodada}/{rodadas})",
            )
            resultado = self._esperar_sair_do_login(espera_rodada_s)
            if resultado is True:
                return
            if resultado is None:
                raise TimeoutException(
                    "Verificação de e-mail ainda na tela. "
                    "Conclua o link no Chrome e rode de novo. "
                    f"URL atual: {self.obter_driver().current_url}"
                )
            if rodada >= rodadas:
                break
            if self._voltar_login_do_comeco():
                url = self.obter_driver().current_url
                self._log("aguardar_login", "ok", f"Login confirmado. URL: {url}")
                return
            self.digitar_usuario()
            self.digitar_senha()
            self.clicar_login()

        print(
            "\n>>> Login não carregou depois de 3 tentativas.\n"
            ">>> Se o quebra-cabeça ainda estiver na tela, arraste manualmente.\n"
        )
        raise TimeoutException(
            "Login não concluído depois de voltar ao começo e tentar o captcha de novo. "
            f"URL atual: {self.obter_driver().current_url}"
        )

    def esta_logado(self) -> bool:
        if self.driver is None:
            return False
        try:
            url = (self.driver.current_url or "").lower()
        except Exception:  # noqa: BLE001
            return False
        return "/login" not in url

    def garantir_sessao(self) -> WebDriver:
        """Se a sessão caiu no meio do fluxo, reloga sem matar o Chrome debug."""
        self.abrir_driver()
        driver = self.obter_driver()
        if self._tem_verificacao_email():
            if self._aguardar_email_manual() is not True:
                raise TimeoutException(
                    "Verificação de e-mail ainda na tela. Conclua o link no Chrome."
                )
            self.preparar_pos_login()
            self._log("sessao", "ok", "Sessão JMS restaurada")
            return self.obter_driver()
        if self.esta_logado():
            return driver
        self._log("sessao", "running", "Sessão expirada — relogando no JMS")
        try:
            driver.get(self.LOGIN_URL)
            time.sleep(1.0)
        except Exception:  # noqa: BLE001
            pass
        if not self.esta_logado():
            self.digitar_usuario()
            self.digitar_senha()
            self.clicar_login()
            self.aguardar_login()
        self.preparar_pos_login()
        self._log("sessao", "ok", "Sessão JMS restaurada")
        return self.obter_driver()

    def entrar(self) -> WebDriver:
        """Fluxo completo do login (pula preenchimento se já autenticado)."""
        self._log("start", "ok", "Início do login JMS")
        try:
            self.abrir_driver()
            if self.esta_logado():
                self._log("done", "ok", "Já autenticado — reutilizando sessão")
                return self.obter_driver()
            self.digitar_usuario()
            self.digitar_senha()
            self.clicar_login()
            self.aguardar_login()
            self._log("done", "ok", "Login JMS concluído com sucesso")
            return self.obter_driver()
        except Exception as exc:
            self._log("error", "error", str(exc))
            self.fechar()
            raise

    def preparar_pos_login(self) -> dict:
        """Idioma PT + URL de sucesso."""
        from src.auth.idioma_pt import garantir_portugues_br

        if self._tem_verificacao_email():
            if self._aguardar_email_manual() is not True:
                raise TimeoutException(
                    "Verificação de e-mail ainda na tela. Conclua o link no Chrome."
                )

        out: dict = {}
        try:
            out["idioma"] = garantir_portugues_br(self)
        except Exception as exc:  # noqa: BLE001
            self._log("idioma", "error", str(exc))
            out["idioma"] = {"ok": False, "erro": str(exc)}
        try:
            self.obter_driver().get(self.SUCCESS_URL)
            time.sleep(1.5)
            out["url_sucesso"] = self.obter_driver().current_url
        except Exception as exc:  # noqa: BLE001
            out["url_sucesso"] = None
            out["url_erro"] = str(exc)
        return out

    def sair(self) -> bool:
        """Clica no HQ e depois em Sair. O Chrome fica aberto na tela de login."""
        driver = self.obter_driver()
        self._log("sair", "running", "Clicando em HQ e em Sair")
        abriu = bool(
            driver.execute_script(
                """
                const el = document.querySelector('.network-name, .el-tooltip.network-name');
                if (!el) return false;
                el.click();
                return true;
                """
            )
        )
        if not abriu:
            self._log("sair", "error", "O nome HQ não apareceu na tela")
            return False
        time.sleep(0.8)
        clicou = bool(
            driver.execute_script(
                """
                const limpar = (s) => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
                for (const el of document.querySelectorAll('.el-dropdown-menu__item')) {
                  const icone = el.querySelector('i');
                  const classe = icone ? String(icone.className) : '';
                  if (classe.includes('iconquit') || limpar(el.innerText) === 'sair') {
                    el.click();
                    return true;
                  }
                }
                return false;
                """
            )
        )
        if not clicou:
            self._log("sair", "error", "O item Sair não apareceu no menu do HQ")
            return False
        fim = time.time() + 25
        while time.time() < fim:
            try:
                url = (driver.current_url or "").lower()
            except Exception:  # noqa: BLE001
                url = ""
            if "/login" in url:
                self._log("sair", "ok", "Saiu da conta. A tela de login voltou.")
                return True
            driver.execute_script(
                """
                const limpar = (s) => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
                for (const b of document.querySelectorAll(
                  '.el-message-box button, .el-message-box__btns button'
                )) {
                  const t = limpar(b.innerText);
                  if (t.includes('confirm') || t === 'sair' || t === 'ok' || t.includes('确定')) {
                    b.click();
                    return true;
                  }
                }
                return false;
                """
            )
            time.sleep(0.5)
        self._log(
            "sair",
            "error",
            f"Sair foi clicado, mas a tela de login não abriu. URL={driver.current_url}",
        )
        return False

    def fechar(self, encerrar_chrome: bool = True) -> None:
        """Desconecta o Selenium; opcionalmente encerra o Chrome."""
        self._log("fechar", "running", "Desconectando ChromeDriver")
        if self.driver is not None:
            try:
                if encerrar_chrome and not self._chrome_externo:
                    self.driver.quit()
                else:
                    # só solta o driver; Chrome debug continua aberto
                    self.driver.quit()
            except Exception:  # noqa: BLE001
                pass
        self.driver = None
        self._log("fechar", "ok", "Driver encerrado/desconectado")

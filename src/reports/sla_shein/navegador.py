"""Abre cada tela do SLA SHEIN numa aba nova da sessão já logada.

O Chrome é o do projeto (porta 9222). Depois do login, o relatório
não mexe na aba atual: abre outra e faz o filtro por ela.
"""

from __future__ import annotations

import os
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver

from src.reports.sla_clientes.abrir_tela_util import abrir_url_aguardar_form
from src.reports.sla_clientes.acoes import AcoesAgingDetalhes

LogFn = Callable[[str, str, str], None]

_JS_VISIVEL = r"""
const visivel = (el) => {
  if (!el) return false;
  const st = getComputedStyle(el);
  const r = el.getBoundingClientRect();
  return st.display !== 'none' && st.visibility !== 'hidden'
    && r.width > 2 && r.height > 2;
};
const norm = (s) => (s || '').replace(/\s+/g, ' ').replace(/[:：]/g, '')
  .trim().toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
"""


def _noop(step: str, status: str, message: str = "") -> None:
    print(f"[sla_shein] {step}={status} {message}".strip())


_RE_NUMERO = re.compile(r"(\d{1,3}(?:[.,\s]\d{3})+|\d+)\s*(mil|万)?", re.IGNORECASE)


def numero_no_aviso(texto: str) -> int | None:
    """Número da mensagem que passa de 200 mil. O '200 mil' do limite não conta."""
    if not texto:
        return None
    achados: list[int] = []
    for match in _RE_NUMERO.finditer(texto):
        bruto = re.sub(r"[.,\s]", "", match.group(1))
        try:
            numero = int(bruto)
        except ValueError:
            continue
        sufixo = match.group(2) or ""
        if sufixo.casefold() == "mil":
            numero *= 1000
        elif sufixo == "万":
            numero *= 10_000
        achados.append(numero)
    maiores = [numero for numero in achados if numero > 200_000]
    return max(maiores) if maiores else None


def classificar_aviso(texto: str) -> str:
    """ocupado = repete. modo = a grade não é por período. estouro = passou de 200 mil."""
    if not texto:
        return ""
    cf = texto.casefold()
    if any(
        p in cf
        for p in (
            "número de encomenda",
            "numero de encomenda",
            "apenas consulta por",
            "tipo de digitalização atual",
            "tipo de digitalizacao atual",
        )
    ):
        return "modo"
    if any(p in texto for p in ("繁忙", "重试", "稍后")) or any(
        p in cf for p in ("ocupad", "tente novamente", "try again", "busy", "aguarde")
    ):
        return "ocupado"
    if numero_no_aviso(texto) or any(p in texto for p in ("超过", "超出", "上限", "数据量")) or any(
        p in cf for p in ("200 mil", "200.000", "200000", "exced", "limite", "timeout")
    ):
        return "estouro"
    if any(p in cf for p in ("falha", "erro", "error", "异常")):
        return "falha"
    return ""


def fim_apos_estouro(
    inicio: datetime, fim: datetime, total: int, limite: int = 200_000
) -> datetime:
    """Encolhe na proporção do total. 280 mil em 4 horas volta mais que 30 minutos."""
    duracao = fim - inicio
    if duracao <= timedelta(seconds=1):
        return inicio
    if total > limite and total != 200_001:
        nova = duracao * ((limite / total) * 0.90)
    else:
        nova = duracao / 2
    if nova >= duracao:
        nova = duracao / 2
    recuo = duracao - nova
    if total >= 250_000 and duracao >= timedelta(hours=2) and recuo < timedelta(minutes=30):
        nova = duracao - timedelta(minutes=30)
    if nova < timedelta(seconds=1):
        nova = timedelta(seconds=1)
    novo = (inicio + nova).replace(microsecond=0)
    if novo >= fim:
        novo = fim - timedelta(seconds=1)
    if novo <= inicio:
        novo = inicio + timedelta(seconds=1)
    return novo


class TelaShein:
    """Ações comuns das três telas. Cada relatório abre a sua aba."""

    def __init__(self, driver: WebDriver, *, log: LogFn | None = None) -> None:
        self.driver = driver
        self.log = log or _noop
        self.staging = Path(".")
        self._central = AcoesAgingDetalhes(driver, log=self.log)
        self.central_leitura_ok = False

    def configurar_download(self, pasta: Path) -> None:
        self.staging = Path(pasta)
        self._central.driver = self.driver
        self._central.configurar_download_dir(self.staging)

    def abrir_aba(self, url: str, titulo: str) -> None:
        """Continua na mesma aba do Chrome. Não abre outra."""
        aba = getattr(self.driver, "_shein_aba", None)
        if aba and aba in self.driver.window_handles:
            self.driver.switch_to.window(aba)
        else:
            setattr(self.driver, "_shein_aba", self.driver.current_window_handle)
        self.log("acao", "running", f"Mesma aba: {titulo}")
        abrir_url_aguardar_form(self.driver, url, log=self.log, titulo=titulo)
        self._central.driver = self.driver
        try:
            self._central._fechar_overlays_aviso()  # noqa: SLF001
        except Exception:  # noqa: BLE001
            pass

    def ir_aba(self, seletor: str, titulo: str) -> None:
        existe = self.driver.execute_script(
            """
            const tab = document.querySelector(arguments[0]);
            if (!tab) return false;
            if (!tab.classList.contains('is-active')) tab.click();
            return true;
            """,
            seletor,
        )
        if not existe:
            raise RuntimeError(f"Aba '{titulo}' não existe ({seletor})")
        fim = time.time() + 4
        while time.time() < fim:
            ativa = self.driver.execute_script(
                """
                const tab = document.querySelector(arguments[0]);
                return !!(tab && tab.classList.contains('is-active'));
                """,
                seletor,
            )
            if ativa:
                self.log("acao", "ok", f"Aba {titulo}")
                return
            time.sleep(0.3)
        raise RuntimeError(f"Aba '{titulo}' não ficou ativa ({seletor})")

    def _esc(self) -> None:
        try:
            ActionChains(self.driver).send_keys(Keys.ESCAPE).perform()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.15)

    def _loading_visivel(self) -> bool:
        return bool(
            self.driver.execute_script(
                """
                const els = [...document.querySelectorAll('.el-loading-mask')];
                return els.some(e => {
                  if (e.closest('.el-dialog, .el-message-box, .el-dialog__wrapper')) return false;
                  const st = getComputedStyle(e);
                  const r = e.getBoundingClientRect();
                  return st.display !== 'none' && st.visibility !== 'hidden'
                    && r.width > 700 && r.height > 12;
                });
                """
            )
        )

    def _aguardar_loading(self, timeout_s: float = 120) -> bool:
        """Espera o loading aparecer e sumir. False se a consulta nem começou."""
        limite = time.time() + 20
        apareceu = False
        while time.time() < limite:
            if self._loading_visivel():
                apareceu = True
                break
            time.sleep(0.2)
        if not apareceu:
            self.log("acao", "running", "A grade não entrou em loading")
            return False
        fim = time.time() + timeout_s
        while time.time() < fim:
            if not self._loading_visivel():
                return True
            time.sleep(0.35)
        self.log("acao", "running", "Loading ainda visível — seguindo")
        return True

    def _clicar_botao(self, *textos: str) -> None:
        el = self.driver.execute_script(
            """
            const alvos = (arguments[0] || []).map(s => (s || '').toLowerCase());
            const limpar = (s) => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
            const visivel = (el) => {
              const st = getComputedStyle(el);
              const r = el.getBoundingClientRect();
              return st.display !== 'none' && st.visibility !== 'hidden'
                && r.width > 8 && r.height > 8;
            };
            const emDialog = (el) => !!(el.closest(
              '.el-dialog, .el-drawer, .el-message-box'
            ));
            const candidatos = [];
            for (const b of document.querySelectorAll('button, a.el-button')) {
              if (!visivel(b) || emDialog(b)) continue;
              const t = limpar(b.innerText || '');
              if (!t || t.includes('importa')) continue;
              for (const a of alvos) {
                if (t === a || t.startsWith(a)) candidatos.push(b);
              }
            }
            return candidatos.find(b => (b.className || '').toString().includes('btn-query'))
              || candidatos[0]
              || null;
            """,
            list(textos),
        )
        if el is None:
            raise RuntimeError(f"Botão não encontrado: {' / '.join(textos)}")
        self.driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
        time.sleep(0.1)
        try:
            ActionChains(self.driver).move_to_element(el).pause(0.05).click().perform()
        except Exception:  # noqa: BLE001
            self.driver.execute_script("arguments[0].click();", el)
        self.log("acao", "ok", f"Clicou {textos[0]}")

    def _campo(self, rotulo: str):
        el = self.driver.execute_script(
            _JS_VISIVEL
            + """
            const alvo = norm(arguments[0]);
            const itens = [...document.querySelectorAll('.el-form-item')].filter(visivel);
            return itens.find(it => {
              const lab = it.querySelector('.el-form-item__label');
              return lab && norm(lab.innerText) === alvo;
            }) || null;
            """,
            rotulo,
        )
        if el is None:
            raise RuntimeError(f"Campo não encontrado: {rotulo}")
        return el

    def _clicar_opcao(self, opcao: str, espera_s: float) -> bool:
        fim = time.time() + espera_s
        while time.time() < fim:
            achou = self.driver.execute_script(
                _JS_VISIVEL
                + """
                const alvo = norm(arguments[0]);
                const dds = [...document.querySelectorAll('.el-select-dropdown')].filter(dd => {
                  const st = getComputedStyle(dd);
                  return st.display !== 'none' && st.visibility !== 'hidden';
                });
                for (const dd of dds) {
                  for (const el of dd.querySelectorAll('.el-select-dropdown__item')) {
                    if (el.classList.contains('is-disabled')) continue;
                    if (norm(el.innerText) !== alvo) continue;
                    el.scrollIntoView({block: 'center'});
                    el.click();
                    return true;
                  }
                }
                return false;
                """,
                opcao,
            )
            if achou:
                return True
            time.sleep(0.25)
        return False

    def escolher(self, rotulo: str, opcao: str) -> None:
        """Abre o combo, espera a lista e escolhe o texto exato."""
        self._esc()
        campo = self._campo(rotulo)
        self.driver.execute_script(
            """
            const campo = arguments[0];
            const alvo = campo.querySelector('.el-select') || campo.querySelector('input');
            if (alvo) alvo.click();
            """,
            campo,
        )
        if not self._clicar_opcao(opcao, 2.5):
            self.driver.execute_script(
                """
                const campo = arguments[0];
                const texto = arguments[1];
                const inp = campo.querySelector('input');
                if (!inp) return;
                inp.focus();
                const proto = window.HTMLInputElement.prototype;
                const desc = Object.getOwnPropertyDescriptor(proto, 'value');
                if (desc && desc.set) desc.set.call(inp, texto);
                else inp.value = texto;
                inp.dispatchEvent(new Event('input', {bubbles: true}));
                """,
                campo,
                opcao,
            )
            if not self._clicar_opcao(opcao, 2.5):
                self._esc()
                raise RuntimeError(f"{rotulo}: opção '{opcao}' não está na lista")
        self._esc()
        self.log("acao", "ok", f"{rotulo} = {opcao}")

    def ligar_colunas(self, nomes: tuple[str, ...]) -> None:
        """Liga no plano da tela as colunas que o export precisa mandar."""
        try:
            self.driver.set_script_timeout(40)
        except Exception:  # noqa: BLE001
            pass
        resultado = self.driver.execute_async_script(
            """
            const callback = arguments[arguments.length - 1];
            const nomes = new Set(arguments[0] || []);
            const tabela = document.querySelector('.el-table');
            let atual = tabela && tabela.__vue__;
            let crud = null;
            for (let i = 0; atual && i < 8; i++) {
              if (atual.$options && atual.$options.name === 'avue-crud') { crud = atual; break; }
              atual = atual.$parent;
            }
            if (!crud || typeof crud.setCustomColumn !== 'function') {
              callback({ok: false, erro: 'A grade não tem o plano de colunas.'});
              return;
            }
            const montar = (origem) => {
              const lista = (origem || []).map(item => {
                const quer = nomes.has(item.column) || nomes.has(item.name);
                return {
                  name: item.name,
                  column: item.column,
                  show: quer ? true : !!item.show,
                  position: item.position
                };
              });
              const faltam = [...nomes].filter(nome => !lista.some(
                item => item.column === nome || item.name === nome
              ));
              const desligadas = (origem || []).filter(item =>
                (nomes.has(item.column) || nomes.has(item.name)) && !item.show
              ).map(item => item.column || item.name);
              return {lista, faltam, desligadas};
            };
            const gravar = (origem) => {
              const plano = montar(origem);
              if (!plano.lista.length) {
                callback({ok: false, erro: 'O plano de colunas veio vazio.'});
                return;
              }
              if (!plano.desligadas.length) {
                callback({ok: true, mudou: false, faltam: plano.faltam, ligadas: 0});
                return;
              }
              crud.setCustomColumn({columnList: plano.lista}).then(resposta => {
                callback({
                  ok: !!(resposta && resposta.code === 1),
                  mudou: true,
                  code: resposta && resposta.code,
                  msg: resposta && resposta.msg,
                  faltam: plano.faltam,
                  ligadas: plano.desligadas
                });
              }).catch(erro => callback({ok: false, erro: String(erro)}));
            };
            const carregadas = crud.dynamicColumns || [];
            if (carregadas.length) {
              gravar(carregadas);
              return;
            }
            if (typeof crud.fetchColumnData !== 'function' || !crud.tableOption) {
              callback({ok: false, erro: 'Não carreguei o plano de colunas.'});
              return;
            }
            crud.fetchColumnData(crud.tableOption).then(gravar).catch(erro => {
              callback({ok: false, erro: String(erro)});
            });
            """,
            list(nomes),
        )
        if not isinstance(resultado, dict) or not resultado.get("ok"):
            detalhe = ""
            if isinstance(resultado, dict):
                detalhe = resultado.get("erro") or resultado.get("msg") or ""
            raise RuntimeError(f"Não liguei as colunas da Gestão. {detalhe}".strip())
        faltam = resultado.get("faltam") or []
        if faltam:
            raise RuntimeError(
                "A tela não tem estas colunas do BI: " + ", ".join(faltam)
            )
        ligadas = resultado.get("ligadas") or []
        if ligadas:
            self.log(
                "colunas",
                "ok",
                f"Liguei {len(ligadas)} coluna(s) que o export não mandava.",
            )
        else:
            self.log("colunas", "ok", "As colunas do BI já estavam ligadas.")

    def marcar_checkbox(self, texto: str) -> None:
        estado = self.driver.execute_script(
            _JS_VISIVEL
            + """
            const alvo = norm(arguments[0]);
            const boxes = [...document.querySelectorAll('.el-checkbox')].filter(visivel);
            const box = boxes.find(b => norm(b.innerText).includes(alvo));
            if (!box) return 'ausente';
            const inp = box.querySelector('input');
            const marcado = box.classList.contains('is-checked') || !!(inp && inp.checked);
            if (!marcado) box.click();
            return 'clicado';
            """,
            texto,
        )
        if estado == "ausente":
            raise RuntimeError(f"Não achei '{texto}'")
        fim = time.time() + 2
        while time.time() < fim:
            estado = self.driver.execute_script(
                _JS_VISIVEL
                + """
                const alvo = norm(arguments[0]);
                const boxes = [...document.querySelectorAll('.el-checkbox')].filter(visivel);
                const box = boxes.find(b => norm(b.innerText).includes(alvo));
                if (!box) return 'ausente';
                const inp = box.querySelector('input');
                return (box.classList.contains('is-checked') || !!(inp && inp.checked))
                  ? 'marcado' : 'desmarcado';
                """,
                texto,
            )
            if estado == "marcado":
                self.log("acao", "ok", texto)
                return
            time.sleep(0.2)
        raise RuntimeError(f"Não marquei '{texto}' ({estado})")

    def marcar_radio(self, texto: str) -> None:
        ok = self.driver.execute_script(
            _JS_VISIVEL
            + """
            const alvo = norm(arguments[0]);
            const radios = [...document.querySelectorAll('.el-radio')].filter(visivel);
            const radio = radios.find(b => norm(b.innerText) === alvo);
            if (!radio) return 'ausente';
            if (!radio.classList.contains('is-checked')) radio.click();
            return 'clicado';
            """,
            texto,
        )
        if ok == "ausente":
            raise RuntimeError(f"Rádio não encontrado: {texto}")
        fim = time.time() + 2
        while time.time() < fim:
            ok = self.driver.execute_script(
                _JS_VISIVEL
                + """
                const alvo = norm(arguments[0]);
                const radios = [...document.querySelectorAll('.el-radio')].filter(visivel);
                const radio = radios.find(b => norm(b.innerText) === alvo);
                if (!radio) return 'ausente';
                return radio.classList.contains('is-checked') ? 'marcado' : 'desmarcado';
                """,
                texto,
            )
            if ok == "marcado":
                self.log("acao", "ok", texto)
                return
            time.sleep(0.2)
        raise RuntimeError(f"Rádio '{texto}' não ficou marcado")

    def limpar_hq(self, rotulo: str) -> None:
        """Tira o HQ | 888888 do campo. Não mexe nos outros filtros."""
        campo = self._campo(rotulo)
        self.driver.execute_script(
            """
            const campo = arguments[0];
            const fechos = campo.querySelectorAll(
              '.el-tag__close, .el-icon-close, .el-icon-circle-close, .el-input__clear'
            );
            fechos.forEach(el => { try { el.click(); } catch (e) {} });
            const inp = campo.querySelector('input');
            if (!inp) return;
            const proto = window.HTMLInputElement.prototype;
            const desc = Object.getOwnPropertyDescriptor(proto, 'value');
            if (desc && desc.set) desc.set.call(inp, '');
            else inp.value = '';
            inp.dispatchEvent(new Event('input', {bubbles: true}));
            inp.dispatchEvent(new Event('change', {bubbles: true}));
            """,
            campo,
        )
        time.sleep(0.4)
        texto = self.driver.execute_script(
            "return (arguments[0].innerText || '') + ' ' + "
            "(arguments[0].querySelector('input') || {}).value;",
            campo,
        ) or ""
        if "888888" in texto:
            raise RuntimeError(f"{rotulo} ainda está com HQ | 888888")
        self.log("acao", "ok", f"{rotulo}: HQ removido")

    def adicionar_clientes(self, rotulo: str, codigos: tuple[str, ...] | list[str]) -> None:
        """Um código por vez no combo. A consulta fica com todos juntos."""
        for codigo in codigos:
            campo = self._campo(rotulo)
            self.driver.execute_script(
                """
                const campo = arguments[0];
                const codigo = arguments[1];
                const sel = campo.querySelector('.el-select');
                const vm = sel && sel.__vue__;
                const inp = campo.querySelector('input.el-select__input');
                if (!vm || !inp) return;
                inp.focus();
                const proto = window.HTMLInputElement.prototype;
                const desc = Object.getOwnPropertyDescriptor(proto, 'value');
                if (desc && desc.set) desc.set.call(inp, codigo);
                else inp.value = codigo;
                inp.dispatchEvent(new Event('input', {bubbles: true}));
                if (vm.previousQuery == null) vm.previousQuery = '';
                if (typeof vm.handleQueryChange === 'function') vm.handleQueryChange(codigo);
                if (typeof vm.remoteMethod === 'function') vm.remoteMethod(codigo);
                """,
                campo,
                codigo,
            )
            fim = time.time() + 8
            achou = False
            while time.time() < fim:
                achou = bool(
                    self.driver.execute_script(
                        """
                        const campo = arguments[0];
                        const codigo = arguments[1];
                        const vm = campo.querySelector('.el-select').__vue__;
                        if (!vm) return false;
                        const opcao = (vm.options || []).find(o => {
                          const t = String(o.currentLabel || o.label || o.value || '');
                          return t.includes(codigo) && !/sem dados/i.test(t);
                        });
                        if (opcao && typeof vm.handleOptionSelect === 'function') {
                          vm.handleOptionSelect(opcao, true);
                          return true;
                        }
                        const pop = vm.popperElm || (vm.$refs && vm.$refs.popper && vm.$refs.popper.$el) || null;
                        const el = pop
                          ? [...pop.querySelectorAll('.el-select-dropdown__item')].find(it => (it.innerText || '').includes(codigo))
                          : null;
                        if (!el) return false;
                        el.click();
                        return true;
                        """,
                        campo,
                        codigo,
                    )
                )
                if achou:
                    break
                time.sleep(0.4)
            if not achou:
                raise RuntimeError(f"Cliente {codigo} não apareceu na lista")
            self.log("acao", "ok", f"Cliente {codigo}")
            time.sleep(0.3)
        campo = self._campo(rotulo)
        resumo = self.driver.execute_script(
            """
            const campo = arguments[0];
            const vm = campo.querySelector('.el-select').__vue__;
            const escolhidos = (vm.selected || []).map(o => String(o.currentLabel || o.label || o.value || ''));
            const tags = [...campo.querySelectorAll('.el-tag, .el-select__tags-text')]
              .map(el => (el.innerText || '').trim()).filter(Boolean);
            return {escolhidos, tags};
            """,
            campo,
        ) or {}
        texto = " ".join(resumo.get("escolhidos") or [])
        faltam = [codigo for codigo in codigos if codigo not in texto]
        if faltam:
            raise RuntimeError(
                "Clientes que não ficaram gravados: " + ", ".join(faltam)
            )
        self.log(
            "acao",
            "ok",
            f"{len(codigos)} clientes gravados; visível: {', '.join(resumo.get('tags') or [])}",
        )

    def definir_periodo(self, inicio: datetime, fim: datetime, *, modo: str) -> None:
        """Data por último, no campo desta tela. Não mexe no par escondido."""
        ini = inicio.strftime("%Y-%m-%d %H:%M:%S")
        ter = fim.strftime("%Y-%m-%d %H:%M:%S")
        if "T" in ini or "Z" in ini:
            raise RuntimeError("Data em ISO não pode ir para o JMS")
        ok = self.driver.execute_script(
            _JS_VISIVEL
            + """
            const inicio = arguments[0];
            const termino = arguments[1];
            const modo = arguments[2];
            const editors = [...document.querySelectorAll('.el-date-editor')];
            const achar = (qual) => {
              if (modo === 'horario') {
                const rotulo = qual === 'ini' ? 'horario de inicio' : 'horario de termino';
                const ed = editors.find(el => {
                  const item = el.closest('.el-form-item');
                  const lab = item && item.querySelector('.el-form-item__label');
                  return visivel(el) && lab && norm(lab.innerText) === rotulo;
                });
                return ed ? ed.querySelector('input') : null;
              }
              if (modo === 'placeholder') {
                const alvo = qual === 'ini' ? 'data de inicio' : 'data de termino';
                const ed = editors.find(el => {
                  const inp = el.querySelector('input');
                  return visivel(el) && inp && norm(inp.getAttribute('placeholder') || '') === alvo;
                });
                return ed ? ed.querySelector('input') : null;
              }
              const visiveis = editors.filter(visivel);
              const ed = visiveis[qual === 'ini' ? 0 : 1];
              return ed ? ed.querySelector('input') : null;
            };
            const inputs = [achar('ini'), achar('fim')];
            if (!inputs[0] || !inputs[1]) return {ok: false, modo, n: inputs.filter(Boolean).length};
            const setar = (inp, valor, lado) => {
              const antigo = inp.value || '';
              const ed = inp.closest('.el-date-editor') || inp;
              let root = ed.__vue__;
              if (!root) {
                for (const el of [ed, ...ed.querySelectorAll('*')]) {
                  if (el.__vue__) { root = el.__vue__; break; }
                }
              }
              let picker = root;
              while (picker) {
                const nome = (picker.$options && picker.$options.name) || '';
                if (nome === 'ElDatePicker' || typeof picker.emitInput === 'function') break;
                picker = picker.$parent;
              }
              const comp = picker || root;
              if (comp) {
                try { comp.$emit('input', valor); } catch (e) {}
                try { comp.$emit('change', valor); } catch (e) {}
                try { if (typeof comp.emitInput === 'function') comp.emitInput(valor); } catch (e) {}
              }
              const diretas = lado === 'inicio' ? ['startDates', 'startTime'] : ['endDates', 'endTime'];
              const trocou = [];
              const visto = new Set();
              const gravarBag = (bag, caminho) => {
                if (!bag || typeof bag !== 'object' || visto.has(bag)) return;
                visto.add(bag);
                for (const k of diretas) {
                  if (!(k in bag)) continue;
                  try { bag[k] = valor; trocou.push(caminho + '.' + k); } catch (e) {}
                }
                if (!('pickerTime' in bag)) return;
                const pt = bag.pickerTime;
                if (Array.isArray(pt)) {
                  const i = lado === 'inicio' ? 0 : Math.min(1, pt.length - 1);
                  try { pt[i] = valor; trocou.push(caminho + '.pickerTime[' + i + ']'); } catch (e) {}
                } else if (pt && typeof pt === 'object') {
                  const chavesPt = Object.keys(pt);
                  const alvo = chavesPt.find(k => String(pt[k]) === antigo)
                    || chavesPt.find(k => /start|inicio|begin|^0$/.test(k) && lado === 'inicio')
                    || chavesPt.find(k => /end|termino|finish|^1$/.test(k) && lado === 'termino');
                  if (alvo) {
                    try { pt[alvo] = valor; trocou.push(caminho + '.pickerTime.' + alvo); } catch (e) {}
                  }
                } else if (typeof pt === 'string') {
                  try { bag.pickerTime = valor; trocou.push(caminho + '.pickerTime'); } catch (e) {}
                }
              };
              let vm = comp;
              for (let i = 0; i < 8 && vm; i++, vm = vm.$parent) {
                try { if (vm.$data) gravarBag(vm.$data, '$data'); } catch (e) {}
                try { if (vm.searchForm) gravarBag(vm.searchForm, 'searchForm'); } catch (e) {}
                try { if (vm.formData) gravarBag(vm.formData, 'formData'); } catch (e) {}
                try { if (vm.model) gravarBag(vm.model, 'model'); } catch (e) {}
              }
              const proto = window.HTMLInputElement.prototype;
              const desc = Object.getOwnPropertyDescriptor(proto, 'value');
              if (desc && desc.set) desc.set.call(inp, valor);
              else inp.value = valor;
              inp.dispatchEvent(new Event('input', {bubbles: true}));
              inp.dispatchEvent(new Event('change', {bubbles: true}));
              inp.dispatchEvent(new Event('blur', {bubbles: true}));
              return {valor: inp.value || '', trocou};
            };
            const a = setar(inputs[0], inicio, 'inicio');
            const b = setar(inputs[1], termino, 'termino');
            return {ok: true, modo, lidos: [a.valor, b.valor], trocou: a.trocou.concat(b.trocou)};
            """,
            ini,
            ter,
            modo,
        )
        lidos = (ok or {}).get("lidos") if isinstance(ok, dict) else None
        trocou = (ok or {}).get("trocou") if isinstance(ok, dict) else None
        if not ok or not ok.get("ok") or lidos != [ini, ter] or not trocou:
            raise RuntimeError(f"Não gravei o período {ini} → {ter} ({ok})")
        self.log("acao", "ok", f"Data depois dos filtros ({modo}) {ini} → {ter} | {', '.join(trocou)}")

    def _ler_grade(self) -> dict:
        return self.driver.execute_script(
            """
            const limpar = (s) => (s || '').replace(/\\s+/g, ' ').trim();
            const visivel = (el) => {
              if (!el) return false;
              const st = getComputedStyle(el);
              const r = el.getBoundingClientRect();
              return st.display !== 'none' && r.width > 8 && r.height > 8;
            };
            const avisos = [...(window.__sheinAvisos || [])];
            for (const el of document.querySelectorAll(
              '.el-message, .el-notification, .el-message-box__message'
            )) {
              const t = limpar(el.innerText);
              if (t && !avisos.includes(t)) avisos.push(t);
            }
            const tot = [...document.querySelectorAll('.el-pagination__total')].find(visivel)
              || document.querySelector('.el-pagination__total');
            const bruto = tot ? limpar(tot.innerText) : '';
            const n = (bruto.match(/\\d[\\d.]*/) || [''])[0].replace(/\\./g, '');
            const linhas = [...document.querySelectorAll('.el-table__body tr')].filter(tr => {
              const t = limpar(tr.innerText);
              return t && !/nenhum dado/i.test(t);
            }).length;
            const vazio = [...document.querySelectorAll('.avue-empty, .el-table__empty-text, .el-table__empty-block')]
              .some(el => visivel(el) && /nenhum dado/i.test(el.innerText || ''));
            return {total: n ? Number(n) : null, linhas, vazio, avisos: avisos.slice(0, 4)};
            """
        ) or {}

    def amostra_grade(self) -> dict:
        """Cabeçalho, as primeiras linhas e o aviso. Serve para saber se a grade é o dia pedido."""
        return self.driver.execute_script(
            """
            const limpar = (s) => (s || '').replace(/\\s+/g, ' ').trim();
            const avisos = [...(window.__sheinAvisos || [])];
            for (const el of document.querySelectorAll(
              '.el-message, .el-notification, .el-message-box__message'
            )) {
              const t = limpar(el.innerText);
              if (t && !avisos.includes(t)) avisos.push(t);
            }
            const cabecalhos = [...document.querySelectorAll(
              '.el-table__header-wrapper thead th .cell'
            )].map(el => limpar(el.innerText)).filter(Boolean);
            const linhas = [...document.querySelectorAll(
              '.el-table__body-wrapper tbody tr'
            )].slice(0, 5).map(tr =>
              [...tr.querySelectorAll('td .cell')].map(el => limpar(el.innerText))
            ).filter(c => c.some(Boolean));
            return {cabecalhos, linhas, avisos: avisos.slice(0, 4)};
            """
        ) or {}

    def _grade_estavel(self) -> dict:
        """O total zera no meio da consulta. Espera o número final ou a grade vazia."""
        anterior = None
        info: dict = {}
        fim = time.time() + 30
        while time.time() < fim:
            info = self._ler_grade()
            total = info.get("total")
            vazio = bool(info.get("vazio"))
            chave = (total, vazio, int(info.get("linhas") or 0))
            firme = chave == anterior and (
                (isinstance(total, (int, float)) and int(total) > 0) or vazio
            )
            if firme:
                return info
            anterior = chave
            time.sleep(0.6)
        return info

    def consultar(self, *, tentativas: int = 3, persistir_ocupado_s: float = 0) -> int:
        """Um Consultar. Devolve o Total, ou 200001 se a grade recusou a janela.

        Com persistir_ocupado_s, o aviso 请求繁忙 repete o Consultar até esse tempo.
        Passou o tempo, devolve -3 para quem chama reabrir a URL.
        """
        self._central.driver = self.driver
        self._central.fechar_central_downloads()
        self._central._fechar_overlays_aviso()  # noqa: SLF001
        self.driver.execute_script(
            """
            window.__sheinAvisos = [];
            if (!window.__sheinObs) {
              const limpar = (s) => (s || '').replace(/\\s+/g, ' ').trim();
              window.__sheinObs = new MutationObserver(() => {
                for (const el of document.querySelectorAll(
                  '.el-message, .el-notification, .el-message-box__message, .el-message__content'
                )) {
                  const t = limpar(el.innerText);
                  if (t && !window.__sheinAvisos.includes(t)) window.__sheinAvisos.push(t);
                }
              });
              window.__sheinObs.observe(document.body, {childList: true, subtree: true});
            }
            """
        )
        inicio_ocupado: float | None = None
        feitas = 0
        limite = max(1, tentativas)
        while feitas < limite:
            self.driver.execute_script("window.__sheinAvisos = [];")
            self._clicar_botao("consultar")
            if persistir_ocupado_s > 0:
                time.sleep(1.2)
                avisos_rapidos = self._ler_avisos()
                if classificar_aviso(avisos_rapidos) == "ocupado":
                    if self._ocupado_demais(inicio_ocupado, persistir_ocupado_s):
                        return -3
                    inicio_ocupado = inicio_ocupado or time.time()
                    self.log(
                        "acao",
                        "running",
                        f"请求繁忙，请稍后重试. Consulto de novo. {avisos_rapidos[:120]}",
                    )
                    time.sleep(2)
                    continue
            if not self._aguardar_loading():
                if persistir_ocupado_s > 0 and self._ocupado_demais(inicio_ocupado, persistir_ocupado_s):
                    return -3
                if persistir_ocupado_s > 0:
                    inicio_ocupado = inicio_ocupado or time.time()
                    self.log("acao", "running", "Consulta sem grade. Clico em Consultar de novo.")
                    time.sleep(2)
                    continue
                feitas += 1
                time.sleep(1.5)
                continue
            info = self._grade_estavel()
            avisos = " ".join(info.get("avisos") or "")
            classe = classificar_aviso(avisos)
            if classe == "modo":
                self.log("acao", "running", f"Consulta por período recusada: {avisos[:180]}")
                return -2
            if classe == "ocupado":
                if persistir_ocupado_s > 0 and self._ocupado_demais(inicio_ocupado, persistir_ocupado_s):
                    return -3
                if persistir_ocupado_s > 0:
                    inicio_ocupado = inicio_ocupado or time.time()
                    self.log("acao", "running", f"请求繁忙，请稍后重试. Consulto de novo. {avisos[:120]}")
                    time.sleep(2)
                    continue
                feitas += 1
                self.log("acao", "running", f"JMS ocupado, repetindo a mesma consulta ({feitas})")
                time.sleep(5)
                continue
            inicio_ocupado = None
            total = info.get("total")
            if (total is None or int(total) == 0) and not info.get("vazio"):
                self.log("acao", "running", "O total da grade ainda não firmou")
                time.sleep(2)
                feitas += 1
                continue
            if classe in ("estouro", "falha"):
                contado = numero_no_aviso(avisos)
                if contado is None and isinstance(total, (int, float)) and int(total) > 200_000:
                    contado = int(total)
                self.log(
                    "acao",
                    "running",
                    f"Mensagem {classe}: {avisos[:180]} | total da tela={total}",
                )
                return contado if contado and contado > 200_000 else 200_001
            if total is None:
                total = 1 if int(info.get("linhas") or 0) else 0
            self.log("acao", "ok", f"Total {int(total)}")
            return int(total)
        self.log("acao", "running", f"Consulta falhou em {limite} tentativa(s). O total da tela não vale.")
        return -1

    def _ler_avisos(self) -> str:
        texto = self.driver.execute_script(
            """
            const limpar = (s) => (s || '').replace(/\\s+/g, ' ').trim();
            const lista = [...(window.__sheinAvisos || [])];
            for (const el of document.querySelectorAll(
              '.el-message__content, .el-message, .el-notification'
            )) {
              const t = limpar(el.innerText);
              if (t && !lista.includes(t)) lista.push(t);
            }
            return lista.join(' ');
            """
        )
        return str(texto or "")

    def _ocupado_demais(self, inicio: float | None, limite_s: float) -> bool:
        if inicio is None:
            return False
        if time.time() - inicio < limite_s:
            return False
        self.log("acao", "running", "请求繁忙 continua. O horário vai diminuir 1 hora.")
        return True

    def consultar_confirmado(self) -> int:
        """Total de verdade. Falha repete. Zero nas 5 consultas é grade vazia de verdade."""
        ultimo = -1
        zeros = 0
        for rodada in range(5):
            ultimo = self.consultar()
            if ultimo > 0:
                return ultimo
            if ultimo == 0:
                zeros += 1
            self.log(
                "acao",
                "running",
                f"Consulta sem linhas (total={ultimo}), repetindo ({rodada + 1})",
            )
            time.sleep(8 if ultimo < 0 else 3)
        if ultimo == 0 and zeros == 5:
            self.log("acao", "ok", "Grade vazia nas 5 consultas. O dia fica zerado.")
            return 0
        raise RuntimeError(
            f"Consulta não devolveu linhas (total={ultimo}). Arquivo vazio não foi gravado."
        )

    def central_em_andamento(self, nome_contem: str) -> str:
        """Linha Processando ou Na fila deste relatório. Vazia se a Central está livre."""
        for linha in self.ler_central(nome_contem):
            if linha.get("resultado") in {"Processando", "Na fila"}:
                return str(linha.get("texto") or "")
        return ""

    def _ajustar_periodo_central(self) -> None:
        """A Central abre filtrada só em hoje. O export de ontem some e a grade fica vazia."""
        agora = datetime.now()
        inicio = datetime.combine(
            (agora - timedelta(days=3)).date(), datetime.min.time()
        )
        fim = datetime.combine(agora.date(), datetime.min.time()).replace(
            hour=23, minute=59, second=59
        )
        ini = inicio.strftime("%Y-%m-%d %H:%M:%S")
        ter = fim.strftime("%Y-%m-%d %H:%M:%S")
        ok = self.driver.execute_script(
            """
            const inicio = arguments[0];
            const termino = arguments[1];
            const limpar = (s) => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase()
              .normalize('NFD').replace(/[\\u0300-\\u036f]/g, '');
            const wrap = (function(){ """
            + self._central._dialog_central_js()  # noqa: SLF001
            + """ })();
            if (!wrap) return {ok: false, motivo: 'sem_dialog'};
            const editors = [...wrap.querySelectorAll('.el-date-editor')];
            const achar = (rotulo) => {
              const ed = editors.find(el => {
                const item = el.closest('.el-form-item');
                const lab = item && item.querySelector('.el-form-item__label');
                return lab && limpar(lab.innerText).includes(rotulo);
              });
              return ed ? ed.querySelector('input') : null;
            };
            const inputs = [achar('horario de inicio'), achar('horario de termino')];
            if (!inputs[0] || !inputs[1]) return {ok: false, motivo: 'sem_datas', n: inputs.filter(Boolean).length};
            const setar = (inp, valor) => {
              const ed = inp.closest('.el-date-editor') || inp;
              let root = ed.__vue__;
              if (!root) {
                for (const el of [ed, ...ed.querySelectorAll('*')]) {
                  if (el.__vue__) { root = el.__vue__; break; }
                }
              }
              let picker = root;
              while (picker) {
                const nome = (picker.$options && picker.$options.name) || '';
                if (nome === 'ElDatePicker' || typeof picker.emitInput === 'function') break;
                picker = picker.$parent;
              }
              const comp = picker || root;
              if (comp) {
                try { comp.$emit('input', valor); } catch (e) {}
                try { comp.$emit('change', valor); } catch (e) {}
                try { if (typeof comp.emitInput === 'function') comp.emitInput(valor); } catch (e) {}
              }
              const proto = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value');
              if (proto && proto.set) proto.set.call(inp, valor);
              else inp.value = valor;
              inp.dispatchEvent(new Event('input', {bubbles: true}));
              inp.dispatchEvent(new Event('change', {bubbles: true}));
            };
            setar(inputs[0], inicio);
            setar(inputs[1], termino);
            return {ok: true, inicio: inputs[0].value, termino: inputs[1].value};
            """,
            ini,
            ter,
        ) or {}
        if ok.get("ok"):
            self.log(
                "acao",
                "ok",
                f"Central: período {ini} → {ter} (não só o dia de hoje)",
            )
        else:
            self.log(
                "acao",
                "running",
                f"Central: não ajustei o período ({ok.get('motivo') or 'sem retorno'})",
            )

    def central_aberta(self) -> bool:
        self._central.driver = self.driver
        return self._central._central_esta_aberta()  # noqa: SLF001

    def ler_central(self, nome_contem: str, *, manter: bool = False) -> list[dict[str, str]]:
        """Clica em Consultar na Central e devolve as linhas. Com manter, a tela fica aberta."""
        self._central.driver = self.driver
        self.central_leitura_ok = False
        if not self._central._central_esta_aberta():  # noqa: SLF001
            self._central.abrir_central_downloads()
        if not self._central._central_esta_aberta():  # noqa: SLF001
            return []
        self.central_leitura_ok = True
        self._ajustar_periodo_central()
        self.driver.execute_script(
                """
                const limpar = (s) => (s || '').replace(/\\s+/g, ' ').trim();
                const wrap = (function(){ """
                + self._central._dialog_central_js()  # noqa: SLF001
                + """ })();
                if (!wrap) return false;
                for (const b of wrap.querySelectorAll('button')) {
                  if (limpar(b.innerText).toLowerCase().includes('consultar')) { b.click(); return true; }
                }
                return false;
                """
            )
        time.sleep(2.0)
        linhas = self.driver.execute_script(
            """
            const limpar = (s) => (s || '').replace(/\\s+/g, ' ').trim();
            const wrap = (function(){ """
            + self._central._dialog_central_js()  # noqa: SLF001
            + """ })();
            if (!wrap) return [];
            const corpo = wrap.querySelector('.el-table__body-wrapper tbody');
            const rows = [...(corpo ? corpo.querySelectorAll('tr') : [])];
            const alvo = (arguments[0] || '').toLowerCase();
            const saida = [];
            for (const tr of rows) {
              const texto = limpar(tr.innerText);
              const t = texto.toLowerCase();
              if (!texto || (alvo && !t.includes(alvo))) continue;
              const m = texto.match(/(\\d{4}-\\d{2}-\\d{2})\\s+(\\d{2}:\\d{2}:\\d{2})/);
              const hora = m ? (m[1] + ' ' + m[2]) : '';
              let resultado = 'Outro';
              if (t.includes('conclu') || t.includes('sucesso') || t.includes('success')) resultado = 'Concluído';
              else if (t.includes('process') || t.includes('andamento')) resultado = 'Processando';
              else if (t.includes('fila')) resultado = 'Na fila';
              let operacao = '';
              if (t.includes('descarregado')) operacao = 'Descarregado';
              else if (t.includes('baixar')) operacao = 'Baixar';
              saida.push({hora, resultado, operacao, texto: texto.slice(0, 300)});
            }
            return saida;
            """,
            nome_contem,
        )
        if not self._central._central_esta_aberta():  # noqa: SLF001
            self.central_leitura_ok = False
            return []
        if not manter:
            self._central.fechar_central_downloads()
        return [item for item in (linhas or []) if isinstance(item, dict)]

    def baixar_linha_central(self, nome_contem: str, hora: str) -> Path | None:
        """Clica em Baixar só na linha cuja hora de exportação foi gravada."""
        self._central.driver = self.driver
        self._central.abrir_central_downloads()
        self._ajustar_periodo_central()
        self.driver.execute_script(
            """
            const limpar = (s) => (s || '').replace(/\\s+/g, ' ').trim();
            const wrap = (function(){ """
            + self._central._dialog_central_js()  # noqa: SLF001
            + """ })();
            if (!wrap) return false;
            for (const b of wrap.querySelectorAll('button')) {
              if (limpar(b.innerText).toLowerCase().includes('consultar')) { b.click(); return true; }
            }
            return false;
            """
        )
        time.sleep(2.0)
        staging = Path(self.staging)
        staging.mkdir(parents=True, exist_ok=True)
        antes = {p.name for p in staging.iterdir() if p.is_file()}
        clicou = self.driver.execute_script(
            """
            const limpar = (s) => (s || '').replace(/\\s+/g, ' ').trim();
            const wrap = (function(){ """
            + self._central._dialog_central_js()  # noqa: SLF001
            + """ })();
            if (!wrap) return false;
            const corpo = wrap.querySelector('.el-table__body-wrapper tbody');
            const rows = [...(corpo ? corpo.querySelectorAll('tr') : [])];
            const hora = arguments[0];
            const alvo = (arguments[1] || '').toLowerCase();
            for (let i = 0; i < rows.length; i++) {
              const texto = limpar(rows[i].innerText);
              const t = texto.toLowerCase();
              if (!texto.includes(hora) || (alvo && !t.includes(alvo))) continue;
              const fixa = wrap.querySelector('.el-table__fixed-right .el-table__body');
              const trFixa = fixa ? fixa.querySelectorAll('tr')[i] : null;
              const ops = trFixa || rows[i];
              const btns = [...ops.querySelectorAll('button, a, i, span, .el-button')];
              for (const b of btns) {
                const nome = limpar((b.innerText || '') + ' ' + (b.className || '')).toLowerCase();
                if (nome.includes('baixar') || nome.includes('download') || nome.includes('el-icon-download')) {
                  b.click();
                  return true;
                }
              }
            }
            return false;
            """,
            hora,
            nome_contem,
        )
        if not clicou:
            self._central.fechar_central_downloads()
            return None
        fim = time.time() + 180
        while time.time() < fim:
            for caminho in staging.iterdir():
                if not caminho.is_file() or caminho.name in antes:
                    continue
                if caminho.suffix.lower() == ".crdownload" or caminho.stat().st_size < 1000:
                    continue
                self._central.fechar_central_downloads()
                self.log("acao", "ok", f"Baixou a linha {hora}: {caminho.name}")
                return caminho
            time.sleep(1)
        self._central.fechar_central_downloads()
        raise TimeoutError(f"A linha {hora} foi concluída, mas o arquivo não chegou")

    def exportar_baixar(self, nome_contem: str) -> Path:
        """Gestão e Handover: pede o export e espera o arquivo desta consulta."""
        exportado = self.solicitar_exportacao(nome_contem)
        return self.colher_exportacao(nome_contem, exportado)

    def solicitar_exportacao(self, nome_contem: str) -> datetime:
        """Pede o arquivo e volta. A Central continua sem segurar os outros relatórios."""
        self._central.driver = self.driver
        self._central._snapshot_central_detalhes(nome_contem)  # noqa: SLF001
        self._central.fechar_central_downloads()
        exportado = self._central.exportar()
        self.log(
            "acao",
            "ok",
            f"Export solicitado {exportado:%Y-%m-%d %H:%M:%S}; a Central segue sozinha",
        )
        return exportado

    def colher_exportacao(self, nome_contem: str, exportado_em: datetime) -> Path:
        """Volta na Central e baixa a tarefa já pedida. Não clica em Exportar de novo."""
        self._central.driver = self.driver
        try:
            espera = max(60.0, float(os.getenv("SHEIN_CENTRAL_ESPERA_S", "10800") or "10800"))
        except ValueError:
            espera = 10800.0
        caminho = self._central.aguardar_e_baixar(
            staging=self.staging,
            nome_contem=nome_contem,
            exportado_em=exportado_em,
            linhas_antes=[],
            aceitar_desde=exportado_em,
            timeout_s=espera,
        )
        self.log("acao", "ok", f"Baixou {Path(caminho).name}")
        return Path(caminho)

from pathlib import Path
import re

src = Path("scripts/_mapear_pacote_problematico.py").read_text(encoding="utf-8")
m = re.search(r'DUMP_JS = r"""(.*?)"""', src, re.S)
assert m, "no dump"
out = Path("src/reports/sla_clientes/pacote_problematico/dump_js.py")
out.write_text(
    '"""JS Selenium para dump da tela pacote problemático."""\n\n'
    'DUMP_JS = r"""' + m.group(1) + '"""\n',
    encoding="utf-8",
)
print("wrote", out, "len", len(m.group(1)))

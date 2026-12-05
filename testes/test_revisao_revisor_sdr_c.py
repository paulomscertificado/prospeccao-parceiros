"""Revisão de 04/12/2026, conferência dos passos sdr-c1 e sdr-c2 (feita em 05/12/2026). Dados inventados.

- Exportação em Excel: a proteção contra fórmula do sdr-c2 achava a linha recém-escrita com aba[aba.max_row], e o
  max_row percorre a planilha inteira a cada linha (o tempo crescia com o quadrado das linhas: 5 mil linhas de 15
  colunas levavam 28 s, contra 0,1 s agora). Agora a célula é achada pelo número da linha.
"""

import io
import time

from openpyxl import load_workbook

from app import planilhas


def test_exportar_muitas_linhas_em_excel_nao_fica_lento():
    linhas = [[f"Escritorio {i}", i, "=1+2" if i % 1000 == 0 else "Recife"] for i in range(8000)]
    inicio = time.perf_counter()
    conteudo = planilhas.gerar_xlsx("Leads", ["Empresa", "Número", "Cidade"], linhas)
    demorou = time.perf_counter() - inicio
    assert demorou < 3, demorou  # antes: uns 15 s com estas 8 mil linhas (e minutos com 20 mil); agora, menos de 1 s
    aba = load_workbook(io.BytesIO(conteudo)).active
    assert (aba["A2"].value, aba["B8001"].value) == ("Escritorio 0", 7999)  # cada valor na sua linha
    formulas = [c for c in aba["C"] if c.value == "=1+2"]
    assert len(formulas) == 8 and {c.data_type for c in formulas} == {"s"}  # continua texto, nunca fórmula
    assert [c.row for c in formulas] == [i + 2 for i in range(0, 8000, 1000)]

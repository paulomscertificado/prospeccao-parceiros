"""O 1º contato escrito por uma pessoa em duas versões: o teste A/B das Empresas novas e dos textos prontos do ritmo
humanizado (pedido de 24/12/2026, "testar mensagens novas"; feito em 25/12/2026).

O teste da pergunta final (Campanha.cta_b) é das campanhas de parceria escritas pela IA. Aqui o texto inteiro é da equipe, e a
segunda versão também: nenhuma IA escreve nada.

- `Campanha.versoes` guarda o texto como estava na montagem: {"angulo": o do 1º toque, "a": {...}, "b": {...}}, sem "b" quando
  não há teste. Mudar o texto na tela depois não muda o que a campanha manda nem o que a conta mede.
- `Tarefa.versao` ("a" ou "b") vai em todos os toques da empresa, no WhatsApp e no e-mail: ela recebe uma versão só.
- Quem muda à mão o 1º contato de uma empresa, antes de ele sair, tira essa empresa da conta (`escrita_a_mao`).
- O teste é o par de textos, e não a campanha: as campanhas com as mesmas duas versões somam (aprendizado_contas._versoes), e
  mudar uma palavra começa outro teste.
"""
from __future__ import annotations

import hashlib
import json
import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .mensagens import ENVIADAS
from .modelos import Campanha, Mensagem, Tarefa

LETRAS = ("a", "b")
CAMPOS = ("whatsapp", "texto", "assunto", "email")  # o que uma versão pode ter; o ritmo humanizado usa texto e assunto


def guardar(angulo: str, a: dict, b: dict | None = None) -> str:
    """O valor de `Campanha.versoes`."""
    return json.dumps({"angulo": angulo, **{letra: {c: _quebras(v.get(c, "")) for c in CAMPOS if v.get(c)}
                                            for letra, v in (("a", a), ("b", b)) if v}}, ensure_ascii=False)


def ler(texto: str | None) -> dict | None:
    """As versões guardadas na campanha: {"angulo", "a", "b"} ("b" = None sem teste). None = campanha sem versões."""
    try:
        v = json.loads(texto or "null")
    except ValueError:
        return None
    if not isinstance(v, dict) or not v.get("angulo") or not isinstance(v.get("a"), dict):
        return None
    return {"angulo": v["angulo"], "a": v["a"], "b": v["b"] if isinstance(v.get("b"), dict) else None}


def em_teste(camp: Campanha | None) -> dict | None:
    """As duas versões da campanha, se ela tem o teste."""
    v = ler(camp.versoes) if camp is not None else None
    return v if v and v["b"] else None


def do_toque(versoes: dict | None, letra: str | None, angulo: str | None) -> dict | None:
    """O texto escrito para este toque, ou None: só o 1º contato tem versões."""
    return versoes[letra] if versoes and letra in LETRAS and angulo == versoes["angulo"] else None


def sortear(versoes: dict | None, campanha_id: int, leads: list[int], sem_canal=()) -> dict[int, str]:
    """A versão de cada empresa da campanha. Com o teste, metade para cada lado e por sorteio (sdr.metade_do_teste). Quem
    ainda não tem WhatsApp nem e-mail é sorteado à parte: senão, um lado podia ficar com quase todas as que não dá para
    contatar."""
    from .sdr import metade_do_teste

    if versoes is None or not versoes["b"]:
        return {i: "a" for i in leads} if versoes else {}
    parados = set(sem_canal)
    da_b = metade_do_teste(campanha_id, [i for i in leads if i not in parados]) | metade_do_teste(
        campanha_id, [i for i in leads if i in parados])
    return {i: "b" if i in da_b else "a" for i in leads}


def _quebras(texto: str) -> str:
    return (texto or "").replace("\r\n", "\n").replace("\r", "\n").strip()


def _iguala(versao: dict) -> dict:
    """A versão sem contar espaços e quebras de linha: a caixa de texto da tela os muda sozinha."""
    return {c: " ".join((versao.get(c) or "").split()) for c in CAMPOS if (versao.get(c) or "").strip()}


def iguais(a: dict, b: dict) -> bool:
    return _iguala(a) == _iguala(b)


def que_sai(a: dict, b: dict, canais) -> dict | None:
    """A versão B como sai pelos `canais` da campanha: o que ninguém recebe (o e-mail da campanha só de WhatsApp) fica como na
    A e não conta como diferença. None: por eles, as duas são iguais."""
    de_quem = {"whatsapp": ("whatsapp",), "assunto": ("email",), "email": ("email",), "texto": ("whatsapp", "email")}
    b = {campo: valor if any(c in canais for c in de_quem[campo]) else a.get(campo, "") for campo, valor in b.items()}
    return None if iguais(a, b) else b


def o_que_falta(a: dict, b: dict, canais) -> str:
    """O que impede o teste com estas duas versões, para avisar quem as escreveu (vazio = pode). Só não valem as frases de
    spam: os textos são da equipe, e os das Empresas novas têm preço."""
    from .sdr import texto_sem_spam

    if not all(v.strip() for versao in (a, b) for v in versao.values()):
        return "Teste A/B do 1º contato: preencha as duas versões, ou desligue o teste."
    if not all(texto_sem_spam(v) for versao in (a, b) for v in versao.values()):
        return ("Teste A/B do 1º contato: tire as frases de spam (\"excelente oportunidade\", \"promoção\", "
                "\"não perca\"...).")
    if que_sai(a, b, canais) is None:
        return ("Teste A/B do 1º contato: as duas versões estão iguais no que a campanha envia. Mude alguma coisa na versão B, "
                "ou desligue o teste.")
    return ""


def codigo(versao: dict) -> str:
    """O mesmo texto tem o mesmo código em qualquer campanha."""
    return hashlib.sha256(json.dumps(_iguala(versao), sort_keys=True).encode()).hexdigest()[:12]


def par(a: dict, b: dict) -> str:
    """O código do teste: as mesmas duas versões, mesmo com a A no lugar da B."""
    return hashlib.sha256("|".join(sorted((codigo(a), codigo(b)))).encode()).hexdigest()[:12]


# ---------------------------------------------------------------- como chamar cada versão

_FIM_DE_FRASE = re.compile(r"(?<=[.!?…])\s+|\s*\n\s*")


def _frases(texto: str | None) -> list[str]:
    return [f for f in (" ".join(x.split()) for x in _FIM_DE_FRASE.split(texto or "")) if f]


def nomes(a: dict, b: dict, encurtar=lambda texto: texto) -> tuple[str, str]:
    """Como chamar cada versão nas telas, depois de "o 1º contato" ou "a versão": pelo que só ela diz ('com "Quer emitir
    hoje?"'). A que só tem uma frase a menos é a 'sem "..."'. Vale o primeiro campo diferente: o texto do WhatsApp vem antes
    do assunto e do e-mail."""
    for campo, antes, depois in (("whatsapp", "", ""), ("texto", "", ""), ("assunto", "o assunto ", ""), ("email", "", " no e-mail")):
        da_a, da_b = _frases(a.get(campo)), _frases(b.get(campo))
        if da_a == da_b:
            continue
        so_a, so_b = [f for f in da_a if f not in da_b], [f for f in da_b if f not in da_a]
        if not so_a and not so_b:  # as mesmas frases em outra ordem: a partir de onde elas mudam
            n = next((i for i, (x, y) in enumerate(zip(da_a, da_b)) if x != y), min(len(da_a), len(da_b)))
            so_a, so_b = da_a[n:], da_b[n:]
        dita_a, dita_b = (f'{antes}"{encurtar(" ".join(so))}"{depois}' for so in (so_a, so_b))
        return (f"com {dita_a}" if so_a else f"sem {dita_b}", f"com {dita_b}" if so_b else f"sem {dita_a}")
    return "", ""


# ---------------------------------------------------------------- o texto mudado à mão

def escrita_a_mao(db: Session, t: Tarefa) -> bool:
    """O texto do 1º contato desta empresa foi mudado à mão: ela já não recebe nenhuma das versões, e sai da conta em todos os
    toques dela na campanha. Mudar os toques seguintes não tira, nem mudar ou reenviar o 1º contato depois que ele saiu por
    algum canal: a versão dela já foi (a mensagem que falhou não foi). Devolve se ela saiu de um teste A/B."""
    if not t.versao:
        return False
    versoes = ler(db.execute(select(Campanha.versoes).where(Campanha.id == t.campanha_id)).scalar())
    if versoes is None or (t.angulo or "") != versoes["angulo"]:
        return False
    if db.execute(select(Mensagem.id).where(
            Mensagem.campanha_id == t.campanha_id, Mensagem.lead_id == t.lead_id, Mensagem.direcao == "saida",
            Mensagem.angulo == t.angulo, Mensagem.status.in_(ENVIADAS)).limit(1)).first():
        return False
    for x in db.execute(select(Tarefa).where(Tarefa.campanha_id == t.campanha_id, Tarefa.lead_id == t.lead_id)).scalars():
        x.versao = None
    return versoes["b"] is not None


def fora_da_conta(db: Session, camp: Campanha) -> int:
    """Quantas empresas do teste tiveram o 1º contato mudado à mão."""
    versoes = em_teste(camp)
    return 0 if versoes is None else db.execute(select(func.count(Tarefa.lead_id.distinct())).where(
        Tarefa.campanha_id == camp.id, Tarefa.angulo == versoes["angulo"], Tarefa.versao.is_(None),
        Tarefa.status != "cancelada")).scalar() or 0

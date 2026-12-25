"""O pedido para sair: quando a resposta de um lead é mesmo um pedido para não receber mais mensagens.

Uma decisão só (`pede`), para as campanhas, para quem já está com a equipe e para o número oficial. Até 25/12/2026 qualquer "sair"
contava, e três coisas que não são pedido tiravam a empresa da lista:
- "sair" em outra conversa: "quanto vai sair o A1?", "vou sair agora, me liga amanhã", "quando sair o certificado do sócio";
- a opção de saída do robô dele: "0 - Sair", "digite SAIR para encerrar o atendimento";
- o nosso rodapé ("Descadastre-se"), na resposta por e-mail que traz a nossa mensagem embaixo.
Na dúvida ninguém continua recebendo: quem fala em sair sem pedir com clareza (`fala_em_sair`) não é tomado por robô, e a IA ou uma
pessoa lê. As frases de cada caso estão em testes/test_leitura_da_resposta.py."""

import re

from . import util

# ---------------------------------------------------------------- O que não foi ele quem escreveu

_LINK = re.compile(r"(?:https?://|www\.)\S+", re.I)  # o nosso traz /descadastrar/
# o rodapé dos nossos e-mails (email_smtp.rodape e visual.html_do_email), mesmo dobrado em duas linhas ou com ">" na frente
NOSSO_RODAPE = re.compile(
    r"n[ãa]o\s+quer\s+mais\s+receber\s+nossos\s+e-?mails\s*\?(?:[\s>]*(?:descadastre-se(?:[\s>]+em[\s>]+1[\s>]+clique)?\s*:?|clique\s+aqui))?"
    r"(?:[\s>]*[<(\[]?https?://\S+)?"
    r"|(?:se\s+n[ãa]o\s+quiser\s+mais\s+receber\s+nossos\s+e-?mails|para\s+n[ãa]o\s+receber\s+mais\s+e-?mails)\s*,[\s>]*responda"
    r"(?:[\s>]+esta[\s>]+mensagem)?[\s>]+com[\s>]+a[\s>]+palavra[\s>]+sair(?:[\s>]+e[\s>]+removeremos[\s>]+seu[\s>]+contato)?\.?"
    # o link do e-mail com visual: sozinho na linha, com o endereço ou no fim do texto. Sem isso, é o que a pessoa escreveria
    r"|n[ãa]o\s+quero\s+mais\s+receber\s+e-?mails(?=[\s>]*[<(\[]?https?://)(?:[\s>]*[<(\[]?https?://\S+)", re.I)
# o rodapé e o aviso legal do e-mail dele: "se você recebeu esta mensagem por engano, apague este e-mail"
_AVISO_LEGAL = re.compile(
    r"(?=(?:aviso\w*(?: \w+)?\W+)?(?:se|caso|para)\b)(?=.*\b(?:engano|equivoco|indevid\w+|por erro|destinatari\w+|informativos?|newsletters?|"
    r"descadastr\w+|cancelar (?:a|sua) inscricao)\b)(?!.*\b(?:me|meus?|minhas?|nosso)\b).*")

_SAIDA = r"(?:sair|parar|cancelar|encerrar|finalizar|descadastrar|stop)"
_TEM_SAIDA = re.compile(_SAIDA, re.I)
_BASTA = r"(?:basta|e so|so|favor|por gentileza) "
# o robô manda digitar: "digite 0 para sair", "é só responder SAIR", "escolha uma opção"
_TECLE = (rf"(?<!\w)(?<!nao )(?:(?:digite|tecle|pressione|aperte)\b|{_BASTA}(?:digitar|teclar|pressionar|apertar)\b)")
_ORDEM = re.compile(
    rf"{_TECLE}|(?<!\w)(?<!nao )(?<!um )(?<!o )(?:clique|toque) (?:aqui|abaixo|n[oa]s?|em|sobre|para|pra)\b|"  # não "foi um toque errado"
    r"(?<!\w)(?<!nao )(?:selecione|escolha) (?:[oa]s?|uma?|entre|abaixo|aqui|opcao|opcoes|\d+)\b|"  # nem "a escolha é de vocês"
    rf"(?<!\w){_BASTA}(?:clicar|tocar|selecionar|escolher)\b|"
    rf"(?<!\w)(?<!nao )(?:(?:envie|responda|escreva|mande)|{_BASTA}(?:enviar|responder|escrever|mandar|dizer))"
    rf"(?: (?:a|o|esta|essa|este|esse|com|por|da|ou|apenas|numero|mensagem|palavra|opcao|e-?mail)\b)*"
    rf":?\W{{1,3}}(?:{_SAIDA}|nao|\d{{1,2}} (?:para|pra))\b|"
    r"^(?:opcoes|menu|setores|departamentos)\b[^:,]{0,30}:(?:[^,]+,){2}")
_TECLE_PARA_SAIR = re.compile(rf"{_TECLE}.*\b{_SAIDA}\b|\b{_SAIDA}\b.*{_TECLE}")
# a tecla e o que ela faz: "[ SAIR ] encerrar atendimento" (entre colchetes ou com a marca invisível que só um robô põe) e, junto
# com mais coisas, "SAIR - encerrar atendimento". "Boa tarde! Sair, encerrar conversa" é ele pedindo
_ENCERRA = r" ?(?:(?:para|pra) )?(?:encerrar|finalizar|terminar|fechar)\b"
_TECLA_SAIR = re.compile(rf"(?:\[ ?sair ?\]|[\u200b-\u200f\u2060\ufeff] ?sair\b)[^\w,;.]*{_ENCERRA}")
_SAIR_ENCERRA = re.compile(rf"\bsair ?[-\u2013\u2014:=>]+{_ENCERRA} (?:\w+ )?(?:atendimento|conversa|chat|sessao|menu)\b")
_ESCOLHA = re.compile(r"\b(?:opc(?:ao|oes)|menu|escolh\w+|selecion\w+|botao|botoes)\b")
_DA_PESSOA = re.compile(r"\b(?:quero|queria|queremos|eu|ja (?:digit|mand|respond|ped|envi)\w+|pedi|digitei|mandei|respondi|"
                        r"(?:me|nos) (?:tir|remov|retir)\w+|(?:tir|remov|retir|exclu|apag|delet)\w+ (?:[oa] )?(?:meu|minha|nosso|nossa|a gente)|"
                        r"nao (?:funciona|adianta|abre|vai|existe|para|aceita)|parem)\b|\?$")
# uma opção do menu: "1 - Fiscal", "2) Pessoal", "(3) Contábil", "4️⃣ RH", "0 para sair", "C - Sair" (e não "e-CNPJ")
_NUMERO = r"[\[(#]? ?\d{1,2} ?[-\u2013\u2014).\]:=>|\u20e3]+ ?"
_LETRA = r"[a-z#](?: [-\u2013\u2014:=]|[):=]|-(?= )) ?"
_OPCAO = re.compile(rf"(?:{_NUMERO}|\d{{1,2}} (?:(?:para|pra) |(?=sair\b))|{_LETRA})(?=\w)")
_OUTRA_OPCAO = re.compile(rf"(?<=[^\w/]) ?(?=(?:{_NUMERO}|{_LETRA})[a-z])")  # "1 - Fiscal 2 - Pessoal 0 - Sair", tudo na mesma linha
# a opção sem número: "• Fiscal", "➡️ Pessoal", "- Sair", "[Sair]" (3 delas, ou 2 depois de "escolha"), ou só o nome do setor
_MARCADA = re.compile(r"[^\w\s\"'\u201c\u201d(]{1,5} ?(?=\w)")
_SETOR = re.compile(r"(?:(?:setor|departamento|depto|dep) )?(?:fiscal|contabil|contabilidade|pessoal|rh|financeiro|societario|legalizacao|"
                    r"trabalhista|comercial|"
                    r"administrativo|falar com (?:um |uma )?atendente|outros assuntos)\W*")
_SAIR_DO_MENU = re.compile(rf"(?:{_OPCAO.pattern}|{_MARCADA.pattern})?{_SAIDA}(?: (?:(?:d\w+|o|a|este|esse) )?(?:\w+ )?"
                           rf"(?:atendimento|menu|chat|conversa|fila|sessao|bot))?(?:\W+{_ENCERRA.strip()}.{{0,30}})?\W*")

# linha dobrada pelo programa de e-mail, ou escrita em duas: "quanto vai / sair o A1?"
_CONTINUA = re.compile(r"\b(?:[aeo]|[dn][aeo]s?|em|com|por|para|pra|que|se|eu|me|nos|nao|mais|ja|meu|minha|nosso|nossa|favor|v(?:ai|ao|ou)|"
                       r"quer(?:o|ia|emos)|gostaria|desejo|posso|pode|como|quanto|quando|pedi|receber|mande[m]?|envie[m]?|entre[m]?)$")
_CONTINUACAO = re.compile(r"(?:[aeo]s?|[dn][aeo]s?|dess[ae]s?|dest[ae]s?|daqui|disso|em|com|por|para|pra|que|mais|meu|minha|nosso|nossa|"
                          r"sua|receber|mensage\w+|contato)\b")


_FIM_DE_FRASE = re.compile(r"(?<=[.!?;])(?<!\b\d\.)(?<!\b\d\d\.) ")  # sem partir "1. Fiscal"
_TAMANHO = 3000


def _partes(texto: str) -> list[str]:
    """As frases e as opções do texto, comparáveis (`util.chave_texto`), uma por linha, ponto ou número de menu. Sem os links, o
    nosso rodapé e o negrito do WhatsApp (*SAIR*)."""
    if len(texto or "") > 2 * _TAMANHO:  # ninguém escreve tanto para pedir: vale o começo e o fim
        texto = texto[:_TAMANHO] + "\n" + texto[-_TAMANHO:]
    limpo = _LINK.sub(" ", NOSSO_RODAPE.sub("\n", re.sub(r"[*_~`]", "", texto or "")))
    linhas: list[list[str]] = []
    for paragrafo in re.split(r"\n[^\S\n]*\n", "\n".join(limpo.splitlines())):
        inicio = len(linhas)
        for linha in filter(None, map(util.chave_texto, paragrafo.splitlines())):
            if len(linhas) > inicio and not _OPCAO.match(linha) and (_CONTINUA.search(linhas[-1][-1]) or _CONTINUACAO.match(linha)):
                linhas[-1].append(linha)
            else:
                linhas.append([linha])
    partes = (p.strip() for linha in linhas for frase in _FIM_DE_FRASE.split(" ".join(linha)) for p in _OUTRA_OPCAO.split(frase))
    return [p for p in partes if p and not _AVISO_LEGAL.match(p)]


def _separar(texto: str) -> tuple[list[str], bool]:
    """(as frases da pessoa, é um robô oferecendo a saída?)."""
    partes = _partes(texto)
    teclas = {p for p in partes if _TECLA_SAIR.search(p) or len(partes) > 1 and _SAIR_ENCERRA.search(p)}
    ordens = {p for p in partes if (p in teclas or _ORDEM.search(p)) and not _DA_PESSOA.search(p)}
    menu = sum(bool(_OPCAO.match(p)) for p in partes) >= 2 or sum(bool(_SETOR.fullmatch(p)) for p in partes) >= 2 \
        or sum(bool(_MARCADA.match(p)) for p in partes) >= (2 if ordens or _ESCOLHA.search(" ".join(partes)) else 3)
    dela, saidas = [], [p for p in ordens if re.search(rf"\b{_SAIDA}\b", p)]
    for i, p in enumerate(partes):
        if (menu or i and ordens) and _SAIR_DO_MENU.fullmatch(p):
            saidas.append(p)
        elif p not in ordens and not (ordens and _OPCAO.match(p)):
            dela.append(p)
    so_isso = not re.search(r"\w", re.sub(_OI, "", " ".join(dela)))
    return dela, bool(saidas) and (menu or so_isso or any(p in teclas or _TECLE_PARA_SAIR.search(p) for p in saidas))


def texto_dele(texto: str) -> str:
    """O que a pessoa escreveu, comparável, sem link, sem o nosso rodapé e sem o que o robô manda digitar."""
    return " ".join(_separar(texto)[0])


def frases_dele(texto: str) -> list[str]:
    """As frases da pessoa, sem as opções numeradas de um menu ("1 - Quero ser cliente" não é ela que quer)."""
    dela = _separar(texto)[0]
    opcoes = [p for p in dela if _OPCAO.match(p)]
    return [p for p in dela if p not in opcoes] if len(opcoes) >= 2 else dela


def robo_oferece_a_saida(texto: str) -> bool:
    """"Digite SAIR para encerrar o atendimento", "1 - Fiscal / 2 - Pessoal / 0 - Sair": quem fala é um robô."""
    return bool(_TEM_SAIDA.search(texto or "")) and _separar(texto)[1]  # as contas do aprendizado leem milhares de mensagens


# ---------------------------------------------------------------- O pedido

_CORTESIA = r"(?:por (?:favor|gentileza)|pfv?r?|pf|obg|obrigad\w*|grat[ao])"
_OI = rf"(?:(?:oi+e?|ola|opa|bom dia|boa (?:tarde|noite)|tudo (?:bem|bom)|favor|ok|okay|{_CORTESIA})(?:\W+|$)){{0,6}}"
_ACABA = rf"(?= ?(?:[^\w ]|$)| {_CORTESIA}\b)"
_FIM = rf"(?=(?:\W*{_CORTESIA}){{0,3}}\W*(?:\n|$))"  # acaba a frase: "me tira", mas não "me tira por favor uma dúvida"
_DESTA = r"d(?:[aeo]s?|ess[ae]s?|est[ae]s?|aquel[ae]s?|e (?:suas?|seus?))"
# a nossa lista; "lista de espera", "cadastro do sócio" e "cadastro de MEI" são de outro assunto
_ENVIOS = (r"(?:listas?(?! de (?:espera|soci\w+|presenca|compras?|convidad\w+|documentos?)\b)|avisos?|mensage(?:m|ns)|disparos?|envios?|mailing|"
           r"transmiss(?:ao|oes)|newsletter|propagandas?)\b")
_CADASTRO = (r"(?:contatos?|base|cadastros?)\b(?! (?:de (?!voces?\b|vcs?\b|contato|cliente|lead|parceir)|"
             r"d[ao]s? (?:soci|receita|prefeitura|simples|cliente)|"
             r"errad|nacional|estadual|municipal))")
_DA_LISTA = rf"{_DESTA} (?:\w+ ){{0,2}}?(?:{_ENVIOS}|{_CADASTRO})"
# só com um verbo de pedido junto: "preciso sair daqui a pouco" e "é pra sair do grupo?" são outra conversa
_DAQUI = (rf"(?:{_DA_LISTA}|d(?:aqui(?! (?:a|as|pra|para)\b)|ai|isso|isto)\b|{_DESTA} (?:\w+ )?grupos?\b(?! (?:d[aeo]s? outr|economico|empresarial)))")
_E_MAIS = (rf"(?= (?:agora|ja|mesmo|hoje|viu|ta|ok|urgente|kk\w*|rs\w*)(?:{_ACABA}| {_DAQUI}))|"
           r"(?= (?:pois|porque|pq|nao|faz|ha|e (?:nao|par\w+|nada|(?:(?:voces?|vcs?) )?(?:ainda )?continu\w+)|"
           r"(?:\d+|duas|tres|varias|muitas) vezes)\b)")
_E_SO = rf"(?:{_ACABA}|{_E_MAIS})"
_QUERO = (r"(?:quer(?:o|ia|emos|iamos)|qe?ro|kero|desej(?:o|amos|aria)|gostaria(?:mos)? de|prefir(?:o|imos)|preferia|"
          r"solicit(?:o|amos|ei)|peco|ped(?:i|imos)|mand(?:o|ei)|envi(?:o|ei)|respond(?:o|i)|escrev(?:o|i)|digit(?:o|ei|ar)|falei|"
          r"(?:tenho que|preciso|adianta|estou|to|estamos) ped(?:ir|indo)|opcao|resposta)"
          r"(?: (?:para|pra|p|de|a|palavra|e|eu|so|muito|mesmo|apenas|ja|me)){0,4}")
_COMO = (r"(?:como (?:(?:eu|se) )?(?:(?:faco|faz|fazer|fazemos|posso|consigo)(?: eu)? )?(?:(?:para|pra|p) )?|pode(?:m)? me |(?:me|nos) ajud\w+ a )")
_TIRA = r"(?:tir|remov|retir|exclu|delet|apag)(?:a|e|i|em|am|ar|er|ir|ue|uem|assem|essem|issem)"
_ONDE_FALAM = r"(?:numero(?: de (?:telefone|whats\w*|celular))?|contato|nome|telefone|celular|whats\w*|zap|e-?mail|endereco|cadastro)"
_MEU = rf"(?:[oa] )?(?:(?:meu|minha|nosso|nossa) {_ONDE_FALAM}|(?:este|esse) (?:numero|contato))"
_MANDAR = r"(?:mand|envi|escrev|cham|incomod|perturb)"
_QUAIS = r"(?:[oa]s?|ess[ae]s?|est[ae]s?|su[ae]s?|nenhum\w*|tod[oa]s [oa]s)"
_MENSAGENS = r"(?:mensage(?:m|ns)|msgs?|avisos?|e-?mails?|propagandas?|notificac(?:ao|oes)|contatos?|ofertas?|spams?)"
# "não quero mais contato", "... e-mails de vocês"; não "... contato com a certificadora atual"
_NOSSAS = (rf"(?:{_ACABA}|(?= (?:(?:de|com) (?:voces?|vcs?|propaganda|marketing|divulgacao)|suas?|seus?|d?aqui|assim|como ess\w+|dess\w+|dest\w+|"
           r"nenhum\w*)\b))")
# "não me mande áudio", "não quero receber boleto", "o emissor para de mandar a nota", "não entre em contato com ele": outra conversa. O
# que vem depois de "mensagem" ou de "nada" não conta: "não quero mais mensagem de certificado"
_OUTRA_COISA = (rf"(?! (?:(?:(?!{_MENSAGENS}|nada\b)\w+ ){{0,4}}?(?:audios?|videos?|fotos?|boletos?|pix|cheques?|comiss(?:ao|oes)|descontos?|dinheiro|"
                r"propostas?|contratos?|orcamentos?|tabelas?|certificados?|tokens?|cartao|senhas?|arquivos?|documentos?|guias?|notas?|nfs?|nfe|"
                r"ligac(?:ao|oes)|conteudo|clientes?|soci[oa]s?|el[ae]s?|correio|telefone|fixo|virus|emitir|funcionar|aparecer|sair|"
                r"se preocupar|de um)"
                r"|(?:(?:para |pra |n)?o|por|pro|em) e-?mail)\b)")

# outro "sair", que sai do texto antes de procurar: "quando sair o certificado", "o sócio vai sair", "não quero sair", "me avisa
# quando o certificado / sair, por favor" (a linha que o e-mail dobrou)
_OUTRO_SAIR = re.compile(
    r"(?<!\w)(?:quando|assim que|aguard\w+|quanto)(?:[ \n][\w-]+){1,12}\nsair+\b|"
    r"(?<!\w)(?:v(?:ai|ao)|iam?|iria|acab\w+ de|quando|assim que|se|antes de(?: eu)?|depois de|"
    r"(?:nao|nem|nunca) (?:quero|queremos|vou|vamos|pretendo|preciso|pedi|desejo)(?: mais)?(?: (?:para|pra|de))?) sair+\b")

# Pedidos para parar em qualquer lugar do texto (sem acento e em minúsculas), quando não são de outra coisa
FRASES_SAIR = [
    "nao me mande", "nao autorizo", "nao quero contato", "nao entrem? em contato", "nao entrem? mais em contato", "nao me procure",
    "nao nos procure", "nao me chame mais", "nao chamem mais", "parem? de", r"remova\w*", "remover (?:meu|nosso)", "(?:tir|retir)em? meu numero",
]
_PEDIDOS = [
    rf"(?<!\w)(?:{'|'.join(FRASES_SAIR)})m?\b{_OUTRA_COISA}",
    # "SAIR", "sair por favor", "boa tarde, sair", "0 - sair" (só isso: é ele respondendo)
    rf"^\W*{_OI}(?:digite\W+|\d{{1,2}}\W+)?sair+\b(?! (?:por )?(?:quanto|qto|qnt)\b| mais (?:barato|caro|em conta)| (?:hoje|ainda|amanha|com [oa]s?) |"
    r" e (?!nao|par|me\b|nos\b|tir|remov|exclu|apag|delet|cancel|encerr|obrig)| daqui (?:a|as|pra|para)\b|"
    rf" d[aeo]s? (?!(?:\w+ ){{0,2}}?(?:{_ENVIOS}|{_CADASTRO}|"  # não "sair do MEI"
    r"(?:grupos?|sistema|programa|site|whats\w*|zap|e-?mails?|campanhas?)\b)))",
    rf"[^\w ] ?{_OI}sair+\b{_ACABA}",  # "exclui meu número, sair", "resposta: SAIR"
    # "quero sair", "gostaria de sair da lista", "já pedi pra sair", "respondi SAIR 3 vezes"; não "quero sair da certificadora"
    rf"(?<!\w){_QUERO} sair+\b(?:{_E_SO}| {_DAQUI}| {_DESTA}(?: (?:sistema de voces|whats\w*|zap|e-?mail|campanha)\b|{_ACABA}))",
    rf"(?<!\w){_COMO}sair+\b(?:{_ACABA}| {_DAQUI})",  # "como faço para sair?"; não "tem como sair hoje?"
    rf"(?:^\W*{_OI}|[^\w ] ?)posso sair+\b{_ACABA}",  # não "estou numa reunião e não posso sair"
    rf"(?<!\w)(?<!pare de )sair+ {_DA_LISTA}",  # "vou sair da lista", "me ajuda a sair dessa lista"
    rf"(?<!\w)(?:unsubscribe|opt[- ]?out|desinscr\w+)\b(?:{_E_SO}| {_DAQUI})",
    # "descadastrar", "já descadastrado"; não "fui descadastrado do portal" nem "não me descadastre"
    r"(?<!\w)(?<!nao )(?<!nao me )(?<!fui )(?<!foi )(?<!foram )(?<!esta )(?<!estava )descadastr\w*\b"
    r"(?! (?:[oa]s?|uma?) (?!meu|minha|noss|numero|contato|e-?mail|telefone|whats|zap|nome|celular|cadastro|empresa))",
    rf"(?<!\w)(?:nao|n) (?:quer(?:o|emos|ia)|desej(?:o|amos)|gostaria(?:mos)? de)(?: mais)? (?:receber|ser contat\w+)\b"
    rf"(?! (?:por|pel[oa]|n[ao]) ){_OUTRA_COISA}",
    rf"(?<!\w)(?:nao|n) (?:quer(?:o|emos)|desej(?:o|amos)) mais (?:{_QUAIS} )?{_MENSAGENS}\b{_NOSSAS}",
    rf"(?<!\w)(?:chega de|sem mais) (?:{_QUAIS} )?{_MENSAGENS}\b{_NOSSAS}",
    r"(?<!\w)(?:gostaria(?:mos)? de|prefiro) nao (?:mais )?receber\b(?! (?:por|pel[oa]|n[ao]) )",
    r"(?<!\w)quer(?:o|emos) parar de receber\b",
    r"(?<!\w)cancelar (?:o recebimento|os? envios?|a inscricao(?! (?:estadual|municipal)))\b",
    rf"(?<!\w)nao (?:(?:me|nos) )?contat(?:ar|e|em)\b(?: mais)?{_ACABA}",
    rf"(?<!\w)(?<!nao )podem? parar\b{_ACABA}",
    rf"(?<!\w)(?<!nao )deix(?:a|e|em) de (?:(?:me|nos) )?{_MANDAR}\w*(?: (?:{_QUAIS} )?(?:{_MENSAGENS}|isso)\b|{_ACABA})",
    rf"(?<!\w)ped(?:i|imos) (?:para|pra) (?:(?:voces|me|nos) )*(?:nao|parar(?:em)? de) (?:(?:me|nos) )?{_MANDAR}\w* (?:mais|mensage|nada)",
    # "não me mandem mais", "favor não enviar mais", "nunca mais me mande mensagem"; não "não me chama mais nesse número, meu novo é ..."
    # nem o robô da fila: "não envie mais mensagens até ser atendido"
    rf"(?<!\w)nao (?:(?:me|nos) )?{_MANDAR}(?:e|em|am|a|ar|er) mais\b(?! n?(?:ess|est)[ea] .{{0,40}}\b(?:nov[oa]|desativ\w+|mudou)\b)"
    rf"(?!(?: \w+){{0,3}},? (?:ate|senao|enquanto)\b){_OUTRA_COISA}",
    rf"(?<!\w)nunca mais (?:(?:me|nos) )?{_MANDAR}(?:e|em|am|a)\b{_OUTRA_COISA}",
    rf"(?<!\w)(?:para|pare|parem|(?:podem?|favor) parar) (?:de|com) (?:(?:me|nos|as|os|ess[ae]s?|isso) )*(?:{_MANDAR}\w*|mensage\w+)\b{_OUTRA_COISA}",
    rf"(?<!\w)(?:me|nos) {_TIRA}(?:(?: {_CORTESIA})? {_DAQUI}|{_FIM})",  # "me tirem da lista", "nos remover dessa lista", "me exclui"
    rf"(?<!\w){_QUERO} (?:ser|sermos) (?:tirad|retirad|removid|excluid|apagad)[oa]s? {_DAQUI}",
    rf"(?<!\w){_TIRA}-(?:me|nos)(?: {_DAQUI}|{_FIM})",
    rf"(?<!\w){_TIRA} (?:{_MEU} {_DA_LISTA}|{_DESTA} (?:\w+ ){{0,2}}?{_ENVIOS})(?: de voces)?{_ACABA}",
    rf"(?<!\w){_TIRA} {_MEU}(?: (?:d?ai|d?aqui|disso))?{_ACABA}",  # "favor retirar meu contato"; não "tira meu telefone do certificado"
    rf"(?<!\w)(?:exclusao|remocao|retirada) d(?:[oa] )?(?:meu|minha|nosso|nossa|est[ea]|ess[ea]) {_ONDE_FALAM}\b"
    r"(?! d[ao]s? (?:certificado|contrato|nota|site))",
]
_PEDE = re.compile("|".join(_PEDIDOS))
# no começo de qualquer frase: "PARE", "Agradecemos o contato. Parem", "cancelar", "remover meu contato", "retirar do cadastro"; "cancelar
# a reunião" e "remover o sócio" são de outro assunto
_PEDE_NA_FRASE = re.compile(
    rf"\W*{_OI}(?:(?:parar|pare|parem|stop)\b(?! (?:para|pra|n[ao]s?|[ao]s? empresa) ){_OUTRA_COISA}|"
    rf"{_TIRA} {_DESTA} {_CADASTRO}(?: de voces)?{_ACABA}|"
    rf"(?:cancelar|remover)\b(?! ?\?)(?:{_FIM}|{_E_MAIS}| {_DA_LISTA}| (?:a |minha )?assinatura{_ACABA}|"
    rf" (?:{_QUAIS} )?(?:(?:meus?|minhas?|nossos?|nossas?) )?"
    rf"(?:numero|contato|cadastro|inscricao|recebimento|{_MENSAGENS}|disparos?|envios? (?:de|dess[ae]s?|dest[ae]s?|das?) mensage\w+)\b"
    r"(?! (?:estadual|municipal)\b| d[aeo]s? (?:\w+ )?(?:soci\w+|clientes?|cnpj|cpf|mei)\b| com [ao]s? )))")

# Na dúvida: qualquer jeito de falar em sair, parar ou não querer mais. Só serve para não tomar a pessoa por robô, então é largo
_CONTATO = r"(?:mand|envi|entr|procur|cham|lig|incomod|escrev|perturb|contat|insist)"
_FALA_EM_SAIR = re.compile("|".join((
    r"(?<!\w)(?:sair\w*|descadastr\w*|desinscr\w*|unsubscribe|opt[- ]?out|remov(?:a|e|er|am|em)\b|retir(?:a|e|em|ar|assem)\b|"
    r"exclu(?:a|i|am|ir|sao)\b|(?:ser|sermos|sejam?) (?:tirad|retirad|removid|excluid|apagad)|"  # não "você foi removido do menu"
    r"cancel(?:a|e|em|ar)\b|parem?\b|parar\b|para (?:de|com) |bloque(?:ia|ie|iem|ar)\b|spam\b|denunci\w+|"
    r"em paz\b|interromp\w+|suspend(?:a|e|em|am|er)\b|chega de\b|deix(?:a|e|em|ar) de\b)",
    r"(?<!\w)(?:nao|n) (?:quer\w*|desej\w+|gostaria\w* de|autoriz\w+) (?:(?:mais|que|ser|ter|as?|os?|nenhum\w*|d?ess[ae]s?) )*"
    r"(?:receb|mensage|msg|avis|e-?mail|contat|propagand|nada|isso|ligac|incomod|perturb|uso|envi|voces? )",
    rf"(?<!\w)(?:nao|n) (?:(?:me|nos|mais|favor|e (?:para|pra)) )*{_CONTATO}\w*(?: (?:mais|nada|msgs?|mensage\w+|propagand\w+|e-?mails?|em contato)\b|"
    rf"{_ACABA})",
    r"(?<!\w)(?:nao respond\w+|sem) mais\b",
    r"(?<!\w)(?:me|nos) (?:tir|remov|retir|exclu|apag|delet|esquec|bloque)\w*",
    r"(?<!\w)(?:tir|remov|retir|exclu|apag|delet|esquec|elimin)\w* (?:(?:d?[oa]s?|tod[oa]s [oa]s) )?(?:meus?|minhas?|nossos?|nossas?)\b",
)))
_SO_ISSO = re.compile(rf"\W*{_OI}(?:sai|tir[ae]|encerr(?:ar?|e|em)|chega|para|ja deu|basta)(?: (?:fora|daqui|contato|{_CORTESIA}))*\W*")
# "se não enviar mensagem em 5 minutos, o atendimento será encerrado": condição do robô, não pedido
_CONDICAO = re.compile(r"(?<!\w)(?:se|caso|quando|enquanto) (?:(?:voce|vc|o senhor|a senhora|o cliente|ainda) )?nao \w+")


def pede(texto: str) -> bool:
    """É um pedido claro para não receber mais mensagens?"""
    dele = frases_dele(texto)
    for junto in ("\n", " "):
        t = _OUTRO_SAIR.sub(" ", junto.join(dele))
        if _PEDE.search(t):
            return True
    return any(_PEDE_NA_FRASE.match(f) for f in dele) or bool(
        re.fullmatch(rf"\W*(?:(?:digite|\d{{1,2}})\W+)?(?:sair+|parar|cancelar|descadastrar|stop)\W*", util.chave_texto(texto)))


def fala_em_sair(texto: str) -> bool:
    """Fala em sair, parar ou ser retirado da lista, com pedido claro ou não."""
    dele = _separar(texto)[0]
    return any(map(_SO_ISSO.fullmatch, dele)) or bool(_FALA_EM_SAIR.search(_CONDICAO.sub(" ", " ".join(dele))))

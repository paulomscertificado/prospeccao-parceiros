"""Endereços que o servidor abre a pedido de quem usa o sistema: o site de um lead (pesquisa e enriquecimento,
app/pesquisa.py e app/prospeccao.py) e o servidor de e-mail digitado na tela E-mail ("Outro provedor").

Quem abre é o próprio servidor. Um nome que leva a ele mesmo (localhost) ou à rede interna abriria os serviços de
dentro (banco, WhatsApp Leads, API de licenças) para quem cadastrou o endereço: o site do lead pode ser editado por
quem tem leads.editar (também de outras marcas, no white label) e vem das importações. Por isso o nome é procurado no
DNS e TODOS os endereços que voltam precisam ser da internet (ipaddress.is_global): nada de 127.x, 10.x, 172.16-31.x,
192.168.x, 169.254.x, ::1, fc00::/7... Na dúvida (o nome não existe ou o DNS não respondeu), não conecta. Sites de
escritórios e servidores de e-mail de verdade (Gmail, Outlook, Hostinger...) passam normalmente.
A arte da Renovação tem a conferência dela (renovacao.endereco_publico: só https e nunca pelo número).
"""

import ipaddress
import socket

import httpx

SUFIXOS_INTERNOS = (".localhost", ".local", ".internal", ".lan", ".home", ".arpa")


class ForaDaInternet(httpx.RequestError):
    """O pedido nem saiu: o endereço leva a este servidor ou à rede interna (ou o nome não existe)."""


def _enderecos(host: str) -> set[str]:
    """Os IPs do nome, pelo mesmo DNS que a conexão usa (um número escrito direto volta ele mesmo)."""
    return {i[4][0] for i in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)}


def _da_internet(ip: str) -> bool:
    endereco = ipaddress.ip_address(ip.split("%")[0])
    if endereco.version == 6 and endereco.ipv4_mapped:  # ::ffff:127.0.0.1 é o 127.0.0.1 (Pythons antigos erravam)
        endereco = endereco.ipv4_mapped
    return endereco.is_global


def host_publico(host: str) -> bool:
    """O nome (ou o número) leva só a endereços da internet."""
    host = (host or "").strip().lower().rstrip(".")
    if not host or host == "localhost" or host.endswith(SUFIXOS_INTERNOS):
        return False
    try:
        enderecos = _enderecos(host)
        return bool(enderecos) and all(_da_internet(e) for e in enderecos)
    except (OSError, UnicodeError, ValueError):
        return False


def _conferir_pedido(pedido: httpx.Request) -> None:
    """Gancho do httpx: roda antes de cada pedido, inclusive de cada redirecionamento."""
    host = pedido.url.raw_host.decode("ascii", "replace")
    if pedido.url.scheme not in ("http", "https") or not host_publico(host):
        raise ForaDaInternet(f"{host} não é um endereço da internet", request=pedido)


# httpx.Client(..., event_hooks=rede.SO_INTERNET): o site e cada redirecionamento dele são conferidos antes do pedido
SO_INTERNET = {"request": [_conferir_pedido]}

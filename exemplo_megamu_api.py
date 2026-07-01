#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Exemplo autossuficiente de como consultar a API do dashboard do MEGAMU.

O QUE FAZ
---------
Manda um POST para o dashboard do MEGAMU com uma ou mais contas
(login + key + keyM) e imprime as informacoes de cada personagem:
online, servidor, mapa (traduzido), coordenada, guild, ultima morte etc.

COMO USAR
---------
1. Tenha Python 3 instalado (so usa a biblioteca padrao, nao precisa instalar nada).
2. Edite a lista CONTAS la embaixo com os seus dados reais.
3. Rode no terminal:

       python exemplo_megamu_api.py

DE ONDE VEM key / keyM
----------------------
Do config.ini do launcher do MEGAMU:
   %LocalAppData%\\Programs\\MEGAMU\\config.ini
   - secao [accounts]   -> a "key"  de cada login
   - secao [accountsM]  -> a "keyM" de cada login
"""

import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


# ============================================================================
# CONFIGURACAO — edite aqui
# ============================================================================

# Endpoint da API do dashboard do MEGAMU.
API_URL = "https://dashboard.megamu.net/dashboard-s14/data1.4.php"

# Versao do protocolo (fixa).
VERSION = "1.4"

# Tempo maximo de espera pela resposta (segundos).
TIMEOUT = 8

# Lista de contas a consultar. Pode colocar quantas quiser — o POST vai em lote.
# Cada conta: {"login": ..., "key": ..., "keyM": ...}
CONTAS = [
    {"login": "minhaconta", "key": "SUA_KEY", "keyM": "SUA_KEYM"},
    # {"login": "outraconta", "key": "SUA_KEY", "keyM": "SUA_KEYM"},
]


# ============================================================================
# TABELA DE MAPAS — traduz o numero do "map" para o nome do mapa
# ============================================================================

MAP_NAMES = {
    "0": "Lorencia", "1": "Dungeon", "2": "Devias", "3": "Noria",
    "4": "Lost Tower", "6": "Survive", "7": "Atlans", "8": "Tarkan",
    "9": "Devil Square", "10": "Icarus",
    "11": "Blood Castle", "12": "Blood Castle", "13": "Blood Castle",
    "14": "Blood Castle", "15": "Blood Castle", "16": "Blood Castle",
    "18": "Chaos Castle", "19": "Chaos Castle", "20": "Chaos Castle",
    "21": "Chaos Castle", "22": "Chaos Castle", "23": "Chaos Castle",
    "24": "Kalima 1", "25": "Kalima 2", "26": "Kalima 3", "27": "Kalima 4",
    "28": "Kalima 5", "29": "Kalima 6", "30": "Castle Siege",
    "31": "Land of Trials", "32": "Devil Square", "33": "Aida",
    "34": "Crywolf", "36": "Kalima 7", "37": "Kanturu 1", "38": "Kanturu 2",
    "39": "Kanturu 3", "40": "Coliseum", "41": "Battle", "42": "Refuge",
    "45": "Illusion T.", "46": "Illusion T.", "47": "Illusion T.",
    "48": "Illusion T.", "49": "Illusion T.", "50": "Illusion T.",
    "51": "Elbeland", "52": "Blood Cast.", "53": "Chaos Cast.",
    "56": "Swamp of Ca.", "57": "Raklion", "58": "Raklion",
    "62": "Santa Town", "63": "Vulcanus", "64": "Duel Arena",
    "65": "Coliseum", "66": "Ice Temple", "67": "Double Goer",
    "68": "Double Goer", "69": "Imperial G.", "70": "Imperial G.",
    "71": "Imperial G.", "72": "Imperial G.", "79": "L. Market",
    "80": "Karutan 1", "81": "Karutan 2", "82": "Double Goer",
    "83": "Double Goer", "84": "Double Goer", "85": "Double Goer",
    "86": "Double Goer", "87": "Double Goer", "88": "Double Goer",
    "89": "Double Goer", "90": "Double Goer", "91": "Acheron",
    "92": "Acheron", "95": "Deventer", "96": "Deventer",
    "97": "Chaos Castle", "98": "Illusion T.", "99": "Illusion T.",
    "100": "Urk Mountain", "101": "Urk Mountain", "102": "Devil Square",
    "110": "Nars", "112": "Ferea", "113": "Nixies Lake",
    "114": "Instance Zone", "115": "Labyrinth",
    "116": "Deep Dungeon 1", "117": "Deep Dungeon 2", "118": "Deep Dungeon 3",
    "119": "Deep Dungeon 4", "120": "Deep Dungeon 5", "121": "Trial Area",
    "122": "Swamp of Dar.", "123": "Kubera Mine 1 (Fire)",
    "124": "Kubera Mine 2", "125": "Kubera Mine 3 (Earth)",
    "126": "Kubera Mine 4 (Wind)", "127": "Kubera Mine 5 (Dark)",
    "128": "Atlans Abyss 1", "129": "Atlans Abyss 2", "130": "Atlans Abyss 3",
    "131": "Scorched Can.",
}


def nome_do_mapa(map_value):
    """Converte o numero do mapa para o nome. Mapa desconhecido -> 'Mapa N'."""
    if map_value is None:
        return None
    map_id = str(map_value).strip()
    if not map_id:
        return None
    return MAP_NAMES.get(map_id, f"Mapa {map_id}")


# ============================================================================
# A REQUISICAO — monta e envia o POST
# ============================================================================

def consultar(contas):
    """Faz o POST em lote e devolve o dict {login: dados_do_personagem}.

    Corpo enviado (form-urlencoded), arrays paralelos:
        accounts[] = login da conta
        keys[]     = key  da conta
        keysM[]    = keyM da conta
        version    = 1.4
    A posicao N de cada array pertence a MESMA conta.
    """
    payload = {
        "accounts[]": [c["login"] for c in contas],
        "keys[]":     [c["key"] for c in contas],
        "keysM[]":    [c["keyM"] for c in contas],
        "version":    VERSION,
    }
    # doseq=True faz repetir accounts[]=..&accounts[]=.. (essencial para os arrays).
    body = urlencode(payload, doseq=True).encode("utf-8")

    request = Request(
        API_URL,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "Mozilla/5.0",  # obrigatorio: sem isso o servidor recusa
        },
        method="POST",
    )

    with urlopen(request, timeout=TIMEOUT) as response:
        parsed = json.loads(response.read().decode("utf-8"))

    # A resposta vem como {"chars": {login: {...campos...}}}.
    return parsed.get("chars") or {}


# ============================================================================
# EXIBICAO — imprime as informacoes de cada personagem
# ============================================================================

def parse_online(value):
    """online vem como string: '1' = online; qualquer outra coisa = offline."""
    return str(value).strip() == "1"


def coordenada(c):
    """Junta x e y numa string 'x, y' (None se faltar algum)."""
    x = str(c.get("x")).strip() if c.get("x") is not None else ""
    y = str(c.get("y")).strip() if c.get("y") is not None else ""
    if not x or not y:
        return None
    return f"{x}, {y}"


def mostrar(login, c):
    print("=" * 50)
    print(f"Conta:       {login}")
    if not c:
        print("  (sem dados — login/key/keyM errados ou conta nao retornada)")
        return
    online = parse_online(c.get("online"))
    print(f"  Status:     {'ONLINE' if online else 'offline'}")
    print(f"  Servidor:   Sv{c.get('server')}" if c.get("server") else "  Servidor:   -")
    print(f"  Mapa:       {nome_do_mapa(c.get('map')) or '-'}")
    print(f"  Coordenada: {coordenada(c) or '-'}")
    print(f"  Resets:     {c.get('reset', '-')}")
    print(f"  Guild:      {c.get('guild') or '-'}")
    print(f"  Ult. morte: {c.get('lastDeath') or '-'}  (por {c.get('lastDeathName') or '-'})")
    print(f"  Ult. ataque:{c.get('lastAttack') or '-'}  (por {c.get('lastAttackName') or '-'})")


def main():
    try:
        chars = consultar(CONTAS)
    except (HTTPError, URLError) as exc:
        print(f"Erro de rede ao consultar a API: {exc}")
        return
    except (json.JSONDecodeError, OSError) as exc:
        print(f"Resposta invalida da API: {exc}")
        return

    # A API normaliza o login para minusculo na chave do dict.
    for conta in CONTAS:
        login = conta["login"]
        dados = chars.get(login) or chars.get(login.lower())
        mostrar(login, dados)

    # Descomente para ver o JSON cru completo (todos os campos):
    # print("\nJSON cru:")
    # print(json.dumps(chars, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

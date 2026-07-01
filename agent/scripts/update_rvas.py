#!/usr/bin/env python
"""Atualiza os RVAs IL2CPP do agente apos um update do MEGAMU.

A cada atualizacao do jogo o `GameAssembly.dll` e recompilado e os RVAs (enderecos
de codigo) mudam — os offsets ficam defasados e o agente trava em
"Waiting for MLoginUI.Instance..." (TypeInfo* vem lixo). Este script:

  1. Localiza o `GameAssembly.dll` + `global-metadata.dat` instalados.
  2. Roda o Il2CppDumper neles (num diretorio temporario).
  3. Extrai os RVAs das classes/metodos que o agente usa (lidos das chaves ja
     presentes em `config.json` -> generico/futuro-proof).
  4. Grava os novos RVAs em `config.json` (decimal) e no `DEFAULT_CONFIG` de
     `src/relogbot/config_manager.py` (hex).

IMPORTANTE: os *offsets de campo* (`offsets.py`) NAO sao tocados. Eles mudam so
quando o build adiciona/reordena campos de classe — nesse caso e preciso recalibrar
a mao comparando o `dump.cs` novo (ver agent/docs/implementation-guide.md). Este
script avisa se algum RVA nao for encontrado, o que costuma indicar build muito
diferente (ai vale conferir os offsets tambem).

Uso:
    python scripts/update_rvas.py
    python scripts/update_rvas.py --dumper "C:\\...\\Il2CppDumper.exe"
    python scripts/update_rvas.py --game "C:\\...\\bin\\GameAssembly.dll" \
        --metadata "C:\\...\\global-metadata.dat"
    python scripts/update_rvas.py --keep-dump   # nao apaga o dump gerado
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]          # agent/
CONFIG_JSON = ROOT / "config.json"
CONFIG_MANAGER = ROOT / "src" / "relogbot" / "config_manager.py"


def _localappdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))


def _userprofile() -> Path:
    return Path(os.environ.get("USERPROFILE", str(Path.home())))


def find_game(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    candidates = [
        _localappdata() / "Programs" / "MEGAMU" / "bin" / "GameAssembly.dll",
        _localappdata() / "MEGAMU" / "bin" / "GameAssembly.dll",
    ]
    for c in candidates:
        if c.is_file():
            return c
    raise SystemExit(
        "GameAssembly.dll nao encontrado. Passe --game com o caminho do binario do jogo."
    )


def find_metadata(explicit: str | None, game: Path) -> Path:
    if explicit:
        return Path(explicit)
    # Caminho padrao relativo ao GameAssembly.dll (pasta bin/).
    guess = game.parent / "MEGAMU_Data" / "il2cpp_data" / "Metadata" / "global-metadata.dat"
    if guess.is_file():
        return guess
    # Procura por qualquer global-metadata.dat sob a pasta do jogo.
    for found in game.parent.rglob("global-metadata.dat"):
        return found
    raise SystemExit(
        "global-metadata.dat nao encontrado. Passe --metadata com o caminho do arquivo."
    )


def find_dumper(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    roots = [_userprofile() / "Downloads", _userprofile() / "Desktop", _userprofile()]
    for root in roots:
        if not root.exists():
            continue
        # Prefere o x64 (Il2CppDumper.exe) sobre o x86.
        matches = sorted(root.rglob("Il2CppDumper.exe"))
        if matches:
            return matches[0]
    raise SystemExit(
        "Il2CppDumper.exe nao encontrado em Downloads/Desktop. Baixe em "
        "https://github.com/Perfare/Il2CppDumper/releases e passe --dumper."
    )


def run_dumper(dumper: Path, game: Path, metadata: Path, outdir: Path) -> Path:
    outdir.mkdir(parents=True, exist_ok=True)
    print(f"Rodando Il2CppDumper...\n  dumper={dumper}\n  game={game}\n  metadata={metadata}")
    # O Il2CppDumper faz Console.ReadKey() no fim e lanca excecao quando o stdin
    # esta redirecionado — mas isso acontece DEPOIS de gravar os arquivos. Por isso
    # nao confiamos no returncode; validamos pela existencia do script.json.
    try:
        subprocess.run(
            [str(dumper), str(game), str(metadata), str(outdir)],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, timeout=600,
        )
    except subprocess.TimeoutExpired:
        raise SystemExit("Il2CppDumper excedeu o tempo limite (10 min).")
    script_json = outdir / "script.json"
    if not script_json.is_file():
        raise SystemExit(
            f"Dump falhou: {script_json} nao foi gerado. Confira dumper/binario/metadata."
        )
    return script_json


def _split_overload_hint(config_key: str) -> tuple[str, str | None]:
    """Separa a chave de um discriminador de overload opcional.

    "UnityEngine.GameObject.GetComponent(System.Type)" -> (".GetComponent", "System.Type")
    "UnityEngine.UI.Button.Press"                      -> (..., None)

    O discriminador (tipo do parâmetro relevante) só é necessário quando o método
    tem mais de um overload com o mesmo nome no dump.
    """
    if config_key.endswith(")") and "(" in config_key:
        base, _, rest = config_key.partition("(")
        return base.strip(), rest[:-1].strip() or None
    return config_key, None


def _dump_name(config_key: str, kind: str) -> str:
    """Converte a chave do config no nome usado pelo Il2CppDumper no script.json.

    type:   "Mega.MLoginUI"                       -> "Mega.MLoginUI_TypeInfo"
    method: "UnityEngine.UI.Button.Press"         -> "UnityEngine.UI.Button$$Press"
            "UnityEngine.GameObject.GetComponent(System.Type)" -> "...GameObject$$GetComponent"
    """
    if kind == "type":
        return f"{config_key}_TypeInfo"
    base, _hint = _split_overload_hint(config_key)
    cls, _, method = base.rpartition(".")
    return f"{cls}$${method}"


def _signature_matches_hint(signature: str, hint: str) -> bool:
    """True se a assinatura (C, com nomes 'A_B_o*') tem um parâmetro do tipo `hint`.

    Ex.: hint "System.Type" casa "... (Component_o* __this, System_Type_o* type, ...)".
    Ignora o `__this` e o `MethodInfo*` finais comparando só os parâmetros do meio.
    """
    needle = hint.replace(".", "_").strip()
    params = signature[signature.find("(") + 1: signature.rfind(")")]
    parts = [p.strip() for p in params.split(",")]
    middle = [p for p in parts if "__this" not in p and "MethodInfo" not in p]
    return any(needle in p for p in middle)


def _resolve_method(config_key: str, candidates: list[dict]) -> int:
    """Escolhe o RVA do overload certo entre os candidatos (mesmo nome no dump).

    - 0 candidatos -> KeyError (tratado pelo chamador como "faltando").
    - 1 candidato  -> usa direto (caso comum).
    - >1           -> exige o discriminador "(Tipo)" na chave e casa pela assinatura;
                       sem discriminador (ou ambíguo) levanta erro listando os overloads.
    """
    if not candidates:
        raise KeyError(config_key)
    if len(candidates) == 1:
        return candidates[0]["Address"]
    _base, hint = _split_overload_hint(config_key)
    if not hint:
        sigs = "\n    ".join(c.get("Signature", "?") for c in candidates)
        raise SystemExit(
            f"'{config_key}' tem {len(candidates)} overloads no dump; desambigue a chave "
            f"com o tipo do parâmetro, ex.: \"{config_key}(System.Type)\".\n    {sigs}"
        )
    matches = [c for c in candidates if _signature_matches_hint(c.get("Signature", ""), hint)]
    if len(matches) != 1:
        sigs = "\n    ".join(c.get("Signature", "?") for c in candidates)
        raise SystemExit(
            f"'{config_key}': o discriminador '({hint})' casou {len(matches)} overloads "
            f"(esperado 1). Overloads no dump:\n    {sigs}"
        )
    return matches[0]["Address"]


def extract_rvas(script_json: Path, type_keys: list[str], method_keys: list[str]) -> dict[str, int]:
    print(f"Lendo {script_json.name} ({script_json.stat().st_size // (1024*1024)} MB)...")
    data = json.loads(script_json.read_text(encoding="utf-8"))
    meta = {i.get("Name"): i.get("Address") for i in data.get("ScriptMetadata", [])}
    # Métodos podem ter overloads (mesmo Name): guardamos TODOS por nome para
    # desambiguar pela assinatura (um dict simples descartaria silenciosamente).
    methods: dict[str, list[dict]] = {}
    for item in data.get("ScriptMethod", []):
        if isinstance(item.get("Address"), int):
            methods.setdefault(item.get("Name"), []).append(item)

    result: dict[str, int] = {}
    missing: list[str] = []
    for key in type_keys:
        addr = meta.get(_dump_name(key, "type"))
        if isinstance(addr, int):
            result[key] = addr
        else:
            missing.append(_dump_name(key, "type"))
    for key in method_keys:
        candidates = methods.get(_dump_name(key, "method"), [])
        if candidates:
            result[key] = _resolve_method(key, candidates)
        else:
            missing.append(_dump_name(key, "method"))

    if missing:
        raise SystemExit(
            "Nao achei no dump: " + ", ".join(missing) + ".\n"
            "Build muito diferente? Confira os nomes em dump.cs e tambem os offsets de campo."
        )
    return result


def update_config_json(rvas: dict[str, int], type_keys: list[str], method_keys: list[str]) -> None:
    cfg = json.loads(CONFIG_JSON.read_text(encoding="utf-8"))
    mem = cfg.setdefault("memory", {})
    ti = mem.setdefault("type_info_rvas", {})
    mr = mem.setdefault("method_rvas", {})
    for key in type_keys:
        ti[key] = rvas[key]
    for key in method_keys:
        mr[key] = rvas[key]
    CONFIG_JSON.write_text(
        json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Atualizado {CONFIG_JSON} (decimal).")


def update_defaults(rvas: dict[str, int]) -> None:
    """Atualiza os literais hex do DEFAULT_CONFIG por chave (best-effort, via regex)."""
    text = CONFIG_MANAGER.read_text(encoding="utf-8")
    changed = 0
    for key, value in rvas.items():
        # Casa: "<key>": 0x.....,  (dentro de type_info_rvas/method_rvas)
        pattern = re.compile(rf'("{re.escape(key)}"\s*:\s*)0x[0-9A-Fa-f]+')
        new_text, n = pattern.subn(rf"\g<1>0x{value:08X}", text)
        if n:
            text = new_text
            changed += n
        else:
            print(f"  aviso: chave {key} nao encontrada no DEFAULT_CONFIG (pulada).")
    CONFIG_MANAGER.write_text(text, encoding="utf-8")
    print(f"Atualizado {CONFIG_MANAGER} (hex): {changed} valor(es).")


def _il2cpp_section(dll_bytes: bytes) -> tuple[int, int, int]:
    """(rva, file_offset, raw_size) da seção que contém o código IL2CPP.

    No GameAssembly.dll o código fica na seção 'il2cpp' (a '.text' é só o
    bootstrap nativo). Cai para '.text' se 'il2cpp' não existir.
    """
    e_lfanew = struct.unpack_from("<I", dll_bytes, 0x3C)[0]
    nsec = struct.unpack_from("<H", dll_bytes, e_lfanew + 6)[0]
    opt = struct.unpack_from("<H", dll_bytes, e_lfanew + 20)[0]
    sec_off = e_lfanew + 24 + opt
    found = {}
    for i in range(nsec):
        o = sec_off + i * 40
        name = dll_bytes[o:o + 8].rstrip(b"\x00").decode("latin1")
        _vsize, vaddr, rawsize, rawptr = struct.unpack_from("<IIII", dll_bytes, o + 8)
        found[name] = (vaddr, rawptr, rawsize)
    for name in ("il2cpp", ".text"):
        if name in found:
            return found[name]
    raise SystemExit("Seção de código (il2cpp/.text) não encontrada no GameAssembly.dll.")


def resolve_rvas_by_string(
    game: Path, script_json: Path, string_keys: dict[str, str]
) -> dict[str, int]:
    """Resolve RVAs de métodos com NOME OFUSCADO via xref de uma string estável.

    Para cada chave "Classe.Alias" -> texto_da_string: acha a string no dump
    (ScriptString.Address), escaneia a seção de código por uma referência
    RIP-relative a essa string (mov/lea reg,[rip+disp]) e devolve o RVA do método
    (ScriptMethod) que a contém cuja classe casa com o prefixo da chave. Robustez:
    filtra por opcode (REX 8B/8D ModRM-RIP) e exige a classe no nome do método,
    eliminando os falsos positivos de bytes coincidentes.
    """
    if not string_keys:
        return {}
    try:
        import numpy as np
    except Exception:
        print("  aviso: numpy ausente; não dá para re-resolver por string-xref. "
              "Mantendo os RVAs atuais de: " + ", ".join(string_keys))
        return {}
    data = json.loads(script_json.read_text(encoding="utf-8"))
    str_addr = {s.get("Value"): s.get("Address") for s in data.get("ScriptString", [])}
    methods = sorted(
        (m["Address"], m["Name"]) for m in data.get("ScriptMethod", [])
        if isinstance(m.get("Address"), int)
    )
    import bisect
    maddr = [a for a, _ in methods]

    def method_of(rva: int) -> tuple[int, str] | None:
        i = bisect.bisect_right(maddr, rva) - 1
        return methods[i] if i >= 0 else None

    dll = game.read_bytes()
    crva, cfile, csize = _il2cpp_section(dll)
    raw = np.frombuffer(dll, dtype=np.uint8, count=csize, offset=cfile)
    cb = raw.astype(np.int64)
    n = len(cb)
    disp = (cb[0:n - 3] | (cb[1:n - 2] << 8) | (cb[2:n - 1] << 16) | (cb[3:n] << 24)).astype(np.int64)
    disp = np.where(disp >= 2**31, disp - 2**32, disp)
    instr_end = crva + np.arange(n - 3, dtype=np.int64) + 4
    modrm = {0x05, 0x0D, 0x15, 0x1D, 0x25, 0x2D, 0x35, 0x3D}

    result: dict[str, int] = {}
    for key, text in string_keys.items():
        cls_hint = key.split(".", 1)[0] + "$$"
        target = str_addr.get(text)
        if not isinstance(target, int):
            print(f"  aviso: string {text!r} (chave {key}) não está no dump; pulada.")
            continue
        idx = np.where(disp == (target - instr_end))[0]
        hits: list[int] = []
        for p in idx.tolist():
            if p >= 3 and int(raw[p - 1]) in modrm and int(raw[p - 2]) in (0x8B, 0x8D) and int(raw[p - 3]) in (0x48, 0x4C, 0x49, 0x4D):
                mo = method_of(crva + p - 3)
                if mo and mo[1].startswith(cls_hint):
                    hits.append(mo[0])
        uniq = sorted(set(hits))
        if len(uniq) == 1:
            result[key] = uniq[0]
        elif not uniq:
            raise SystemExit(
                f"string-xref de {key!r} ({text!r}) não achou método em {cls_hint[:-2]}. "
                "A string ou a classe mudaram? Confira no dump.cs."
            )
        else:
            raise SystemExit(
                f"string-xref de {key!r} achou {len(uniq)} métodos em {cls_hint[:-2]} "
                f"({[hex(a) for a in uniq]}); ambíguo."
            )
    return result


def _norm_sig_type(tok: str) -> str:
    """Normaliza um tipo da Signature do script.json para um token curto comparável.

    'int32_t'->'int', 'Coord_o*'->'Coord', 'Mega_BodyActions_o*'->'Mega.BodyActions',
    'UnityAction_o*'->'UnityAction'. Mapeia primitivos; tira '*'/'_o'."""
    t = tok.replace("*", "").strip()
    prims = {
        "int32_t": "int", "uint32_t": "uint", "int64_t": "long", "uint64_t": "ulong",
        "int16_t": "short", "uint16_t": "ushort", "int8_t": "sbyte", "uint8_t": "byte",
        "float": "float", "double": "double", "bool": "bool", "intptr_t": "intptr",
    }
    if t in prims:
        return prims[t]
    if t.endswith("_o"):
        t = t[:-2]
    return t.replace("_", ".")  # 'Mega_BodyActions' -> 'Mega.BodyActions'


def _sig_param_types(signature: str) -> list[str]:
    """Tipos dos parâmetros do meio (sem __this nem MethodInfo) já normalizados."""
    inside = signature[signature.find("(") + 1: signature.rfind(")")]
    out: list[str] = []
    for p in (x.strip() for x in inside.split(",") if x.strip()):
        if "__this" in p or "MethodInfo" in p:
            continue
        toks = p.split()
        tok = toks[1] if toks and toks[0] == "const" else toks[0]
        out.append(_norm_sig_type(tok))
    return out


def resolve_rvas_by_signature(
    script_json: Path, sig_keys: dict, current: dict[str, int]
) -> dict[str, int]:
    """Resolve RVAs por CLASSE + ASSINATURA (nome do método é ofuscado/muda por build,
    mas a classe e os tipos dos parâmetros são estáveis). Cada chave -> spec:
        {"class": "Mega.BodyActions", "params": ["Coord"]}
        {"class": "Coord", "method": ".ctor", "params": ["int", "int"]}
    Único -> resolve. 0 ou >1 -> AVISA (lista candidatos) e mantém o valor atual, sem
    abortar o resto (ex.: o método de mover tem vários overloads de mesma assinatura)."""
    if not sig_keys:
        return {}
    data = json.loads(script_json.read_text(encoding="utf-8"))
    methods = [m for m in data.get("ScriptMethod", []) if isinstance(m.get("Address"), int)]
    result: dict[str, int] = {}
    for key, spec in sig_keys.items():
        cls = str(spec.get("class", "")).strip()
        method = spec.get("method")
        # Tokens do config já são curtos (Coord/int/bool/float...); normaliza por
        # garantia (idempotente para esses tokens).
        want = [_norm_sig_type(str(p).strip()) for p in (spec.get("params") or [])]
        prefix = f"{cls}$$"
        exact = f"{cls}$${method}" if method else None
        cands: list[int] = []
        for m in methods:
            nm = m.get("Name", "")
            if exact:
                if nm != exact:
                    continue
            elif not nm.startswith(prefix):
                continue
            if _sig_param_types(m.get("Signature", "")) == want:
                cands.append(m["Address"])
        uniq = sorted(set(cands))
        label = f"{cls}{'.' + method if method else ''}({','.join(str(p) for p in (spec.get('params') or []))})"
        cur = current.get(key)
        cur_hex = f"0x{cur:X}" if isinstance(cur, int) else "—"
        if len(uniq) == 1:
            result[key] = uniq[0]
        elif not uniq:
            print(f"  aviso: assinatura de {key} ({label}) nao achou metodo; mantendo {cur_hex}.")
        else:
            cands_hex = ", ".join(f"0x{a:X}" for a in uniq)
            print(
                f"  AVISO: {key} ({label}) tem {len(uniq)} candidatos de mesma assinatura: "
                f"{cands_hex}. AMBIGUO -> verifique ao vivo qual move (run_agent.py moveto) "
                f"e fixe a mao. Mantendo {cur_hex}."
            )
    return result


def resolve_rvas_by_field_writes(
    game: Path, script_json: Path, fw_keys: dict, current: dict[str, int]
) -> dict[str, int]:
    """Resolve RVAs por CLASSE + ASSINATURA + CAMPOS QUE A FUNÇÃO ESCREVE — desambigua
    overloads de mesma assinatura lendo os BYTES da função no GameAssembly.dll. É o
    'pulo do gato' do auto-move: entre os métodos `(Coord,int,bool)` de LocalCharacterBody,
    o auto-move é o que escreve AutoMoveWorking@0x498/Type@0x49C/Helper@0x4A0. Cada chave:
        {"class":"Mega.LocalCharacterBody","params":["Coord","int","bool"],
         "writes":["0x498","0x49C","0x4A0"]}
    Escolhe o candidato que escreve TODOS os offsets (procura o disp32 little-endian no
    corpo da função, limitado pelo próximo método). Âncora estável por build; o RVA cai
    sozinho. Se nenhum bater 100%, avisa e mantém o atual."""
    if not fw_keys:
        return {}
    data = json.loads(script_json.read_text(encoding="utf-8"))
    methods = sorted(
        (m["Address"], m.get("Name", ""), m.get("Signature", ""))
        for m in data.get("ScriptMethod", []) if isinstance(m.get("Address"), int)
    )
    rvas = [a for a, _, _ in methods]
    import bisect
    dll = game.read_bytes()
    sec_vaddr, sec_rawptr, _sz = _il2cpp_section(dll)

    def file_off(rva: int) -> int:
        return rva - sec_vaddr + sec_rawptr

    result: dict[str, int] = {}
    for key, spec in fw_keys.items():
        cls = str(spec.get("class", "")).strip()
        want = [_norm_sig_type(str(p).strip()) for p in (spec.get("params") or [])]
        writes = [int(w, 16) if isinstance(w, str) else int(w) for w in (spec.get("writes") or [])]
        prefix = f"{cls}$$"
        cands = [(a, nm) for a, nm, sig in methods
                 if nm.startswith(prefix) and _sig_param_types(sig) == want]
        best, best_score = None, -1
        for a, _nm in cands:
            k = bisect.bisect_right(rvas, a)
            end = rvas[k] if k < len(rvas) else a + 0x800
            length = max(0, min(end - a, 0x1000))
            body = dll[file_off(a): file_off(a) + length]
            score = sum(1 for w in writes if body.count(struct.pack("<i", w)) > 0)
            if score > best_score:
                best, best_score = a, score
        cur = current.get(key)
        cur_hex = f"0x{cur:X}" if isinstance(cur, int) else "—"
        if best is not None and best_score == len(writes) and writes:
            result[key] = best
        elif best is not None:
            print(f"  aviso: {key}: melhor candidato 0x{best:X} escreve {best_score}/{len(writes)} "
                  f"campos (incerto); mantendo {cur_hex}.")
        else:
            print(f"  aviso: {key}: nenhum candidato {cls}({','.join(str(p) for p in spec.get('params') or [])}); "
                  f"mantendo {cur_hex}.")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Atualiza RVAs IL2CPP do agente MEGAMU.")
    parser.add_argument("--game", help="Caminho do GameAssembly.dll")
    parser.add_argument("--metadata", help="Caminho do global-metadata.dat")
    parser.add_argument("--dumper", help="Caminho do Il2CppDumper.exe")
    parser.add_argument("--keep-dump", action="store_true", help="Nao apaga o dump gerado")
    parser.add_argument("--no-defaults", action="store_true",
                        help="Atualiza so config.json, nao o DEFAULT_CONFIG")
    parser.add_argument("--push", action="store_true",
                        help="Apos atualizar, publica os RVAs novos no backend (admin)")
    args = parser.parse_args(argv)

    # Chaves a atualizar: lidas do config.json atual (generico/futuro-proof).
    cfg = json.loads(CONFIG_JSON.read_text(encoding="utf-8"))
    mem = cfg.get("memory", {})
    type_keys = list((mem.get("type_info_rvas") or {}).keys())
    all_method_keys = list((mem.get("method_rvas") or {}).keys())
    # Métodos de nome ofuscado são re-resolvidos por xref de uma string estável
    # (method_rva_strings) ou por CLASSE+ASSINATURA (method_rva_signatures), não pelo
    # nome (que muda a cada build). Ex.: Coord..ctor e o método de mover (BodyActions).
    string_keys = dict(mem.get("method_rva_strings") or {})
    sig_keys = dict(mem.get("method_rva_signatures") or {})
    fw_keys = dict(mem.get("method_rva_field_writes") or {})
    method_keys = [k for k in all_method_keys
                   if k not in string_keys and k not in sig_keys and k not in fw_keys]
    if not type_keys and not all_method_keys:
        raise SystemExit("config.json nao tem memory.type_info_rvas/method_rvas para atualizar.")

    game = find_game(args.game)
    metadata = find_metadata(args.metadata, game)
    dumper = find_dumper(args.dumper)

    tmp = Path(tempfile.mkdtemp(prefix="megamu_il2cpp_"))
    try:
        script_json = run_dumper(dumper, game, metadata, tmp)
        new_rvas = extract_rvas(script_json, type_keys, method_keys)
        old_mr = mem.get("method_rvas") or {}
        # Métodos ofuscados: re-resolve por xref da string estável...
        new_rvas.update(resolve_rvas_by_string(game, script_json, string_keys))
        # ...ou por classe+assinatura (Coord..ctor auto-resolve)...
        new_rvas.update(resolve_rvas_by_signature(script_json, sig_keys, old_mr))
        # ...ou por campos que a função escreve (auto-move: quem escreve AutoMove*).
        new_rvas.update(resolve_rvas_by_field_writes(game, script_json, fw_keys, old_mr))

        print("\nRVAs encontrados:")
        old_ti = mem.get("type_info_rvas") or {}
        extra_keys = [k for k in (list(string_keys) + list(sig_keys) + list(fw_keys)) if k in new_rvas]
        for key in type_keys + method_keys + extra_keys:
            old = old_ti.get(key, old_mr.get(key))
            old_hex = f"0x{old:X}" if isinstance(old, int) else "—"
            mark = " (sem mudanca)" if old == new_rvas[key] else "  <-- MUDOU"
            print(f"  {key}: {old_hex} -> 0x{new_rvas[key]:X}{mark}")

        # As chaves resolvidas por string/assinatura também vão para method_rvas.
        resolved_method_keys = method_keys + extra_keys
        update_config_json(new_rvas, type_keys, resolved_method_keys)
        if not args.no_defaults and CONFIG_MANAGER.is_file():
            update_defaults(new_rvas)

        print("\nPronto. Abra o jogo e rode o agente (ou 'Inspecionar') para validar.")
        print("Se ainda travar em MLoginUI.Instance, os offsets de campo (offsets.py) "
              "tambem mudaram — recalibre comparando o dump.cs novo.")

        if args.push:
            print("\nPublicando os RVAs novos no backend...")
            sys.path.insert(0, str(ROOT))
            from src.relogbot.config_manager import ConfigManager
            from src.relogbot.rvas_publish import publish_rvas
            config = ConfigManager.load(str(CONFIG_JSON))
            publish_rvas(config)
    finally:
        if args.keep_dump:
            dest = ROOT / f"_il2cppdump_{tmp.name}"
            shutil.move(str(tmp), str(dest))
            print(f"Dump preservado em {dest}")
        else:
            shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

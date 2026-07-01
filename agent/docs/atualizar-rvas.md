# Atualizar os RVAs IL2CPP (offsets de memória) do agente

O agente lê a memória do jogo usando **RVAs** (endereços de código dentro do
`GameAssembly.dll`). A cada atualização do MEGAMU o `GameAssembly.dll` é recompilado e
esses RVAs **mudam**. Quando os RVAs do agente não batem com o build instalado, aparece:

> ⚠️ *"Se TypeInfo*/instance vierem 0 ou absurdos, os offsets não batem com este build.
> Atualize memory.type_info_rvas (e os offsets de campo) com um dump novo do GameAssembly.dll atual."*

…e o agente trava em "Waiting for MLoginUI.Instance…" (não loga/reloga).

## Como funciona agora (RVAs servidos pelo backend)

Os RVAs ficam **centralizados no backend**. Ao iniciar, o agente busca
`GET /agent/runtime-config` e **sobrepõe** os RVAs embutidos no `.exe` (`DEFAULT_CONFIG`).
Assim, quando o jogo atualiza, basta **publicar os RVAs novos uma vez** — todos os agentes
passam a usá-los **sem reembarcar o `.exe`**.

- Se o backend não tiver RVAs ou estiver offline, o agente usa os RVAs locais
  (`config.json` → `DEFAULT_CONFIG`). Nada quebra.
- Publicar exige uma sessão de **administrador** (o dono).

---

## Caso A — você tem uma máquina que JÁ funciona (sem Il2CppDumper)

É o caminho normal do dia a dia. A máquina que está relogando bem já tem os RVAs corretos
do build atual no `config.json` local. Basta publicá-los:

### Pela interface (Dashboard.exe)
1. Abra o Dashboard e faça login (como admin).
2. Aba **Jogo & Conexão** → botão **"Enviar RVAs deste PC ao servidor"**.
3. Pronto. Os outros agentes pegam os novos RVAs no próximo início.

### Pela linha de comando
```bash
# do código-fonte (pasta agent/):
python run_agent.py push-rvas            # publica o config.json local
python run_agent.py push-rvas --dry-run  # só mostra o que enviaria
python run_agent.py push-rvas --from C:\caminho\config.json   # usa outro arquivo

# equivalente, atalho:
python scripts/push_rvas.py
```
> Usa a sessão já salva (login da GUI). Se não houver sessão salva, faça login pela GUI antes,
> ou preencha `backend.name`/`backend.code` no `config.json`.

---

## Caso B — build totalmente novo que NINGUÉM tem ainda (precisa do Il2CppDumper)

Quando o jogo atualiza e **nenhuma** máquina tem os RVAs novos, é preciso gerá-los a partir do
binário, com o [Il2CppDumper](https://github.com/Perfare/Il2CppDumper/releases) e o jogo instalado.

### Jeito fácil (clique e pronto)
Dê **duplo clique** em **`atualizar-rvas.bat`** (na pasta `agent/`). Ele instala as dependências,
acha o Il2CppDumper (e baixa se não tiver), gera os RVAs do build atual e publica no backend.
- Se o seu Il2CppDumper estiver numa pasta fixa (fora de Downloads/Desktop), abra o
  `atualizar-rvas.ps1` e cole o caminho na linha `$DUMPER = ""` (ou defina a env
  `MEGAMU_IL2CPP_DUMPER`).
- Só gerar, sem publicar: `atualizar-rvas.bat --dry-run`.

### Pela linha de comando (alternativa)
```bash
# gera os RVAs do build atual E publica no backend de uma vez:
python scripts/update_rvas.py --push

# sem publicar (só atualiza config.json + DEFAULT_CONFIG):
python scripts/update_rvas.py
```
O `update_rvas.py` localiza o `GameAssembly.dll` + `global-metadata.dat`, roda o Il2CppDumper e
extrai os RVAs das classes/métodos que o agente usa. Veja `--help` para apontar caminhos manuais.

> Se, mesmo com RVAs novos, o agente travar em `MLoginUI.Instance`, então os **offsets de campo**
> (`src/relogbot/offsets.py`) também mudaram — recalibre comparando o `dump.cs` novo
> (ver `docs/implementation-guide.md`).

---

## Conferir o que o backend está servindo

```bash
# como admin (Bearer):
GET  /agent/runtime-config   -> {"memory": {"type_info_rvas": {...}, "method_rvas": {...}}}
GET  /admin/agent-rvas       -> RVAs atuais
PUT  /admin/agent-rvas       -> {"type_info_rvas": {...}, "method_rvas": {...}}
```

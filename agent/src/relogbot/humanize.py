"""Humanização e aleatoriedade das ações do agente.

Centraliza a variação de tempo e de posição de clique para que o relog não forme
padrões perfeitos (timing periódico, digitação uniforme, clique sempre no mesmo
pixel) que delatam automação. Tudo é configurável pelo bloco `humanization` e por
`input.click_hitboxes`; com `humanization.enabled=False` o comportamento volta a
ser idêntico ao determinístico de antes.

Regras:
- Funções de cálculo são puras e testáveis (RNG injetável); quem dorme são os
  `sleep_*`. A digitação só varia TEMPO — nunca os caracteres.
- Todo delay tem piso de segurança; settles críticos do Unity usam `floor_delay`,
  que faz jitter mas nunca cai abaixo de uma fração do valor base.
"""

from __future__ import annotations

import random
import time
from typing import Any


def _pair(value: Any, default: tuple[float, float]) -> tuple[float, float]:
    """Normaliza um par [min, max] vindo do config, tolerando lixo."""
    try:
        lo, hi = float(value[0]), float(value[1])
        if hi < lo:
            lo, hi = hi, lo
        return lo, hi
    except (TypeError, ValueError, IndexError):
        return default


class Humanizer:
    """Fonte única de aleatoriedade do agente (tempos e posições de clique)."""

    def __init__(self, config: Any, rng: random.Random | None = None) -> None:
        self.config = config
        self._rng = rng or random.Random()

    # ── flags/parâmetros (lidos do config a cada uso para refletir edições) ──────
    @property
    def enabled(self) -> bool:
        return bool(self.config.get("humanization.enabled", True))

    def _frac(self) -> float:
        return max(0.0, float(self.config.get("humanization.timing_jitter_frac", 0.3) or 0.0))

    def _floor(self) -> float:
        return max(0.0, float(self.config.get("humanization.min_delay_floor_seconds", 0.03) or 0.0))

    # ── tempos ───────────────────────────────────────────────────────────────────
    def delay(self, base: float) -> float:
        """Jitter multiplicativo simétrico (±frac) com piso de segurança.

        Com humanização desligada (ou base<=0), devolve o próprio base.
        """
        base = float(base)
        if not self.enabled or base <= 0:
            return base
        frac = self._frac()
        value = base * self._rng.uniform(1.0 - frac, 1.0 + frac)
        return max(self._floor(), value)

    def floor_delay(self, base: float, min_ratio: float = 0.8) -> float:
        """Como `delay`, mas nunca abaixo de `base*min_ratio`.

        Para settles/esperas que o Unity precisa cumprir (scroll assentar,
        carregamento): varia para os dois lados sem comprometer a confiabilidade.
        """
        base = float(base)
        if not self.enabled or base <= 0:
            return base
        value = self.delay(base)
        return max(base * float(min_ratio), value)

    def sleep(self, base: float) -> None:
        d = self.delay(base)
        if d > 0:
            time.sleep(d)

    def sleep_floor(self, base: float, min_ratio: float = 0.8) -> None:
        d = self.floor_delay(base, min_ratio)
        if d > 0:
            time.sleep(d)

    def reaction_pause(self) -> float:
        """Micro-pausa de 'reação' antes de clicar (0.0 quando não dispara)."""
        if not self.enabled:
            return 0.0
        prob = float(self.config.get("humanization.reaction_pause_probability", 0.5) or 0.0)
        if self._rng.random() >= prob:
            return 0.0
        lo, hi = _pair(self.config.get("humanization.reaction_pause_seconds"), (0.05, 0.22))
        return self._rng.uniform(lo, hi)

    def sleep_reaction(self) -> None:
        pause = self.reaction_pause()
        if pause > 0:
            time.sleep(pause)

    def keystroke_delays(self, text: str) -> list[float]:
        """Delay (s) por caractere; comprimento == len(text). NUNCA altera o texto.

        Cada tecla leva um tempo entre typing_fast/slow; com baixa probabilidade
        insere uma pausa 'pensando' adicional. Desligado: 0.01s fixo (igual antes).
        """
        n = len(text)
        if not self.enabled:
            return [0.01] * n
        fast = float(self.config.get("humanization.typing_fast_seconds", 0.06) or 0.06)
        slow = float(self.config.get("humanization.typing_slow_seconds", 0.16) or 0.16)
        if slow < fast:
            fast, slow = slow, fast
        pause_prob = float(self.config.get("humanization.typing_pause_probability", 0.08) or 0.0)
        pause_lo, pause_hi = _pair(
            self.config.get("humanization.typing_pause_seconds"), (0.25, 0.6)
        )
        delays: list[float] = []
        for _ in range(n):
            d = self._rng.uniform(fast, slow)
            if pause_prob > 0 and self._rng.random() < pause_prob:
                d += self._rng.uniform(pause_lo, pause_hi)
            delays.append(d)
        return delays

    # ── posição do clique ─────────────────────────────────────────────────────────
    def click_offset(
        self, label: str, hitbox: tuple[float, float] | list[float] | None = None
    ) -> tuple[float, float]:
        """Deslocamento (dx, dy) em design px dentro da área clicável do alvo.

        Prioridade da caixa: `hitbox` explícito > `input.click_hitboxes[label]` >
        quadrado de `input.click_jitter_px` (comportamento antigo). A margem recua
        das bordas para nunca clicar fora. Com humanização desligada, (0, 0).
        """
        if not self.enabled:
            return 0.0, 0.0
        hx, hy = self._resolve_hitbox(label, hitbox)
        if hx <= 0 and hy <= 0:
            return 0.0, 0.0
        dx = self._rng.uniform(-hx, hx) if hx > 0 else 0.0
        dy = self._rng.uniform(-hy, hy) if hy > 0 else 0.0
        return dx, dy

    def _resolve_hitbox(
        self, label: str, hitbox: tuple[float, float] | list[float] | None
    ) -> tuple[float, float]:
        """Meia-extensão (hx, hy) já descontada a margem de segurança."""
        margin = max(0.0, float(self.config.get("input.click_hitbox_margin_px", 3) or 0.0))
        if hitbox is not None:
            try:
                hx, hy = float(hitbox[0]), float(hitbox[1])
            except (TypeError, ValueError, IndexError):
                hx = hy = 0.0
        else:
            boxes = self.config.get("input.click_hitboxes", {}) or {}
            # Labels reais tem sufixo de indice (ex.: "another_account[1]",
            # "server[13]"); a caixa e configurada pelo nome base.
            base_label = label.split("[", 1)[0].strip()
            box = boxes.get(base_label) if isinstance(boxes, dict) else None
            if box is not None:
                try:
                    hx, hy = float(box[0]), float(box[1])
                except (TypeError, ValueError, IndexError):
                    hx = hy = 0.0
            else:
                # Sem caixa calibrada: cai no jitter quadrado de antes.
                radius = float(self.config.get("input.click_jitter_px", 4) or 0.0)
                hx = hy = radius
        return max(0.0, hx - margin), max(0.0, hy - margin)

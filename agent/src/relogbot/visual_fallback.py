from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageGrab

from .window_controller import WindowController


@dataclass(frozen=True)
class VisualButtonMatch:
    """Resultado da deteccao visual em coordenadas de desenho 1280x720."""

    point: list[int]
    bbox: tuple[int, int, int, int]
    score: int


class VisualFallbackDetector:
    """Deteccoes externas por screenshot da janela.

    A memoria continua sendo usada para estado e validacao. Esta classe entra
    quando a posicao renderizada exata depende do layout nativo do Unity, que nao
    aparece como campos simples no dump IL2CPP.
    """

    def __init__(self, config: Any, logger: Any, window: WindowController) -> None:
        self.config = config
        self.logger = logger
        self.window = window

    # Painel inteiro de contas (design 1280x720): cobre o botao tanto alto (poucas
    # contas, sem rolar) quanto baixo (muitas contas, apos rolar).
    FULL_PANEL_REGION = [60, 250, 420, 705]

    def find_another_account_button(self) -> VisualButtonMatch | None:
        """Localiza visualmente o botao azul 'OUTRA CONTA' no painel esquerdo."""
        image = self._capture_client()
        width, height = image.size
        region = self.config.get(
            "input.login_form.another_account_visual_region",
            self.FULL_PANEL_REGION,
        )
        match = self._detect_in_region(image, region, width, height)
        # Auto-cura para config.json antigos com a regiao estreita do rodape:
        # re-tenta no painel inteiro se a regiao configurada nao achou nada.
        if not match and list(region) != self.FULL_PANEL_REGION:
            match = self._detect_in_region(image, self.FULL_PANEL_REGION, width, height)
        if not match:
            self.logger.warning(
                "Visual detector did not find 'Outra Conta' button in client region=%s",
                [int(v) for v in region],
            )
            self._save_debug_image(image, suffix="not_found")
            return None

        self.logger.info(
            "Visual detector found 'Outra Conta' button: point=%s bbox=%s score=%s",
            match.point,
            match.bbox,
            match.score,
        )
        self._save_debug_image(image, suffix="found")
        return match

    def _detect_in_region(
        self,
        image: Image.Image,
        region: list[int],
        width: int,
        height: int,
    ) -> VisualButtonMatch | None:
        left, top, right, bottom = self._design_region_to_client(region, width, height)
        crop = image.crop((left, top, right, bottom))
        return self._find_blue_button(crop, left, top, width, height)

    def _capture_client(self) -> Image.Image:
        self.window.bring_to_front()
        bbox = self.window.client_screen_bbox()
        # all_screens cobre todos os monitores; sem isso, jogo em monitor
        # secundario sai cortado/errado. O Pillow ja compensa a origem da tela
        # virtual no crop, entao o bbox continua em coordenadas absolutas.
        return ImageGrab.grab(bbox=bbox, all_screens=True).convert("RGB")

    def _find_blue_button(
        self,
        crop: Image.Image,
        offset_x: int,
        offset_y: int,
        client_width: int,
        client_height: int,
    ) -> VisualButtonMatch | None:
        width, height = crop.size
        pixels = crop.load()
        mask: list[list[bool]] = []
        for y in range(height):
            row: list[bool] = []
            for x in range(width):
                row.append(self._is_button_blue(pixels[x, y]))
            mask.append(row)

        bands = self._find_dense_bands(mask, width)
        best: VisualButtonMatch | None = None
        best_bottom = -1
        for y1, y2, row_score in bands:
            x1, x2, col_score = self._find_dense_columns(mask, y1, y2, width)
            box_width = x2 - x1 + 1
            box_height = y2 - y1 + 1
            if box_width < 120 or box_height < 25:
                continue
            # Discriminador: o botao "OUTRA CONTA" e uma barra solida; a linha de
            # contas tem uma calha vertical NAO-azul no centro do painel (entre as 2
            # colunas). Exige azul na coluna central para descartar a linha de contas.
            if not self._center_is_solid(mask, y1, y2, width):
                continue
            client_box = (
                offset_x + x1,
                offset_y + y1,
                offset_x + x2,
                offset_y + y2,
            )
            center_client_x = (client_box[0] + client_box[2]) / 2
            center_client_y = (client_box[1] + client_box[3]) / 2
            point = self._client_to_design(center_client_x, center_client_y, client_width, client_height)
            score = row_score + col_score + box_width * box_height
            candidate = VisualButtonMatch(point=point, bbox=client_box, score=score)
            # O botao fica sempre ABAIXO dos cartoes -> prefere a band mais inferior.
            if y2 > best_bottom:
                best = candidate
                best_bottom = y2
        return best

    @staticmethod
    def _center_is_solid(mask: list[list[bool]], y1: int, y2: int, width: int) -> bool:
        """True se a coluna central da band for predominantemente azul (barra solida).

        Verifica uma faixa estreita de colunas em torno do centro do painel. Numa
        barra cheia (botao) o azul cobre boa parte da altura mesmo com o texto
        branco no meio; na linha de 2 contas o centro e a calha vazia (~0 azul).
        """
        band_height = y2 - y1 + 1
        if band_height <= 0:
            return False
        center = width // 2
        span = max(2, int(width * 0.04))
        x_lo = max(0, center - span)
        x_hi = min(width - 1, center + span)
        best_fraction = 0.0
        for x in range(x_lo, x_hi + 1):
            count = sum(1 for y in range(y1, y2 + 1) if mask[y][x])
            best_fraction = max(best_fraction, count / band_height)
        return best_fraction >= 0.35

    def _find_dense_bands(self, mask: list[list[bool]], width: int) -> list[tuple[int, int, int]]:
        bands: list[tuple[int, int, int]] = []
        threshold = max(80, int(width * 0.35))
        start: int | None = None
        score = 0
        for y, row in enumerate(mask):
            count = sum(1 for value in row if value)
            if count >= threshold:
                if start is None:
                    start = y
                    score = 0
                score += count
            elif start is not None:
                if y - start >= 20:
                    bands.append((start, y - 1, score))
                start = None
                score = 0
        if start is not None and len(mask) - start >= 20:
            bands.append((start, len(mask) - 1, score))
        return bands

    def _find_dense_columns(
        self,
        mask: list[list[bool]],
        y1: int,
        y2: int,
        width: int,
    ) -> tuple[int, int, int]:
        band_height = y2 - y1 + 1
        threshold = max(10, int(band_height * 0.30))
        columns = []
        for x in range(width):
            count = 0
            for y in range(y1, y2 + 1):
                if mask[y][x]:
                    count += 1
            columns.append(count)

        valid = [index for index, count in enumerate(columns) if count >= threshold]
        if not valid:
            return 0, width - 1, 0
        return min(valid), max(valid), sum(columns)

    @staticmethod
    def _is_button_blue(rgb: tuple[int, int, int]) -> bool:
        r, g, b = rgb
        return (
            15 <= r <= 90
            and 35 <= g <= 115
            and 60 <= b <= 155
            and b >= r + 25
            and b >= g + 5
        )

    def _design_region_to_client(
        self,
        region: list[int],
        client_width: int,
        client_height: int,
    ) -> tuple[int, int, int, int]:
        design_width = float(self.config.get("input.design_width", 1280))
        design_height = float(self.config.get("input.design_height", 720))
        left = round(float(region[0]) * client_width / design_width)
        top = round(float(region[1]) * client_height / design_height)
        right = round(float(region[2]) * client_width / design_width)
        bottom = round(float(region[3]) * client_height / design_height)
        return (
            max(0, min(left, client_width - 1)),
            max(0, min(top, client_height - 1)),
            max(1, min(right, client_width)),
            max(1, min(bottom, client_height)),
        )

    def _client_to_design(
        self,
        client_x: float,
        client_y: float,
        client_width: int,
        client_height: int,
    ) -> list[int]:
        design_width = float(self.config.get("input.design_width", 1280))
        design_height = float(self.config.get("input.design_height", 720))
        return [
            round(client_x * design_width / client_width),
            round(client_y * design_height / client_height),
        ]

    def _save_debug_image(self, image: Image.Image, suffix: str) -> None:
        if not self.config.get("input.login_form.save_visual_debug_screenshots", False):
            return
        path = Path(self.config.get("input.login_form.visual_debug_dir", "logs"))
        path.mkdir(parents=True, exist_ok=True)
        image.save(path / f"another_account_{suffix}.png")

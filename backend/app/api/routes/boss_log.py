import re
from datetime import datetime

import httpx
from bs4 import BeautifulSoup
from fastapi import APIRouter, Depends, HTTPException

from app.core.deps import CurrentUser, get_current_identity

router = APIRouter(prefix="/boss-log", tags=["boss-log"])

BOSS_LOG_URL = "https://megamu.net/boss-log"
EXCLUDED_BOSSES = {"kundun", "medusa", "balgass"}

ROW_RE = re.compile(
    r"(\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2}:\d{2})"
    r"\s*\|\s*(.+?)"
    r"\s*\|\s*(.+?)"
    r"\s*\|\s*(.+?)"
    r"\s*\|\s*(.+?)\s*$",
    re.MULTILINE,
)


@router.get("")
async def get_boss_log(
    exclude_svc: bool = True,
    current_user: CurrentUser = Depends(get_current_identity),
):
    """Fetch and parse boss kill log from megamu.net, excluding SvC by default."""
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            resp = await client.get(BOSS_LOG_URL, headers={"User-Agent": "Mozilla/5.0"})
            resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Erro ao acessar megamu.net: {exc}")

    soup = BeautifulSoup(resp.text, "html.parser")

    entries = []
    for row in soup.select("table tr"):
        cells = row.find_all("td")
        if len(cells) < 5:
            continue

        raw_dt = cells[0].get_text(strip=True)
        boss = cells[1].get_text(strip=True)
        player = cells[2].get_text(strip=True)
        server = cells[3].get_text(strip=True)
        location = cells[4].get_text(strip=True)

        if boss.strip().lower() in EXCLUDED_BOSSES:
            continue

        if exclude_svc and server.lower() in ("svc", "servidor c"):
            continue

        try:
            dt = datetime.strptime(raw_dt, "%d/%m/%Y %H:%M:%S")
            iso = dt.isoformat()
        except ValueError:
            iso = raw_dt

        entries.append(
            {
                "datetime": iso,
                "boss": boss,
                "player": player,
                "server": server,
                "location": location,
            }
        )

    return {"entries": entries, "count": len(entries)}

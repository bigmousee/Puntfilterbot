import asyncio
import aiohttp
import re
import json
import logging
from typing import Optional

logger = logging.getLogger(__name__)

SPORTYBET_API_URL = "https://www.sportybet.com/api/ng/orders/share/tourist"
SPORTYBET_SHARE_URL = "https://www.sportybet.com/ng/share"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 11; SM-G991B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": "https://www.sportybet.com",
    "Referer": "https://www.sportybet.com/ng/",
}

def parse_pick(market_name, outcome_name):
    mn = market_name.lower()
    on = outcome_name.strip()
    if "1x2" in mn or "match winner" in mn or "full time result" in mn:
        mapping = {"home": "1", "draw": "X", "away": "2", "1": "1", "x": "X", "2": "2"}
        return mapping.get(on.lower(), on)
    if "over/under" in mn or "total goals" in mn:
        return on
    if "double chance" in mn:
        mapping = {"1x": "1X", "12": "12", "x2": "X2"}
        return mapping.get(on.lower().replace(" ", ""), on)
    if "both teams" in mn or "btts" in mn:
        return f"BTTS {on}"
    return on

def parse_games_from_api(data):
    games = []
    try:
        outcomes = data.get("data", {}).get("bizData", {}).get("outcomes", [])
        if not outcomes:
            outcomes = data.get("data", {}).get("outcomes", [])
        for event in outcomes:
            home = event.get("homeName", event.get("home", "")).strip()
            away = event.get("awayName", event.get("away", "")).strip()
            market = event.get("marketName", "1X2")
            outcome = event.get("outcomeName", event.get("outcome", "?"))
            odds = event.get("odds", event.get("outcomeOdds", ""))
            if not home or not away:
                continue
            games.append({"home": home, "away": away, "pick": parse_pick(market, outcome), "market": market, "odds": str(odds) if odds else ""})
    except Exception as e:
        logger.error(f"Error parsing API response: {e}")
    return games

def parse_games_from_html(html):
    games = []
    patterns = [r'window\.__INITIAL_STATE__\s*=\s*({.+?});', r'window\.__data__\s*=\s*({.+?});', r'"outcomes"\s*:\s*(\[.+?\])']
    for pattern in patterns:
        match = re.search(pattern, html, re.DOTALL)
        if match:
            try:
                raw = match.group(1)
                data = json.loads(raw)
                parsed = parse_games_from_api({"data": data})
                if parsed:
                    return parsed
                if isinstance(data, list):
                    for item in data:
                        home = item.get("homeName", item.get("home", ""))
                        away = item.get("awayName", item.get("away", ""))
                        if home and away:
                            games.append({"home": home.strip(), "away": away.strip(), "pick": parse_pick(item.get("marketName", "1X2"), item.get("outcomeName", "?")), "market": item.get("marketName", "1X2"), "odds": str(item.get("odds", ""))})
                    if games:
                        return games
            except json.JSONDecodeError:
                continue
    team_pattern = re.findall(r'([A-Za-z\s\.\-]{3,30})\s+(?:vs?\.?|--|–)\s+([A-Za-z\s\.\-]{3,30})', html)
    seen = set()
    for home, away in team_pattern:
        home = home.strip()
        away = away.strip()
        key = f"{home.lower()}_{away.lower()}"
        if key not in seen and len(home) > 2 and len(away) > 2:
            seen.add(key)
            games.append({"home": home, "away": away, "pick": "?", "market": "?", "odds": ""})
    return games

async def fetch_booking_code(code):
    code = code.strip().upper()
    async with aiohttp.ClientSession(headers=HEADERS) as session:
        try:
            params = {"bookingCode": code, "terminal": "m"}
            async with session.get(SPORTYBET_API_URL, params=params, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    games = parse_games_from_api(data)
                    if games:
                        return games, None
        except Exception as e:
            logger.warning(f"API failed for {code}: {e}")
        try:
            url = f"{SPORTYBET_SHARE_URL}?bookingCode={code}"
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                if resp.status == 200:
                    html = await resp.text()
                    games = parse_games_from_html(html)
                    if games:
                        return games, None
                    return [], "Code loaded but games could not be read. Try again."
                elif resp.status == 404:
                    return [], "Code not found. Please check and try again."
                else:
                    return [], f"SportyBet error (status {resp.status}). Try again later."
        except asyncio.TimeoutError:
            return [], "Request timed out. Try again."
        except Exception as e:
            return [], f"Network error: {str(e)[:100]}"
    return [], "Could not fetch code. Please try again."

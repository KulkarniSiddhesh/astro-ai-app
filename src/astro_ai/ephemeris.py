from datetime import datetime, timezone
from enum import Enum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import BaseModel

ZODIAC_SIGNS = [
    "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
    "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
]

NAKSHATRAS = [
    "Ashwini", "Bharani", "Krittika", "Rohini", "Mrigashira", "Ardra",
    "Punarvasu", "Pushya", "Ashlesha", "Magha", "Purva Phalguni", "Uttara Phalguni",
    "Hasta", "Chitra", "Swati", "Vishakha", "Anuradha", "Jyeshtha",
    "Mula", "Purva Ashadha", "Uttara Ashadha", "Shravana", "Dhanishta",
    "Shatabhisha", "Purva Bhadrapada", "Uttara Bhadrapada", "Revati",
]

DASHA_LORDS = ["Ketu", "Venus", "Sun", "Moon", "Mars", "Rahu", "Jupiter", "Saturn", "Mercury"]


class ChartTradition(str, Enum):
    VEDIC = "vedic"       # Sidereal (Lahiri Ayanamsha)
    WESTERN = "western"   # Tropical


class ChartRequest(BaseModel):
    birth_date: str  # YYYY-MM-DD
    birth_time: str  # HH:MM
    latitude: float
    longitude: float
    timezone: str = "UTC"
    tradition: ChartTradition = ChartTradition.VEDIC


class PlanetPosition(BaseModel):
    planet: str
    sign: str
    degree_in_sign: float
    longitude: float
    house: int


class AstrologyChart(BaseModel):
    tradition: ChartTradition
    ayanamsha: str
    timezone_used: str
    utc_timestamp: str
    lagna_sign: str
    navamsa_sign: str
    sun_sign: str
    moon_sign: str
    moon_nakshatra: str
    active_mahadasha: str
    mangal_dosha: bool
    planets: list[PlanetPosition]
    houses: dict[int, str]
    daily_panchang: dict[str, str]


def _compute_julian_day(dt_utc: datetime) -> float:
    year = dt_utc.year
    month = dt_utc.month
    day = dt_utc.day + (dt_utc.hour + dt_utc.minute / 60.0 + dt_utc.second / 3600.0) / 24.0
    if month <= 2:
        year -= 1
        month += 12
    a = year // 100
    b = 2 - a + (a // 4)
    return int(365.25 * (year + 4716)) + int(30.6001 * (month + 1)) + day + b - 1524.5


def _lahiri_ayanamsha_deg(jd: float) -> float:
    """Linear precession-based Lahiri Ayanamsha (~23.85° at J2000, ~50.29''/year)."""
    centuries = (jd - 2451545.0) / 36525.0
    return 23.856 + centuries * 1.3969


def _parse_to_utc(birth_date: str, birth_time: str, tz_name: str) -> datetime:
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Invalid IANA timezone: {tz_name}") from exc
    local_dt = datetime.strptime(f"{birth_date} {birth_time}", "%Y-%m-%d %H:%M").replace(tzinfo=tz)
    return local_dt.astimezone(timezone.utc)


def generate_chart(req: ChartRequest) -> AstrologyChart:
    """Timezone-aware Vedic (Sidereal/Lahiri) and Western (Tropical) chart generator."""
    dt_utc = _parse_to_utc(req.birth_date, req.birth_time, req.timezone)
    jd = _compute_julian_day(dt_utc)
    d = jd - 2451545.0
    ayanamsha_offset = _lahiri_ayanamsha_deg(jd) if req.tradition == ChartTradition.VEDIC else 0.0

    # Mean tropical longitudes from J2000 epoch (degrees/day orbital rates)
    raw_tropical = {
        "Sun": (280.466 + 0.98564736 * d) % 360.0,
        "Moon": (218.316 + 13.1763965 * d) % 360.0,
        "Mercury": (252.251 + 4.09233445 * d) % 360.0,
        "Venus": (181.979 + 1.60213034 * d) % 360.0,
        "Mars": (355.433 + 0.52403295 * d) % 360.0,
        "Jupiter": (34.351 + 0.08309121 * d) % 360.0,
        "Saturn": (50.077 + 0.03345965 * d) % 360.0,
        "Rahu": (125.045 - 0.05295377 * d) % 360.0,
    }
    raw_tropical["Ketu"] = (raw_tropical["Rahu"] + 180.0) % 360.0

    # Local Sidereal Time approximation for Ascendant (Lagna)
    gmst = (280.46061837 + 360.98564736629 * d) % 360.0
    lst = (gmst + req.longitude) % 360.0
    lagna_deg = (lst - ayanamsha_offset) % 360.0
    lagna_idx = int(lagna_deg // 30) % 12
    navamsa_idx = int((lagna_deg * 9) // 30) % 12

    houses = {h: ZODIAC_SIGNS[(lagna_idx + h - 1) % 12] for h in range(1, 13)}
    planets: list[PlanetPosition] = []
    sun_lon = moon_lon = 0.0
    mars_house = 1

    for name, trop_lon in raw_tropical.items():
        lon = (trop_lon - ayanamsha_offset) % 360.0
        sign_idx = int(lon // 30) % 12
        house_num = ((sign_idx - lagna_idx) % 12) + 1
        planets.append(
            PlanetPosition(
                planet=name,
                sign=ZODIAC_SIGNS[sign_idx],
                degree_in_sign=round(lon % 30.0, 2),
                longitude=round(lon, 2),
                house=house_num,
            )
        )
        if name == "Sun":
            sun_lon = lon
        elif name == "Moon":
            moon_lon = lon
        elif name == "Mars":
            mars_house = house_num

    nakshatra_idx = int(moon_lon // (360.0 / 27.0)) % 27
    dasha_idx = nakshatra_idx % 9
    tithi_num = (int((moon_lon - sun_lon) % 360.0) // 12) + 1
    paksha = "Shukla" if tithi_num <= 15 else "Krishna"
    tithi_day = tithi_num if tithi_num <= 15 else tithi_num - 15

    return AstrologyChart(
        tradition=req.tradition,
        ayanamsha="Lahiri" if req.tradition == ChartTradition.VEDIC else "Tropical (0.0°)",
        timezone_used=req.timezone,
        utc_timestamp=dt_utc.isoformat(),
        lagna_sign=ZODIAC_SIGNS[lagna_idx],
        navamsa_sign=ZODIAC_SIGNS[navamsa_idx],
        sun_sign=ZODIAC_SIGNS[int(sun_lon // 30) % 12],
        moon_sign=ZODIAC_SIGNS[int(moon_lon // 30) % 12],
        moon_nakshatra=NAKSHATRAS[nakshatra_idx],
        active_mahadasha=DASHA_LORDS[dasha_idx],
        mangal_dosha=mars_house in {1, 4, 7, 8, 12},
        planets=planets,
        houses=houses,
        daily_panchang={
            "tithi": f"{paksha} {tithi_day}",
            "nakshatra": NAKSHATRAS[nakshatra_idx],
            "abhijit_muhurat": "11:54 - 12:38 Local",
            "rahu_kaal": "15:00 - 16:30 Local",
            "timezone": req.timezone,
        },
    )


# Backwards-compatible alias for existing callers
generate_vedic_chart = generate_chart
VedicChart = AstrologyChart

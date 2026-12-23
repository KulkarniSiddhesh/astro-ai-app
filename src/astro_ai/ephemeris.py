from datetime import datetime, timezone
from enum import Enum
from importlib.metadata import version as package_version
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import xalen
from pydantic import BaseModel, Field, field_validator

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
DASHA_YEARS = [7, 20, 6, 10, 7, 18, 16, 19, 17]
DASHA_YEAR_DAYS = 365.2425
PLANETS = [
    ("Sun", 0), ("Moon", 1), ("Mercury", 2), ("Venus", 3), ("Mars", 4),
    ("Jupiter", 5), ("Saturn", 6), ("Rahu", 9), ("Ketu", 13),
]
HOUSE_SYSTEMS = {"whole_sign": 0, "equal": 1, "placidus": 2}


class ChartTradition(str, Enum):
    VEDIC = "vedic"
    WESTERN = "western"


class ChartRequest(BaseModel):
    birth_date: str
    birth_time: str
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    timezone: str = "UTC"
    tradition: ChartTradition = ChartTradition.VEDIC
    house_system: str | None = None
    fold: int | None = Field(default=None, ge=0, le=1)

    @field_validator("house_system")
    @classmethod
    def validate_house_system(cls, value: str | None) -> str | None:
        if value is not None and value.lower() not in HOUSE_SYSTEMS:
            raise ValueError(f"Unsupported house system. Choose one of: {', '.join(HOUSE_SYSTEMS)}")
        return value.lower() if value else value


class PlanetPosition(BaseModel):
    planet: str
    sign: str
    degree_in_sign: float
    longitude: float
    house: int
    retrograde: bool = False
    longitude_speed: float = 0.0


class AstrologyChart(BaseModel):
    tradition: ChartTradition
    ayanamsha: str
    house_system: str
    timezone_used: str
    utc_timestamp: str
    lagna_sign: str
    navamsa_sign: str
    sun_sign: str
    moon_sign: str
    moon_nakshatra: str
    birth_mahadasha_lord: str
    active_mahadasha: str
    dasha_year_basis: str
    mangal_dosha: bool
    planets: list[PlanetPosition]
    houses: dict[int, str]
    daily_panchang: dict[str, str]
    calculation_engine: str
    calculation_disclaimer: str


def _parse_to_utc(birth_date: str, birth_time: str, tz_name: str, fold: int | None) -> datetime:
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Invalid IANA timezone: {tz_name}") from exc

    try:
        local_naive = datetime.strptime(f"{birth_date} {birth_time}", "%Y-%m-%d %H:%M")
    except ValueError as exc:
        raise ValueError("Birth date/time must use YYYY-MM-DD and HH:MM formats.") from exc

    first = local_naive.replace(tzinfo=tz, fold=0)
    second = local_naive.replace(tzinfo=tz, fold=1)
    first_roundtrip = first.astimezone(timezone.utc).astimezone(tz).replace(tzinfo=None)
    second_roundtrip = second.astimezone(timezone.utc).astimezone(tz).replace(tzinfo=None)
    if first_roundtrip != local_naive and second_roundtrip != local_naive:
        raise ValueError("Birth time does not exist in this timezone because of a daylight-saving transition.")
    ambiguous = first.utcoffset() != second.utcoffset() and first_roundtrip == local_naive and second_roundtrip == local_naive
    if ambiguous and fold is None:
        raise ValueError("Birth time is ambiguous because of a daylight-saving transition; specify fold=0 or fold=1.")
    if fold not in (None, 0, 1):
        raise ValueError("fold must be 0 or 1.")
    return local_naive.replace(tzinfo=tz, fold=fold or 0).astimezone(timezone.utc)


def _julian_day(dt_utc: datetime) -> float:
    hour = dt_utc.hour + dt_utc.minute / 60.0 + dt_utc.second / 3600.0 + dt_utc.microsecond / 3_600_000_000.0
    return float(xalen.julian_day(dt_utc.year, dt_utc.month, dt_utc.day, hour))


def _sign_name(longitude: float) -> str:
    return ZODIAC_SIGNS[int(longitude % 360.0 // 30.0) % 12]


def _house_for_longitude(longitude: float, cusps: list[float]) -> int:
    normalized = longitude % 360.0
    if len(cusps) != 12:
        raise ValueError("Ephemeris returned an invalid house-cusp count.")
    for index in range(12):
        start = float(cusps[index]) % 360.0
        end = float(cusps[(index + 1) % 12]) % 360.0
        span = (end - start) % 360.0
        offset = (normalized - start) % 360.0
        if offset < span or (span == 0.0 and offset == 0.0):
            return index + 1
    return 12


def _vimshottari_lords(moon_longitude: float, birth_utc: datetime) -> tuple[str, str]:
    nakshatra_width = 360.0 / 27.0
    nakshatra_index = int((moon_longitude % 360.0) // nakshatra_width)
    starting_index = nakshatra_index % 9
    birth_lord = DASHA_LORDS[starting_index]
    elapsed_fraction = (moon_longitude % nakshatra_width) / nakshatra_width
    balance_years = DASHA_YEARS[starting_index] * (1.0 - elapsed_fraction)
    elapsed_years = max(0.0, (datetime.now(timezone.utc) - birth_utc).total_seconds() / 86400.0 / DASHA_YEAR_DAYS)

    if elapsed_years <= balance_years:
        return birth_lord, birth_lord

    elapsed_years -= balance_years
    index = (starting_index + 1) % 9
    for _ in range(18):
        duration = DASHA_YEARS[index]
        if elapsed_years < duration:
            return birth_lord, DASHA_LORDS[index]
        elapsed_years -= duration
        index = (index + 1) % 9
    return birth_lord, DASHA_LORDS[index]


def generate_chart(req: ChartRequest) -> AstrologyChart:
    """Generate a dual-tradition natal chart using the XALEN analytical engine."""
    dt_utc = _parse_to_utc(req.birth_date, req.birth_time, req.timezone, req.fold)
    if dt_utc > datetime.now(timezone.utc):
        raise ValueError("Birth date/time cannot be in the future.")
    jd = _julian_day(dt_utc)
    is_vedic = req.tradition == ChartTradition.VEDIC
    house_system = req.house_system or ("whole_sign" if is_vedic else "placidus")
    if is_vedic and house_system != "whole_sign":
        raise ValueError("Vedic charts currently use Whole Sign houses to preserve the defined Lahiri convention.")

    ayanamsa_deg = float(xalen.ayanamsa(jd, system=0)) if is_vedic else 0.0
    if is_vedic:
        vedic_chart = xalen.full_chart(jd, req.latitude, req.longitude, ayanamsa=0)
        ascendant = float(vedic_chart["ascendant"])
        cusps = [float(value) for value in vedic_chart["cusps"]]
    else:
        house_data = xalen.houses(jd, req.latitude, req.longitude, system=HOUSE_SYSTEMS[house_system])
        ascendant = float(house_data["ascendant"])
        cusps = [float(value) for value in house_data["cusps"]]

    longitudes: dict[str, float] = {}
    retrograde: dict[str, bool] = {}
    speeds: dict[str, float] = {}
    planets: list[PlanetPosition] = []
    lagna_sign_index = int((ascendant % 360.0) // 30.0)

    for name, body_id in PLANETS:
        position = xalen.planet_position(jd, body_id, sidereal=is_vedic, ayanamsa=0)
        longitude = float(position["longitude"]) % 360.0
        longitudes[name] = longitude
        retrograde[name] = bool(position["is_retrograde"])
        speeds[name] = float(position["lon_speed"])
        sign_index = int(longitude // 30.0) % 12
        if is_vedic:
            house = ((sign_index - lagna_sign_index) % 12) + 1
        else:
            house = _house_for_longitude(longitude, cusps)
        planets.append(
            PlanetPosition(
                planet=name,
                sign=ZODIAC_SIGNS[sign_index],
                degree_in_sign=round(longitude % 30.0, 4),
                longitude=round(longitude, 6),
                house=house,
                retrograde=retrograde[name],
                longitude_speed=round(speeds[name], 6),
            )
        )

    sun_longitude = longitudes["Sun"]
    moon_longitude = longitudes["Moon"]
    moon_nakshatra = xalen.nakshatra(moon_longitude) if is_vedic else None
    if is_vedic:
        birth_dasha, active_dasha = _vimshottari_lords(moon_longitude, dt_utc)
        panchang = xalen.panchang(jd, ayanamsa=0)
        tithi = panchang.get("tithi") or {}
        daily_panchang = {
            "tithi": str(tithi.get("name") or tithi.get("number") or "Unavailable"),
            "paksha": str(tithi.get("paksha") or "Unavailable"),
            "nakshatra": str(panchang.get("nakshatra") or moon_nakshatra.get("name") or "Unavailable"),
            "yoga": str((panchang.get("yoga") or {}).get("name") or "Unavailable"),
            "karana": str(panchang.get("karana") or "Unavailable"),
            "vara": str(panchang.get("vara") or "Unavailable"),
            "calculated_at": "birth timestamp; local sunrise adjustment not applied",
            "timezone": req.timezone,
        }
        nakshatra_name = str(moon_nakshatra.get("name") or NAKSHATRAS[int(moon_longitude // (360.0 / 27.0)) % 27])
        navamsa_index = int((ascendant * 9.0) // 30.0) % 12
        navamsa_sign = ZODIAC_SIGNS[navamsa_index]
        mangal_dosha = next(p.house for p in planets if p.planet == "Mars") in {1, 4, 7, 8, 12}
    else:
        birth_dasha = active_dasha = "Not applicable"
        daily_panchang = {"status": "not applicable to Western tropical chart"}
        nakshatra_name = "Not applicable"
        navamsa_sign = "Not applicable"
        mangal_dosha = False

    house_signs = {
        house: ZODIAC_SIGNS[int((float(cusp) % 360.0) // 30.0) % 12]
        for house, cusp in enumerate(cusps, start=1)
    }
    return AstrologyChart(
        tradition=req.tradition,
        ayanamsha=f"Lahiri ({ayanamsa_deg:.6f}°)" if is_vedic else "Tropical (0.0°)",
        house_system=house_system.replace("_", " ").title(),
        timezone_used=req.timezone,
        utc_timestamp=dt_utc.isoformat(),
        lagna_sign=_sign_name(ascendant),
        navamsa_sign=navamsa_sign,
        sun_sign=_sign_name(sun_longitude),
        moon_sign=_sign_name(moon_longitude),
        moon_nakshatra=nakshatra_name,
        birth_mahadasha_lord=birth_dasha,
        active_mahadasha=active_dasha,
        dasha_year_basis=f"Vimshottari; {DASHA_YEAR_DAYS} days per dasha year",
        mangal_dosha=mangal_dosha,
        planets=planets,
        houses=house_signs,
        daily_panchang=daily_panchang,
        calculation_engine=f"XALEN Ephemeris {package_version('xalen')}",
        calculation_disclaimer=(
            "Planetary positions use XALEN's published analytical ephemeris. "
            "Panchang is calculated for the birth timestamp; sunrise-based local-day "
            "adjustments and tradition-specific interpretation rules require further validation."
        ),
    )


# Backwards-compatible alias for existing callers
generate_vedic_chart = generate_chart
VedicChart = AstrologyChart

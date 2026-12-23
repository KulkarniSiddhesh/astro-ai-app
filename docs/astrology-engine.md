# Astrology engine and calculation conventions

## Selected engine

AstroAI uses **XALEN Ephemeris 0.7.0** through its Python binding (`xalen==0.7.0`). The package is Apache-2.0 licensed and the corresponding license and attribution files are retained under `licenses/` and `THIRD_PARTY_NOTICES.md`.

This avoids introducing Swiss Ephemeris's AGPL/commercial dual-license dependency into the proprietary SaaS codebase. The published XALEN package is a third-party dependency; AstroAI does not claim ownership of its algorithms or accuracy measurements.

## Product conventions

| Dimension | Vedic | Western |
|---|---|---|
| Zodiac | Sidereal | Tropical |
| Ayanamsha | Lahiri | None |
| Default house system | Whole Sign | Placidus |
| Nodes | Mean Rahu and Ketu | Mean Rahu and Ketu |
| Dasha | Vimshottari | Not applicable |
| Panchang | Calculated at birth timestamp | Not applicable |

Vedic charts currently reject non-Whole-Sign house systems. Western callers may select Whole Sign, Equal or Placidus; Placidus is the default.

Vimshottari uses a **365.2425-day dasha year** for balance and current-Mahadasha calculation. This is an explicit AstroAI convention. It must be presented to customers and must not be described as universal across all Jyotish schools.

Panchang values are calculated for the supplied birth timestamp. Sunrise-based local-day adjustment, location-specific day-boundary handling and a full local Muhurta engine are not implemented. The product must not infer Rahu Kaal or Abhijit Muhurta from hard-coded times.

## Time and location handling

- IANA timezone names are required.
- Nonexistent local times during daylight-saving transitions are rejected.
- Ambiguous repeated local times require `fold=0` or `fold=1`; the frontend exposes this choice.
- Latitude and longitude are range-validated.
- The UTC birth instant is converted to Julian Day UT1 for the engine. UTC/UT1 difference is below one second for modern dates; historical time-scale handling requires additional validation for very old dates.

## Current test coverage

- J2000 Sun and Moon positions are compared against published JPL Horizons DE440 spot-check values.
- Vedic and Western chart generation, house-system conventions and nine graha positions are tested.
- DST ambiguous and nonexistent local times are tested.
- PostgreSQL migrations, Docker image build and the full Python test suite run in CI.

The J2000 vectors are regression checks, not a full independent accuracy certification. XALEN's larger accuracy claims are vendor-reported in its own accuracy report.

## Production gates still required

1. Build an AstroAI-owned golden dataset spanning dates, latitudes, longitudes, DST boundaries and historical time scales.
2. Independently compare planetary longitudes, ascendant, houses, nakshatra, tithi and dasha boundaries against a licensed reference engine and published sources.
3. Validate Vedic and Western conventions with domain experts and representative regional practices.
4. Add sunrise-based Panchang and location-specific Muhurta calculations before exposing daily auspicious windows.
5. Review XALEN release provenance. The referenced PyPI release does not publish provenance metadata; pin and checksum the approved artifact in the internal package supply chain before production rollout.
6. Do not expose unsupported flags, house systems or calculations in consumer UX.

## References

- XALEN source and license: https://github.com/vedika-io/xalen-ephemeris
- XALEN accuracy report: https://github.com/vedika-io/xalen-ephemeris/blob/main/docs/ACCURACY.md
- XALEN Python binding: https://github.com/vedika-io/xalen-ephemeris/tree/main/crates/xalen-python
- PyPI package release: https://pypi.org/project/xalen/0.7.0/
- NASA/JPL Horizons: https://ssd.jpl.nasa.gov/horizons/

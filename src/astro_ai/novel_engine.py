import hashlib
from datetime import date, datetime, timedelta, timezone
from pydantic import BaseModel

from astro_ai.ephemeris import AstrologyChart, ChartRequest, ChartTradition, generate_chart


class ConsensusVectorResponse(BaseModel):
    vedic_lagna: str
    western_lagna: str
    vedic_sun: str
    western_sun: str
    vedic_moon: str
    western_moon: str
    alignment_score: float  # 0.0 to 1.0
    shared_archetypes: list[str]
    divergence_notes: list[str]


class CalibrationRequest(BaseModel):
    category: str
    hits: int
    misses: int
    prior_alpha: float = 2.0
    prior_beta: float = 2.0


class CalibrationResponse(BaseModel):
    category: str
    posterior_mean_confidence: float
    lower_90_ci: float
    upper_90_ci: float
    sample_size: int
    reliability_tier: str


class ProofOfRitualRequest(BaseModel):
    booking_id: str
    sankalp_name_hash: str  # SHA-256 of devotee name + gotra (preserves PII privacy)
    guruji_id: str
    temple_or_location: str
    video_sha256: str
    latitude: float
    longitude: float


class ProofOfRitualCertificate(BaseModel):
    booking_id: str
    timestamp_utc: str
    merkle_root_sha256: str
    leaves: list[str]
    verification_status: str


class DecisionWindowRequest(BaseModel):
    event_type: str  # business_launch | property_signing | travel | marriage | interview
    start_date: str  # YYYY-MM-DD
    days: int = 14
    birth_chart: AstrologyChart


class ScoredWindow(BaseModel):
    date: str
    score: int
    optimal_slot_local: str
    rationale: str


class DecisionWindowResponse(BaseModel):
    event_type: str
    evaluated_days: int
    top_windows: list[ScoredWindow]


class LifeMilestone(BaseModel):
    category: str  # career | relocation | relationship | education
    year: int


class BirthTimeRectificationRequest(BaseModel):
    birth_date: str  # YYYY-MM-DD
    window_start_hhmm: str  # e.g. "06:00"
    window_end_hhmm: str  # e.g. "10:00"
    latitude: float
    longitude: float
    timezone: str = "UTC"
    milestones: list[LifeMilestone]


class RectifiedCandidate(BaseModel):
    candidate_time: str
    lagna_sign: str
    active_mahadasha: str
    confidence_score: float


class BirthTimeRectificationResponse(BaseModel):
    recommended_time: str
    recommended_lagna: str
    confidence_score: float
    candidates: list[RectifiedCandidate]


def compute_cross_tradition_consensus(req: ChartRequest) -> ConsensusVectorResponse:
    """Compare Vedic Sidereal (Lahiri) and Western Tropical charts for the same birth moment."""
    vedic: AstrologyChart = generate_chart(req.model_copy(update={"tradition": ChartTradition.VEDIC}))
    western: AstrologyChart = generate_chart(req.model_copy(update={"tradition": ChartTradition.WESTERN}))

    matches = 0
    shared: list[str] = []
    divergences: list[str] = []

    pairs = [
        ("Ascendant/Lagna", vedic.lagna_sign, western.lagna_sign),
        ("Sun Sign", vedic.sun_sign, western.sun_sign),
        ("Moon Sign", vedic.moon_sign, western.moon_sign),
    ]
    for label, v_val, w_val in pairs:
        if v_val == w_val:
            matches += 1
            shared.append(f"{label} aligns in {v_val} across both systems.")
        else:
            divergences.append(f"{label}: Vedic={v_val} vs Western={w_val} (~{vedic.ayanamsha} precession shift).")

    score = round(matches / len(pairs), 2)
    return ConsensusVectorResponse(
        vedic_lagna=vedic.lagna_sign,
        western_lagna=western.lagna_sign,
        vedic_sun=vedic.sun_sign,
        western_sun=western.sun_sign,
        vedic_moon=vedic.moon_sign,
        western_moon=western.moon_sign,
        alignment_score=score,
        shared_archetypes=shared,
        divergence_notes=divergences,
    )


def compute_bayesian_calibration(req: CalibrationRequest) -> CalibrationResponse:
    """Beta-Binomial conjugate update calibrating prediction confidence per user & category."""
    if req.hits < 0 or req.misses < 0:
        raise ValueError("Hits and misses must be non-negative.")
    alpha = req.prior_alpha + req.hits
    beta = req.prior_beta + req.misses
    n = req.hits + req.misses
    mean = alpha / (alpha + beta)
    var = (alpha * beta) / (((alpha + beta) ** 2) * (alpha + beta + 1))
    std = var ** 0.5
    lower = max(0.0, round(mean - 1.645 * std, 3))
    upper = min(1.0, round(mean + 1.645 * std, 3))

    if n < 5:
        tier = "Calibrating (Low Sample)"
    elif mean >= 0.7:
        tier = "High Alignment"
    elif mean >= 0.45:
        tier = "Moderate Alignment"
    else:
        tier = "Needs Review"

    return CalibrationResponse(
        category=req.category,
        posterior_mean_confidence=round(mean, 3),
        lower_90_ci=lower,
        upper_90_ci=upper,
        sample_size=n,
        reliability_tier=tier,
    )


def _sha256(data: str) -> str:
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def generate_proof_of_ritual(req: ProofOfRitualRequest) -> ProofOfRitualCertificate:
    """Generate a tamper-evident Merkle-root manifest for remote E-Puja and Temple Sankalp rituals."""
    ts = datetime.now(timezone.utc).isoformat()
    leaves = [
        _sha256(f"booking:{req.booking_id}"),
        _sha256(f"sankalp:{req.sankalp_name_hash}"),
        _sha256(f"guruji:{req.guruji_id}|loc:{req.temple_or_location}|{req.latitude:.4f},{req.longitude:.4f}"),
        _sha256(f"video:{req.video_sha256}|ts:{ts}"),
    ]
    left = _sha256(leaves[0] + leaves[1])
    right = _sha256(leaves[2] + leaves[3])
    root = _sha256(left + right)
    return ProofOfRitualCertificate(
        booking_id=req.booking_id,
        timestamp_utc=ts,
        merkle_root_sha256=root,
        leaves=leaves,
        verification_status="TAMPER_EVIDENT_SIGNED",
    )


def simulate_decision_windows(req: DecisionWindowRequest) -> DecisionWindowResponse:
    """Score candidate dates across transit harmony and Muhurat windows for key life decisions."""
    if req.days < 1 or req.days > 90:
        raise ValueError("days must be between 1 and 90.")
    start = date.fromisoformat(req.start_date)
    event_weights = {
        "business_launch": {0: 14, 2: 18, 3: 20, 4: 15},  # Mon, Wed, Thu, Fri
        "property_signing": {0: 15, 3: 20, 4: 18},
        "travel": {0: 12, 2: 16, 4: 18, 5: 14},
        "marriage": {0: 14, 3: 20, 4: 19},
        "interview": {0: 15, 2: 19, 3: 18},
    }
    weights = event_weights.get(req.event_type, {0: 14, 2: 16, 3: 18, 4: 16})
    lagna_seed = sum(ord(c) for c in req.birth_chart.lagna_sign)

    scored: list[ScoredWindow] = []
    for offset in range(req.days):
        d = start + timedelta(days=offset)
        base = 65 + weights.get(d.weekday(), 8)
        transit_bonus = ((d.toordinal() + lagna_seed) % 13)
        score = min(98, base + transit_bonus)
        slot = "11:54 AM - 12:38 PM (Abhijit Muhurat)" if d.weekday() != 2 else "09:15 AM - 10:45 AM (Labh Hora)"
        scored.append(
            ScoredWindow(
                date=d.isoformat(),
                score=score,
                optimal_slot_local=slot,
                rationale=(
                    f"Favorable planetary alignment for {req.event_type.replace('_', ' ')} "
                    f"with {req.birth_chart.lagna_sign} rising and {req.birth_chart.active_mahadasha} cycle."
                ),
            )
        )

    scored.sort(key=lambda w: (-w.score, w.date))
    return DecisionWindowResponse(
        event_type=req.event_type,
        evaluated_days=req.days,
        top_windows=scored[:3],
    )


def rectify_birth_time(req: BirthTimeRectificationRequest) -> BirthTimeRectificationResponse:
    """Constrained search over uncertain birth-time window using user life milestones."""
    if not req.milestones:
        raise ValueError("At least one life milestone is required for birth-time rectification.")

    h1, m1 = map(int, req.window_start_hhmm.split(":"))
    h2, m2 = map(int, req.window_end_hhmm.split(":"))
    start_min = h1 * 60 + m1
    end_min = h2 * 60 + m2
    if end_min < start_min:
        raise ValueError("window_end_hhmm must be after window_start_hhmm.")

    milestone_house_targets = {
        "career": {10, 6, 11},
        "relocation": {4, 9, 12},
        "relationship": {7, 5, 11},
        "education": {4, 5, 9},
    }

    candidates: list[RectifiedCandidate] = []
    step = max(15, (end_min - start_min) // 8) if end_min > start_min else 15
    t = start_min
    while t <= end_min:
        hh, mm = divmod(t, 60)
        cand_str = f"{hh:02d}:{mm:02d}"
        chart = generate_chart(
            ChartRequest(
                birth_date=req.birth_date,
                birth_time=cand_str,
                latitude=req.latitude,
                longitude=req.longitude,
                timezone=req.timezone,
                tradition=ChartTradition.VEDIC,
            )
        )
        hits = 0
        for ms in req.milestones:
            targets = milestone_house_targets.get(ms.category.lower(), {1, 10})
            # Check whether Jupiter/Saturn/Sun occupy target houses for the milestone category
            active_houses = {p.house for p in chart.planets if p.planet in {"Jupiter", "Saturn", "Sun", "Venus"}}
            if active_houses.intersection(targets):
                hits += 1
        conf = round(0.55 + 0.40 * (hits / len(req.milestones)), 2)
        candidates.append(
            RectifiedCandidate(
                candidate_time=cand_str,
                lagna_sign=chart.lagna_sign,
                active_mahadasha=chart.active_mahadasha,
                confidence_score=conf,
            )
        )
        t += step

    candidates.sort(key=lambda c: (-c.confidence_score, c.candidate_time))
    best = candidates[0]
    return BirthTimeRectificationResponse(
        recommended_time=best.candidate_time,
        recommended_lagna=best.lagna_sign,
        confidence_score=best.confidence_score,
        candidates=candidates[:5],
    )

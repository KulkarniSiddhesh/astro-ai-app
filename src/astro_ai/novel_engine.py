import hashlib
from datetime import datetime, timezone
from pydantic import BaseModel, Field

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
    category: str = Field(min_length=1, max_length=64)
    hits: int = Field(ge=0, le=100_000)
    misses: int = Field(ge=0, le=100_000)
    prior_alpha: float = Field(default=2.0, gt=0, le=1_000)
    prior_beta: float = Field(default=2.0, gt=0, le=1_000)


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
    timezone: str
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
        verification_status="UNVERIFIED_MANIFEST",
    )


def simulate_decision_windows(req: DecisionWindowRequest) -> DecisionWindowResponse:
    """Disabled: the previous weekday-based score and fixed time slots were not validated."""
    raise NotImplementedError(
        "Personalized Muhurat ranking is disabled until astronomical transit and local Panchang calculations are validated."
    )


def rectify_birth_time(req: BirthTimeRectificationRequest) -> BirthTimeRectificationResponse:
    """Disabled: the previous milestone scoring did not use event dates or validated rectification rules."""
    raise NotImplementedError(
        "Birth-time rectification is disabled until the milestone-scoring method is independently validated."
    )

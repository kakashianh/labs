//! P3-02B: pure floor-domain validation shared by the ingestion API and the
//! future floor-mode simulation initializer (P3-02C).
//!
//! Rules approved in P3-02A (2026-12-23):
//! - floor_number 0 = ground, positive integers = upper floors, negative
//!   integers = basement, `.5` only for mezzanine.
//! - Floor population is an integer >= 0; building population is an input per
//!   run and must equal SUM(floor population) exactly before floor mode.
//! - Every floor needs a provenance source; snapshots require provenance and
//!   start as `unverified` until explicitly verified/rejected.
//! - Floor mode requires every floor to have a latest snapshot that is
//!   `verified`, and the floor population total to match the building
//!   population exactly. Missing/partial/unverified/rejected data is reported
//!   with explicit reasons; nothing is auto-filled.

use thiserror::Error;
use uuid::Uuid;

pub const FLOOR_SOURCE_TYPES: [&str; 6] = [
    "manual_entry",
    "survey",
    "bim",
    "cad",
    "owner_record",
    "other",
];
pub const SNAPSHOT_SOURCE_TYPES: [&str; 4] = ["manual_entry", "survey", "owner_record", "other"];
pub const VERIFICATION_STATUSES: [&str; 3] = ["unverified", "verified", "rejected"];

pub const REASON_MISSING_FLOOR_DATA: &str = "missing_floor_data";
pub const REASON_INCOMPLETE_FLOOR_DATA: &str = "incomplete_floor_data";
pub const REASON_REJECTED_FLOOR_DATA: &str = "rejected_floor_data";
pub const REASON_UNVERIFIED_FLOOR_DATA: &str = "unverified_floor_data";
pub const REASON_FLOOR_POPULATION_MISMATCH: &str = "floor_population_mismatch";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FloorKind {
    Basement,
    Ground,
    Upper,
    Mezzanine,
}

impl FloorKind {
    pub fn parse(value: &str) -> Result<Self, FloorError> {
        match value {
            "basement" => Ok(Self::Basement),
            "ground" => Ok(Self::Ground),
            "upper" => Ok(Self::Upper),
            "mezzanine" => Ok(Self::Mezzanine),
            _ => Err(FloorError::InvalidKind),
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Self::Basement => "basement",
            Self::Ground => "ground",
            Self::Upper => "upper",
            Self::Mezzanine => "mezzanine",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CoverageStatus {
    Missing,
    Partial,
    Rejected,
    Unverified,
    Complete,
}

impl CoverageStatus {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Missing => "missing",
            Self::Partial => "partial",
            Self::Rejected => "rejected",
            Self::Unverified => "unverified",
            Self::Complete => "complete",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum FloorError {
    #[error("floor_number must be finite with at most one decimal place")]
    InvalidFloorNumber,
    #[error("floor_number is outside the NUMERIC(6,1) range")]
    FloorNumberOutOfRange,
    #[error("kind must be one of basement, ground, upper, mezzanine")]
    InvalidKind,
    #[error("floor_number does not match the floor kind convention")]
    KindNumberMismatch,
    #[error("label must not be empty")]
    EmptyLabel,
    #[error("elevation_m must be finite")]
    InvalidElevation,
    #[error("floor_area_m2 must be finite and greater than zero")]
    InvalidFloorArea,
    #[error("source_type must be one of manual_entry, survey, bim, cad, owner_record, other")]
    InvalidSourceType,
    #[error("snapshot source_type must be one of manual_entry, survey, owner_record, other")]
    InvalidSnapshotSourceType,
    #[error("source_reference must not be empty")]
    EmptySourceReference,
    #[error("population must be a non-negative 32-bit integer")]
    InvalidPopulation,
    #[error("building population must be finite and greater than zero")]
    InvalidBuildingPopulation,
    #[error("verification_status must be verified or rejected")]
    InvalidVerificationStatus,
}

fn validate_source_reference(source_reference: &str) -> Result<(), FloorError> {
    if source_reference.trim().is_empty() {
        return Err(FloorError::EmptySourceReference);
    }
    Ok(())
}

/// Validate floor identity/convention fields. Returns the parsed kind.
pub fn validate_floor_convention(
    floor_number: f64,
    kind: &str,
    label: &str,
) -> Result<FloorKind, FloorError> {
    if label.trim().is_empty() {
        return Err(FloorError::EmptyLabel);
    }
    let parsed_kind = FloorKind::parse(kind)?;
    if !floor_number.is_finite() {
        return Err(FloorError::InvalidFloorNumber);
    }
    let scaled_raw = floor_number * 10.0;
    let scaled = scaled_raw.round();
    if (scaled_raw - scaled).abs() > 1e-9 {
        return Err(FloorError::InvalidFloorNumber);
    }
    if scaled.abs() > 999_999.0 {
        return Err(FloorError::FloorNumberOutOfRange);
    }
    let scaled = scaled as i64;
    // Only integer levels (tenths digit 0) and mezzanine half-levels (tenths digit 5)
    // are valid; reject other one-decimal values such as 0.2 or 1.7.
    let tenths_digit = scaled.rem_euclid(10);
    if tenths_digit != 0 && tenths_digit != 5 {
        return Err(FloorError::InvalidFloorNumber);
    }
    let matches = match parsed_kind {
        FloorKind::Ground => scaled == 0,
        FloorKind::Upper => scaled > 0 && scaled % 10 == 0,
        FloorKind::Basement => scaled < 0 && scaled % 10 == 0,
        FloorKind::Mezzanine => scaled >= 0 && scaled % 10 == 5,
    };
    if !matches {
        return Err(FloorError::KindNumberMismatch);
    }
    Ok(parsed_kind)
}

pub fn validate_floor_attributes(
    elevation_m: Option<f64>,
    floor_area_m2: Option<f64>,
) -> Result<(), FloorError> {
    if let Some(elevation) = elevation_m {
        if !elevation.is_finite() {
            return Err(FloorError::InvalidElevation);
        }
    }
    if let Some(area) = floor_area_m2 {
        if !area.is_finite() || area <= 0.0 {
            return Err(FloorError::InvalidFloorArea);
        }
    }
    Ok(())
}

pub fn validate_floor_source_type(source_type: &str) -> Result<(), FloorError> {
    if FLOOR_SOURCE_TYPES.contains(&source_type) {
        Ok(())
    } else {
        Err(FloorError::InvalidSourceType)
    }
}

pub fn validate_floor_provenance(
    source_type: &str,
    source_reference: &str,
) -> Result<(), FloorError> {
    validate_floor_source_type(source_type)?;
    validate_source_reference(source_reference)
}

pub fn validate_snapshot_provenance(
    source_type: &str,
    source_reference: &str,
) -> Result<(), FloorError> {
    if !SNAPSHOT_SOURCE_TYPES.contains(&source_type) {
        return Err(FloorError::InvalidSnapshotSourceType);
    }
    validate_source_reference(source_reference)
}

/// Floor population must be an integer in the PostgreSQL INTEGER range.
pub fn validate_floor_population(population: i64) -> Result<i32, FloorError> {
    if !(0..=i32::MAX as i64).contains(&population) {
        return Err(FloorError::InvalidPopulation);
    }
    Ok(population as i32)
}

/// Building population must be a positive whole number within f64's exact
/// integer range. Fractions and non-finite values are invalid.
pub fn is_valid_building_population(building_population: f64) -> bool {
    const MAX_EXACT_F64_INTEGER: f64 = 9_007_199_254_740_992.0;
    building_population.is_finite()
        && building_population > 0.0
        && building_population.fract() == 0.0
        && building_population <= MAX_EXACT_F64_INTEGER
}

/// Building population must be a positive whole number that matches the floor
/// total exactly. Fractions and values beyond f64's exact integer range fail.
pub fn building_population_matches_floor_total(
    floor_population_total: i64,
    building_population: f64,
) -> bool {
    is_valid_building_population(building_population)
        && building_population as i64 == floor_population_total
}

/// Accept only explicit review decisions for a snapshot.
pub fn parse_verification_decision(value: &str) -> Result<&'static str, FloorError> {
    match value {
        "verified" => Ok("verified"),
        "rejected" => Ok("rejected"),
        _ => Err(FloorError::InvalidVerificationStatus),
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FloorPopulationEntry {
    pub floor_id: Uuid,
    pub population: Option<i32>,
    pub verification_status: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FloorCoverageSummary {
    pub status: CoverageStatus,
    pub floor_count: usize,
    pub populated_floor_count: usize,
    pub population_total: i64,
    pub missing_snapshot_floor_ids: Vec<Uuid>,
    pub unverified_floor_ids: Vec<Uuid>,
    pub rejected_floor_ids: Vec<Uuid>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FloorReadiness {
    pub coverage: FloorCoverageSummary,
    pub reasons: Vec<&'static str>,
    pub population_matches: bool,
    pub floor_mode_eligible: bool,
}

/// Summarize the latest-snapshot state of a building's floors.
/// Precedence: missing (no floors) > partial (any floor without snapshot) >
/// rejected (any latest rejected) > unverified (any latest unverified) > complete.
pub fn summarize_floor_coverage(entries: &[FloorPopulationEntry]) -> FloorCoverageSummary {
    let mut populated_floor_count = 0usize;
    let mut population_total = 0i64;
    let mut missing_snapshot_floor_ids = Vec::new();
    let mut unverified_floor_ids = Vec::new();
    let mut rejected_floor_ids = Vec::new();

    for entry in entries {
        match (entry.population, entry.verification_status.as_deref()) {
            (Some(population), Some(status)) => {
                populated_floor_count += 1;
                population_total += i64::from(population);
                match status {
                    "verified" => {}
                    "rejected" => rejected_floor_ids.push(entry.floor_id),
                    // `unverified` and any unexpected stored value stay unverified.
                    _ => unverified_floor_ids.push(entry.floor_id),
                }
            }
            _ => missing_snapshot_floor_ids.push(entry.floor_id),
        }
    }

    let status = if entries.is_empty() {
        CoverageStatus::Missing
    } else if !missing_snapshot_floor_ids.is_empty() {
        CoverageStatus::Partial
    } else if !rejected_floor_ids.is_empty() {
        CoverageStatus::Rejected
    } else if !unverified_floor_ids.is_empty() {
        CoverageStatus::Unverified
    } else {
        CoverageStatus::Complete
    };

    FloorCoverageSummary {
        status,
        floor_count: entries.len(),
        populated_floor_count,
        population_total,
        missing_snapshot_floor_ids,
        unverified_floor_ids,
        rejected_floor_ids,
    }
}

/// Evaluate whether a building can enter floor mode for the given building
/// population (the per-run manual input). No tolerance and no rebalancing:
/// the floor total must equal the building population exactly.
pub fn evaluate_floor_readiness(
    building_population: f64,
    entries: &[FloorPopulationEntry],
) -> Result<FloorReadiness, FloorError> {
    if !building_population.is_finite() || building_population <= 0.0 {
        return Err(FloorError::InvalidBuildingPopulation);
    }
    let coverage = summarize_floor_coverage(entries);
    let mut reasons = Vec::new();
    if coverage.floor_count == 0 {
        reasons.push(REASON_MISSING_FLOOR_DATA);
    }
    if !coverage.missing_snapshot_floor_ids.is_empty() {
        reasons.push(REASON_INCOMPLETE_FLOOR_DATA);
    }
    if !coverage.rejected_floor_ids.is_empty() {
        reasons.push(REASON_REJECTED_FLOOR_DATA);
    }
    if !coverage.unverified_floor_ids.is_empty() {
        reasons.push(REASON_UNVERIFIED_FLOOR_DATA);
    }

    let population_matches = coverage.floor_count > 0
        && coverage.missing_snapshot_floor_ids.is_empty()
        && building_population_matches_floor_total(coverage.population_total, building_population);
    if coverage.floor_count > 0
        && coverage.missing_snapshot_floor_ids.is_empty()
        && !population_matches
    {
        reasons.push(REASON_FLOOR_POPULATION_MISMATCH);
    }

    let floor_mode_eligible = coverage.status == CoverageStatus::Complete && population_matches;
    Ok(FloorReadiness {
        coverage,
        reasons,
        population_matches,
        floor_mode_eligible,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn floor_id(value: u128) -> Uuid {
        Uuid::from_u128(value)
    }

    fn entry(value: u128, population: Option<i32>, status: Option<&str>) -> FloorPopulationEntry {
        FloorPopulationEntry {
            floor_id: floor_id(value),
            population,
            verification_status: status.map(str::to_string),
        }
    }

    #[test]
    fn convention_accepts_ground_upper_basement_and_mezzanine() {
        assert_eq!(
            validate_floor_convention(0.0, "ground", "Ground"),
            Ok(FloorKind::Ground)
        );
        assert_eq!(
            validate_floor_convention(1.0, "upper", "1"),
            Ok(FloorKind::Upper)
        );
        assert_eq!(
            validate_floor_convention(12.0, "upper", "12"),
            Ok(FloorKind::Upper)
        );
        assert_eq!(
            validate_floor_convention(-1.0, "basement", "B1"),
            Ok(FloorKind::Basement)
        );
        assert_eq!(
            validate_floor_convention(-2.0, "basement", "B2"),
            Ok(FloorKind::Basement)
        );
        assert_eq!(
            validate_floor_convention(0.5, "mezzanine", "Mezzanine"),
            Ok(FloorKind::Mezzanine)
        );
        assert_eq!(
            validate_floor_convention(1.5, "mezzanine", "Mezzanine 1"),
            Ok(FloorKind::Mezzanine)
        );
        assert_eq!(
            validate_floor_convention(99999.5, "mezzanine", "Mezzanine top"),
            Ok(FloorKind::Mezzanine)
        );
    }

    #[test]
    fn convention_rejects_mismatched_numbers_and_bad_decimals() {
        assert_eq!(
            validate_floor_convention(1.0, "ground", "Ground"),
            Err(FloorError::KindNumberMismatch)
        );
        assert_eq!(
            validate_floor_convention(0.0, "upper", "1"),
            Err(FloorError::KindNumberMismatch)
        );
        assert_eq!(
            validate_floor_convention(0.5, "upper", "1"),
            Err(FloorError::KindNumberMismatch)
        );
        assert_eq!(
            validate_floor_convention(1.0, "mezzanine", "M"),
            Err(FloorError::KindNumberMismatch)
        );
        assert_eq!(
            validate_floor_convention(-0.5, "mezzanine", "M"),
            Err(FloorError::KindNumberMismatch)
        );
        assert_eq!(
            validate_floor_convention(0.2, "upper", "U"),
            Err(FloorError::InvalidFloorNumber)
        );
        assert_eq!(
            validate_floor_convention(0.49999999, "mezzanine", "M"),
            Err(FloorError::InvalidFloorNumber)
        );
        assert_eq!(
            validate_floor_convention(f64::NAN, "upper", "U"),
            Err(FloorError::InvalidFloorNumber)
        );
        assert_eq!(
            validate_floor_convention(f64::INFINITY, "upper", "U"),
            Err(FloorError::InvalidFloorNumber)
        );
        assert_eq!(
            validate_floor_convention(100000.0, "upper", "U"),
            Err(FloorError::FloorNumberOutOfRange)
        );
        assert_eq!(
            validate_floor_convention(0.0, "roof", "R"),
            Err(FloorError::InvalidKind)
        );
        assert_eq!(
            validate_floor_convention(0.0, "ground", "   "),
            Err(FloorError::EmptyLabel)
        );
    }

    #[test]
    fn validates_attributes_provenance_and_population_bounds() {
        assert!(validate_floor_attributes(None, None).is_ok());
        assert!(validate_floor_attributes(Some(0.0), Some(120.5)).is_ok());
        assert_eq!(
            validate_floor_attributes(Some(f64::NAN), None),
            Err(FloorError::InvalidElevation)
        );
        assert_eq!(
            validate_floor_attributes(None, Some(0.0)),
            Err(FloorError::InvalidFloorArea)
        );
        assert_eq!(
            validate_floor_attributes(None, Some(f64::INFINITY)),
            Err(FloorError::InvalidFloorArea)
        );

        assert!(validate_floor_provenance("manual_entry", "ref").is_ok());
        assert!(validate_floor_provenance("bim", "ref").is_ok());
        assert_eq!(
            validate_floor_provenance("guess", "ref"),
            Err(FloorError::InvalidSourceType)
        );
        assert_eq!(
            validate_floor_provenance("manual_entry", "  "),
            Err(FloorError::EmptySourceReference)
        );
        assert!(validate_snapshot_provenance("survey", "ref").is_ok());
        assert_eq!(
            validate_snapshot_provenance("bim", "ref"),
            Err(FloorError::InvalidSnapshotSourceType)
        );

        assert_eq!(validate_floor_population(0), Ok(0));
        assert_eq!(validate_floor_population(12), Ok(12));
        assert_eq!(
            validate_floor_population(i64::from(i32::MAX) + 1),
            Err(FloorError::InvalidPopulation)
        );
        assert_eq!(
            validate_floor_population(-1),
            Err(FloorError::InvalidPopulation)
        );
        assert_eq!(parse_verification_decision("verified"), Ok("verified"));
        assert_eq!(parse_verification_decision("rejected"), Ok("rejected"));
        assert_eq!(
            parse_verification_decision("unverified"),
            Err(FloorError::InvalidVerificationStatus)
        );
    }

    #[test]
    fn coverage_statuses_are_explicit() {
        let missing = summarize_floor_coverage(&[]);
        assert_eq!(missing.status, CoverageStatus::Missing);
        assert_eq!(missing.floor_count, 0);
        assert_eq!(missing.population_total, 0);

        let partial =
            summarize_floor_coverage(&[entry(1, Some(12), Some("verified")), entry(2, None, None)]);
        assert_eq!(partial.status, CoverageStatus::Partial);
        assert_eq!(partial.populated_floor_count, 1);
        assert_eq!(partial.population_total, 12);
        assert_eq!(partial.missing_snapshot_floor_ids, vec![floor_id(2)]);

        let unverified = summarize_floor_coverage(&[entry(1, Some(12), Some("unverified"))]);
        assert_eq!(unverified.status, CoverageStatus::Unverified);
        assert_eq!(unverified.unverified_floor_ids, vec![floor_id(1)]);

        let rejected = summarize_floor_coverage(&[
            entry(1, Some(12), Some("rejected")),
            entry(2, Some(8), Some("verified")),
        ]);
        assert_eq!(rejected.status, CoverageStatus::Rejected);
        assert_eq!(rejected.rejected_floor_ids, vec![floor_id(1)]);

        let complete = summarize_floor_coverage(&[
            entry(1, Some(12), Some("verified")),
            entry(2, Some(8), Some("verified")),
        ]);
        assert_eq!(complete.status, CoverageStatus::Complete);
        assert_eq!(complete.population_total, 20);
    }

    #[test]
    fn floor_mode_requires_verified_complete_floors_and_exact_population() {
        let verified = [
            entry(1, Some(12), Some("verified")),
            entry(2, Some(8), Some("verified")),
        ];
        let ready = evaluate_floor_readiness(20.0, &verified).unwrap();
        assert!(ready.population_matches);
        assert!(ready.floor_mode_eligible);
        assert!(ready.reasons.is_empty());

        let mismatch = evaluate_floor_readiness(21.0, &verified).unwrap();
        assert!(!mismatch.population_matches);
        assert!(!mismatch.floor_mode_eligible);
        assert_eq!(mismatch.reasons, vec![REASON_FLOOR_POPULATION_MISMATCH]);

        let fractional_building = evaluate_floor_readiness(20.5, &verified).unwrap();
        assert!(!fractional_building.population_matches);
        assert!(!fractional_building.floor_mode_eligible);

        let unverified = evaluate_floor_readiness(
            20.0,
            &[
                entry(1, Some(12), Some("verified")),
                entry(2, Some(8), Some("unverified")),
            ],
        )
        .unwrap();
        assert!(!unverified.floor_mode_eligible);
        assert_eq!(unverified.reasons, vec![REASON_UNVERIFIED_FLOOR_DATA]);

        let rejected = evaluate_floor_readiness(
            20.0,
            &[
                entry(1, Some(12), Some("rejected")),
                entry(2, Some(8), Some("verified")),
            ],
        )
        .unwrap();
        assert!(!rejected.floor_mode_eligible);
        assert_eq!(rejected.reasons, vec![REASON_REJECTED_FLOOR_DATA]);

        let missing_snapshot = evaluate_floor_readiness(
            20.0,
            &[entry(1, Some(12), Some("verified")), entry(2, None, None)],
        )
        .unwrap();
        assert!(!missing_snapshot.floor_mode_eligible);
        assert_eq!(missing_snapshot.reasons, vec![REASON_INCOMPLETE_FLOOR_DATA]);

        let no_floors = evaluate_floor_readiness(20.0, &[]).unwrap();
        assert!(!no_floors.floor_mode_eligible);
        assert!(!no_floors.population_matches);
        assert_eq!(no_floors.reasons, vec![REASON_MISSING_FLOOR_DATA]);
    }

    #[test]
    fn building_population_matching_requires_exact_whole_number() {
        assert!(building_population_matches_floor_total(20, 20.0));
        assert!(!building_population_matches_floor_total(0, 0.0));
        assert!(!building_population_matches_floor_total(20, 20.5));
        assert!(!building_population_matches_floor_total(20, 21.0));
        assert!(!building_population_matches_floor_total(20, 20.0000001));
        assert!(!building_population_matches_floor_total(
            20,
            9_007_199_254_740_992.0
        ));
        assert!(!building_population_matches_floor_total(20, f64::NAN));
        assert!(!building_population_matches_floor_total(20, f64::INFINITY));
    }

    #[test]
    fn rejects_invalid_building_population() {
        assert_eq!(
            evaluate_floor_readiness(0.0, &[]),
            Err(FloorError::InvalidBuildingPopulation)
        );
        assert_eq!(
            evaluate_floor_readiness(-5.0, &[]),
            Err(FloorError::InvalidBuildingPopulation)
        );
        assert_eq!(
            evaluate_floor_readiness(f64::NAN, &[]),
            Err(FloorError::InvalidBuildingPopulation)
        );
        assert_eq!(
            evaluate_floor_readiness(f64::INFINITY, &[]),
            Err(FloorError::InvalidBuildingPopulation)
        );
    }
}

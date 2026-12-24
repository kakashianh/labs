//! P3-02B: floor records and versioned floor-population ingestion.
//!
//! Endpoints:
//! - GET  /api/v1/buildings/{building_id}/floors
//! - POST /api/v1/buildings/{building_id}/floors
//! - POST /api/v1/buildings/{building_id}/floors/validate-population
//! - PUT  /api/v1/floors/{floor_id}/population
//! - POST /api/v1/floors/{floor_id}/population/{version}/verify
//! - POST /api/v1/floors/import
//!
//! Validation rules live in `backend::simulation::floor` so the future
//! floor-mode initializer (P3-02C) shares the same checks.

use std::collections::HashSet;

use crate::{
    error::{AppError, Result},
    simulation::floor::{
        building_population_matches_floor_total, evaluate_floor_readiness,
        parse_verification_decision, summarize_floor_coverage, validate_floor_attributes,
        validate_floor_convention, validate_floor_population, validate_floor_provenance,
        validate_snapshot_provenance, FloorPopulationEntry,
    },
    state::AppState,
};
use axum::{
    extract::{rejection::JsonRejection, Path, State},
    http::StatusCode,
    routing::{get, post, put},
    Json, Router,
};
use chrono::{DateTime, Utc};
use serde::{Deserialize, Serialize};
use sqlx::PgPool;
use uuid::Uuid;

const LIST_BUILDING_FLOORS_SQL: &str = r#"SELECT f.id AS floor_id, f.building_id,
       f.floor_number::DOUBLE PRECISION AS floor_number,
       f.kind, f.label, f.elevation_m, f.floor_area_m2,
       f.source_type, f.source_reference, f.captured_at, f.notes,
       s.population, s.version AS population_version, s.verification_status,
       s.source_type AS population_source_type,
       s.source_reference AS population_source_reference,
       s.captured_at AS population_captured_at
FROM public.floors f
LEFT JOIN LATERAL (
    SELECT population, version, verification_status, source_type, source_reference, captured_at
    FROM public.floor_population_snapshots
    WHERE floor_id = f.id
    ORDER BY version DESC
    LIMIT 1
) s ON TRUE
WHERE f.building_id = $1
ORDER BY f.floor_number ASC, f.created_at ASC"#;

#[derive(Debug, Serialize)]
pub struct DataResponse<T> {
    pub data: T,
}

#[derive(Debug, sqlx::FromRow)]
struct FloorRow {
    floor_id: Uuid,
    building_id: Uuid,
    floor_number: f64,
    kind: String,
    label: String,
    elevation_m: Option<f64>,
    floor_area_m2: Option<f64>,
    source_type: String,
    source_reference: String,
    captured_at: Option<DateTime<Utc>>,
    notes: Option<String>,
    population: Option<i32>,
    population_version: Option<i32>,
    verification_status: Option<String>,
    population_source_type: Option<String>,
    population_source_reference: Option<String>,
    population_captured_at: Option<DateTime<Utc>>,
}

#[derive(Debug, Serialize)]
pub struct FloorItem {
    pub floor_id: Uuid,
    pub building_id: Uuid,
    pub floor_number: f64,
    pub kind: String,
    pub label: String,
    pub elevation_m: Option<f64>,
    pub floor_area_m2: Option<f64>,
    pub source_type: String,
    pub source_reference: String,
    pub captured_at: Option<DateTime<Utc>>,
    pub notes: Option<String>,
    pub population: Option<i32>,
    pub population_version: Option<i32>,
    pub verification_status: Option<String>,
    pub population_source_type: Option<String>,
    pub population_source_reference: Option<String>,
    pub population_captured_at: Option<DateTime<Utc>>,
}

impl From<FloorRow> for FloorItem {
    fn from(row: FloorRow) -> Self {
        Self {
            floor_id: row.floor_id,
            building_id: row.building_id,
            floor_number: row.floor_number,
            kind: row.kind,
            label: row.label,
            elevation_m: row.elevation_m,
            floor_area_m2: row.floor_area_m2,
            source_type: row.source_type,
            source_reference: row.source_reference,
            captured_at: row.captured_at,
            notes: row.notes,
            population: row.population,
            population_version: row.population_version,
            verification_status: row.verification_status,
            population_source_type: row.population_source_type,
            population_source_reference: row.population_source_reference,
            population_captured_at: row.population_captured_at,
        }
    }
}

#[derive(Debug, Serialize)]
pub struct FloorCoverageDto {
    pub status: &'static str,
    pub floor_count: usize,
    pub populated_floor_count: usize,
    pub population_total: i64,
    pub missing_snapshot_floor_ids: Vec<Uuid>,
    pub unverified_floor_ids: Vec<Uuid>,
    pub rejected_floor_ids: Vec<Uuid>,
}

#[derive(Debug, Serialize)]
pub struct FloorListResponse {
    pub data: Vec<FloorItem>,
    pub coverage: FloorCoverageDto,
}

#[derive(Debug, Deserialize)]
pub struct CreateFloorRequest {
    pub floor_number: f64,
    pub kind: String,
    pub label: String,
    #[serde(default)]
    pub elevation_m: Option<f64>,
    #[serde(default)]
    pub floor_area_m2: Option<f64>,
    pub source_type: String,
    pub source_reference: String,
    #[serde(default)]
    pub captured_at: Option<DateTime<Utc>>,
    #[serde(default)]
    pub notes: Option<String>,
}

#[derive(Debug, Deserialize)]
pub struct AppendFloorPopulationRequest {
    pub population: i64,
    pub source_type: String,
    pub source_reference: String,
    #[serde(default)]
    pub captured_at: Option<DateTime<Utc>>,
    #[serde(default)]
    pub notes: Option<String>,
}

#[derive(Debug, Deserialize)]
pub struct VerifyFloorSnapshotRequest {
    pub verification_status: String,
}

#[derive(Debug, Deserialize)]
pub struct ValidateFloorPopulationRequest {
    pub population: f64,
}

#[derive(Debug, Serialize)]
pub struct ValidateFloorPopulationResponse {
    pub building_id: Uuid,
    pub coverage_status: &'static str,
    pub floor_count: usize,
    pub populated_floor_count: usize,
    pub population_total: i64,
    pub building_population: f64,
    pub population_matches: bool,
    pub floor_mode_eligible: bool,
    /// Distinguishes real reviewed population from run-scoped synthetic fixture readiness.
    pub readiness_basis: &'static str,
    pub reasons: Vec<&'static str>,
    pub missing_snapshot_floor_ids: Vec<Uuid>,
    pub unverified_floor_ids: Vec<Uuid>,
    pub rejected_floor_ids: Vec<Uuid>,
}

#[derive(Debug, sqlx::FromRow, Serialize)]
pub struct FloorPopulationSnapshot {
    pub floor_id: Uuid,
    pub version: i32,
    pub population: i32,
    pub verification_status: String,
    pub source_type: String,
    pub source_reference: String,
    pub captured_at: Option<DateTime<Utc>>,
    pub notes: Option<String>,
}

#[derive(Debug, Deserialize)]
pub struct FloorImportRequest {
    #[serde(default)]
    pub dataset_reference: Option<String>,
    pub source_type: String,
    pub source_reference: String,
    #[serde(default)]
    pub captured_at: Option<DateTime<Utc>>,
    pub buildings: Vec<FloorImportBuilding>,
}

#[derive(Debug, Deserialize)]
pub struct FloorImportBuilding {
    pub building_id: Uuid,
    pub population: f64,
    pub floors: Vec<FloorImportFloor>,
}

#[derive(Debug, Deserialize)]
pub struct FloorImportFloor {
    pub floor_number: f64,
    pub kind: String,
    pub label: String,
    #[serde(default)]
    pub elevation_m: Option<f64>,
    #[serde(default)]
    pub floor_area_m2: Option<f64>,
    pub population: i64,
    #[serde(default)]
    pub population_source_type: Option<String>,
    #[serde(default)]
    pub population_source_reference: Option<String>,
    #[serde(default)]
    pub population_captured_at: Option<DateTime<Utc>>,
    #[serde(default)]
    pub notes: Option<String>,
}

#[derive(Debug, Serialize)]
pub struct FloorImportBuildingResult {
    pub building_id: Uuid,
    pub floor_count: usize,
    pub floor_ids: Vec<Uuid>,
    pub population_total: i64,
    pub coverage_status: &'static str,
}

#[derive(Debug, Serialize)]
pub struct FloorImportResult {
    pub dataset_reference: Option<String>,
    pub source_type: String,
    pub source_reference: String,
    pub buildings: Vec<FloorImportBuildingResult>,
}

#[derive(Debug)]
struct NormalizedImportFloor {
    floor_number: f64,
    kind: &'static str,
    label: String,
    elevation_m: Option<f64>,
    floor_area_m2: Option<f64>,
    population: i32,
    snapshot_source_type: String,
    snapshot_source_reference: String,
    snapshot_captured_at: Option<DateTime<Utc>>,
    notes: Option<String>,
}

#[derive(Debug)]
struct NormalizedImportBuilding {
    building_id: Uuid,
    population_total: i64,
    floors: Vec<NormalizedImportFloor>,
}

pub fn router() -> Router<AppState> {
    Router::new()
        .route(
            "/api/v1/buildings/:building_id/floors",
            get(list_building_floors).post(create_floor),
        )
        .route(
            "/api/v1/buildings/:building_id/floors/validate-population",
            post(validate_building_floor_population),
        )
        .route(
            "/api/v1/floors/:floor_id/population",
            put(append_floor_population),
        )
        .route(
            "/api/v1/floors/:floor_id/population/:version/verify",
            post(verify_floor_snapshot),
        )
        .route("/api/v1/floors/import", post(import_floors))
}

async fn ensure_building_exists(db: &PgPool, building_id: Uuid) -> Result<()> {
    let exists: Option<Uuid> = sqlx::query_scalar("SELECT id FROM public.buildings WHERE id = $1")
        .bind(building_id)
        .fetch_optional(db)
        .await?;
    if exists.is_none() {
        return Err(AppError::NotFound);
    }
    Ok(())
}

async fn fetch_floor_rows(db: &PgPool, building_id: Uuid) -> Result<Vec<FloorRow>> {
    sqlx::query_as::<_, FloorRow>(LIST_BUILDING_FLOORS_SQL)
        .bind(building_id)
        .fetch_all(db)
        .await
        .map_err(AppError::from)
}

fn entries_from_rows(rows: &[FloorRow]) -> Vec<FloorPopulationEntry> {
    rows.iter()
        .map(|row| FloorPopulationEntry {
            floor_id: row.floor_id,
            population: row.population,
            verification_status: row.verification_status.clone(),
        })
        .collect()
}

fn coverage_dto(rows: &[FloorRow]) -> FloorCoverageDto {
    let summary = summarize_floor_coverage(&entries_from_rows(rows));
    FloorCoverageDto {
        status: summary.status.as_str(),
        floor_count: summary.floor_count,
        populated_floor_count: summary.populated_floor_count,
        population_total: summary.population_total,
        missing_snapshot_floor_ids: summary.missing_snapshot_floor_ids,
        unverified_floor_ids: summary.unverified_floor_ids,
        rejected_floor_ids: summary.rejected_floor_ids,
    }
}

fn map_write_error(error: sqlx::Error, conflict_message: &str) -> AppError {
    if let sqlx::Error::Database(database_error) = &error {
        if database_error.is_unique_violation() {
            return AppError::Conflict(conflict_message.to_string());
        }
        if database_error.is_check_violation() {
            return AppError::BadRequest("floor record violates a database constraint".to_string());
        }
    }
    AppError::Database(error)
}

pub async fn list_building_floors(
    State(state): State<AppState>,
    Path(building_id): Path<Uuid>,
) -> Result<Json<FloorListResponse>> {
    ensure_building_exists(&state.db, building_id).await?;
    let rows = fetch_floor_rows(&state.db, building_id).await?;
    let coverage = coverage_dto(&rows);
    let data = rows.into_iter().map(FloorItem::from).collect();
    Ok(Json(FloorListResponse { data, coverage }))
}

pub async fn create_floor(
    State(state): State<AppState>,
    Path(building_id): Path<Uuid>,
    payload: std::result::Result<Json<CreateFloorRequest>, JsonRejection>,
) -> Result<(StatusCode, Json<DataResponse<FloorItem>>)> {
    let Json(request) =
        payload.map_err(|_| AppError::BadRequest("invalid JSON request body".into()))?;
    ensure_building_exists(&state.db, building_id).await?;

    let kind = validate_floor_convention(request.floor_number, &request.kind, &request.label)
        .map_err(|error| AppError::BadRequest(error.to_string()))?;
    validate_floor_attributes(request.elevation_m, request.floor_area_m2)
        .map_err(|error| AppError::BadRequest(error.to_string()))?;
    validate_floor_provenance(&request.source_type, &request.source_reference)
        .map_err(|error| AppError::BadRequest(error.to_string()))?;

    let label = request.label.trim().to_string();
    let source_reference = request.source_reference.trim().to_string();
    let row: FloorRow = sqlx::query_as(
        r#"INSERT INTO public.floors
           (building_id, floor_number, kind, label, elevation_m, floor_area_m2,
            source_type, source_reference, captured_at, notes)
           VALUES ($1, $2::DOUBLE PRECISION::NUMERIC, $3, $4, $5, $6, $7, $8, $9, $10)
           RETURNING id AS floor_id, building_id,
                     floor_number::DOUBLE PRECISION AS floor_number,
                     kind, label, elevation_m, floor_area_m2,
                     source_type, source_reference, captured_at, notes,
                     NULL::INTEGER AS population,
                     NULL::INTEGER AS population_version,
                     NULL::TEXT AS verification_status,
                     NULL::TEXT AS population_source_type,
                     NULL::TEXT AS population_source_reference,
                     NULL::TIMESTAMPTZ AS population_captured_at"#,
    )
    .bind(building_id)
    .bind(request.floor_number)
    .bind(kind.as_str())
    .bind(&label)
    .bind(request.elevation_m)
    .bind(request.floor_area_m2)
    .bind(&request.source_type)
    .bind(&source_reference)
    .bind(request.captured_at)
    .bind(request.notes.as_deref())
    .fetch_one(&state.db)
    .await
    .map_err(|error| {
        map_write_error(
            error,
            "a floor with this floor_number or label already exists for this building",
        )
    })?;

    Ok((
        StatusCode::CREATED,
        Json(DataResponse {
            data: FloorItem::from(row),
        }),
    ))
}

pub async fn append_floor_population(
    State(state): State<AppState>,
    Path(floor_id): Path<Uuid>,
    payload: std::result::Result<Json<AppendFloorPopulationRequest>, JsonRejection>,
) -> Result<(StatusCode, Json<DataResponse<FloorPopulationSnapshot>>)> {
    let Json(request) =
        payload.map_err(|_| AppError::BadRequest("invalid JSON request body".into()))?;
    let population = validate_floor_population(request.population)
        .map_err(|error| AppError::BadRequest(error.to_string()))?;
    validate_snapshot_provenance(&request.source_type, &request.source_reference)
        .map_err(|error| AppError::BadRequest(error.to_string()))?;

    let mut tx = state.db.begin().await?;
    let existing: Option<Uuid> =
        sqlx::query_scalar("SELECT id FROM public.floors WHERE id = $1 FOR UPDATE")
            .bind(floor_id)
            .fetch_optional(&mut *tx)
            .await?;
    if existing.is_none() {
        return Err(AppError::NotFound);
    }

    let version: i32 = sqlx::query_scalar(
        "SELECT (COALESCE(MAX(version), 0) + 1)::INTEGER FROM public.floor_population_snapshots WHERE floor_id = $1",
    )
    .bind(floor_id)
    .fetch_one(&mut *tx)
    .await?;

    let snapshot: FloorPopulationSnapshot = sqlx::query_as(
        r#"INSERT INTO public.floor_population_snapshots
           (floor_id, version, population, verification_status, source_type, source_reference,
            captured_at, notes)
           VALUES ($1, $2, $3, 'unverified', $4, $5, $6, $7)
           RETURNING floor_id, version, population, verification_status, source_type,
                     source_reference, captured_at, notes"#,
    )
    .bind(floor_id)
    .bind(version)
    .bind(population)
    .bind(&request.source_type)
    .bind(request.source_reference.trim())
    .bind(request.captured_at)
    .bind(request.notes.as_deref())
    .fetch_one(&mut *tx)
    .await
    .map_err(|error| map_write_error(error, "floor population snapshot version conflict"))?;

    tx.commit().await?;
    Ok((StatusCode::CREATED, Json(DataResponse { data: snapshot })))
}

pub async fn verify_floor_snapshot(
    State(state): State<AppState>,
    Path((floor_id, version)): Path<(Uuid, i32)>,
    payload: std::result::Result<Json<VerifyFloorSnapshotRequest>, JsonRejection>,
) -> Result<Json<DataResponse<FloorPopulationSnapshot>>> {
    let Json(request) =
        payload.map_err(|_| AppError::BadRequest("invalid JSON request body".into()))?;
    let target = parse_verification_decision(&request.verification_status)
        .map_err(|error| AppError::BadRequest(error.to_string()))?;

    let mut tx = state.db.begin().await?;
    let current: Option<String> = sqlx::query_scalar(
        "SELECT verification_status FROM public.floor_population_snapshots WHERE floor_id = $1 AND version = $2 FOR UPDATE",
    )
    .bind(floor_id)
    .bind(version)
    .fetch_optional(&mut *tx)
    .await?;
    let Some(current) = current else {
        return Err(AppError::NotFound);
    };
    let synthetic_run_id: Option<Uuid> = sqlx::query_scalar(
        r#"SELECT b.synthetic_demo_run_id
           FROM public.floors f
           JOIN public.buildings b ON b.id = f.building_id
           WHERE f.id = $1"#,
    )
    .bind(floor_id)
    .fetch_one(&mut *tx)
    .await?;
    if synthetic_run_id.is_some() {
        return Err(AppError::Conflict(
            "synthetic demo snapshots intentionally remain unverified; their readiness is scoped to the demo run".into(),
        ));
    }

    if current != target && current != "unverified" {
        return Err(AppError::Conflict(format!(
            "snapshot {floor_id} v{version} is already {current}"
        )));
    }

    let snapshot: FloorPopulationSnapshot = if current == "unverified" && current != target {
        sqlx::query_as(
            r#"UPDATE public.floor_population_snapshots
               SET verification_status = $3
               WHERE floor_id = $1 AND version = $2
               RETURNING floor_id, version, population, verification_status, source_type,
                         source_reference, captured_at, notes"#,
        )
        .bind(floor_id)
        .bind(version)
        .bind(target)
        .fetch_one(&mut *tx)
        .await?
    } else {
        sqlx::query_as(
            r#"SELECT floor_id, version, population, verification_status, source_type,
                      source_reference, captured_at, notes
               FROM public.floor_population_snapshots
               WHERE floor_id = $1 AND version = $2"#,
        )
        .bind(floor_id)
        .bind(version)
        .fetch_one(&mut *tx)
        .await?
    };
    tx.commit().await?;
    Ok(Json(DataResponse { data: snapshot }))
}

pub async fn validate_building_floor_population(
    State(state): State<AppState>,
    Path(building_id): Path<Uuid>,
    payload: std::result::Result<Json<ValidateFloorPopulationRequest>, JsonRejection>,
) -> Result<Json<ValidateFloorPopulationResponse>> {
    let Json(request) =
        payload.map_err(|_| AppError::BadRequest("invalid JSON request body".into()))?;
    ensure_building_exists(&state.db, building_id).await?;

    let synthetic_run_id: Option<Uuid> = sqlx::query_scalar(
        "SELECT synthetic_demo_run_id FROM public.buildings WHERE id = $1",
    )
    .bind(building_id)
    .fetch_one(&state.db)
    .await?;
    let rows = fetch_floor_rows(&state.db, building_id).await?;
    let mut entries = entries_from_rows(&rows);
    let readiness_basis = if let Some(run_id) = synthetic_run_id {
        let expected_source = format!("SYNTHETIC:P3-02G:{run_id}");
        for (entry, row) in entries.iter_mut().zip(&rows) {
            // A synthetic fixture is eligible only when its snapshot remains unverified
            // and carries the exact run-scoped provenance. Never rewrite DB verification.
            if row.verification_status.as_deref() == Some("unverified")
                && row.population_source_reference.as_deref() == Some(expected_source.as_str())
            {
                entry.verification_status = Some("verified".to_string());
            }
        }
        "synthetic_demo_fixture"
    } else {
        "verified_population"
    };
    let readiness = evaluate_floor_readiness(request.population, &entries)
        .map_err(|error| AppError::BadRequest(error.to_string()))?;

    Ok(Json(ValidateFloorPopulationResponse {
        building_id,
        coverage_status: readiness.coverage.status.as_str(),
        floor_count: readiness.coverage.floor_count,
        populated_floor_count: readiness.coverage.populated_floor_count,
        population_total: readiness.coverage.population_total,
        building_population: request.population,
        population_matches: readiness.population_matches,
        floor_mode_eligible: readiness.floor_mode_eligible,
        readiness_basis,
        reasons: readiness.reasons,
        missing_snapshot_floor_ids: readiness.coverage.missing_snapshot_floor_ids,
        unverified_floor_ids: readiness.coverage.unverified_floor_ids,
        rejected_floor_ids: readiness.coverage.rejected_floor_ids,
    }))
}

fn normalize_import(request: &FloorImportRequest) -> Result<Vec<NormalizedImportBuilding>> {
    validate_floor_provenance(&request.source_type, &request.source_reference)
        .map_err(|error| AppError::BadRequest(error.to_string()))?;
    if let Some(dataset_reference) = &request.dataset_reference {
        if dataset_reference.trim().is_empty() {
            return Err(AppError::BadRequest(
                "dataset_reference must not be blank when provided".into(),
            ));
        }
    }
    if request.buildings.is_empty() {
        return Err(AppError::BadRequest(
            "buildings must contain at least one item".into(),
        ));
    }

    let mut seen_buildings = HashSet::with_capacity(request.buildings.len());
    let mut normalized = Vec::with_capacity(request.buildings.len());
    for building in &request.buildings {
        if !seen_buildings.insert(building.building_id) {
            return Err(AppError::BadRequest(
                "duplicate building_id values are not allowed".into(),
            ));
        }
        if !building.population.is_finite() || building.population <= 0.0 {
            return Err(AppError::BadRequest(format!(
                "building population must be finite and greater than zero ({})",
                building.building_id
            )));
        }
        if building.floors.is_empty() {
            return Err(AppError::BadRequest(format!(
                "building {} must contain at least one floor",
                building.building_id
            )));
        }

        let mut seen_numbers = HashSet::with_capacity(building.floors.len());
        let mut seen_labels = HashSet::with_capacity(building.floors.len());
        let mut floors = Vec::with_capacity(building.floors.len());
        let mut population_total = 0i64;
        for floor in &building.floors {
            let kind = validate_floor_convention(floor.floor_number, &floor.kind, &floor.label)
                .map_err(|error| {
                    AppError::BadRequest(format!(
                        "building {} floor '{}': {error}",
                        building.building_id, floor.label
                    ))
                })?;
            validate_floor_attributes(floor.elevation_m, floor.floor_area_m2).map_err(|error| {
                AppError::BadRequest(format!(
                    "building {} floor '{}': {error}",
                    building.building_id, floor.label
                ))
            })?;
            let population = validate_floor_population(floor.population).map_err(|error| {
                AppError::BadRequest(format!(
                    "building {} floor '{}': {error}",
                    building.building_id, floor.label
                ))
            })?;
            let label = floor.label.trim().to_string();
            let number_key = (floor.floor_number * 10.0).round() as i64;
            if !seen_numbers.insert(number_key) {
                return Err(AppError::BadRequest(format!(
                    "building {} has duplicate floor_number {}",
                    building.building_id, floor.floor_number
                )));
            }
            if !seen_labels.insert(label.clone()) {
                return Err(AppError::BadRequest(format!(
                    "building {} has duplicate floor label '{}'",
                    building.building_id, label
                )));
            }

            let snapshot_source_type = floor
                .population_source_type
                .clone()
                .unwrap_or_else(|| request.source_type.clone());
            let snapshot_source_reference = floor
                .population_source_reference
                .clone()
                .unwrap_or_else(|| request.source_reference.clone());
            validate_snapshot_provenance(&snapshot_source_type, &snapshot_source_reference)
                .map_err(|error| {
                    AppError::BadRequest(format!(
                        "building {} floor '{}' population: {error}",
                        building.building_id, label
                    ))
                })?;

            population_total += i64::from(population);
            floors.push(NormalizedImportFloor {
                floor_number: floor.floor_number,
                kind: kind.as_str(),
                label,
                elevation_m: floor.elevation_m,
                floor_area_m2: floor.floor_area_m2,
                population,
                snapshot_source_type,
                snapshot_source_reference: snapshot_source_reference.trim().to_string(),
                snapshot_captured_at: floor.population_captured_at.or(request.captured_at),
                notes: floor.notes.clone(),
            });
        }

        if !building_population_matches_floor_total(population_total, building.population) {
            return Err(AppError::BadRequest(format!(
                "building {} floor population total {population_total} does not match building population {}",
                building.building_id, building.population
            )));
        }

        normalized.push(NormalizedImportBuilding {
            building_id: building.building_id,
            population_total,
            floors,
        });
    }
    Ok(normalized)
}

pub async fn import_floors(
    State(state): State<AppState>,
    payload: std::result::Result<Json<FloorImportRequest>, JsonRejection>,
) -> Result<(StatusCode, Json<DataResponse<FloorImportResult>>)> {
    let Json(request) =
        payload.map_err(|_| AppError::BadRequest("invalid JSON request body".into()))?;
    let buildings = normalize_import(&request)?;
    let building_ids: Vec<Uuid> = buildings.iter().map(|item| item.building_id).collect();

    let mut tx = state.db.begin().await?;
    let found: Vec<Uuid> = sqlx::query_scalar(
        "SELECT id FROM public.buildings WHERE id = ANY($1::uuid[]) ORDER BY id",
    )
    .bind(&building_ids)
    .fetch_all(&mut *tx)
    .await?;
    let found_set: HashSet<Uuid> = found.into_iter().collect();
    if let Some(missing) = building_ids.iter().find(|id| !found_set.contains(id)) {
        return Err(AppError::BadRequest(format!(
            "building_id {missing} does not exist"
        )));
    }

    let floor_source_reference = request.source_reference.trim().to_string();
    let mut results = Vec::with_capacity(buildings.len());
    for building in &buildings {
        let mut floor_ids = Vec::with_capacity(building.floors.len());
        for floor in &building.floors {
            let floor_id: Uuid = sqlx::query_scalar(
                r#"INSERT INTO public.floors
                   (building_id, floor_number, kind, label, elevation_m, floor_area_m2,
                    source_type, source_reference, captured_at, notes)
                   VALUES ($1, $2::DOUBLE PRECISION::NUMERIC, $3, $4, $5, $6, $7, $8, $9, $10)
                   RETURNING id"#,
            )
            .bind(building.building_id)
            .bind(floor.floor_number)
            .bind(floor.kind)
            .bind(&floor.label)
            .bind(floor.elevation_m)
            .bind(floor.floor_area_m2)
            .bind(&request.source_type)
            .bind(&floor_source_reference)
            .bind(request.captured_at)
            .bind(floor.notes.as_deref())
            .fetch_one(&mut *tx)
            .await
            .map_err(|error| {
                map_write_error(
                    error,
                    "a floor with this floor_number or label already exists for this building",
                )
            })?;

            sqlx::query(
                r#"INSERT INTO public.floor_population_snapshots
                   (floor_id, version, population, verification_status, source_type,
                    source_reference, captured_at, notes)
                   VALUES ($1, 1, $2, 'unverified', $3, $4, $5, $6)"#,
            )
            .bind(floor_id)
            .bind(floor.population)
            .bind(&floor.snapshot_source_type)
            .bind(&floor.snapshot_source_reference)
            .bind(floor.snapshot_captured_at)
            .bind(floor.notes.as_deref())
            .execute(&mut *tx)
            .await
            .map_err(|error| map_write_error(error, "floor population snapshot conflict"))?;

            floor_ids.push(floor_id);
        }
        results.push(FloorImportBuildingResult {
            building_id: building.building_id,
            floor_count: building.floors.len(),
            floor_ids,
            population_total: building.population_total,
            coverage_status: "unverified",
        });
    }
    tx.commit().await?;

    Ok((
        StatusCode::CREATED,
        Json(DataResponse {
            data: FloorImportResult {
                dataset_reference: request
                    .dataset_reference
                    .as_ref()
                    .map(|value| value.trim().to_string()),
                source_type: request.source_type,
                source_reference: floor_source_reference,
                buildings: results,
            },
        }),
    ))
}

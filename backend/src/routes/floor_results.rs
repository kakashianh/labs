//! Read APIs for persisted floor-level SIR results and risk classification.
use crate::{
    error::{AppError, Result},
    routes::spatial_risk::thresholds_from_config,
    simulation::risk::{BuildingRiskInput, RiskLevel, RiskThresholds},
    state::AppState,
};
use axum::{
    extract::{Path, Query, State},
    routing::get,
    Json, Router,
};
use serde::{Deserialize, Serialize};
use sqlx::Row;
use uuid::Uuid;

const DEFAULT_PAGE: u64 = 1;
const DEFAULT_PAGE_SIZE: u64 = 100;
const MAX_PAGE_SIZE: u64 = 500;

#[derive(Debug, Default, Deserialize)]
pub struct FloorResultsQuery {
    time_step: Option<String>,
    building_id: Option<String>,
    region_id: Option<String>,
    page: Option<String>,
    page_size: Option<String>,
}

#[derive(Debug, Default, Deserialize)]
pub struct FloorStateQuery {
    time_step: Option<String>,
}

#[derive(Debug, PartialEq, Eq)]
struct ValidatedFloorQuery {
    time_step: i32,
    building_id: Option<Uuid>,
    region_id: Option<Uuid>,
    page: u64,
    page_size: u64,
    offset: i64,
}

#[derive(Debug, Serialize)]
pub struct FloorResultItem {
    pub floor_id: Uuid,
    pub building_id: Uuid,
    pub region_id: Uuid,
    pub floor_number: f64,
    pub kind: String,
    pub label: String,
    pub elevation_m: Option<f64>,
    pub floor_area_m2: Option<f64>,
    pub population: f64,
    pub susceptible: f64,
    pub infected: f64,
    pub recovered: f64,
    pub infection_ratio: Option<f64>,
    pub risk_level: RiskLevel,
    pub unclassified_reason: Option<&'static str>,
    pub population_snapshot_id: Uuid,
    pub population_version: i32,
    pub verification_status: String,
}

#[derive(Debug, Serialize)]
pub struct FloorPagination {
    pub page: u64,
    pub page_size: u64,
    pub total: i64,
    pub total_pages: u64,
}

#[derive(Debug, Serialize)]
pub struct FloorResultsResponse {
    pub simulation_id: Uuid,
    pub time_step: i32,
    pub time: f64,
    pub thresholds: RiskThresholds,
    pub data: Vec<FloorResultItem>,
    pub pagination: FloorPagination,
}

#[derive(Debug, Serialize)]
pub struct BuildingFloorStatesResponse {
    pub simulation_id: Uuid,
    pub time_step: i32,
    pub time: f64,
    pub building_id: Uuid,
    pub region_id: Uuid,
    pub thresholds: RiskThresholds,
    pub population: f64,
    pub susceptible: f64,
    pub infected: f64,
    pub recovered: f64,
    pub infection_ratio: Option<f64>,
    pub risk_level: RiskLevel,
    pub unclassified_reason: Option<&'static str>,
    pub floor_count: usize,
    pub data: Vec<FloorResultItem>,
}

pub fn router() -> Router<AppState> {
    Router::new()
        .route(
            "/api/v1/simulations/:simulation_id/floors",
            get(list_floor_results),
        )
        .route(
            "/api/v1/simulations/:simulation_id/buildings/:building_id/floor-states",
            get(get_building_floor_states),
        )
}

impl FloorResultsQuery {
    fn validate(self) -> Result<ValidatedFloorQuery> {
        let time_step = parse_time_step(self.time_step.as_deref())?;
        let building_id = parse_optional_uuid(self.building_id.as_deref(), "building_id")?;
        let region_id = parse_optional_uuid(self.region_id.as_deref(), "region_id")?;
        let page = parse_positive(self.page.as_deref(), "page", DEFAULT_PAGE)?;
        let page_size = parse_positive(self.page_size.as_deref(), "page_size", DEFAULT_PAGE_SIZE)?;
        if page_size > MAX_PAGE_SIZE {
            return Err(AppError::BadRequest(format!(
                "page_size must not exceed {MAX_PAGE_SIZE}"
            )));
        }
        let offset = page
            .checked_sub(1)
            .and_then(|value| value.checked_mul(page_size))
            .and_then(|value| i64::try_from(value).ok())
            .ok_or_else(|| AppError::BadRequest("pagination offset is out of range".into()))?;

        Ok(ValidatedFloorQuery {
            time_step,
            building_id,
            region_id,
            page,
            page_size,
            offset,
        })
    }
}

fn parse_time_step(value: Option<&str>) -> Result<i32> {
    let time_step = value
        .ok_or_else(|| AppError::BadRequest("time_step is required".into()))?
        .parse::<i32>()
        .map_err(|_| AppError::BadRequest("time_step must be a non-negative integer".into()))?;
    if time_step < 0 {
        return Err(AppError::BadRequest(
            "time_step must be a non-negative integer".into(),
        ));
    }
    Ok(time_step)
}

fn parse_optional_uuid(value: Option<&str>, field: &str) -> Result<Option<Uuid>> {
    value
        .map(|raw| {
            Uuid::parse_str(raw)
                .map_err(|_| AppError::BadRequest(format!("{field} must be a valid UUID")))
        })
        .transpose()
}

fn parse_positive(value: Option<&str>, field: &str, default: u64) -> Result<u64> {
    let Some(value) = value else {
        return Ok(default);
    };
    let parsed = value
        .parse::<u64>()
        .map_err(|_| AppError::BadRequest(format!("{field} must be a positive integer")))?;
    if parsed == 0 {
        return Err(AppError::BadRequest(format!(
            "{field} must be greater than zero"
        )));
    }
    Ok(parsed)
}

async fn completed_floor_run_thresholds(
    db: &sqlx::PgPool,
    simulation_id: Uuid,
) -> Result<RiskThresholds> {
    let row = sqlx::query(
        "SELECT status, simulation_mode, simulation_config FROM public.simulation_runs WHERE id = $1",
    )
    .bind(simulation_id)
    .fetch_optional(db)
    .await?
    .ok_or(AppError::NotFound)?;
    let status: String = row.try_get("status")?;
    if status != "completed" {
        return Err(AppError::Conflict("simulation_not_completed".into()));
    }
    let simulation_mode: String = row.try_get("simulation_mode")?;
    if simulation_mode != "floor" {
        return Err(AppError::Conflict("simulation_not_floor_mode".into()));
    }
    let config = row
        .try_get::<Option<serde_json::Value>, _>("simulation_config")?
        .unwrap_or_else(|| serde_json::json!({}));
    thresholds_from_config(&config)
}

async fn validate_floor_time_step(
    db: &sqlx::PgPool,
    simulation_id: Uuid,
    time_step: i32,
) -> Result<f64> {
    sqlx::query_scalar::<_, Option<f64>>(
        "SELECT MIN(time) FROM public.simulation_floor_results WHERE simulation_id = $1 AND time_step = $2",
    )
    .bind(simulation_id)
    .bind(time_step)
    .fetch_one(db)
    .await?
    .ok_or(AppError::NotFound)
}

async fn validate_filters(
    db: &sqlx::PgPool,
    building_id: Option<Uuid>,
    region_id: Option<Uuid>,
) -> Result<()> {
    if let Some(region_id) = region_id {
        let exists: bool =
            sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM public.regions WHERE id = $1)")
                .bind(region_id)
                .fetch_one(db)
                .await?;
        if !exists {
            return Err(AppError::NotFound);
        }
    }
    if let Some(building_id) = building_id {
        let exists: bool =
            sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM public.buildings WHERE id = $1)")
                .bind(building_id)
                .fetch_one(db)
                .await?;
        if !exists {
            return Err(AppError::NotFound);
        }
    }
    Ok(())
}

fn floor_item_from_row(
    row: &sqlx::postgres::PgRow,
    thresholds: &RiskThresholds,
) -> Result<FloorResultItem> {
    let floor_id: Uuid = row.try_get("floor_id")?;
    let building_id: Uuid = row.try_get("building_id")?;
    let region_id: Uuid = row.try_get("region_id")?;
    let population: i32 = row.try_get("population")?;
    let infected: f64 = row.try_get("infected")?;
    let population_f64 = f64::from(population);
    let risk = thresholds
        .classify(BuildingRiskInput {
            building_id,
            region_id,
            population: Some(population_f64),
            infected,
        })
        .map_err(|error| {
            AppError::Conflict(format!("floor simulation results are invalid: {error}"))
        })?;

    Ok(FloorResultItem {
        floor_id,
        building_id,
        region_id,
        floor_number: row.try_get("floor_number")?,
        kind: row.try_get("kind")?,
        label: row.try_get("label")?,
        elevation_m: row.try_get("elevation_m")?,
        floor_area_m2: row.try_get("floor_area_m2")?,
        population: population_f64,
        susceptible: row.try_get("susceptible")?,
        infected,
        recovered: row.try_get("recovered")?,
        infection_ratio: risk.infection_ratio,
        risk_level: risk.risk_level,
        unclassified_reason: risk.unclassified_reason,
        population_snapshot_id: row.try_get("population_snapshot_id")?,
        population_version: row.try_get("population_version")?,
        verification_status: row.try_get("verification_status")?,
    })
}

async fn list_floor_results(
    State(state): State<AppState>,
    Path(simulation_id): Path<Uuid>,
    Query(query): Query<FloorResultsQuery>,
) -> Result<Json<FloorResultsResponse>> {
    let query = query.validate()?;
    let thresholds = completed_floor_run_thresholds(&state.db, simulation_id).await?;
    let time = validate_floor_time_step(&state.db, simulation_id, query.time_step).await?;
    validate_filters(&state.db, query.building_id, query.region_id).await?;

    let total: i64 = sqlx::query_scalar(
        r#"SELECT COUNT(*)::BIGINT
           FROM public.simulation_floor_results r
           JOIN public.simulation_floor_states s
             ON s.simulation_id = r.simulation_id AND s.floor_id = r.floor_id
           JOIN public.floors f ON f.id = r.floor_id
           JOIN public.buildings b ON b.id = f.building_id
           WHERE r.simulation_id = $1 AND r.time_step = $2
             AND ($3::uuid IS NULL OR f.building_id = $3)
             AND ($4::uuid IS NULL OR b.region_id = $4)"#,
    )
    .bind(simulation_id)
    .bind(query.time_step)
    .bind(query.building_id)
    .bind(query.region_id)
    .fetch_one(&state.db)
    .await?;

    let rows = sqlx::query(
        r#"SELECT r.floor_id, f.building_id, b.region_id,
                  f.floor_number::DOUBLE PRECISION AS floor_number, f.kind, f.label,
                  f.elevation_m, f.floor_area_m2,
                  s.population, s.population_snapshot_id,
                  p.version AS population_version, p.verification_status,
                  r.susceptible, r.infected, r.recovered
           FROM public.simulation_floor_results r
           JOIN public.simulation_floor_states s
             ON s.simulation_id = r.simulation_id AND s.floor_id = r.floor_id
           JOIN public.floors f ON f.id = r.floor_id
           JOIN public.buildings b ON b.id = f.building_id
           JOIN public.floor_population_snapshots p ON p.id = s.population_snapshot_id
           WHERE r.simulation_id = $1 AND r.time_step = $2
             AND ($3::uuid IS NULL OR f.building_id = $3)
             AND ($4::uuid IS NULL OR b.region_id = $4)
           ORDER BY f.building_id ASC, f.floor_number ASC, r.floor_id ASC
           LIMIT $5 OFFSET $6"#,
    )
    .bind(simulation_id)
    .bind(query.time_step)
    .bind(query.building_id)
    .bind(query.region_id)
    .bind(
        i64::try_from(query.page_size)
            .map_err(|_| AppError::BadRequest("page_size is out of range".into()))?,
    )
    .bind(query.offset)
    .fetch_all(&state.db)
    .await?;

    let data = rows
        .iter()
        .map(|row| floor_item_from_row(row, &thresholds))
        .collect::<Result<Vec<_>>>()?;
    let total_pages = if total == 0 {
        0
    } else {
        (total as u64).div_ceil(query.page_size)
    };

    Ok(Json(FloorResultsResponse {
        simulation_id,
        time_step: query.time_step,
        time,
        thresholds,
        data,
        pagination: FloorPagination {
            page: query.page,
            page_size: query.page_size,
            total,
            total_pages,
        },
    }))
}

async fn get_building_floor_states(
    State(state): State<AppState>,
    Path((simulation_id, building_id)): Path<(Uuid, Uuid)>,
    Query(query): Query<FloorStateQuery>,
) -> Result<Json<BuildingFloorStatesResponse>> {
    let time_step = parse_time_step(query.time_step.as_deref())?;
    let thresholds = completed_floor_run_thresholds(&state.db, simulation_id).await?;
    let time = validate_floor_time_step(&state.db, simulation_id, time_step).await?;

    let building_row = sqlx::query(
        r#"SELECT b.region_id, s.population,
                  r.susceptible, r.infected, r.recovered
           FROM public.simulation_building_results r
           JOIN public.simulation_building_states s
             ON s.simulation_id = r.simulation_id AND s.building_id = r.building_id
           JOIN public.buildings b ON b.id = r.building_id
           WHERE r.simulation_id = $1 AND r.building_id = $2 AND r.time_step = $3"#,
    )
    .bind(simulation_id)
    .bind(building_id)
    .bind(time_step)
    .fetch_optional(&state.db)
    .await?
    .ok_or(AppError::NotFound)?;

    let region_id: Uuid = building_row.try_get("region_id")?;
    let population: f64 = building_row.try_get("population")?;
    let susceptible: f64 = building_row.try_get("susceptible")?;
    let infected: f64 = building_row.try_get("infected")?;
    let recovered: f64 = building_row.try_get("recovered")?;
    let building_risk = thresholds
        .classify(BuildingRiskInput {
            building_id,
            region_id,
            population: Some(population),
            infected,
        })
        .map_err(|error| {
            AppError::Conflict(format!("building simulation results are invalid: {error}"))
        })?;

    let rows = sqlx::query(
        r#"SELECT r.floor_id, f.building_id, b.region_id,
                  f.floor_number::DOUBLE PRECISION AS floor_number, f.kind, f.label,
                  f.elevation_m, f.floor_area_m2,
                  s.population, s.population_snapshot_id,
                  p.version AS population_version, p.verification_status,
                  r.susceptible, r.infected, r.recovered
           FROM public.simulation_floor_results r
           JOIN public.simulation_floor_states s
             ON s.simulation_id = r.simulation_id AND s.floor_id = r.floor_id
           JOIN public.floors f ON f.id = r.floor_id
           JOIN public.buildings b ON b.id = f.building_id
           JOIN public.floor_population_snapshots p ON p.id = s.population_snapshot_id
           WHERE r.simulation_id = $1 AND r.time_step = $2 AND f.building_id = $3
           ORDER BY f.floor_number ASC, r.floor_id ASC"#,
    )
    .bind(simulation_id)
    .bind(time_step)
    .bind(building_id)
    .fetch_all(&state.db)
    .await?;

    let data = rows
        .iter()
        .map(|row| floor_item_from_row(row, &thresholds))
        .collect::<Result<Vec<_>>>()?;

    Ok(Json(BuildingFloorStatesResponse {
        simulation_id,
        time_step,
        time,
        building_id,
        region_id,
        thresholds,
        population,
        susceptible,
        infected,
        recovered,
        infection_ratio: building_risk.infection_ratio,
        risk_level: building_risk.risk_level,
        unclassified_reason: building_risk.unclassified_reason,
        floor_count: data.len(),
        data,
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn query_requires_non_negative_time_step_and_applies_defaults() {
        let query = FloorResultsQuery {
            time_step: Some("0".into()),
            ..Default::default()
        }
        .validate()
        .unwrap();
        assert_eq!(query.time_step, 0);
        assert_eq!(query.page, 1);
        assert_eq!(query.page_size, 100);
        assert_eq!(query.offset, 0);
        assert!(query.building_id.is_none());
        assert!(query.region_id.is_none());
    }

    #[test]
    fn query_rejects_missing_negative_or_invalid_time_step() {
        for time_step in [None, Some("-1".into()), Some("abc".into())] {
            assert!(FloorResultsQuery {
                time_step,
                ..Default::default()
            }
            .validate()
            .is_err());
        }
    }

    #[test]
    fn query_rejects_invalid_uuid_filters_and_pagination() {
        assert!(FloorResultsQuery {
            time_step: Some("1".into()),
            building_id: Some("invalid".into()),
            ..Default::default()
        }
        .validate()
        .is_err());
        assert!(FloorResultsQuery {
            time_step: Some("1".into()),
            region_id: Some("invalid".into()),
            ..Default::default()
        }
        .validate()
        .is_err());
        assert!(FloorResultsQuery {
            time_step: Some("1".into()),
            page_size: Some("501".into()),
            ..Default::default()
        }
        .validate()
        .is_err());
        assert!(FloorResultsQuery {
            time_step: Some("1".into()),
            page: Some("0".into()),
            ..Default::default()
        }
        .validate()
        .is_err());
    }

    #[test]
    fn query_computes_stable_page_offset_and_accepts_uuid_filters() {
        let building_id = Uuid::new_v4();
        let region_id = Uuid::new_v4();
        let query = FloorResultsQuery {
            time_step: Some("2".into()),
            building_id: Some(building_id.to_string()),
            region_id: Some(region_id.to_string()),
            page: Some("3".into()),
            page_size: Some("25".into()),
        }
        .validate()
        .unwrap();
        assert_eq!(query.offset, 50);
        assert_eq!(query.building_id, Some(building_id));
        assert_eq!(query.region_id, Some(region_id));
    }
}

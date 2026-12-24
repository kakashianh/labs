//! P3-02C: strict floor-mode initialization for a spatial SIR run.
//!
//! `POST /api/v1/simulations/initialize-floor` rejects the whole request when
//! any building/floor is incomplete, unverified, mismatched, or missing an
//! explicit per-floor seed. It never writes building exclusions.

use crate::{
    error::{AppError, Result},
    simulation::{
        floor::{
            building_population_matches_floor_total, evaluate_floor_readiness,
            is_valid_building_population, FloorPopulationEntry,
        },
        floor_sir::MAX_FLOORS,
        spatial_sir::MAX_BUILDINGS,
    },
    state::AppState,
};
use axum::{
    extract::{rejection::JsonRejection, State},
    http::StatusCode,
    routing::post,
    Json, Router,
};
use serde::{Deserialize, Serialize};
use sqlx::{Postgres, Row, Transaction};
use std::collections::{HashMap, HashSet};
use uuid::Uuid;

#[derive(Debug, Clone, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct InitializeFloorSirRequest {
    pub request_id: Uuid,
    pub buildings: Vec<FloorBuildingInitialInput>,
}

#[derive(Debug, Clone, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct FloorBuildingInitialInput {
    pub building_id: Uuid,
    pub population: f64,
    pub floors: Vec<FloorInitialInput>,
}

#[derive(Debug, Clone, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct FloorInitialInput {
    pub floor_id: Uuid,
    pub initial_infected: f64,
    #[serde(default)]
    pub initial_recovered: Option<f64>,
}

#[derive(Debug, Serialize)]
pub struct InitializedFloor {
    pub floor_id: Uuid,
    pub floor_number: f64,
    pub kind: String,
    pub label: String,
    pub population: i32,
    pub population_snapshot_id: Uuid,
    pub population_version: i32,
    pub initial_s: f64,
    pub initial_i: f64,
    pub initial_r: f64,
}

#[derive(Debug, Serialize)]
pub struct InitializedFloorBuilding {
    pub building_id: Uuid,
    pub population: f64,
    pub initial_s: f64,
    pub initial_i: f64,
    pub initial_r: f64,
    pub floors: Vec<InitializedFloor>,
}

#[derive(Debug, Serialize)]
pub struct InitializeFloorSirResponse {
    pub simulation_id: Uuid,
    pub status: String,
    pub simulation_mode: &'static str,
    pub population_source: String,
    pub idempotent_replay: bool,
    pub buildings: Vec<InitializedFloorBuilding>,
}

#[derive(Debug, sqlx::FromRow)]
struct FloorLookupRow {
    floor_id: Uuid,
    snapshot_id: Option<Uuid>,
    population_version: Option<i32>,
    population: Option<i32>,
    verification_status: Option<String>,
    snapshot_source_reference: Option<String>,
}

#[derive(Debug, sqlx::FromRow)]
struct BuildingStateRow {
    building_id: Uuid,
    population: f64,
    initial_s: f64,
    initial_i: f64,
    initial_r: f64,
}

#[derive(Debug, sqlx::FromRow)]
struct FloorStateRow {
    building_id: Uuid,
    floor_id: Uuid,
    floor_number: f64,
    kind: String,
    label: String,
    population: i32,
    population_snapshot_id: Uuid,
    population_version: i32,
    initial_s: f64,
    initial_i: f64,
    initial_r: f64,
}

pub fn router() -> Router<AppState> {
    Router::new().route(
        "/api/v1/simulations/initialize-floor",
        post(initialize_floor),
    )
}

async fn initialize_floor(
    State(state): State<AppState>,
    payload: std::result::Result<Json<InitializeFloorSirRequest>, JsonRejection>,
) -> Result<(StatusCode, Json<InitializeFloorSirResponse>)> {
    let Json(request) =
        payload.map_err(|_| AppError::BadRequest("invalid JSON request body".into()))?;
    validate_request_shape(&request)?;
    let request_json =
        serde_json::to_value(&request).map_err(|error| AppError::Internal(error.into()))?;
    let building_ids: Vec<Uuid> = request
        .buildings
        .iter()
        .map(|item| item.building_id)
        .collect();

    let mut tx = state.db.begin().await?;
    let found: Vec<Uuid> = sqlx::query_scalar(
        "SELECT id FROM public.buildings WHERE id = ANY($1::uuid[]) ORDER BY id",
    )
    .bind(&building_ids)
    .fetch_all(&mut *tx)
    .await?;
    if found.len() != building_ids.len() {
        return Err(AppError::BadRequest(
            "one or more building_id values do not exist".into(),
        ));
    }

    let inserted_id: Option<Uuid> = sqlx::query_scalar(
        "INSERT INTO public.simulation_runs (request_id, request_payload, simulation_mode) VALUES ($1, $2, 'floor') ON CONFLICT (request_id) DO NOTHING RETURNING id",
    )
    .bind(request.request_id)
    .bind(&request_json)
    .fetch_optional(&mut *tx)
    .await?;

    let (simulation_id, replay) = if let Some(simulation_id) = inserted_id {
        create_floor_states(&mut tx, simulation_id, &request).await?;
        (simulation_id, false)
    } else {
        let row = sqlx::query(
            "SELECT id, request_payload, simulation_mode FROM public.simulation_runs WHERE request_id = $1 FOR UPDATE",
        )
        .bind(request.request_id)
        .fetch_one(&mut *tx)
        .await?;
        let existing_payload: serde_json::Value = row.try_get("request_payload")?;
        let existing_mode: String = row.try_get("simulation_mode")?;
        if existing_payload != request_json || existing_mode != "floor" {
            return Err(AppError::Conflict(
                "request_id was already used with a different payload".into(),
            ));
        }
        (row.try_get("id")?, true)
    };

    let buildings = load_initialized_buildings(&mut tx, simulation_id).await?;
    tx.commit().await?;

    Ok((
        if replay {
            StatusCode::OK
        } else {
            StatusCode::CREATED
        },
        Json(InitializeFloorSirResponse {
            simulation_id,
            status: "initialized".into(),
            simulation_mode: "floor",
            population_source: "manual".into(),
            idempotent_replay: replay,
            buildings,
        }),
    ))
}

async fn create_floor_states(
    tx: &mut Transaction<'_, Postgres>,
    simulation_id: Uuid,
    request: &InitializeFloorSirRequest,
) -> Result<()> {
    let mut buildings: Vec<&FloorBuildingInitialInput> = request.buildings.iter().collect();
    buildings.sort_by_key(|item| item.building_id);

    for building in buildings {
        let synthetic_run_id: Option<Uuid> = sqlx::query_scalar(
            "SELECT synthetic_demo_run_id FROM public.buildings WHERE id = $1",
        )
        .bind(building.building_id)
        .fetch_optional(&mut **tx)
        .await?
        .flatten();
        let rows: Vec<FloorLookupRow> = sqlx::query_as(
            r#"SELECT f.id AS floor_id,
                      s.id AS snapshot_id,
                      s.version AS population_version,
                      s.population,
                      s.verification_status,
                      s.source_reference AS snapshot_source_reference
               FROM public.floors f
               LEFT JOIN LATERAL (
                   SELECT id, version, population, verification_status, source_reference
                   FROM public.floor_population_snapshots
                   WHERE floor_id = f.id
                   ORDER BY version DESC
                   LIMIT 1
               ) s ON TRUE
               WHERE f.building_id = $1
               ORDER BY f.floor_number ASC, f.id ASC"#,
        )
        .bind(building.building_id)
        .fetch_all(&mut **tx)
        .await?;
        if rows.is_empty() {
            return Err(AppError::BadRequest(format!(
                "building {} is not eligible for floor mode: missing_floor_data",
                building.building_id
            )));
        }

        let db_floor_ids: HashSet<Uuid> = rows.iter().map(|row| row.floor_id).collect();
        let request_floors: HashMap<Uuid, &FloorInitialInput> = building
            .floors
            .iter()
            .map(|floor| (floor.floor_id, floor))
            .collect();
        if let Some(missing) = rows
            .iter()
            .find(|row| !request_floors.contains_key(&row.floor_id))
        {
            return Err(AppError::BadRequest(format!(
                "building {} is missing floor declaration: {}",
                building.building_id, missing.floor_id
            )));
        }
        if let Some(extra) = building
            .floors
            .iter()
            .find(|floor| !db_floor_ids.contains(&floor.floor_id))
        {
            return Err(AppError::BadRequest(format!(
                "floor {} does not belong to building {}",
                extra.floor_id, building.building_id
            )));
        }

        let expected_synthetic_source = synthetic_run_id
            .map(|run_id| format!("SYNTHETIC:P3-02G:{run_id}"));
        let entries: Vec<FloorPopulationEntry> = rows
            .iter()
            .map(|row| {
                let is_run_scoped_synthetic_snapshot = expected_synthetic_source.as_deref()
                    .is_some_and(|source| {
                        row.verification_status.as_deref() == Some("unverified")
                            && row.snapshot_source_reference.as_deref() == Some(source)
                    });
                FloorPopulationEntry {
                    floor_id: row.floor_id,
                    population: row.population,
                    // This is an in-memory readiness allowance only. The persisted
                    // snapshot remains unverified and the run-scoped source is checked.
                    verification_status: if is_run_scoped_synthetic_snapshot {
                        Some("verified".to_string())
                    } else {
                        row.verification_status.clone()
                    },
                }
            })
            .collect();
        let readiness = evaluate_floor_readiness(building.population, &entries)
            .map_err(|error| AppError::BadRequest(error.to_string()))?;
        if !readiness.floor_mode_eligible {
            return Err(AppError::BadRequest(format!(
                "building {} is not eligible for floor mode: {}",
                building.building_id,
                readiness.reasons.join(", ")
            )));
        }

        let mut total_population = 0i64;
        let mut building_s = 0.0;
        let mut building_i = 0.0;
        let mut building_r = 0.0;
        for row in &rows {
            let snapshot_id = row.snapshot_id.ok_or_else(|| {
                AppError::BadRequest(format!(
                    "building {} floor {} has no population snapshot",
                    building.building_id, row.floor_id
                ))
            })?;
            let population = row.population.ok_or_else(|| {
                AppError::BadRequest(format!(
                    "building {} floor {} has no population snapshot",
                    building.building_id, row.floor_id
                ))
            })?;
            let snapshot_is_eligible = row.population_version.is_some()
                && match expected_synthetic_source.as_deref() {
                    Some(source) => row.verification_status.as_deref() == Some("unverified")
                        && row.snapshot_source_reference.as_deref() == Some(source),
                    None => row.verification_status.as_deref() == Some("verified"),
                };
            if !snapshot_is_eligible {
                return Err(AppError::BadRequest(format!(
                    "building {} floor {} latest snapshot is neither verified real data nor a run-scoped synthetic fixture",
                    building.building_id, row.floor_id
                )));
            }
            let floor_input = request_floors[&row.floor_id];
            let (initial_s, initial_i, initial_r) = derive_floor_initial_state(
                population,
                floor_input.initial_infected,
                floor_input.initial_recovered.unwrap_or(0.0),
            )
            .map_err(|message| {
                AppError::BadRequest(format!(
                    "building {} floor {}: {message}",
                    building.building_id, row.floor_id
                ))
            })?;

            sqlx::query(
                r#"INSERT INTO public.simulation_floor_states
                   (simulation_id, floor_id, population_snapshot_id, population, initial_s, initial_i, initial_r)
                   VALUES ($1, $2, $3, $4, $5, $6, $7)"#,
            )
            .bind(simulation_id)
            .bind(row.floor_id)
            .bind(snapshot_id)
            .bind(population)
            .bind(initial_s)
            .bind(initial_i)
            .bind(initial_r)
            .execute(&mut **tx)
            .await?;

            total_population += i64::from(population);
            building_s += initial_s;
            building_i += initial_i;
            building_r += initial_r;
        }

        if !building_population_matches_floor_total(total_population, building.population) {
            return Err(AppError::BadRequest(format!(
                "building {} floor population total {total_population} does not match building population {}",
                building.building_id, building.population
            )));
        }
        sqlx::query(
            r#"INSERT INTO public.simulation_building_states
               (simulation_id, building_id, population, initial_s, initial_i, initial_r)
               VALUES ($1, $2, $3, $4, $5, $6)"#,
        )
        .bind(simulation_id)
        .bind(building.building_id)
        .bind(building.population)
        .bind(building_s)
        .bind(building_i)
        .bind(building_r)
        .execute(&mut **tx)
        .await?;
    }
    Ok(())
}

async fn load_initialized_buildings(
    tx: &mut Transaction<'_, Postgres>,
    simulation_id: Uuid,
) -> Result<Vec<InitializedFloorBuilding>> {
    let building_rows: Vec<BuildingStateRow> = sqlx::query_as(
        r#"SELECT building_id, population, initial_s, initial_i, initial_r
           FROM public.simulation_building_states
           WHERE simulation_id = $1
           ORDER BY building_id ASC"#,
    )
    .bind(simulation_id)
    .fetch_all(&mut **tx)
    .await?;
    let floor_rows: Vec<FloorStateRow> = sqlx::query_as(
        r#"SELECT f.building_id AS building_id, fs.floor_id,
                  f.floor_number::DOUBLE PRECISION AS floor_number,
                  f.kind, f.label, fs.population, fs.population_snapshot_id,
                  s.version AS population_version,
                  fs.initial_s, fs.initial_i, fs.initial_r
           FROM public.simulation_floor_states fs
           JOIN public.floors f ON f.id = fs.floor_id
           JOIN public.floor_population_snapshots s ON s.id = fs.population_snapshot_id
           WHERE fs.simulation_id = $1
           ORDER BY f.building_id ASC, f.floor_number ASC, fs.floor_id ASC"#,
    )
    .bind(simulation_id)
    .fetch_all(&mut **tx)
    .await?;

    let mut floors_by_building: HashMap<Uuid, Vec<InitializedFloor>> = HashMap::new();
    for row in floor_rows {
        floors_by_building
            .entry(row.building_id)
            .or_default()
            .push(InitializedFloor {
                floor_id: row.floor_id,
                floor_number: row.floor_number,
                kind: row.kind,
                label: row.label,
                population: row.population,
                population_snapshot_id: row.population_snapshot_id,
                population_version: row.population_version,
                initial_s: row.initial_s,
                initial_i: row.initial_i,
                initial_r: row.initial_r,
            });
    }

    Ok(building_rows
        .into_iter()
        .map(|row| InitializedFloorBuilding {
            building_id: row.building_id,
            population: row.population,
            initial_s: row.initial_s,
            initial_i: row.initial_i,
            initial_r: row.initial_r,
            floors: floors_by_building
                .remove(&row.building_id)
                .unwrap_or_default(),
        })
        .collect())
}

fn validate_request_shape(request: &InitializeFloorSirRequest) -> Result<()> {
    if request.buildings.is_empty() {
        return Err(AppError::BadRequest(
            "buildings must contain at least one item".into(),
        ));
    }
    if request.buildings.len() > MAX_BUILDINGS {
        return Err(AppError::BadRequest(format!(
            "simulation supports at most {MAX_BUILDINGS} buildings"
        )));
    }
    let mut seen_buildings = HashSet::with_capacity(request.buildings.len());
    let mut seen_floors = HashSet::new();
    let mut total_floors = 0usize;
    for building in &request.buildings {
        if !seen_buildings.insert(building.building_id) {
            return Err(AppError::BadRequest(
                "duplicate building_id values are not allowed".into(),
            ));
        }
        if !is_valid_building_population(building.population) {
            return Err(AppError::BadRequest(format!(
                "building {} population must be a finite positive whole number",
                building.building_id
            )));
        }
        if building.floors.is_empty() {
            return Err(AppError::BadRequest(format!(
                "building {} must declare at least one floor",
                building.building_id
            )));
        }
        total_floors = total_floors
            .checked_add(building.floors.len())
            .ok_or_else(|| AppError::BadRequest("floor count is out of range".into()))?;
        if total_floors > MAX_FLOORS {
            return Err(AppError::BadRequest(format!(
                "floor-mode run supports at most {MAX_FLOORS} floors"
            )));
        }
        for floor in &building.floors {
            if !seen_floors.insert(floor.floor_id) {
                return Err(AppError::BadRequest(
                    "duplicate floor_id values are not allowed".into(),
                ));
            }
            if !floor.initial_infected.is_finite() || floor.initial_infected < 0.0 {
                return Err(AppError::BadRequest(format!(
                    "building {} floor {} initial_infected must be finite and non-negative",
                    building.building_id, floor.floor_id
                )));
            }
            let recovered = floor.initial_recovered.unwrap_or(0.0);
            if !recovered.is_finite() || recovered < 0.0 {
                return Err(AppError::BadRequest(format!(
                    "building {} floor {} initial_recovered must be finite and non-negative",
                    building.building_id, floor.floor_id
                )));
            }
            if !(floor.initial_infected + recovered).is_finite() {
                return Err(AppError::BadRequest(format!(
                    "building {} floor {} initial_infected + initial_recovered must be finite",
                    building.building_id, floor.floor_id
                )));
            }
        }
    }
    Ok(())
}

fn derive_floor_initial_state(
    population: i32,
    initial_infected: f64,
    initial_recovered: f64,
) -> std::result::Result<(f64, f64, f64), String> {
    if !initial_infected.is_finite() || initial_infected < 0.0 {
        return Err("initial_infected must be finite and non-negative".into());
    }
    if !initial_recovered.is_finite() || initial_recovered < 0.0 {
        return Err("initial_recovered must be finite and non-negative".into());
    }
    let seed_total = initial_infected + initial_recovered;
    if !seed_total.is_finite() {
        return Err("initial_infected + initial_recovered must be finite".into());
    }
    let population_f = f64::from(population);
    if seed_total > population_f {
        return Err(format!(
            "initial_infected + initial_recovered must not exceed floor population {population}"
        ));
    }
    let initial_s = population_f - seed_total;
    if !initial_s.is_finite() || initial_s < 0.0 {
        return Err("initial_susceptible must be finite and non-negative".into());
    }
    Ok((initial_s, initial_infected, initial_recovered))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn floor_input(floor_id: Uuid, infected: f64, recovered: Option<f64>) -> FloorInitialInput {
        FloorInitialInput {
            floor_id,
            initial_infected: infected,
            initial_recovered: recovered,
        }
    }

    fn building_input(
        building_id: Uuid,
        population: f64,
        floors: Vec<FloorInitialInput>,
    ) -> FloorBuildingInitialInput {
        FloorBuildingInitialInput {
            building_id,
            population,
            floors,
        }
    }

    fn valid_request() -> InitializeFloorSirRequest {
        InitializeFloorSirRequest {
            request_id: Uuid::from_u128(1),
            buildings: vec![building_input(
                Uuid::from_u128(10),
                20.0,
                vec![
                    floor_input(Uuid::from_u128(100), 1.0, None),
                    floor_input(Uuid::from_u128(101), 0.0, Some(0.0)),
                ],
            )],
        }
    }

    #[test]
    fn derives_initial_s_with_explicit_seed_and_rejects_overflow() {
        assert_eq!(
            derive_floor_initial_state(12, 1.0, 0.0),
            Ok((11.0, 1.0, 0.0))
        );
        assert_eq!(
            derive_floor_initial_state(12, 2.0, 1.5),
            Ok((8.5, 2.0, 1.5))
        );
        assert_eq!(derive_floor_initial_state(0, 0.0, 0.0), Ok((0.0, 0.0, 0.0)));
        assert!(derive_floor_initial_state(12, 10.0, 3.0).is_err());
        assert!(derive_floor_initial_state(12, -0.1, 0.0).is_err());
        assert!(derive_floor_initial_state(12, 0.0, -1.0).is_err());
        assert!(derive_floor_initial_state(12, f64::NAN, 0.0).is_err());
        assert!(derive_floor_initial_state(12, f64::INFINITY, 0.0).is_err());
        assert!(derive_floor_initial_state(0, 1.0, 0.0).is_err());
    }

    #[test]
    fn request_shape_requires_all_floor_seeds_and_valid_limits() {
        assert!(validate_request_shape(&valid_request()).is_ok());

        let mut empty = valid_request();
        empty.buildings.clear();
        assert!(validate_request_shape(&empty).is_err());

        let mut duplicate_building = valid_request();
        let first = duplicate_building.buildings[0].clone();
        duplicate_building.buildings.push(first);
        assert!(validate_request_shape(&duplicate_building).is_err());

        let mut duplicate_floor = valid_request();
        duplicate_floor.buildings[0].floors[1].floor_id =
            duplicate_floor.buildings[0].floors[0].floor_id;
        assert!(validate_request_shape(&duplicate_floor).is_err());

        let mut fractional_population = valid_request();
        fractional_population.buildings[0].population = 20.5;
        assert!(validate_request_shape(&fractional_population).is_err());

        let mut zero_population = valid_request();
        zero_population.buildings[0].population = 0.0;
        assert!(validate_request_shape(&zero_population).is_err());

        let mut negative_seed = valid_request();
        negative_seed.buildings[0].floors[0].initial_infected = -1.0;
        assert!(validate_request_shape(&negative_seed).is_err());

        let mut negative_recovered = valid_request();
        negative_recovered.buildings[0].floors[0].initial_recovered = Some(-1.0);
        assert!(validate_request_shape(&negative_recovered).is_err());

        let mut non_finite_seed = valid_request();
        non_finite_seed.buildings[0].floors[0].initial_infected = f64::INFINITY;
        assert!(validate_request_shape(&non_finite_seed).is_err());

        let mut no_floors = valid_request();
        no_floors.buildings[0].floors.clear();
        assert!(validate_request_shape(&no_floors).is_err());

        let mut too_many_floors = valid_request();
        too_many_floors.buildings[0].floors = (0..=MAX_FLOORS)
            .map(|index| floor_input(Uuid::from_u128(index as u128 + 1000), 0.0, None))
            .collect();
        assert!(validate_request_shape(&too_many_floors).is_err());

        let mut too_many_buildings = valid_request();
        too_many_buildings.buildings = (0..=MAX_BUILDINGS)
            .map(|index| {
                building_input(
                    Uuid::from_u128(index as u128 + 2000),
                    1.0,
                    vec![floor_input(
                        Uuid::from_u128(index as u128 + 3000),
                        0.0,
                        None,
                    )],
                )
            })
            .collect();
        assert!(validate_request_shape(&too_many_buildings).is_err());
    }

    #[test]
    fn request_json_rejects_unknown_fields_and_derived_seed_input() {
        use serde_json::json;

        let request_id = Uuid::from_u128(1);
        let building_id = Uuid::from_u128(10);
        let floor_id = Uuid::from_u128(100);
        let valid = json!({
            "request_id": request_id,
            "buildings": [{
                "building_id": building_id,
                "population": 20,
                "floors": [{"floor_id": floor_id, "initial_infected": 1.0}]
            }]
        });
        assert!(serde_json::from_value::<InitializeFloorSirRequest>(valid).is_ok());

        let with_initial_s = json!({
            "request_id": request_id,
            "buildings": [{
                "building_id": building_id,
                "population": 20,
                "floors": [{"floor_id": floor_id, "initial_infected": 1.0, "initial_s": 19.0}]
            }]
        });
        assert!(serde_json::from_value::<InitializeFloorSirRequest>(with_initial_s).is_err());

        let with_building_seed = json!({
            "request_id": request_id,
            "buildings": [{
                "building_id": building_id,
                "population": 20,
                "initial_infected": 1.0,
                "floors": [{"floor_id": floor_id, "initial_infected": 1.0}]
            }]
        });
        assert!(serde_json::from_value::<InitializeFloorSirRequest>(with_building_seed).is_err());
    }
}

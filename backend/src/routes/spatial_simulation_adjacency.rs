//! P2-09: read API for the building adjacency graph (topology) of a building-mode
//! spatial SIR run.
//!
//! The adjacency edges are not persisted: they are a pure function of the run's
//! eligible buildings (`simulation_building_states`) and its `radius_m`, which is
//! stored in `simulation_runs.simulation_config` when the run completes. The
//! endpoint recomputes them with the same PostGIS query the engine used, so the
//! returned graph matches the run exactly.

use crate::{
    db::building_neighbors::{self, BuildingAdjacencyError},
    error::{AppError, Result},
    state::AppState,
};
use axum::{
    extract::{Path, State},
    routing::get,
    Json, Router,
};
use serde::Serialize;
use serde_json::Value;
use sqlx::Row;
use uuid::Uuid;

#[derive(Debug, Serialize)]
pub struct SimulationAdjacencyEdge {
    pub building_a_id: Uuid,
    pub building_b_id: Uuid,
    pub distance_m: f64,
}

#[derive(Debug, Serialize)]
pub struct SimulationAdjacencyResponse {
    pub simulation_id: Uuid,
    pub radius_m: f64,
    pub building_count: usize,
    pub edge_count: usize,
    pub excluded_invalid_geometry_count: i64,
    pub edges: Vec<SimulationAdjacencyEdge>,
}

pub fn router() -> Router<AppState> {
    Router::new().route(
        "/api/v1/simulations/:simulation_id/adjacency",
        get(get_simulation_adjacency),
    )
}

pub async fn get_simulation_adjacency(
    State(state): State<AppState>,
    Path(simulation_id): Path<Uuid>,
) -> Result<Json<SimulationAdjacencyResponse>> {
    let row = sqlx::query(
        "SELECT simulation_mode, status, simulation_config FROM public.simulation_runs WHERE id = $1",
    )
    .bind(simulation_id)
    .fetch_optional(&state.db)
    .await?
    .ok_or(AppError::NotFound)?;

    let simulation_mode: String = row.try_get("simulation_mode")?;
    if simulation_mode == "floor" {
        return Err(AppError::BadRequest(
            "adjacency_not_supported_for_floor_mode".into(),
        ));
    }
    let status: String = row.try_get("status")?;
    if status != "completed" {
        return Err(AppError::Conflict("simulation_not_completed".into()));
    }

    let config: Option<Value> = row.try_get("simulation_config")?;
    let radius_m = config
        .as_ref()
        .and_then(|value| value.get("radius_m"))
        .and_then(Value::as_f64)
        .ok_or_else(|| {
            AppError::Internal(anyhow::anyhow!(
                "completed simulation_config is missing radius_m"
            ))
        })?;
    validate_radius_m(radius_m)?;

    let building_ids: Vec<Uuid> = sqlx::query_scalar(
        "SELECT building_id FROM public.simulation_building_states WHERE simulation_id = $1 ORDER BY building_id",
    )
    .bind(simulation_id)
    .fetch_all(&state.db)
    .await?;
    if building_ids.is_empty() {
        return Err(AppError::BadRequest(
            "simulation has no eligible building states".into(),
        ));
    }

    let adjacency = building_neighbors::build_building_adjacency(&state.db, &building_ids, radius_m)
        .await
        .map_err(map_adjacency_error)?;
    if adjacency.missing_building_count != 0 {
        return Err(AppError::Conflict(
            "simulation references buildings that no longer exist".into(),
        ));
    }

    let edges = adjacency
        .edges
        .into_iter()
        .map(|edge| SimulationAdjacencyEdge {
            building_a_id: edge.building_a_id,
            building_b_id: edge.building_b_id,
            distance_m: edge.distance_m,
        })
        .collect::<Vec<_>>();

    Ok(Json(SimulationAdjacencyResponse {
        simulation_id,
        radius_m,
        building_count: building_ids.len(),
        edge_count: edges.len(),
        excluded_invalid_geometry_count: adjacency.excluded_invalid_geometry_count,
        edges,
    }))
}

fn validate_radius_m(radius_m: f64) -> Result<()> {
    if !radius_m.is_finite()
        || radius_m <= 0.0
        || radius_m > building_neighbors::MAX_NEIGHBOR_RADIUS_M
    {
        return Err(AppError::BadRequest(format!(
            "radius_m must be greater than 0 and no greater than {}",
            building_neighbors::MAX_NEIGHBOR_RADIUS_M
        )));
    }
    Ok(())
}

fn map_adjacency_error(error: BuildingAdjacencyError) -> AppError {
    match error {
        BuildingAdjacencyError::InvalidRadius => AppError::BadRequest(format!(
            "radius_m must be greater than 0 and no greater than {}",
            building_neighbors::MAX_NEIGHBOR_RADIUS_M
        )),
        BuildingAdjacencyError::Database(error) => AppError::Database(error),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn radius_validation_rejects_out_of_range_values() {
        for radius in [0.0, -1.0, f64::NAN, f64::INFINITY, 5000.1] {
            assert!(validate_radius_m(radius).is_err(), "radius {radius} must fail");
        }
        for radius in [1.0, 100.0, 5000.0] {
            assert!(validate_radius_m(radius).is_ok(), "radius {radius} must pass");
        }
    }
}

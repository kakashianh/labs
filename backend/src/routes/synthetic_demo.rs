//! P3-02G: tightly scoped provisioning of schematic synthetic demo buildings.
//!
//! This route is disabled unless P3_02G_PROVISIONING_TOKEN is configured on
//! the API deployment. It does not use the placeholder AuthUser extractor.

use crate::{
    error::{AppError, Result},
    state::AppState,
};
use axum::{
    extract::State,
    http::{HeaderMap, StatusCode},
    routing::{delete, post},
    Json, Router,
};
use serde::{Deserialize, Serialize};
use sqlx::Row;
use uuid::Uuid;

const TOKEN_HEADER: &str = "x-p3-02g-provisioning-token";

#[derive(Debug, Deserialize, Serialize)]
pub struct ProvisionSyntheticDemoRequest {
    pub run_id: Uuid,
    pub center_longitude: f64,
    pub center_latitude: f64,
    #[serde(default = "default_building_radius")]
    pub building_radius_m: f64,
}

fn default_building_radius() -> f64 {
    20.0
}

#[derive(Debug, Serialize)]
pub struct ProvisionedSyntheticBuilding {
    pub building_id: Uuid,
    pub external_id: String,
    pub population: i32,
    pub floor_ids: Vec<Uuid>,
    /// Synthetic fixture populations in floor_ids order; never a verified census.
    pub floor_populations: Vec<i32>,
}

#[derive(Debug, Serialize)]
pub struct ProvisionSyntheticDemoResponse {
    pub run_id: Uuid,
    pub region_id: Uuid,
    pub buildings: Vec<ProvisionedSyntheticBuilding>,
    pub provenance: &'static str,
    pub geometry_kind: &'static str,
}

pub fn router() -> Router<AppState> {
    Router::new()
        .route(
            "/api/v1/internal/p3-02g/synthetic-demo/provision",
            post(provision_synthetic_demo),
        )
        .route(
            "/api/v1/internal/p3-02g/synthetic-demo/runs/:run_id",
            delete(cleanup_synthetic_demo),
        )
}

fn token_matches(expected: &[u8], supplied: &[u8]) -> bool {
    let max_len = expected.len().max(supplied.len());
    let mut difference = expected.len() ^ supplied.len();
    for index in 0..max_len {
        let left = expected.get(index).copied().unwrap_or(0);
        let right = supplied.get(index).copied().unwrap_or(0);
        difference |= usize::from(left ^ right);
    }
    difference == 0
}

fn authorize(headers: &HeaderMap) -> Result<()> {
    let expected = std::env::var("P3_02G_PROVISIONING_TOKEN").unwrap_or_default();
    if expected.len() < 32 {
        // Disabled by default; do not reveal whether a token was configured.
        return Err(AppError::NotFound);
    }
    let supplied = headers
        .get(TOKEN_HEADER)
        .and_then(|value| value.to_str().ok())
        .unwrap_or_default();
    if !token_matches(expected.as_bytes(), supplied.as_bytes()) {
        return Err(AppError::NotFound);
    }
    Ok(())
}

fn validate_request(request: &ProvisionSyntheticDemoRequest) -> Result<()> {
    if !request.center_longitude.is_finite()
        || !(-180.0..=180.0).contains(&request.center_longitude)
    {
        return Err(AppError::BadRequest(
            "center_longitude must be finite and between -180 and 180".into(),
        ));
    }
    if !request.center_latitude.is_finite()
        || !(-85.0..=85.0).contains(&request.center_latitude)
    {
        return Err(AppError::BadRequest(
            "center_latitude must be finite and between -85 and 85".into(),
        ));
    }
    if !request.building_radius_m.is_finite()
        || !(5.0..=50.0).contains(&request.building_radius_m)
    {
        return Err(AppError::BadRequest(
            "building_radius_m must be between 5 and 50".into(),
        ));
    }
    Ok(())
}

pub async fn provision_synthetic_demo(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(request): Json<ProvisionSyntheticDemoRequest>,
) -> Result<(StatusCode, Json<ProvisionSyntheticDemoResponse>)> {
    authorize(&headers)?;
    validate_request(&request)?;

    let request_payload = serde_json::to_value(&request)
        .map_err(|error| AppError::Internal(error.into()))?;
    let mut tx = state.db.begin().await?;
    // Serialize retries of the same idempotency key. Hash collisions only
    // serialize unrelated requests; they cannot mix their rows.
    sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))")
        .bind(request.run_id.to_string())
        .execute(&mut *tx)
        .await?;

    let existing_run = sqlx::query(
        "SELECT region_id, request_payload FROM public.p3_02g_demo_runs WHERE run_id = $1",
    )
    .bind(request.run_id)
    .fetch_optional(&mut *tx)
    .await?;

    if let Some(existing_run) = existing_run {
        let region_id: Uuid = existing_run.try_get("region_id")?;
        let existing_payload: serde_json::Value = existing_run.try_get("request_payload")?;
        if existing_payload != request_payload {
            return Err(AppError::Conflict(
                "run_id was already used with a different provisioning payload".into(),
            ));
        }
        let rows = sqlx::query(
            r#"SELECT id AS building_id, external_id
               FROM public.buildings
               WHERE synthetic_demo_run_id = $1
               ORDER BY external_id"#,
        )
        .bind(request.run_id)
        .fetch_all(&mut *tx)
        .await?;
        if rows.len() != 2 {
            return Err(AppError::Conflict(
                "existing synthetic demo run is incomplete; refusing to repair it implicitly"
                    .into(),
            ));
        }
        let mut buildings = Vec::with_capacity(2);
        for (index, row) in rows.into_iter().enumerate() {
            let building_id: Uuid = row.try_get("building_id")?;
            let floor_rows = sqlx::query(
                r#"SELECT f.id, s.version, s.population, s.verification_status, s.source_reference
                   FROM public.floors f
                   LEFT JOIN LATERAL (
                       SELECT version, population, verification_status, source_reference
                       FROM public.floor_population_snapshots
                       WHERE floor_id = f.id
                       ORDER BY version DESC LIMIT 1
                   ) s ON TRUE
                   WHERE f.building_id = $1
                   ORDER BY f.floor_number"#,
            )
            .bind(building_id)
            .fetch_all(&mut *tx)
            .await?;
            let expected_populations = if index == 0 { vec![18, 12, 10] } else { vec![10, 14, 6] };
            let expected_source = format!("SYNTHETIC:P3-02G:{}", request.run_id);
            if floor_rows.len() != 3 || floor_rows.iter().enumerate().any(|(floor_index, floor)| {
                floor.try_get::<Option<i32>, _>("version").ok().flatten() != Some(1)
                    || floor.try_get::<Option<i32>, _>("population").ok().flatten() != expected_populations.get(floor_index).copied()
                    || floor.try_get::<Option<String>, _>("verification_status").ok().flatten().as_deref() != Some("unverified")
                    || floor.try_get::<Option<String>, _>("source_reference").ok().flatten().as_deref() != Some(expected_source.as_str())
            }) {
                return Err(AppError::Conflict(
                    "existing synthetic demo run has incomplete or inconsistent floor snapshots; refusing implicit repair".into(),
                ));
            }
            let floor_ids = floor_rows.iter().map(|floor| floor.try_get("id"))
                .collect::<std::result::Result<Vec<Uuid>, sqlx::Error>>()?;
            buildings.push(ProvisionedSyntheticBuilding {
                building_id,
                external_id: row.try_get("external_id")?,
                population: expected_populations.iter().sum(),
                floor_ids,
                floor_populations: expected_populations,
            });
        }
        tx.commit().await?;
        return Ok((
            StatusCode::OK,
            Json(ProvisionSyntheticDemoResponse {
                run_id: request.run_id,
                region_id,
                buildings,
                provenance: "SYNTHETIC:P3-02G",
                geometry_kind: "schematic_not_surveyed",
            }),
        ));
    }

    let source_reference = format!("SYNTHETIC:P3-02G:{}", request.run_id);
    let region_code = format!("synthetic:p3-02g:{}", request.run_id);
    let region_id: Uuid = sqlx::query_scalar(
        r#"INSERT INTO public.regions
           (code, name, description, boundary_method, source_reference, boundary)
           SELECT $1, 'P3-02G Synthetic Demo Region',
                  'Fictional schematic area; not a surveyed geographic boundary.',
                  'synthetic_demo',
                  $2,
                  ST_Multi(ST_Buffer(
                      ST_SetSRID(ST_MakePoint($3, $4), 4326)::geography,
                      $5
                  )::geometry)::geometry(MultiPolygon, 4326)
           RETURNING id"#,
    )
    .bind(&region_code)
    .bind(&source_reference)
    .bind(request.center_longitude)
    .bind(request.center_latitude)
    .bind(request.building_radius_m * 5.0 + 50.0)
    .fetch_one(&mut *tx)
    .await?;

    sqlx::query(
        "INSERT INTO public.p3_02g_demo_runs (run_id, region_id, request_payload) VALUES ($1, $2, $3)",
    )
    .bind(request.run_id)
    .bind(region_id)
    .bind(&request_payload)
    .execute(&mut *tx)
    .await?;

    let mut buildings = Vec::with_capacity(2);
    for (index, bearing) in [90.0_f64, 270.0_f64].into_iter().enumerate() {
        let external_id = format!(
            "synthetic:p3-02g:{}:building:{}",
            request.run_id,
            index + 1
        );
        let building_id: Uuid = sqlx::query_scalar(
            r#"WITH center AS (
                   SELECT ST_SetSRID(ST_MakePoint($5, $6), 4326)::geography AS point
               ),
               location AS (
                   SELECT ST_Project(point, $7, radians($8)) AS point FROM center
               )
               INSERT INTO public.buildings
                   (external_id, osm_type, osm_id, osm_way_id, region_id,
                    name, building_type, footprint, synthetic_demo_run_id)
               SELECT $1, 'synthetic', NULL, NULL, $2,
                      $3, 'demo_schematic',
                      ST_Multi(ST_Buffer(point, $4)::geometry)::geometry(MultiPolygon, 4326),
                      $9
               FROM location
               RETURNING id"#,
        )
        .bind(&external_id)
        .bind(region_id)
        .bind(format!("P3-02G Demo Building {}", index + 1))
        .bind(request.building_radius_m)
        .bind(request.center_longitude)
        .bind(request.center_latitude)
        .bind(request.building_radius_m * 2.5 + 10.0)
        .bind(bearing)
        .bind(request.run_id)
        .fetch_one(&mut *tx)
        .await?;

        let floor_population = if index == 0 {
            [18_i32, 12, 10]
        } else {
            [10_i32, 14, 6]
        };
        let mut floor_ids = Vec::with_capacity(3);
        for (floor_index, population) in floor_population.into_iter().enumerate() {
            let floor_number = floor_index as f64;
            let kind = if floor_index == 0 { "ground" } else { "upper" };
            let label = if floor_index == 0 {
                "Ground".to_string()
            } else {
                floor_index.to_string()
            };
            let notes = "SYNTHETIC demo value; fictional teaching data, not measured or verified. Synthetic demo readiness is isolated from real-population verification.";
            let floor_id: Uuid = sqlx::query_scalar(
                r#"INSERT INTO public.floors
                   (building_id, floor_number, kind, label, source_type,
                    source_reference, notes)
                   VALUES ($1, $2::DOUBLE PRECISION::NUMERIC, $3, $4,
                           'other', $5, $6)
                   RETURNING id"#,
            )
            .bind(building_id)
            .bind(floor_number)
            .bind(kind)
            .bind(&label)
            .bind(&source_reference)
            .bind(notes)
            .fetch_one(&mut *tx)
            .await?;
            sqlx::query(
                r#"INSERT INTO public.floor_population_snapshots
                   (floor_id, version, population, verification_status,
                    source_type, source_reference, notes)
                   VALUES ($1, 1, $2, 'unverified', 'other', $3, $4)"#,
            )
            .bind(floor_id)
            .bind(population)
            .bind(&source_reference)
            .bind(notes)
            .execute(&mut *tx)
            .await?;
            floor_ids.push(floor_id);
        }
        buildings.push(ProvisionedSyntheticBuilding {
            building_id,
            external_id,
            population: floor_population.iter().sum(),
            floor_ids,
            floor_populations: floor_population.to_vec(),
        });
    }

    tx.commit().await?;
    Ok((
        StatusCode::CREATED,
        Json(ProvisionSyntheticDemoResponse {
            run_id: request.run_id,
            region_id,
            buildings,
            provenance: "SYNTHETIC:P3-02G",
            geometry_kind: "schematic_not_surveyed",
        }),
    ))
}


#[derive(Debug, Serialize)]
pub struct CleanupSyntheticDemoResponse {
    pub run_id: Uuid,
    pub deleted_simulations: u64,
    pub deleted_snapshots: u64,
    pub deleted_floors: u64,
    pub deleted_buildings: u64,
    pub deleted_regions: u64,
}

/// Delete only rows owned by the exact synthetic demo run. The operation is
/// intentionally separate from provisioning and requires the same secret.
pub async fn cleanup_synthetic_demo(
    State(state): State<AppState>,
    headers: HeaderMap,
    axum::extract::Path(run_id): axum::extract::Path<Uuid>,
) -> Result<Json<CleanupSyntheticDemoResponse>> {
    authorize(&headers)?;
    let mut tx = state.db.begin().await?;
    sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))")
        .bind(run_id.to_string())
        .execute(&mut *tx)
        .await?;

    let region_id: Option<Uuid> = sqlx::query_scalar(
        "SELECT region_id FROM public.p3_02g_demo_runs WHERE run_id = $1",
    )
    .bind(run_id)
    .fetch_optional(&mut *tx)
    .await?;
    let Some(region_id) = region_id else {
        tx.commit().await?;
        return Ok(Json(CleanupSyntheticDemoResponse {
            run_id,
            deleted_simulations: 0,
            deleted_snapshots: 0,
            deleted_floors: 0,
            deleted_buildings: 0,
            deleted_regions: 0,
        }));
    };

    let external_simulation_reference: bool = sqlx::query_scalar(
        r#"SELECT EXISTS (
               -- Any external simulation referencing this run's floors.
               SELECT 1 FROM public.simulation_floor_states fs
               JOIN public.floors f ON f.id = fs.floor_id
               JOIN public.buildings b ON b.id = f.building_id
               JOIN public.simulation_runs sr ON sr.id = fs.simulation_id
               WHERE b.synthetic_demo_run_id = $1
                 AND (sr.request_id IS DISTINCT FROM $1 OR sr.simulation_mode <> 'floor')
               UNION ALL
               SELECT 1 FROM public.simulation_floor_results fr
               JOIN public.floors f ON f.id = fr.floor_id
               JOIN public.buildings b ON b.id = f.building_id
               JOIN public.simulation_runs sr ON sr.id = fr.simulation_id
               WHERE b.synthetic_demo_run_id = $1
                 AND (sr.request_id IS DISTINCT FROM $1 OR sr.simulation_mode <> 'floor')
               -- Any external simulation referencing this run's buildings.
               UNION ALL
               SELECT 1 FROM public.simulation_building_states bs
               JOIN public.buildings b ON b.id = bs.building_id
               JOIN public.simulation_runs sr ON sr.id = bs.simulation_id
               WHERE b.synthetic_demo_run_id = $1
                 AND (sr.request_id IS DISTINCT FROM $1 OR sr.simulation_mode <> 'floor')
               UNION ALL
               SELECT 1 FROM public.simulation_building_results br
               JOIN public.buildings b ON b.id = br.building_id
               JOIN public.simulation_runs sr ON sr.id = br.simulation_id
               WHERE b.synthetic_demo_run_id = $1
                 AND (sr.request_id IS DISTINCT FROM $1 OR sr.simulation_mode <> 'floor')
               -- The run-owned floor simulation must not mix in non-owned buildings/floors.
               UNION ALL
               SELECT 1 FROM public.simulation_building_states bs
               JOIN public.simulation_runs sr ON sr.id = bs.simulation_id
               WHERE sr.request_id = $1 AND sr.simulation_mode = 'floor'
                 AND NOT EXISTS (SELECT 1 FROM public.buildings b
                                 WHERE b.id = bs.building_id AND b.synthetic_demo_run_id = $1)
               UNION ALL
               SELECT 1 FROM public.simulation_building_results br
               JOIN public.simulation_runs sr ON sr.id = br.simulation_id
               WHERE sr.request_id = $1 AND sr.simulation_mode = 'floor'
                 AND NOT EXISTS (SELECT 1 FROM public.buildings b
                                 WHERE b.id = br.building_id AND b.synthetic_demo_run_id = $1)
               UNION ALL
               SELECT 1 FROM public.simulation_floor_states fs
               JOIN public.simulation_runs sr ON sr.id = fs.simulation_id
               WHERE sr.request_id = $1 AND sr.simulation_mode = 'floor'
                 AND NOT EXISTS (SELECT 1 FROM public.floors f
                                 JOIN public.buildings b ON b.id = f.building_id
                                 WHERE f.id = fs.floor_id AND b.synthetic_demo_run_id = $1)
               UNION ALL
               SELECT 1 FROM public.simulation_floor_results fr
               JOIN public.simulation_runs sr ON sr.id = fr.simulation_id
               WHERE sr.request_id = $1 AND sr.simulation_mode = 'floor'
                 AND NOT EXISTS (SELECT 1 FROM public.floors f
                                 JOIN public.buildings b ON b.id = f.building_id
                                 WHERE f.id = fr.floor_id AND b.synthetic_demo_run_id = $1)
           )"#,
    )
    .bind(run_id)
    .fetch_one(&mut *tx)
    .await?;
    if external_simulation_reference {
        return Err(AppError::Conflict(
            "synthetic floors are referenced by another simulation; refusing scoped cleanup"
                .into(),
        ));
    }

    let deleted_simulations = sqlx::query(
        "DELETE FROM public.simulation_runs WHERE request_id = $1 AND simulation_mode = 'floor'",
    )
    .bind(run_id)
    .execute(&mut *tx)
    .await?
    .rows_affected();

    let deleted_snapshots = sqlx::query(
        r#"DELETE FROM public.floor_population_snapshots
           WHERE floor_id IN (
               SELECT f.id
               FROM public.floors f
               JOIN public.buildings b ON b.id = f.building_id
               WHERE b.synthetic_demo_run_id = $1
           )"#,
    )
    .bind(run_id)
    .execute(&mut *tx)
    .await?
    .rows_affected();

    let deleted_floors = sqlx::query(
        r#"DELETE FROM public.floors f
           USING public.buildings b
           WHERE f.building_id = b.id
             AND b.synthetic_demo_run_id = $1"#,
    )
    .bind(run_id)
    .execute(&mut *tx)
    .await?
    .rows_affected();

    let deleted_buildings = sqlx::query(
        "DELETE FROM public.buildings WHERE synthetic_demo_run_id = $1",
    )
    .bind(run_id)
    .execute(&mut *tx)
    .await?
    .rows_affected();

    sqlx::query("DELETE FROM public.p3_02g_demo_runs WHERE run_id = $1")
        .bind(run_id)
        .execute(&mut *tx)
        .await?;

    let deleted_regions = sqlx::query("DELETE FROM public.regions WHERE id = $1")
        .bind(region_id)
        .execute(&mut *tx)
        .await?
        .rows_affected();

    tx.commit().await?;
    Ok(Json(CleanupSyntheticDemoResponse {
        run_id,
        deleted_simulations,
        deleted_snapshots,
        deleted_floors,
        deleted_buildings,
        deleted_regions,
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn provisioning_token_comparison_requires_exact_match() {
        assert!(token_matches(
            b"0123456789abcdef0123456789abcdef",
            b"0123456789abcdef0123456789abcdef"
        ));
        assert!(!token_matches(
            b"0123456789abcdef0123456789abcdef",
            b"0123456789abcdef0123456789abcdeg"
        ));
        assert!(!token_matches(b"secret", b"secret-longer"));
        assert!(!token_matches(b"secret-longer", b"secret"));
    }

    #[test]
    fn provisioning_request_rejects_invalid_coordinates_and_radius() {
        let valid = ProvisionSyntheticDemoRequest {
            run_id: Uuid::new_v4(),
            center_longitude: 106.7,
            center_latitude: 10.8,
            building_radius_m: 20.0,
        };
        assert!(validate_request(&valid).is_ok());

        let invalid_longitude = ProvisionSyntheticDemoRequest {
            center_longitude: f64::NAN,
            ..valid
        };
        assert!(validate_request(&invalid_longitude).is_err());
    }
}

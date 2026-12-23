//! P3-02B integration tests for floor records and population ingestion.
//!
//! Uses Testcontainers PostGIS and the real SQLx migrations.

use axum::{
    body::Body,
    http::{Method, Request, StatusCode},
};
use backend::{db, router::router, state::AppState};
use serde_json::{json, Value};
use sqlx::postgres::PgPoolOptions;
use testcontainers::{
    core::{IntoContainerPort, WaitFor},
    runners::AsyncRunner,
    ContainerAsync, GenericImage, ImageExt,
};
use tower::ServiceExt;
use uuid::Uuid;

async fn setup_pool() -> (sqlx::PgPool, Uuid, Option<ContainerAsync<GenericImage>>) {
    // CI uses Testcontainers. Locally an existing PostGIS instance can be
    // supplied with FLOOR_TEST_DATABASE_URL to avoid Docker-in-Docker.
    let (url, container) = match std::env::var("FLOOR_TEST_DATABASE_URL") {
        Ok(url) => (url, None),
        Err(_) => {
            let container = GenericImage::new("postgis/postgis", "17-3.5")
                .with_wait_for(WaitFor::message_on_stderr(
                    "database system is ready to accept connections",
                ))
                .with_exposed_port(5432.tcp())
                .with_env_var("POSTGRES_USER", "gis_test")
                .with_env_var("POSTGRES_PASSWORD", "gis_test")
                .with_env_var("POSTGRES_DB", "gis_test")
                .start()
                .await
                .expect("start PostGIS container");
            let port = container
                .get_host_port_ipv4(5432)
                .await
                .expect("mapped port");
            (
                format!("postgres://gis_test:gis_test@127.0.0.1:{port}/gis_test"),
                Some(container),
            )
        }
    };
    let pool = PgPoolOptions::new()
        .max_connections(5)
        .connect(&url)
        .await
        .expect("connect DB");
    db::run_migrations(&pool).await.expect("run migrations");

    let region_id: Uuid = sqlx::query_scalar(
        r#"INSERT INTO public.regions
           (code,name,boundary_method,boundary)
           VALUES ('FLOOR-REGION','Floor Region','fixture',
           ST_GeomFromText('MULTIPOLYGON(((106 10,107 10,107 11,106 11,106 10)))',4326))
           RETURNING id"#,
    )
    .fetch_one(&pool)
    .await
    .expect("insert region");
    (pool, region_id, container)
}

async fn insert_building(pool: &sqlx::PgPool, region_id: Uuid, external_id: &str) -> Uuid {
    sqlx::query_scalar(
        r#"INSERT INTO public.buildings
           (external_id, osm_type, osm_way_id, region_id, footprint)
           VALUES ($1, 'way', 1, $2,
           ST_GeomFromText('MULTIPOLYGON(((106.1 10.1,106.2 10.1,106.2 10.2,106.1 10.2,106.1 10.1)))',4326))
           RETURNING id"#,
    )
    .bind(external_id)
    .bind(region_id)
    .fetch_one(pool)
    .await
    .expect("insert building")
}

fn request(method: Method, uri: &str, payload: Option<Value>) -> Request<Body> {
    let builder = Request::builder().method(method).uri(uri);
    match payload {
        Some(value) => builder
            .header("content-type", "application/json")
            .body(Body::from(value.to_string()))
            .expect("build request"),
        None => builder.body(Body::empty()).expect("build request"),
    }
}

async fn read_json(response: axum::response::Response) -> Value {
    let bytes = axum::body::to_bytes(response.into_body(), 2 * 1024 * 1024)
        .await
        .expect("body");
    serde_json::from_slice(&bytes).expect("JSON")
}

fn floor_payload(number: f64, kind: &str, label: &str) -> Value {
    json!({
        "floor_number": number,
        "kind": kind,
        "label": label,
        "elevation_m": null,
        "floor_area_m2": null,
        "source_type": "manual_entry",
        "source_reference": "p3-02b-test"
    })
}

fn population_payload(population: i64) -> Value {
    json!({
        "population": population,
        "source_type": "manual_entry",
        "source_reference": "p3-02b-test-population"
    })
}

#[tokio::test]
async fn floor_ingestion_api_validates_convention_provenance_and_population_readiness() {
    let (pool, region_id, _container) = setup_pool().await;
    let building_id = insert_building(&pool, region_id, "way/920000001").await;
    let other_building_id = insert_building(&pool, region_id, "way/920000002").await;
    let app = router(AppState::new(pool.clone()));

    // Unknown building is 404.
    let response = app
        .clone()
        .oneshot(request(
            Method::GET,
            &format!("/api/v1/buildings/{}/floors", Uuid::new_v4()),
            None,
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::NOT_FOUND);

    // Unknown building on create is 404; malformed body is 400.
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/buildings/{}/floors", Uuid::new_v4()),
            Some(floor_payload(0.0, "ground", "Ground")),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::NOT_FOUND);
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/buildings/{building_id}/floors"),
            Some(json!({})),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);
    assert_eq!(
        read_json(response).await["error"],
        "invalid JSON request body"
    );

    // Building with no floor data -> missing.
    let response = app
        .clone()
        .oneshot(request(
            Method::GET,
            &format!("/api/v1/buildings/{building_id}/floors"),
            None,
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let body = read_json(response).await;
    assert_eq!(body["data"].as_array().unwrap().len(), 0);
    assert_eq!(body["coverage"]["status"], "missing");
    assert_eq!(body["coverage"]["floor_count"], 0);
    assert_eq!(body["coverage"]["population_total"], 0);

    // Invalid convention -> 400 and no row inserted.
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/buildings/{building_id}/floors"),
            Some(floor_payload(1.0, "ground", "Ground")),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);

    // Missing provenance -> 400.
    let mut bad_provenance = floor_payload(0.0, "ground", "Ground");
    bad_provenance["source_reference"] = json!("   ");
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/buildings/{building_id}/floors"),
            Some(bad_provenance),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);

    // Create ground floor without a population snapshot -> partial.
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/buildings/{building_id}/floors"),
            Some(floor_payload(0.0, "ground", "Ground")),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let body = read_json(response).await;
    let ground_floor_id = body["data"]["floor_id"].as_str().unwrap().to_string();
    assert_eq!(body["data"]["floor_number"], 0.0);
    assert_eq!(body["data"]["population"], Value::Null);

    // Duplicate floor_number / label -> 409.
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/buildings/{building_id}/floors"),
            Some(floor_payload(0.0, "ground", "Another Ground")),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CONFLICT);

    // Duplicate label with another floor_number -> 409.
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/buildings/{building_id}/floors"),
            Some(floor_payload(1.0, "upper", "Ground")),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CONFLICT);

    // Create upper floor and mezzanine to cover the convention.
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/buildings/{building_id}/floors"),
            Some(floor_payload(1.0, "upper", "1")),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let upper_floor_id = read_json(response).await["data"]["floor_id"]
        .as_str()
        .unwrap()
        .to_string();

    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/buildings/{building_id}/floors"),
            Some(floor_payload(0.5, "mezzanine", "Mezzanine")),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let mezzanine_floor_id = read_json(response).await["data"]["floor_id"]
        .as_str()
        .unwrap()
        .to_string();

    // GET lists floors ordered by floor_number; partial because no snapshots yet.
    let response = app
        .clone()
        .oneshot(request(
            Method::GET,
            &format!("/api/v1/buildings/{building_id}/floors"),
            None,
        ))
        .await
        .unwrap();
    let body = read_json(response).await;
    assert_eq!(body["data"][0]["kind"], "ground");
    assert_eq!(body["data"][1]["kind"], "mezzanine");
    assert_eq!(body["data"][2]["kind"], "upper");
    assert_eq!(body["coverage"]["status"], "partial");
    assert_eq!(
        body["coverage"]["missing_snapshot_floor_ids"]
            .as_array()
            .unwrap()
            .len(),
        3
    );

    // Population snapshot invalid values / provenance -> 400.
    let response = app
        .clone()
        .oneshot(request(
            Method::PUT,
            &format!("/api/v1/floors/{ground_floor_id}/population"),
            Some(population_payload(-1)),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);

    let mut bad_snapshot = population_payload(12);
    bad_snapshot["source_type"] = json!("bim");
    let response = app
        .clone()
        .oneshot(request(
            Method::PUT,
            &format!("/api/v1/floors/{ground_floor_id}/population"),
            Some(bad_snapshot),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);

    // Unknown floor -> 404.
    let response = app
        .clone()
        .oneshot(request(
            Method::PUT,
            &format!("/api/v1/floors/{}/population", Uuid::new_v4()),
            Some(population_payload(12)),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::NOT_FOUND);

    // Add snapshots: ground=12, mezzanine=0, upper=8 -> total 20.
    for (floor_id, population) in [
        (&ground_floor_id, 12),
        (&upper_floor_id, 8),
        (&mezzanine_floor_id, 0),
    ] {
        let response = app
            .clone()
            .oneshot(request(
                Method::PUT,
                &format!("/api/v1/floors/{floor_id}/population"),
                Some(population_payload(population)),
            ))
            .await
            .unwrap();
        assert_eq!(response.status(), StatusCode::CREATED);
        let snapshot = read_json(response).await;
        assert_eq!(snapshot["data"]["version"], 1);
        assert_eq!(snapshot["data"]["verification_status"], "unverified");
    }

    // Unverified data is not eligible even when totals match.
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/buildings/{building_id}/floors/validate-population"),
            Some(json!({"population": 20})),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let readiness = read_json(response).await;
    assert_eq!(readiness["coverage_status"], "unverified");
    assert_eq!(readiness["population_total"], 20);
    assert_eq!(readiness["population_matches"], true);
    assert_eq!(readiness["floor_mode_eligible"], false);
    assert_eq!(readiness["reasons"], json!(["unverified_floor_data"]));

    // Mismatched building population (fractional / 21) is rejected as not eligible.
    for population in [json!(21), json!(20.5)] {
        let response = app
            .clone()
            .oneshot(request(
                Method::POST,
                &format!("/api/v1/buildings/{building_id}/floors/validate-population"),
                Some(json!({"population": population})),
            ))
            .await
            .unwrap();
        let readiness = read_json(response).await;
        assert_eq!(readiness["coverage_status"], "unverified");
        assert_eq!(readiness["population_matches"], false);
        assert_eq!(readiness["floor_mode_eligible"], false);
        assert!(readiness["reasons"]
            .as_array()
            .unwrap()
            .contains(&json!("floor_population_mismatch")));
    }
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/buildings/{building_id}/floors/validate-population"),
            Some(json!({"population": 0})),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);

    // Verification endpoint validation.
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/floors/{ground_floor_id}/population/1/verify"),
            Some(json!({"verification_status": "unverified"})),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/floors/{ground_floor_id}/population/9/verify"),
            Some(json!({"verification_status": "verified"})),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::NOT_FOUND);

    // Verify all three latest snapshots (read floor ids from GET).
    let floors = read_json(
        app.clone()
            .oneshot(request(
                Method::GET,
                &format!("/api/v1/buildings/{building_id}/floors"),
                None,
            ))
            .await
            .unwrap(),
    )
    .await;
    for floor in floors["data"].as_array().unwrap() {
        let floor_id = floor["floor_id"].as_str().unwrap();
        let response = app
            .clone()
            .oneshot(request(
                Method::POST,
                &format!("/api/v1/floors/{floor_id}/population/1/verify"),
                Some(json!({"verification_status": "verified"})),
            ))
            .await
            .unwrap();
        assert_eq!(response.status(), StatusCode::OK);
        assert_eq!(
            read_json(response).await["data"]["verification_status"],
            "verified"
        );
    }

    // Repeating the same verification decision is idempotent.
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/floors/{ground_floor_id}/population/1/verify"),
            Some(json!({"verification_status": "verified"})),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    assert_eq!(
        read_json(response).await["data"]["verification_status"],
        "verified"
    );

    // Conflicting re-verification -> 409.
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/floors/{ground_floor_id}/population/1/verify"),
            Some(json!({"verification_status": "rejected"})),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CONFLICT);

    // Now ready for floor mode with exact building population 20.
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/buildings/{building_id}/floors/validate-population"),
            Some(json!({"population": 20})),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let readiness = read_json(response).await;
    assert_eq!(readiness["coverage_status"], "complete");
    assert_eq!(readiness["population_matches"], true);
    assert_eq!(readiness["floor_mode_eligible"], true);
    assert_eq!(readiness["reasons"], json!([]));

    // A new population version starts unverified and blocks floor mode again.
    let response = app
        .clone()
        .oneshot(request(
            Method::PUT,
            &format!("/api/v1/floors/{ground_floor_id}/population"),
            Some(population_payload(13)),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let body = read_json(response).await;
    assert_eq!(body["data"]["version"], 2);
    assert_eq!(body["data"]["verification_status"], "unverified");
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/buildings/{building_id}/floors/validate-population"),
            Some(json!({"population": 20})),
        ))
        .await
        .unwrap();
    let readiness = read_json(response).await;
    assert_eq!(readiness["coverage_status"], "unverified");
    assert_eq!(readiness["population_matches"], false);
    assert_eq!(readiness["floor_mode_eligible"], false);

    // Rejecting v2 is explicit and keeps floor mode blocked (total 13+8+0=21 vs 20).
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/floors/{ground_floor_id}/population/2/verify"),
            Some(json!({"verification_status": "rejected"})),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    assert_eq!(
        read_json(response).await["data"]["verification_status"],
        "rejected"
    );
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/buildings/{building_id}/floors/validate-population"),
            Some(json!({"population": 20})),
        ))
        .await
        .unwrap();
    let readiness = read_json(response).await;
    assert_eq!(readiness["coverage_status"], "rejected");
    assert_eq!(readiness["floor_mode_eligible"], false);
    assert_eq!(
        readiness["reasons"],
        json!(["rejected_floor_data", "floor_population_mismatch"])
    );

    // Import: sum mismatch rejects whole batch (no rows for either building).
    let import_payload = json!({
        "dataset_reference": "p3-02b-import-test",
        "source_type": "manual_entry",
        "source_reference": "p3-02b-import-test-source",
        "buildings": [
            {
                "building_id": other_building_id,
                "population": 20,
                "floors": [
                    {"floor_number": 0, "kind": "ground", "label": "Ground", "population": 12},
                    {"floor_number": 1, "kind": "upper", "label": "1", "population": 8}
                ]
            },
            {
                "building_id": Uuid::new_v4(),
                "population": 5,
                "floors": [
                    {"floor_number": 0, "kind": "ground", "label": "Ground", "population": 4}
                ]
            }
        ]
    });
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            "/api/v1/floors/import",
            Some(import_payload),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);
    let other_count: i64 =
        sqlx::query_scalar("SELECT COUNT(*) FROM public.floors WHERE building_id = $1")
            .bind(other_building_id)
            .fetch_one(&pool)
            .await
            .unwrap();
    assert_eq!(other_count, 0, "failed import must not leave partial rows");

    // Unknown building in import -> 400 and no rows.
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            "/api/v1/floors/import",
            Some(json!({
                "source_type": "manual_entry",
                "source_reference": "p3-02b-import-test-source",
                "buildings": [{
                    "building_id": Uuid::new_v4(),
                    "population": 10,
                    "floors": [{"floor_number": 0, "kind": "ground", "label": "Ground", "population": 10}]
                }]
            })),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);

    // A bim envelope cannot be used as snapshot provenance without a per-floor
    // snapshot source_type (bim/cad are not valid snapshot sources) -> 400, no rows.
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            "/api/v1/floors/import",
            Some(json!({
                "source_type": "bim",
                "source_reference": "p3-02b-bim-envelope",
                "buildings": [{
                    "building_id": other_building_id,
                    "population": 12,
                    "floors": [{"floor_number": 0, "kind": "ground", "label": "Ground", "population": 12}]
                }]
            })),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);
    let other_count: i64 =
        sqlx::query_scalar("SELECT COUNT(*) FROM public.floors WHERE building_id = $1")
            .bind(other_building_id)
            .fetch_one(&pool)
            .await
            .unwrap();
    assert_eq!(other_count, 0);

    // Valid import (populations are illustrative test values). Basement overrides
    // snapshot provenance; ground/upper inherit the manual_entry envelope.
    let import_payload = json!({
        "dataset_reference": "p3-02b-import-test",
        "source_type": "manual_entry",
        "source_reference": "p3-02b-import-test-source",
        "buildings": [{
            "building_id": other_building_id,
            "population": 20,
            "floors": [
                {
                    "floor_number": -1, "kind": "basement", "label": "B1", "population": 0,
                    "population_source_type": "survey",
                    "population_source_reference": "p3-02b-survey-ref"
                },
                {"floor_number": 0, "kind": "ground", "label": "Ground", "population": 12, "floor_area_m2": 80.0},
                {"floor_number": 1, "kind": "upper", "label": "1", "population": 8}
            ]
        }]
    });
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            "/api/v1/floors/import",
            Some(import_payload.clone()),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let body = read_json(response).await;
    assert_eq!(body["data"]["buildings"][0]["floor_count"], 3);
    assert_eq!(body["data"]["buildings"][0]["population_total"], 20);
    assert_eq!(
        body["data"]["buildings"][0]["coverage_status"],
        "unverified"
    );
    assert_eq!(
        body["data"]["buildings"][0]["floor_ids"]
            .as_array()
            .unwrap()
            .len(),
        3
    );

    // Duplicate import -> 409.
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            "/api/v1/floors/import",
            Some(import_payload),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CONFLICT);

    // Verify imported snapshots and check readiness.
    let floors = read_json(
        app.clone()
            .oneshot(request(
                Method::GET,
                &format!("/api/v1/buildings/{other_building_id}/floors"),
                None,
            ))
            .await
            .unwrap(),
    )
    .await;
    assert_eq!(floors["data"][0]["kind"], "basement");
    assert_eq!(floors["data"][0]["source_type"], "manual_entry");
    assert_eq!(
        floors["data"][0]["source_reference"],
        "p3-02b-import-test-source"
    );
    assert_eq!(floors["data"][0]["population_source_type"], "survey");
    assert_eq!(
        floors["data"][0]["population_source_reference"],
        "p3-02b-survey-ref"
    );
    assert_eq!(floors["data"][1]["population_source_type"], "manual_entry");
    assert_eq!(
        floors["data"][1]["population_source_reference"],
        "p3-02b-import-test-source"
    );
    assert_eq!(floors["coverage"]["status"], "unverified");
    for floor in floors["data"].as_array().unwrap() {
        let floor_id = floor["floor_id"].as_str().unwrap();
        let response = app
            .clone()
            .oneshot(request(
                Method::POST,
                &format!("/api/v1/floors/{floor_id}/population/1/verify"),
                Some(json!({"verification_status": "verified"})),
            ))
            .await
            .unwrap();
        assert_eq!(response.status(), StatusCode::OK);
    }
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/buildings/{other_building_id}/floors/validate-population"),
            Some(json!({"population": 20})),
        ))
        .await
        .unwrap();
    let readiness = read_json(response).await;
    assert_eq!(readiness["coverage_status"], "complete");
    assert_eq!(readiness["floor_mode_eligible"], true);

    // Review follow-up constraint: floor states must use a snapshot of the same
    // floor and copy its population value exactly.
    let imported_ground_id: Uuid = sqlx::query_scalar(
        "SELECT id FROM public.floors WHERE building_id = $1 AND floor_number = 0",
    )
    .bind(other_building_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    let imported_ground_snapshot_id: Uuid = sqlx::query_scalar(
        "SELECT id FROM public.floor_population_snapshots WHERE floor_id = $1 AND version = 1",
    )
    .bind(imported_ground_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    let first_building_ground_id: Uuid = sqlx::query_scalar(
        "SELECT id FROM public.floors WHERE building_id = $1 AND floor_number = 0",
    )
    .bind(building_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    let first_building_ground_snapshot_id: Uuid = sqlx::query_scalar(
        "SELECT id FROM public.floor_population_snapshots WHERE floor_id = $1 AND version = 1",
    )
    .bind(first_building_ground_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    let check_simulation_id: Uuid = sqlx::query_scalar(
        "INSERT INTO public.simulation_runs (request_id, request_payload, status) VALUES ($1, '{}'::jsonb, 'completed') RETURNING id",
    )
    .bind(Uuid::new_v4())
    .fetch_one(&pool)
    .await
    .unwrap();
    let wrong_population = sqlx::query(
        "INSERT INTO public.simulation_floor_states (simulation_id, floor_id, population_snapshot_id, population, initial_s, initial_i, initial_r) VALUES ($1, $2, $3, 999, 999, 0, 0)",
    )
    .bind(check_simulation_id)
    .bind(imported_ground_id)
    .bind(imported_ground_snapshot_id)
    .execute(&pool)
    .await;
    assert!(
        wrong_population.is_err(),
        "state population must match the selected snapshot"
    );
    let wrong_floor = sqlx::query(
        "INSERT INTO public.simulation_floor_states (simulation_id, floor_id, population_snapshot_id, population, initial_s, initial_i, initial_r) VALUES ($1, $2, $3, 12, 12, 0, 0)",
    )
    .bind(check_simulation_id)
    .bind(first_building_ground_id)
    .bind(imported_ground_snapshot_id)
    .execute(&pool)
    .await;
    assert!(
        wrong_floor.is_err(),
        "state snapshot must belong to the state floor"
    );
    let valid_state = sqlx::query(
        "INSERT INTO public.simulation_floor_states (simulation_id, floor_id, population_snapshot_id, population, initial_s, initial_i, initial_r) VALUES ($1, $2, $3, 12, 12, 0, 0)",
    )
    .bind(check_simulation_id)
    .bind(first_building_ground_id)
    .bind(first_building_ground_snapshot_id)
    .execute(&pool)
    .await;
    assert!(valid_state.is_ok());

    // Migration default: a building-level run keeps simulation_mode = 'building'.
    let request_id = Uuid::new_v4();
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            "/api/v1/simulations/initialize",
            Some(json!({
                "request_id": request_id,
                "buildings": [{
                    "building_id": other_building_id,
                    "population": 20.0,
                    "initial_infected": 1.0
                }]
            })),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let simulation_id = read_json(response).await["simulation_id"]
        .as_str()
        .unwrap()
        .to_string();
    let response = app
        .oneshot(request(
            Method::GET,
            &format!("/api/v1/simulations/{simulation_id}"),
            None,
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    assert_eq!(read_json(response).await["simulation_mode"], "building");

    pool.close().await;
}

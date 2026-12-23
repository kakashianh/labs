//! P3-02E integration tests for floor-level result and risk read APIs.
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
           VALUES ('FLOOR-RESULTS-REGION','Floor Results Region','fixture',
           ST_GeomFromText('MULTIPOLYGON(((106 10,107 10,107 11,106 11,106 10)))',4326))
           RETURNING id"#,
    )
    .fetch_one(&pool)
    .await
    .expect("insert region");
    (pool, region_id, container)
}

async fn insert_building(
    pool: &sqlx::PgPool,
    region_id: Uuid,
    external_id: &str,
    osm_way_id: i64,
) -> Uuid {
    sqlx::query_scalar(
        r#"INSERT INTO public.buildings
           (external_id, osm_type, osm_way_id, region_id, footprint)
           VALUES ($1, 'way', $2, $3,
           ST_GeomFromText('MULTIPOLYGON(((106.1 10.1,106.2 10.1,106.2 10.2,106.1 10.2,106.1 10.1)))',4326))
           RETURNING id"#,
    )
    .bind(external_id)
    .bind(osm_way_id)
    .bind(region_id)
    .fetch_one(pool)
    .await
    .expect("insert building")
}

async fn floor_with_population(
    pool: &sqlx::PgPool,
    building_id: Uuid,
    floor_number: f64,
    kind: &str,
    label: &str,
    population: i32,
) -> Uuid {
    let floor_id: Uuid = sqlx::query_scalar(
        r#"INSERT INTO public.floors
           (building_id, floor_number, kind, label, source_type, source_reference)
           VALUES ($1, $2::DOUBLE PRECISION::NUMERIC, $3, $4, 'manual_entry', 'p3-02e-test')
           RETURNING id"#,
    )
    .bind(building_id)
    .bind(floor_number)
    .bind(kind)
    .bind(label)
    .fetch_one(pool)
    .await
    .expect("insert floor");
    sqlx::query(
        r#"INSERT INTO public.floor_population_snapshots
           (floor_id, version, population, verification_status, source_type, source_reference)
           VALUES ($1, 1, $2, 'verified', 'manual_entry', 'p3-02e-test')"#,
    )
    .bind(floor_id)
    .bind(population)
    .execute(pool)
    .await
    .expect("insert snapshot");
    floor_id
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
    let bytes = axum::body::to_bytes(response.into_body(), 4 * 1024 * 1024)
        .await
        .expect("body");
    serde_json::from_slice(&bytes).expect("JSON")
}

async fn get(app: &axum::Router, uri: &str) -> (StatusCode, Value) {
    let response = app
        .clone()
        .oneshot(request(Method::GET, uri, None))
        .await
        .unwrap();
    let status = response.status();
    (status, read_json(response).await)
}

#[tokio::test]
async fn floor_results_and_building_floor_states_read_real_floor_run() {
    let (pool, region_id, _container) = setup_pool().await;
    let building_a = insert_building(&pool, region_id, "way/950000001", 950000001).await;
    let building_b = insert_building(&pool, region_id, "way/950000002", 950000002).await;
    let building_c = insert_building(&pool, region_id, "way/950000003", 950000003).await;
    let ground_a = floor_with_population(&pool, building_a, 0.0, "ground", "Ground", 12).await;
    let upper_a = floor_with_population(&pool, building_a, 1.0, "upper", "1", 8).await;
    let zero_a = floor_with_population(&pool, building_a, 2.0, "upper", "2", 0).await;
    let ground_b = floor_with_population(&pool, building_b, 0.0, "ground", "Ground", 10).await;
    let app = router(AppState::new(pool.clone()));

    let request_id = Uuid::new_v4();
    let init_payload = json!({
        "request_id": request_id,
        "buildings": [
            {
                "building_id": building_a,
                "population": 20,
                "floors": [
                    {"floor_id": ground_a, "initial_infected": 1.0},
                    {"floor_id": upper_a, "initial_infected": 0.0},
                    {"floor_id": zero_a, "initial_infected": 0.0}
                ]
            },
            {
                "building_id": building_b,
                "population": 10,
                "floors": [{"floor_id": ground_b, "initial_infected": 0.0}]
            }
        ]
    });
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            "/api/v1/simulations/initialize-floor",
            Some(init_payload),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let initialized = read_json(response).await;
    let simulation_id = Uuid::parse_str(initialized["simulation_id"].as_str().unwrap()).unwrap();
    assert_eq!(initialized["simulation_mode"], "floor");

    // Initialized but not completed → 409.
    let (status, body) = get(
        &app,
        &format!("/api/v1/simulations/{simulation_id}/floors?time_step=0"),
    )
    .await;
    assert_eq!(status, StatusCode::CONFLICT);
    assert_eq!(body["error"], "simulation_not_completed");
    let (status, body) = get(
        &app,
        &format!(
            "/api/v1/simulations/{simulation_id}/buildings/{building_a}/floor-states?time_step=0"
        ),
    )
    .await;
    assert_eq!(status, StatusCode::CONFLICT);
    assert_eq!(body["error"], "simulation_not_completed");

    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/simulations/{simulation_id}/run"),
            Some(json!({
                "radius_m": 100.0,
                "beta": 0.4,
                "gamma": 0.1,
                "dt": 0.1,
                "steps": 2
            })),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let run_body = read_json(response).await;
    assert_eq!(run_body["status"], "completed");

    // ---- Floor list at step 0: ordering, risk, zero-population fallback ----
    let (status, body) = get(
        &app,
        &format!("/api/v1/simulations/{simulation_id}/floors?time_step=0"),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["simulation_id"], json!(simulation_id));
    assert_eq!(body["time_step"], 0);
    assert_eq!(body["time"], 0.0);
    assert_eq!(body["thresholds"]["source"], "project_default");
    assert_eq!(body["thresholds"]["risk_low_max"], 0.05);
    assert_eq!(body["thresholds"]["risk_medium_max"], 0.15);
    assert_eq!(body["pagination"]["total"], 4);
    assert_eq!(body["pagination"]["total_pages"], 1);
    let data = body["data"].as_array().unwrap();
    assert_eq!(data.len(), 4);

    // UUIDs are generated randomly, so the globally first building is not
    // guaranteed to be building_a. Assert the intended floor by identity
    // rather than coupling the fixture to UUID sort order.
    let first_a_item = data
        .iter()
        .find(|item| item["building_id"] == json!(building_a))
        .expect("building_a floor result");
    assert_eq!(first_a_item["floor_id"], json!(ground_a));
    assert_eq!(first_a_item["floor_number"], 0.0);
    assert_eq!(first_a_item["label"], "Ground");
    assert_eq!(first_a_item["kind"], "ground");
    assert_eq!(first_a_item["population"], 12.0);
    assert_eq!(first_a_item["susceptible"], 11.0);
    assert_eq!(first_a_item["infected"], 1.0);
    assert_eq!(first_a_item["recovered"], 0.0);
    assert_eq!(first_a_item["risk_level"], "medium");
    assert!((first_a_item["infection_ratio"].as_f64().unwrap() - (1.0 / 12.0)).abs() < 1e-12);
    assert!(first_a_item["population_snapshot_id"].is_string());
    assert_eq!(first_a_item["population_version"], 1);
    assert_eq!(first_a_item["verification_status"], "verified");

    let a_items: Vec<&Value> = data
        .iter()
        .filter(|item| item["building_id"] == json!(building_a))
        .collect();
    assert_eq!(a_items.len(), 3);
    assert_eq!(a_items[0]["floor_id"], json!(ground_a));
    assert_eq!(a_items[0]["risk_level"], "medium");
    assert_eq!(a_items[1]["floor_id"], json!(upper_a));
    assert_eq!(a_items[1]["floor_number"], 1.0);
    assert_eq!(a_items[1]["infected"], 0.0);
    assert_eq!(a_items[1]["infection_ratio"], 0.0);
    assert_eq!(a_items[1]["risk_level"], "low");
    assert_eq!(a_items[2]["floor_id"], json!(zero_a));
    assert_eq!(a_items[2]["floor_number"], 2.0);
    assert_eq!(a_items[2]["population"], 0.0);
    assert_eq!(a_items[2]["infection_ratio"], Value::Null);
    assert_eq!(a_items[2]["risk_level"], "unclassified");
    assert_eq!(a_items[2]["unclassified_reason"], "zero_population");

    // ---- Filtering, pagination and validation ----
    let (status, filtered) = get(
        &app,
        &format!("/api/v1/simulations/{simulation_id}/floors?time_step=0&building_id={building_a}"),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(filtered["pagination"]["total"], 3);
    let filtered_data = filtered["data"].as_array().unwrap();
    assert_eq!(filtered_data.len(), 3);
    assert_eq!(filtered_data[0]["floor_id"], json!(ground_a));
    assert_eq!(filtered_data[1]["floor_id"], json!(upper_a));
    assert_eq!(filtered_data[2]["floor_id"], json!(zero_a));

    let (status, region_filtered) = get(
        &app,
        &format!("/api/v1/simulations/{simulation_id}/floors?time_step=0&region_id={region_id}"),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(region_filtered["pagination"]["total"], 4);

    let (status, page1) = get(
        &app,
        &format!("/api/v1/simulations/{simulation_id}/floors?time_step=1&page=1&page_size=1"),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    let (status, page2) = get(
        &app,
        &format!("/api/v1/simulations/{simulation_id}/floors?time_step=1&page=2&page_size=1"),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(page1["pagination"]["total"], 4);
    assert_eq!(page1["pagination"]["total_pages"], 4);
    assert_eq!(page1["data"].as_array().unwrap().len(), 1);
    assert_eq!(page2["data"].as_array().unwrap().len(), 1);
    assert_ne!(page1["data"][0]["floor_id"], page2["data"][0]["floor_id"]);
    assert_eq!(page1["data"][0]["floor_number"], 0.0);
    assert_eq!(page2["data"][0]["floor_number"], 1.0);
    assert!(page1["time"].as_f64().unwrap() > 0.0);

    for uri in [
        format!("/api/v1/simulations/{simulation_id}/floors"),
        format!("/api/v1/simulations/{simulation_id}/floors?time_step=-1"),
        format!("/api/v1/simulations/{simulation_id}/floors?time_step=abc"),
        format!("/api/v1/simulations/{simulation_id}/floors?time_step=0&building_id=bad"),
        format!("/api/v1/simulations/{simulation_id}/floors?time_step=0&region_id=bad"),
        format!("/api/v1/simulations/{simulation_id}/floors?time_step=0&page=0"),
        format!("/api/v1/simulations/{simulation_id}/floors?time_step=0&page_size=501"),
    ] {
        let (status, _) = get(&app, &uri).await;
        assert_eq!(status, StatusCode::BAD_REQUEST, "uri: {uri}");
    }
    let (status, _) = get(
        &app,
        &format!("/api/v1/simulations/{simulation_id}/floors?time_step=99"),
    )
    .await;
    assert_eq!(status, StatusCode::NOT_FOUND);
    let (status, _) = get(
        &app,
        &format!(
            "/api/v1/simulations/{simulation_id}/floors?time_step=0&region_id={}",
            Uuid::new_v4()
        ),
    )
    .await;
    assert_eq!(status, StatusCode::NOT_FOUND);
    let (status, _) = get(
        &app,
        &format!(
            "/api/v1/simulations/{simulation_id}/floors?time_step=0&building_id={}",
            Uuid::new_v4()
        ),
    )
    .await;
    assert_eq!(status, StatusCode::NOT_FOUND);
    let (status, _) = get(
        &app,
        &format!("/api/v1/simulations/{}/floors?time_step=0", Uuid::new_v4()),
    )
    .await;
    assert_eq!(status, StatusCode::NOT_FOUND);

    // ---- Building floor-states: aggregate building risk uses I_b / N_b ----
    let (status, states_a) = get(
        &app,
        &format!(
            "/api/v1/simulations/{simulation_id}/buildings/{building_a}/floor-states?time_step=0"
        ),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(states_a["simulation_id"], json!(simulation_id));
    assert_eq!(states_a["time_step"], 0);
    assert_eq!(states_a["building_id"], json!(building_a));
    assert_eq!(states_a["region_id"], json!(region_id));
    assert_eq!(states_a["thresholds"]["source"], "project_default");
    assert_eq!(states_a["population"], 20.0);
    assert_eq!(states_a["susceptible"], 19.0);
    assert_eq!(states_a["infected"], 1.0);
    assert_eq!(states_a["recovered"], 0.0);
    assert!((states_a["infection_ratio"].as_f64().unwrap() - 0.05).abs() < 1e-12);
    // 1/20 = 0.05 is low, while floor 0 is medium (1/12); aggregate is not
    // an unweighted mean or floor-level maximum.
    assert_eq!(states_a["risk_level"], "low");
    assert_eq!(states_a["unclassified_reason"], Value::Null);
    assert_eq!(states_a["floor_count"], 3);
    let floors_a = states_a["data"].as_array().unwrap();
    assert_eq!(floors_a.len(), 3);
    assert_eq!(floors_a[0]["floor_id"], json!(ground_a));
    assert_eq!(floors_a[1]["floor_id"], json!(upper_a));
    assert_eq!(floors_a[2]["floor_id"], json!(zero_a));
    assert_eq!(floors_a[2]["risk_level"], "unclassified");

    // Step 1: aggregate equals sum of floors and conservation holds.
    let (status, states_a_step1) = get(
        &app,
        &format!(
            "/api/v1/simulations/{simulation_id}/buildings/{building_a}/floor-states?time_step=1"
        ),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    let floors_step1 = states_a_step1["data"].as_array().unwrap();
    let sum_s: f64 = floors_step1
        .iter()
        .map(|f| f["susceptible"].as_f64().unwrap())
        .sum();
    let sum_i: f64 = floors_step1
        .iter()
        .map(|f| f["infected"].as_f64().unwrap())
        .sum();
    let sum_r: f64 = floors_step1
        .iter()
        .map(|f| f["recovered"].as_f64().unwrap())
        .sum();
    let sum_n: f64 = floors_step1
        .iter()
        .map(|f| f["population"].as_f64().unwrap())
        .sum();
    assert!((sum_n - 20.0).abs() < 1e-12);
    assert!((sum_s - states_a_step1["susceptible"].as_f64().unwrap()).abs() < 1e-9);
    assert!((sum_i - states_a_step1["infected"].as_f64().unwrap()).abs() < 1e-9);
    assert!((sum_r - states_a_step1["recovered"].as_f64().unwrap()).abs() < 1e-9);
    let ratio = states_a_step1["infected"].as_f64().unwrap() / 20.0;
    let expected_level = if ratio <= 0.05 {
        "low"
    } else if ratio <= 0.15 {
        "medium"
    } else {
        "high"
    };
    assert_eq!(states_a_step1["risk_level"], expected_level);
    assert!((states_a_step1["infection_ratio"].as_f64().unwrap() - ratio).abs() < 1e-12);

    let (status, states_b) = get(
        &app,
        &format!(
            "/api/v1/simulations/{simulation_id}/buildings/{building_b}/floor-states?time_step=0"
        ),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(states_b["population"], 10.0);
    assert_eq!(states_b["risk_level"], "low");
    assert_eq!(states_b["floor_count"], 1);

    for uri in [
        format!("/api/v1/simulations/{simulation_id}/buildings/{building_a}/floor-states"),
        format!(
            "/api/v1/simulations/{simulation_id}/buildings/{building_a}/floor-states?time_step=-1"
        ),
        format!(
            "/api/v1/simulations/{simulation_id}/buildings/{building_a}/floor-states?time_step=abc"
        ),
    ] {
        let (status, _) = get(&app, &uri).await;
        assert_eq!(status, StatusCode::BAD_REQUEST, "uri: {uri}");
    }
    let (status, _) = get(
        &app,
        &format!(
            "/api/v1/simulations/{simulation_id}/buildings/{building_a}/floor-states?time_step=99"
        ),
    )
    .await;
    assert_eq!(status, StatusCode::NOT_FOUND);
    let (status, _) = get(
        &app,
        &format!(
            "/api/v1/simulations/{simulation_id}/buildings/{}/floor-states?time_step=0",
            Uuid::new_v4()
        ),
    )
    .await;
    assert_eq!(status, StatusCode::NOT_FOUND);
    // Existing building not part of the run has no floor state → 404.
    let (status, _) = get(
        &app,
        &format!(
            "/api/v1/simulations/{simulation_id}/buildings/{building_c}/floor-states?time_step=0"
        ),
    )
    .await;
    assert_eq!(status, StatusCode::NOT_FOUND);

    // ---- Risk threshold override from run config is honored ----
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/simulations/{simulation_id}/risk-classification"),
            Some(json!({"risk_low_max": 0.02, "risk_medium_max": 0.06})),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let (status, overridden) = get(
        &app,
        &format!("/api/v1/simulations/{simulation_id}/floors?time_step=0&building_id={building_a}"),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(overridden["thresholds"]["source"], "request_override");
    assert_eq!(overridden["thresholds"]["risk_low_max"], 0.02);
    assert_eq!(overridden["thresholds"]["risk_medium_max"], 0.06);
    assert_eq!(overridden["data"][0]["risk_level"], "high");
    assert_eq!(overridden["data"][1]["risk_level"], "low");
    let (status, states_a_overridden) = get(
        &app,
        &format!(
            "/api/v1/simulations/{simulation_id}/buildings/{building_a}/floor-states?time_step=0"
        ),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(
        states_a_overridden["thresholds"]["source"],
        "request_override"
    );
    assert_eq!(states_a_overridden["risk_level"], "medium");

    // ---- Building-mode and missing runs → 409 / 404 ----
    let building_sim: Uuid = sqlx::query_scalar(
        "INSERT INTO public.simulation_runs (request_id, request_payload, status, simulation_mode) VALUES ($1, '{}'::jsonb, 'completed', 'building') RETURNING id",
    )
    .bind(Uuid::new_v4())
    .fetch_one(&pool)
    .await
    .unwrap();
    for uri in [
        format!("/api/v1/simulations/{building_sim}/floors?time_step=0"),
        format!(
            "/api/v1/simulations/{building_sim}/buildings/{building_a}/floor-states?time_step=0"
        ),
    ] {
        let (status, body) = get(&app, &uri).await;
        assert_eq!(status, StatusCode::CONFLICT, "uri: {uri}");
        assert_eq!(body["error"], "simulation_not_floor_mode");
    }
    let (status, body) = get(
        &app,
        &format!("/api/v1/simulations/{}/floors?time_step=0", Uuid::new_v4()),
    )
    .await;
    assert_eq!(status, StatusCode::NOT_FOUND);
    assert_eq!(body["error"], "Not found");

    pool.close().await;
}

//! P3-02C integration tests for floor-mode initialization and floor SIR runs.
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
           VALUES ('FLOOR-SIR-REGION','Floor SIR Region','fixture',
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

async fn insert_floor(
    pool: &sqlx::PgPool,
    building_id: Uuid,
    floor_number: f64,
    kind: &str,
    label: &str,
) -> Uuid {
    sqlx::query_scalar(
        r#"INSERT INTO public.floors
           (building_id, floor_number, kind, label, source_type, source_reference)
           VALUES ($1, $2::DOUBLE PRECISION::NUMERIC, $3, $4, 'manual_entry', 'p3-02c-test')
           RETURNING id"#,
    )
    .bind(building_id)
    .bind(floor_number)
    .bind(kind)
    .bind(label)
    .fetch_one(pool)
    .await
    .expect("insert floor")
}

async fn insert_snapshot(
    pool: &sqlx::PgPool,
    floor_id: Uuid,
    version: i32,
    population: i32,
    status: &str,
) -> Uuid {
    sqlx::query_scalar(
        r#"INSERT INTO public.floor_population_snapshots
           (floor_id, version, population, verification_status, source_type, source_reference)
           VALUES ($1, $2, $3, $4, 'manual_entry', 'p3-02c-test')
           RETURNING id"#,
    )
    .bind(floor_id)
    .bind(version)
    .bind(population)
    .bind(status)
    .fetch_one(pool)
    .await
    .expect("insert snapshot")
}

async fn floor_with_population(
    pool: &sqlx::PgPool,
    building_id: Uuid,
    floor_number: f64,
    kind: &str,
    label: &str,
    population: i32,
) -> (Uuid, Uuid) {
    let floor_id = insert_floor(pool, building_id, floor_number, kind, label).await;
    let snapshot_id = insert_snapshot(pool, floor_id, 1, population, "verified").await;
    (floor_id, snapshot_id)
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

async fn run_count_for_request(pool: &sqlx::PgPool, request_id: Uuid) -> i64 {
    sqlx::query_scalar("SELECT COUNT(*) FROM public.simulation_runs WHERE request_id = $1")
        .bind(request_id)
        .fetch_one(pool)
        .await
        .unwrap()
}

async fn expect_floor_init_rejected(
    app: &axum::Router,
    pool: &sqlx::PgPool,
    payload: Value,
    fragment: &str,
) {
    let request_id = Uuid::parse_str(payload["request_id"].as_str().unwrap()).unwrap();
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            "/api/v1/simulations/initialize-floor",
            Some(payload),
        ))
        .await
        .unwrap();
    let status = response.status();
    let body = read_json(response).await;
    assert_eq!(
        status,
        StatusCode::BAD_REQUEST,
        "unexpected status/body: {body}"
    );
    let error = body["error"].as_str().unwrap_or("");
    assert!(
        error.contains(fragment),
        "expected error fragment {fragment:?}, got {body}"
    );
    assert_eq!(
        run_count_for_request(pool, request_id).await,
        0,
        "rejected initialize-floor must not leave a run row"
    );
}

fn floor_entry(floor_id: Uuid, infected: f64, recovered: Option<f64>) -> Value {
    match recovered {
        Some(recovered) => {
            json!({"floor_id": floor_id, "initial_infected": infected, "initial_recovered": recovered})
        }
        None => json!({"floor_id": floor_id, "initial_infected": infected}),
    }
}

fn valid_floor_init_payload(
    request_id: Uuid,
    building_a: Uuid,
    population_a: f64,
    ground_a: Uuid,
    upper_a: Uuid,
    building_b: Uuid,
    ground_b: Uuid,
) -> Value {
    json!({
        "request_id": request_id,
        "buildings": [
            {
                "building_id": building_a,
                "population": population_a,
                "floors": [
                    floor_entry(ground_a, 1.0, None),
                    floor_entry(upper_a, 0.0, Some(0.0))
                ]
            },
            {
                "building_id": building_b,
                "population": 10,
                "floors": [floor_entry(ground_b, 0.0, None)]
            }
        ]
    })
}

#[tokio::test]
async fn floor_mode_initialization_and_run_are_strict_isolated_and_conserved() {
    let (pool, region_id, _container) = setup_pool().await;
    let building_a = insert_building(&pool, region_id, "way/940000001", 940000001).await;
    let building_b = insert_building(&pool, region_id, "way/940000002", 940000002).await;
    let (ground_a, ground_a_snapshot) =
        floor_with_population(&pool, building_a, 0.0, "ground", "Ground", 12).await;
    let (upper_a, upper_a_snapshot) =
        floor_with_population(&pool, building_a, 1.0, "upper", "1", 8).await;
    let (ground_b, ground_b_snapshot) =
        floor_with_population(&pool, building_b, 0.0, "ground", "Ground", 10).await;
    let app = router(AppState::new(pool.clone()));

    // ---- Happy path initialize-floor + DB states + summary ----
    let request_id = Uuid::new_v4();
    let init_payload = valid_floor_init_payload(
        request_id, building_a, 20.0, ground_a, upper_a, building_b, ground_b,
    );
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            "/api/v1/simulations/initialize-floor",
            Some(init_payload.clone()),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let body = read_json(response).await;
    assert_eq!(body["status"], "initialized");
    assert_eq!(body["simulation_mode"], "floor");
    assert_eq!(body["population_source"], "manual");
    assert_eq!(body["idempotent_replay"], false);
    assert_eq!(body["buildings"].as_array().unwrap().len(), 2);
    let simulation_id = Uuid::parse_str(body["simulation_id"].as_str().unwrap()).unwrap();

    let buildings_resp = body["buildings"].as_array().unwrap();
    let building_ids: Vec<&str> = buildings_resp
        .iter()
        .map(|item| item["building_id"].as_str().unwrap())
        .collect();
    let mut sorted_building_ids = building_ids.clone();
    sorted_building_ids.sort();
    assert_eq!(building_ids, sorted_building_ids);

    let a_resp = buildings_resp
        .iter()
        .find(|item| item["building_id"] == json!(building_a))
        .unwrap();
    assert_eq!(a_resp["population"], 20.0);
    assert_eq!(a_resp["initial_s"], 19.0);
    assert_eq!(a_resp["initial_i"], 1.0);
    assert_eq!(a_resp["initial_r"], 0.0);
    let a_floors = a_resp["floors"].as_array().unwrap();
    assert_eq!(a_floors.len(), 2);
    assert_eq!(a_floors[0]["floor_id"], json!(ground_a));
    assert_eq!(a_floors[0]["floor_number"], 0.0);
    assert_eq!(a_floors[0]["kind"], "ground");
    assert_eq!(a_floors[0]["label"], "Ground");
    assert_eq!(a_floors[0]["population"], 12);
    assert_eq!(
        a_floors[0]["population_snapshot_id"],
        json!(ground_a_snapshot)
    );
    assert_eq!(a_floors[0]["population_version"], 1);
    assert_eq!(a_floors[0]["initial_s"], 11.0);
    assert_eq!(a_floors[0]["initial_i"], 1.0);
    assert_eq!(a_floors[0]["initial_r"], 0.0);
    assert_eq!(a_floors[1]["floor_id"], json!(upper_a));
    assert_eq!(
        a_floors[1]["population_snapshot_id"],
        json!(upper_a_snapshot)
    );
    assert_eq!(a_floors[1]["initial_s"], 8.0);
    assert_eq!(a_floors[1]["initial_i"], 0.0);
    assert_eq!(a_floors[1]["initial_r"], 0.0);

    let b_resp = buildings_resp
        .iter()
        .find(|item| item["building_id"] == json!(building_b))
        .unwrap();
    assert_eq!(b_resp["initial_s"], 10.0);
    assert_eq!(b_resp["initial_i"], 0.0);
    assert_eq!(b_resp["initial_r"], 0.0);
    assert_eq!(b_resp["floors"][0]["floor_id"], json!(ground_b));
    assert_eq!(
        b_resp["floors"][0]["population_snapshot_id"],
        json!(ground_b_snapshot)
    );

    let (mode, status, source): (String, String, String) = sqlx::query_as(
        "SELECT simulation_mode, status, population_source FROM public.simulation_runs WHERE id = $1",
    )
    .bind(simulation_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(mode, "floor");
    assert_eq!(status, "initialized");
    assert_eq!(source, "manual");
    let floor_states: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM public.simulation_floor_states WHERE simulation_id = $1",
    )
    .bind(simulation_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    let building_states: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM public.simulation_building_states WHERE simulation_id = $1",
    )
    .bind(simulation_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    let exclusions: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM public.simulation_building_exclusions WHERE simulation_id = $1",
    )
    .bind(simulation_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!((floor_states, building_states, exclusions), (3, 2, 0));
    let persisted_floors: Vec<(Uuid, i32, Uuid)> = sqlx::query_as(
        r#"SELECT fs.floor_id, fs.population, fs.population_snapshot_id
           FROM public.simulation_floor_states fs
           JOIN public.floors f ON f.id = fs.floor_id
           WHERE fs.simulation_id = $1 AND f.building_id = $2
           ORDER BY f.floor_number"#,
    )
    .bind(simulation_id)
    .bind(building_a)
    .fetch_all(&pool)
    .await
    .unwrap();
    assert_eq!(
        persisted_floors,
        vec![
            (ground_a, 12, ground_a_snapshot),
            (upper_a, 8, upper_a_snapshot)
        ]
    );

    let response = app
        .clone()
        .oneshot(request(
            Method::GET,
            &format!("/api/v1/simulations/{simulation_id}"),
            None,
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let summary = read_json(response).await;
    assert_eq!(summary["simulation_mode"], "floor");
    assert_eq!(summary["status"], "initialized");
    assert_eq!(summary["eligible_building_count"], 2);
    assert_eq!(summary["excluded_building_count"], 0);
    assert_eq!(summary["result_point_count"], 0);

    // ---- Idempotent replay and conflicting payload ----
    let replay = app
        .clone()
        .oneshot(request(
            Method::POST,
            "/api/v1/simulations/initialize-floor",
            Some(init_payload.clone()),
        ))
        .await
        .unwrap();
    assert_eq!(replay.status(), StatusCode::OK);
    let replay_body = read_json(replay).await;
    assert_eq!(replay_body["simulation_id"], json!(simulation_id));
    assert_eq!(replay_body["idempotent_replay"], true);
    assert_eq!(replay_body["buildings"], body["buildings"]);
    assert_eq!(run_count_for_request(&pool, request_id).await, 1);

    let mut conflicting = init_payload.clone();
    conflicting["buildings"][0]["floors"][0]["initial_infected"] = json!(2.0);
    let conflict = app
        .clone()
        .oneshot(request(
            Method::POST,
            "/api/v1/simulations/initialize-floor",
            Some(conflicting),
        ))
        .await
        .unwrap();
    assert_eq!(conflict.status(), StatusCode::CONFLICT);
    assert_eq!(run_count_for_request(&pool, request_id).await, 1);

    // ---- Happy path floor-mode run ----
    let run_payload = json!({
        "radius_m": 100.0,
        "beta": 0.4,
        "gamma": 0.1,
        "dt": 0.1,
        "steps": 5
    });
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/simulations/{simulation_id}/run"),
            Some(run_payload.clone()),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let run_body = read_json(response).await;
    assert_eq!(run_body["status"], "completed");
    assert_eq!(run_body["building_count"], 2);
    assert_eq!(run_body["point_count"], 12);
    assert_eq!(run_body["time_step_count"], 6);
    assert_eq!(run_body["excluded_invalid_geometry_count"], 0);
    assert_eq!(run_body["idempotent_replay"], false);

    let floor_result_count: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM public.simulation_floor_results WHERE simulation_id = $1",
    )
    .bind(simulation_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    let building_result_count: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM public.simulation_building_results WHERE simulation_id = $1",
    )
    .bind(simulation_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(floor_result_count, 18);
    assert_eq!(building_result_count, 12);
    let (stored_status, stored_config): (String, Option<Value>) = sqlx::query_as(
        "SELECT status, simulation_config FROM public.simulation_runs WHERE id = $1",
    )
    .bind(simulation_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(stored_status, "completed");
    assert_eq!(stored_config, Some(run_payload.clone()));

    let bad_floor_states: i64 = sqlx::query_scalar(
        r#"SELECT COUNT(*) FROM public.simulation_floor_results r
           JOIN public.simulation_floor_states s
             ON s.simulation_id = r.simulation_id AND s.floor_id = r.floor_id
           WHERE r.simulation_id = $1 AND (
             r.susceptible < 0 OR r.infected < 0 OR r.recovered < 0
             OR abs((r.susceptible + r.infected + r.recovered) - s.population) > 1e-9 + 1e-9 * s.population
           )"#,
    )
    .bind(simulation_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(bad_floor_states, 0);
    let bad_building_states: i64 = sqlx::query_scalar(
        r#"SELECT COUNT(*) FROM public.simulation_building_results r
           JOIN public.simulation_building_states s
             ON s.simulation_id = r.simulation_id AND s.building_id = r.building_id
           WHERE r.simulation_id = $1 AND (
             r.susceptible < 0 OR r.infected < 0 OR r.recovered < 0
             OR abs((r.susceptible + r.infected + r.recovered) - s.population) > 1e-9 + 1e-9 * s.population
           )"#,
    )
    .bind(simulation_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(bad_building_states, 0);
    let aggregate_mismatches: i64 = sqlx::query_scalar(
        r#"SELECT COUNT(*)::BIGINT FROM (
             SELECT br.building_id, br.time_step
             FROM public.simulation_building_results br
             JOIN public.simulation_floor_states fs ON fs.simulation_id = br.simulation_id
             JOIN public.floors f ON f.id = fs.floor_id AND f.building_id = br.building_id
             JOIN public.simulation_floor_results fr
               ON fr.simulation_id = fs.simulation_id
              AND fr.floor_id = fs.floor_id
              AND fr.time_step = br.time_step
             WHERE br.simulation_id = $1
             GROUP BY br.building_id, br.time_step, br.susceptible, br.infected, br.recovered
             HAVING abs(SUM(fr.susceptible) - br.susceptible) > 1e-9
                 OR abs(SUM(fr.infected) - br.infected) > 1e-9
                 OR abs(SUM(fr.recovered) - br.recovered) > 1e-9
           ) mismatches"#,
    )
    .bind(simulation_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(aggregate_mismatches, 0);

    // Unseeded floor and building stay inert.
    let upper_infected: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM public.simulation_floor_results WHERE simulation_id = $1 AND floor_id = $2 AND (infected <> 0 OR recovered <> 0)",
    )
    .bind(simulation_id)
    .bind(upper_a)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(upper_infected, 0);
    let building_b_infected: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM public.simulation_building_results WHERE simulation_id = $1 AND building_id = $2 AND (infected <> 0 OR recovered <> 0)",
    )
    .bind(simulation_id)
    .bind(building_b)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(building_b_infected, 0);
    let (step0_s, step0_i, step0_r): (f64, f64, f64) = sqlx::query_as(
        "SELECT susceptible, infected, recovered FROM public.simulation_building_results WHERE simulation_id = $1 AND building_id = $2 AND time_step = 0",
    )
    .bind(simulation_id)
    .bind(building_a)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert!((step0_s - 19.0).abs() < 1e-12);
    assert!((step0_i - 1.0).abs() < 1e-12);
    assert_eq!(step0_r, 0.0);
    let step1: (f64, f64) = sqlx::query_as(
        "SELECT infected, recovered FROM public.simulation_floor_results WHERE simulation_id = $1 AND floor_id = $2 AND time_step = 1",
    )
    .bind(simulation_id)
    .bind(ground_a)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert!(step1.0 > 1.0);
    assert!(step1.1 > 0.0);

    // Existing building-level read APIs work on floor-mode aggregates.
    let response = app
        .clone()
        .oneshot(request(
            Method::GET,
            &format!("/api/v1/simulations/{simulation_id}/results?time_step=1"),
            None,
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let results = read_json(response).await;
    assert_eq!(results["pagination"]["total"], 2);
    assert_eq!(results["data"].as_array().unwrap().len(), 2);
    let response = app
        .clone()
        .oneshot(request(
            Method::GET,
            &format!("/api/v1/simulations/{simulation_id}/aggregate?time_step=1"),
            None,
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let aggregate = read_json(response).await;
    assert_eq!(aggregate["building_count"], 2);
    assert!((aggregate["population"].as_f64().unwrap() - 30.0).abs() < 1e-12);
    let response = app
        .clone()
        .oneshot(request(
            Method::GET,
            &format!("/api/v1/simulations/{simulation_id}/risk-results?time_step=1"),
            None,
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let risk = read_json(response).await;
    assert_eq!(risk["pagination"]["total"], 2);
    assert_eq!(risk["data"].as_array().unwrap().len(), 2);
    let response = app
        .clone()
        .oneshot(request(
            Method::GET,
            &format!("/api/v1/simulations/{simulation_id}/hotspots?time_step=1"),
            None,
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let hotspots = read_json(response).await;
    assert!(hotspots["hotspots"].is_array());

    // Run replay and conflict.
    let run_replay = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/simulations/{simulation_id}/run"),
            Some(run_payload.clone()),
        ))
        .await
        .unwrap();
    assert_eq!(run_replay.status(), StatusCode::OK);
    let replay_body = read_json(run_replay).await;
    assert_eq!(replay_body["idempotent_replay"], true);
    assert_eq!(replay_body["point_count"], 12);
    let floor_result_count_after_replay: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM public.simulation_floor_results WHERE simulation_id = $1",
    )
    .bind(simulation_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(floor_result_count_after_replay, 18);
    let mut changed_run = run_payload.clone();
    changed_run["beta"] = json!(0.5);
    let run_conflict = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/simulations/{simulation_id}/run"),
            Some(changed_run),
        ))
        .await
        .unwrap();
    assert_eq!(run_conflict.status(), StatusCode::CONFLICT);

    // ---- radius_m has no effect in floor mode (no coupling) ----
    let second_request_id = Uuid::new_v4();
    let second_init = valid_floor_init_payload(
        second_request_id,
        building_a,
        20.0,
        ground_a,
        upper_a,
        building_b,
        ground_b,
    );
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            "/api/v1/simulations/initialize-floor",
            Some(second_init),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let second_sim =
        Uuid::parse_str(read_json(response).await["simulation_id"].as_str().unwrap()).unwrap();
    let second_run_payload = json!({
        "radius_m": 5000.0,
        "beta": 0.4,
        "gamma": 0.1,
        "dt": 0.1,
        "steps": 5
    });
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/simulations/{second_sim}/run"),
            Some(second_run_payload),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let building_diff: i64 = sqlx::query_scalar(
        r#"SELECT COUNT(*) FROM public.simulation_building_results a
           JOIN public.simulation_building_results b
             ON b.simulation_id = $2 AND b.building_id = a.building_id AND b.time_step = a.time_step
           WHERE a.simulation_id = $1 AND (
             abs(a.susceptible - b.susceptible) > 1e-12
             OR abs(a.infected - b.infected) > 1e-12
             OR abs(a.recovered - b.recovered) > 1e-12
           )"#,
    )
    .bind(simulation_id)
    .bind(second_sim)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(building_diff, 0);
    let floor_diff: i64 = sqlx::query_scalar(
        r#"SELECT COUNT(*) FROM public.simulation_floor_results a
           JOIN public.simulation_floor_results b
             ON b.simulation_id = $2 AND b.floor_id = a.floor_id AND b.time_step = a.time_step
           WHERE a.simulation_id = $1 AND (
             abs(a.susceptible - b.susceptible) > 1e-12
             OR abs(a.infected - b.infected) > 1e-12
             OR abs(a.recovered - b.recovered) > 1e-12
           )"#,
    )
    .bind(simulation_id)
    .bind(second_sim)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(floor_diff, 0);

    // ---- Strict initialize-floor validation matrix ----
    let building_without_floor =
        insert_building(&pool, region_id, "way/940000003", 940000003).await;
    let building_unverified = insert_building(&pool, region_id, "way/940000004", 940000004).await;
    let unverified_floor = insert_floor(&pool, building_unverified, 0.0, "ground", "Ground").await;
    insert_snapshot(&pool, unverified_floor, 1, 5, "unverified").await;
    let building_rejected = insert_building(&pool, region_id, "way/940000005", 940000005).await;
    let rejected_floor = insert_floor(&pool, building_rejected, 0.0, "ground", "Ground").await;
    insert_snapshot(&pool, rejected_floor, 1, 5, "rejected").await;
    let building_no_snapshot = insert_building(&pool, region_id, "way/940000006", 940000006).await;
    let no_snapshot_floor =
        insert_floor(&pool, building_no_snapshot, 0.0, "ground", "Ground").await;
    let building_superseded = insert_building(&pool, region_id, "way/940000007", 940000007).await;
    let superseded_floor = insert_floor(&pool, building_superseded, 0.0, "ground", "Ground").await;
    insert_snapshot(&pool, superseded_floor, 1, 5, "verified").await;
    insert_snapshot(&pool, superseded_floor, 2, 5, "unverified").await;

    let base_building_a = |request_id: Uuid, floors: Value, population: f64| {
        json!({
            "request_id": request_id,
            "buildings": [{"building_id": building_a, "population": population, "floors": floors}]
        })
    };
    let rejection_cases = vec![
        (
            base_building_a(
                Uuid::new_v4(),
                json!([floor_entry(ground_a, 1.0, None)]),
                20.0,
            ),
            "missing floor declaration",
        ),
        (
            base_building_a(
                Uuid::new_v4(),
                json!([
                    floor_entry(ground_a, 1.0, None),
                    floor_entry(upper_a, 0.0, None),
                    floor_entry(ground_b, 0.0, None)
                ]),
                20.0,
            ),
            "does not belong to building",
        ),
        (
            base_building_a(
                Uuid::new_v4(),
                json!([
                    floor_entry(ground_a, 1.0, None),
                    floor_entry(upper_a, 0.0, None),
                    floor_entry(Uuid::new_v4(), 0.0, None)
                ]),
                20.0,
            ),
            "does not belong to building",
        ),
        (
            json!({
                "request_id": Uuid::new_v4(),
                "buildings": [{
                    "building_id": building_a,
                    "population": 20,
                    "initial_infected": 1.0,
                    "floors": [
                        {"floor_id": ground_a},
                        floor_entry(upper_a, 0.0, None)
                    ]
                }]
            }),
            "invalid JSON request body",
        ),
        (
            json!({
                "request_id": Uuid::new_v4(),
                "buildings": [{
                    "building_id": building_a,
                    "population": 20,
                    "floors": [
                        {"floor_id": ground_a, "initial_infected": 1.0, "initial_s": 11.0},
                        floor_entry(upper_a, 0.0, None)
                    ]
                }]
            }),
            "invalid JSON request body",
        ),
        (
            json!({
                "request_id": Uuid::new_v4(),
                "buildings": [{
                    "building_id": building_a,
                    "population": 20,
                    "initial_infected": 1.0,
                    "floors": [
                        floor_entry(ground_a, 1.0, None),
                        floor_entry(upper_a, 0.0, None)
                    ]
                }]
            }),
            "invalid JSON request body",
        ),
        (
            base_building_a(
                Uuid::new_v4(),
                json!([
                    floor_entry(ground_a, 10.0, Some(3.0)),
                    floor_entry(upper_a, 0.0, None)
                ]),
                20.0,
            ),
            "must not exceed floor population",
        ),
        (
            base_building_a(
                Uuid::new_v4(),
                json!([
                    floor_entry(ground_a, -1.0, None),
                    floor_entry(upper_a, 0.0, None)
                ]),
                20.0,
            ),
            "initial_infected must be finite and non-negative",
        ),
        (
            base_building_a(
                Uuid::new_v4(),
                json!([
                    floor_entry(ground_a, 1.0, None),
                    floor_entry(upper_a, 0.0, None)
                ]),
                21.0,
            ),
            "floor_population_mismatch",
        ),
        (
            base_building_a(
                Uuid::new_v4(),
                json!([
                    floor_entry(ground_a, 1.0, None),
                    floor_entry(upper_a, 0.0, None)
                ]),
                20.5,
            ),
            "positive whole number",
        ),
        (
            json!({
                "request_id": Uuid::new_v4(),
                "buildings": [{
                    "building_id": building_unverified,
                    "population": 5,
                    "floors": [floor_entry(unverified_floor, 1.0, None)]
                }]
            }),
            "unverified_floor_data",
        ),
        (
            json!({
                "request_id": Uuid::new_v4(),
                "buildings": [{
                    "building_id": building_rejected,
                    "population": 5,
                    "floors": [floor_entry(rejected_floor, 1.0, None)]
                }]
            }),
            "rejected_floor_data",
        ),
        (
            json!({
                "request_id": Uuid::new_v4(),
                "buildings": [{
                    "building_id": building_no_snapshot,
                    "population": 5,
                    "floors": [floor_entry(no_snapshot_floor, 1.0, None)]
                }]
            }),
            "incomplete_floor_data",
        ),
        (
            json!({
                "request_id": Uuid::new_v4(),
                "buildings": [{
                    "building_id": building_superseded,
                    "population": 5,
                    "floors": [floor_entry(superseded_floor, 1.0, None)]
                }]
            }),
            "unverified_floor_data",
        ),
        (
            json!({
                "request_id": Uuid::new_v4(),
                "buildings": [{
                    "building_id": building_without_floor,
                    "population": 5,
                    "floors": []
                }]
            }),
            "must declare at least one floor",
        ),
        (
            json!({
                "request_id": Uuid::new_v4(),
                "buildings": [{
                    "building_id": building_without_floor,
                    "population": 1,
                    "floors": [floor_entry(Uuid::new_v4(), 0.0, None)]
                }]
            }),
            "missing_floor_data",
        ),
        (
            json!({
                "request_id": Uuid::new_v4(),
                "buildings": (0..=500)
                    .map(|index| json!({
                        "building_id": Uuid::from_u128(9000 + index),
                        "population": 1,
                        "floors": [{"floor_id": Uuid::from_u128(10_000 + index), "initial_infected": 0.0}]
                    }))
                    .collect::<Vec<_>>()
            }),
            "at most 500 buildings",
        ),
        (
            json!({
                "request_id": Uuid::new_v4(),
                "buildings": [{
                    "building_id": building_a,
                    "population": 20,
                    "floors": (0..=1000)
                        .map(|index| json!({"floor_id": Uuid::from_u128(20_000 + index), "initial_infected": 0.0}))
                        .collect::<Vec<_>>()
                }]
            }),
            "at most 1000 floors",
        ),
        (
            json!({
                "request_id": Uuid::new_v4(),
                "buildings": [{
                    "building_id": Uuid::new_v4(),
                    "population": 5,
                    "floors": [floor_entry(Uuid::new_v4(), 0.0, None)]
                }]
            }),
            "do not exist",
        ),
        (
            json!({
                "request_id": Uuid::new_v4(),
                "buildings": [
                    {"building_id": building_a, "population": 20, "floors": [floor_entry(ground_a, 1.0, None), floor_entry(upper_a, 0.0, None)]},
                    {"building_id": building_a, "population": 20, "floors": [floor_entry(ground_a, 1.0, None), floor_entry(upper_a, 0.0, None)]}
                ]
            }),
            "duplicate building_id",
        ),
        (
            base_building_a(
                Uuid::new_v4(),
                json!([
                    floor_entry(ground_a, 1.0, None),
                    floor_entry(ground_a, 0.0, None)
                ]),
                20.0,
            ),
            "duplicate floor_id",
        ),
        (
            json!({"request_id": Uuid::new_v4(), "buildings": []}),
            "at least one item",
        ),
    ];
    for (payload, fragment) in rejection_cases {
        expect_floor_init_rejected(&app, &pool, payload, fragment).await;
    }

    // ---- Floor-mode run consistency and limit checks ----
    let break_request_id = Uuid::new_v4();
    let break_init = valid_floor_init_payload(
        break_request_id,
        building_a,
        20.0,
        ground_a,
        upper_a,
        building_b,
        ground_b,
    );
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            "/api/v1/simulations/initialize-floor",
            Some(break_init),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let broken_sim =
        Uuid::parse_str(read_json(response).await["simulation_id"].as_str().unwrap()).unwrap();
    sqlx::query(
        "DELETE FROM public.simulation_floor_states WHERE simulation_id = $1 AND floor_id = $2",
    )
    .bind(broken_sim)
    .bind(ground_b)
    .execute(&pool)
    .await
    .unwrap();
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/simulations/{broken_sim}/run"),
            Some(json!({"radius_m": 100.0, "beta": 0.4, "gamma": 0.1, "dt": 0.1, "steps": 1})),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CONFLICT);
    assert!(read_json(response).await["error"]
        .as_str()
        .unwrap()
        .contains("inconsistent"));
    let broken_results: i64 = sqlx::query_scalar(
        "SELECT (SELECT COUNT(*) FROM public.simulation_floor_results WHERE simulation_id = $1) + (SELECT COUNT(*) FROM public.simulation_building_results WHERE simulation_id = $1)",
    )
    .bind(broken_sim)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(broken_results, 0);

    let limit_request_id = Uuid::new_v4();
    let limit_init = valid_floor_init_payload(
        limit_request_id,
        building_a,
        20.0,
        ground_a,
        upper_a,
        building_b,
        ground_b,
    );
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            "/api/v1/simulations/initialize-floor",
            Some(limit_init),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let limit_sim =
        Uuid::parse_str(read_json(response).await["simulation_id"].as_str().unwrap()).unwrap();
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/simulations/{limit_sim}/run"),
            Some(json!({"radius_m": 0.0, "beta": 0.4, "gamma": 0.1, "dt": 0.1, "steps": 1})),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);
    assert!(read_json(response).await["error"]
        .as_str()
        .unwrap()
        .contains("radius_m"));
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/simulations/{limit_sim}/run"),
            Some(json!({"radius_m": 5000.1, "beta": 0.4, "gamma": 0.1, "dt": 0.1, "steps": 1})),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);
    assert!(read_json(response).await["error"]
        .as_str()
        .unwrap()
        .contains("radius_m"));
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/simulations/{limit_sim}/run"),
            Some(json!({"radius_m": 100.0, "beta": 0.4, "gamma": 0.1, "dt": 0.1, "steps": 50_001})),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);
    assert!(read_json(response).await["error"]
        .as_str()
        .unwrap()
        .contains("exceed the configured maximum"));
    let limit_results: i64 = sqlx::query_scalar(
        "SELECT (SELECT COUNT(*) FROM public.simulation_floor_results WHERE simulation_id = $1) + (SELECT COUNT(*) FROM public.simulation_building_results WHERE simulation_id = $1)",
    )
    .bind(limit_sim)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(limit_results, 0);
    let limit_status: String =
        sqlx::query_scalar("SELECT status FROM public.simulation_runs WHERE id = $1")
            .bind(limit_sim)
            .fetch_one(&pool)
            .await
            .unwrap();
    assert_eq!(limit_status, "initialized");

    // ---- Building-level path regression for a building without floor data ----
    let plain_building = insert_building(&pool, region_id, "way/940000008", 940000008).await;
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            "/api/v1/simulations/initialize",
            Some(json!({
                "request_id": Uuid::new_v4(),
                "buildings": [{
                    "building_id": plain_building,
                    "population": 30.0,
                    "initial_infected": 1.0
                }]
            })),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let building_sim =
        Uuid::parse_str(read_json(response).await["simulation_id"].as_str().unwrap()).unwrap();
    let response = app
        .clone()
        .oneshot(request(
            Method::POST,
            &format!("/api/v1/simulations/{building_sim}/run"),
            Some(json!({"radius_m": 100.0, "beta": 0.3, "gamma": 0.1, "dt": 0.1, "steps": 2})),
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CREATED);
    let body = read_json(response).await;
    assert_eq!(body["building_count"], 1);
    assert_eq!(body["point_count"], 3);
    let response = app
        .oneshot(request(
            Method::GET,
            &format!("/api/v1/simulations/{building_sim}"),
            None,
        ))
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    assert_eq!(read_json(response).await["simulation_mode"], "building");
    let plain_building_results: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM public.simulation_building_results WHERE simulation_id = $1",
    )
    .bind(building_sim)
    .fetch_one(&pool)
    .await
    .unwrap();
    let plain_floor_results: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM public.simulation_floor_results WHERE simulation_id = $1",
    )
    .bind(building_sim)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(plain_building_results, 3);
    assert_eq!(plain_floor_results, 0);

    pool.close().await;
}

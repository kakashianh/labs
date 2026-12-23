//! P3-02F acceptance tests for floor mode and the building-level fallback.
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
           VALUES ('FLOOR-ACCEPTANCE-REGION','Floor Acceptance Region','fixture',
           ST_GeomFromText('MULTIPOLYGON(((107 11,108 11,108 12,107 12,107 11)))',4326))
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
           ST_GeomFromText('MULTIPOLYGON(((107.1 11.1,107.2 11.1,107.2 11.2,107.1 11.2,107.1 11.1)))',4326))
           RETURNING id"#,
    )
    .bind(external_id)
    .bind(osm_way_id)
    .bind(region_id)
    .fetch_one(pool)
    .await
    .expect("insert building")
}

async fn insert_floor_with_snapshot(
    pool: &sqlx::PgPool,
    building_id: Uuid,
    floor_number: f64,
    kind: &str,
    label: &str,
    population: i32,
    verification_status: &str,
) -> Uuid {
    let floor_id: Uuid = sqlx::query_scalar(
        r#"INSERT INTO public.floors
           (building_id, floor_number, kind, label, source_type, source_reference)
           VALUES ($1, $2::DOUBLE PRECISION::NUMERIC, $3, $4, 'manual_entry', 'p3-02f-test')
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
           VALUES ($1, 1, $2, $3, 'manual_entry', 'p3-02f-test')"#,
    )
    .bind(floor_id)
    .bind(population)
    .bind(verification_status)
    .execute(pool)
    .await
    .expect("insert snapshot");
    floor_id
}

async fn floor_with_population(
    pool: &sqlx::PgPool,
    building_id: Uuid,
    floor_number: f64,
    kind: &str,
    label: &str,
    population: i32,
) -> Uuid {
    insert_floor_with_snapshot(
        pool,
        building_id,
        floor_number,
        kind,
        label,
        population,
        "verified",
    )
    .await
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

async fn call(
    app: &axum::Router,
    method: Method,
    uri: &str,
    payload: Option<Value>,
) -> (StatusCode, Value) {
    let response = app
        .clone()
        .oneshot(request(method, uri, payload))
        .await
        .unwrap();
    let status = response.status();
    (status, read_json(response).await)
}

async fn get(app: &axum::Router, uri: &str) -> (StatusCode, Value) {
    call(app, Method::GET, uri, None).await
}

async fn post(app: &axum::Router, uri: &str, payload: Value) -> (StatusCode, Value) {
    call(app, Method::POST, uri, Some(payload)).await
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
    let (status, body) = post(app, "/api/v1/simulations/initialize-floor", payload).await;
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

fn floor_entry(floor_id: Uuid, infected: f64) -> Value {
    json!({"floor_id": floor_id, "initial_infected": infected})
}

#[tokio::test]
async fn floor_mode_and_building_fallback_acceptance() {
    let (pool, region_id, _container) = setup_pool().await;
    let building_a = insert_building(&pool, region_id, "way/960000001", 960000001).await;
    let building_mismatch = insert_building(&pool, region_id, "way/960000002", 960000002).await;
    let building_missing = insert_building(&pool, region_id, "way/960000003", 960000003).await;
    let building_unverified = insert_building(&pool, region_id, "way/960000004", 960000004).await;
    let building_plain = insert_building(&pool, region_id, "way/960000005", 960000005).await;

    let ground_a = floor_with_population(&pool, building_a, 0.0, "ground", "Ground", 90).await;
    let upper_a = floor_with_population(&pool, building_a, 1.0, "upper", "1", 10).await;
    let zero_a = floor_with_population(&pool, building_a, 2.0, "upper", "2", 0).await;

    let ground_mismatch =
        floor_with_population(&pool, building_mismatch, 0.0, "ground", "Ground", 12).await;
    let upper_mismatch =
        floor_with_population(&pool, building_mismatch, 1.0, "upper", "1", 8).await;

    let unverified_floor = insert_floor_with_snapshot(
        &pool,
        building_unverified,
        0.0,
        "ground",
        "Ground",
        5,
        "unverified",
    )
    .await;

    let app = router(AppState::new(pool.clone()));

    // ---- 1. Reject floor mode when floor data is missing or inconsistent ----
    let rejection_cases = vec![
        (
            json!({
                "request_id": Uuid::new_v4(),
                "buildings": [{
                    "building_id": building_missing,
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
                    "building_id": building_missing,
                    "population": 5,
                    "floors": [floor_entry(Uuid::new_v4(), 0.0)]
                }]
            }),
            "missing_floor_data",
        ),
        (
            json!({
                "request_id": Uuid::new_v4(),
                "buildings": [{
                    "building_id": building_mismatch,
                    "population": 20,
                    "floors": [floor_entry(ground_mismatch, 1.0)]
                }]
            }),
            "missing floor declaration",
        ),
        (
            json!({
                "request_id": Uuid::new_v4(),
                "buildings": [{
                    "building_id": building_mismatch,
                    "population": 21,
                    "floors": [
                        floor_entry(ground_mismatch, 1.0),
                        floor_entry(upper_mismatch, 0.0)
                    ]
                }]
            }),
            "floor_population_mismatch",
        ),
        (
            json!({
                "request_id": Uuid::new_v4(),
                "buildings": [{
                    "building_id": building_unverified,
                    "population": 5,
                    "floors": [floor_entry(unverified_floor, 0.0)]
                }]
            }),
            "unverified_floor_data",
        ),
    ];
    for (payload, fragment) in rejection_cases {
        expect_floor_init_rejected(&app, &pool, payload, fragment).await;
    }

    // ---- 2. Floor population sum must exactly match building population ----
    let init_payload = |request_id: Uuid| {
        json!({
            "request_id": request_id,
            "buildings": [{
                "building_id": building_a,
                "population": 100,
                "floors": [
                    floor_entry(ground_a, 1.0),
                    floor_entry(upper_a, 2.0),
                    floor_entry(zero_a, 0.0)
                ]
            }]
        })
    };
    let first_init = init_payload(Uuid::new_v4());
    let (status, first_body) = post(
        &app,
        "/api/v1/simulations/initialize-floor",
        first_init.clone(),
    )
    .await;
    assert_eq!(status, StatusCode::CREATED, "body: {first_body}");
    assert_eq!(first_body["simulation_mode"], "floor");
    let simulation_id = Uuid::parse_str(first_body["simulation_id"].as_str().unwrap()).unwrap();
    let (sum_states, sum_building): (i64, f64) = sqlx::query_as(
        r#"SELECT
             (SELECT COALESCE(SUM(population), 0)::BIGINT
              FROM public.simulation_floor_states WHERE simulation_id = $1),
             (SELECT COALESCE(SUM(population), 0)::DOUBLE PRECISION
              FROM public.simulation_building_states WHERE simulation_id = $1)"#,
    )
    .bind(simulation_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(sum_states, 100);
    assert!((sum_building - 100.0).abs() < 1e-12);

    // ---- 3. Floor SIR invariants: per floor, aggregate building, zero floor ----
    let run_payload = json!({
        "radius_m": 100.0,
        "beta": 0.4,
        "gamma": 0.1,
        "dt": 0.1,
        "steps": 4
    });
    let (status, run_body) = post(
        &app,
        &format!("/api/v1/simulations/{simulation_id}/run"),
        run_payload.clone(),
    )
    .await;
    assert_eq!(status, StatusCode::CREATED, "body: {run_body}");
    assert_eq!(run_body["status"], "completed");
    assert_eq!(run_body["building_count"], 1);
    assert_eq!(run_body["time_step_count"], 5);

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
    assert_eq!(floor_result_count, 15);
    assert_eq!(building_result_count, 5);

    let bad_floor_rows: i64 = sqlx::query_scalar(
        r#"SELECT COUNT(*) FROM public.simulation_floor_results r
           JOIN public.simulation_floor_states s
             ON s.simulation_id = r.simulation_id AND s.floor_id = r.floor_id
           WHERE r.simulation_id = $1 AND (
             r.susceptible < 0 OR r.infected < 0 OR r.recovered < 0
             OR abs((r.susceptible + r.infected + r.recovered) - s.population)
                > 1e-9 + 1e-9 * s.population
           )"#,
    )
    .bind(simulation_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    let bad_building_rows: i64 = sqlx::query_scalar(
        r#"SELECT COUNT(*) FROM public.simulation_building_results r
           JOIN public.simulation_building_states s
             ON s.simulation_id = r.simulation_id AND s.building_id = r.building_id
           WHERE r.simulation_id = $1 AND (
             r.susceptible < 0 OR r.infected < 0 OR r.recovered < 0
             OR abs((r.susceptible + r.infected + r.recovered) - s.population)
                > 1e-9 + 1e-9 * s.population
           )"#,
    )
    .bind(simulation_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(bad_floor_rows, 0);
    assert_eq!(bad_building_rows, 0);

    let aggregate_mismatches: i64 = sqlx::query_scalar(
        r#"WITH floor_sums AS (
             SELECT f.building_id, fr.time_step,
                    SUM(fr.susceptible) AS sum_s,
                    SUM(fr.infected) AS sum_i,
                    SUM(fr.recovered) AS sum_r,
                    COUNT(*) AS floor_rows
             FROM public.simulation_floor_results fr
             JOIN public.simulation_floor_states fs
               ON fs.simulation_id = fr.simulation_id AND fs.floor_id = fr.floor_id
             JOIN public.floors f ON f.id = fs.floor_id
             WHERE fr.simulation_id = $1
             GROUP BY f.building_id, fr.time_step
           )
           SELECT COUNT(*) FROM public.simulation_building_results br
           JOIN floor_sums fs
             ON fs.building_id = br.building_id AND fs.time_step = br.time_step
           WHERE br.simulation_id = $1 AND (
             fs.floor_rows <> 3
             OR abs(br.susceptible - fs.sum_s) > 1e-9
             OR abs(br.infected - fs.sum_i) > 1e-9
             OR abs(br.recovered - fs.sum_r) > 1e-9
           )"#,
    )
    .bind(simulation_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(aggregate_mismatches, 0);
    let aggregate_sum_rows: i64 = sqlx::query_scalar(
        r#"SELECT COUNT(*)::BIGINT FROM (
             SELECT f.building_id, fr.time_step
             FROM public.simulation_floor_results fr
             JOIN public.simulation_floor_states fs
               ON fs.simulation_id = fr.simulation_id AND fs.floor_id = fr.floor_id
             JOIN public.floors f ON f.id = fs.floor_id
             WHERE fr.simulation_id = $1
             GROUP BY f.building_id, fr.time_step
           ) sums"#,
    )
    .bind(simulation_id)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(aggregate_sum_rows, 5);

    let zero_floor_movement: i64 = sqlx::query_scalar(
        r#"SELECT COUNT(*) FROM public.simulation_floor_results
           WHERE simulation_id = $1 AND floor_id = $2
             AND (susceptible <> 0 OR infected <> 0 OR recovered <> 0)"#,
    )
    .bind(simulation_id)
    .bind(zero_a)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(zero_floor_movement, 0);
    let ground_step1_infected: f64 = sqlx::query_scalar(
        "SELECT infected FROM public.simulation_floor_results WHERE simulation_id = $1 AND floor_id = $2 AND time_step = 1",
    )
    .bind(simulation_id)
    .bind(ground_a)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert!(ground_step1_infected > 1.0);

    // ---- 4. Deterministic time-step behavior with the same input/config ----
    let second_init = init_payload(Uuid::new_v4());
    let (status, second_body) = post(
        &app,
        "/api/v1/simulations/initialize-floor",
        second_init.clone(),
    )
    .await;
    assert_eq!(status, StatusCode::CREATED, "body: {second_body}");
    let second_sim = Uuid::parse_str(second_body["simulation_id"].as_str().unwrap()).unwrap();
    let (status, second_run) = post(
        &app,
        &format!("/api/v1/simulations/{second_sim}/run"),
        run_payload,
    )
    .await;
    assert_eq!(status, StatusCode::CREATED, "body: {second_run}");

    let floor_match_count: i64 = sqlx::query_scalar(
        r#"SELECT COUNT(*) FROM public.simulation_floor_results a
           JOIN public.simulation_floor_results b
             ON b.simulation_id = $2 AND b.floor_id = a.floor_id AND b.time_step = a.time_step
           WHERE a.simulation_id = $1
             AND a.time = b.time
             AND a.susceptible = b.susceptible
             AND a.infected = b.infected
             AND a.recovered = b.recovered"#,
    )
    .bind(simulation_id)
    .bind(second_sim)
    .fetch_one(&pool)
    .await
    .unwrap();
    let building_match_count: i64 = sqlx::query_scalar(
        r#"SELECT COUNT(*) FROM public.simulation_building_results a
           JOIN public.simulation_building_results b
             ON b.simulation_id = $2 AND b.building_id = a.building_id AND b.time_step = a.time_step
           WHERE a.simulation_id = $1
             AND a.time = b.time
             AND a.susceptible = b.susceptible
             AND a.infected = b.infected
             AND a.recovered = b.recovered"#,
    )
    .bind(simulation_id)
    .bind(second_sim)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(floor_match_count, 15);
    assert_eq!(building_match_count, 5);

    let replay = post(
        &app,
        &format!("/api/v1/simulations/{simulation_id}/run"),
        json!({"radius_m": 100.0, "beta": 0.4, "gamma": 0.1, "dt": 0.1, "steps": 4}),
    )
    .await;
    assert_eq!(replay.0, StatusCode::OK);
    assert_eq!(replay.1["idempotent_replay"], true);

    // ---- 5. Risk aggregation uses total infected / total population ----
    // Building A: 3/100 = 0.03 -> low. Floor ground 1/90 = 0.0111 low,
    // upper 2/10 = 0.2 high. An unweighted floor mean would be 0.1056 (medium).
    let (status, risk_step0) = get(
        &app,
        &format!("/api/v1/simulations/{simulation_id}/risk-results?time_step=0"),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(risk_step0["pagination"]["total"], 1);
    let building_risk = &risk_step0["data"][0];
    assert_eq!(building_risk["population"], 100.0);
    assert_eq!(building_risk["infected"], 3.0);
    assert!((building_risk["infection_ratio"].as_f64().unwrap() - 0.03).abs() < 1e-12);
    assert_eq!(building_risk["risk_level"], "low");

    let (status, states_step0) = get(
        &app,
        &format!(
            "/api/v1/simulations/{simulation_id}/buildings/{building_a}/floor-states?time_step=0"
        ),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(states_step0["population"], 100.0);
    assert_eq!(states_step0["infected"], 3.0);
    assert!((states_step0["infection_ratio"].as_f64().unwrap() - 0.03).abs() < 1e-12);
    assert_eq!(states_step0["risk_level"], "low");
    assert_eq!(states_step0["floor_count"], 3);
    let floors_step0 = states_step0["data"].as_array().unwrap();
    let ground_risk = floors_step0
        .iter()
        .find(|item| item["floor_id"] == json!(ground_a))
        .unwrap();
    let upper_risk = floors_step0
        .iter()
        .find(|item| item["floor_id"] == json!(upper_a))
        .unwrap();
    let zero_risk = floors_step0
        .iter()
        .find(|item| item["floor_id"] == json!(zero_a))
        .unwrap();
    assert!((ground_risk["infection_ratio"].as_f64().unwrap() - (1.0 / 90.0)).abs() < 1e-12);
    assert_eq!(ground_risk["risk_level"], "low");
    assert_eq!(upper_risk["infection_ratio"], 0.2);
    assert_eq!(upper_risk["risk_level"], "high");
    assert_eq!(zero_risk["risk_level"], "unclassified");
    assert_eq!(zero_risk["unclassified_reason"], "zero_population");
    assert_eq!(zero_risk["infection_ratio"], Value::Null);

    let (status, risk_step1) = get(
        &app,
        &format!("/api/v1/simulations/{simulation_id}/risk-results?time_step=1"),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    let risk_step1_building = &risk_step1["data"][0];
    let population = risk_step1_building["population"].as_f64().unwrap();
    let infected = risk_step1_building["infected"].as_f64().unwrap();
    let ratio = infected / population;
    assert!((risk_step1_building["infection_ratio"].as_f64().unwrap() - ratio).abs() < 1e-12);
    let expected_level = if ratio <= 0.05 {
        "low"
    } else if ratio <= 0.15 {
        "medium"
    } else {
        "high"
    };
    assert_eq!(risk_step1_building["risk_level"], expected_level);

    // ---- 6. Building-level fallback still works with no floor data ----
    let (status, init_building) = post(
        &app,
        "/api/v1/simulations/initialize",
        json!({
            "request_id": Uuid::new_v4(),
            "buildings": [{
                "building_id": building_plain,
                "population": 30.0,
                "initial_infected": 1.0
            }]
        }),
    )
    .await;
    assert_eq!(status, StatusCode::CREATED, "body: {init_building}");
    let building_sim = Uuid::parse_str(init_building["simulation_id"].as_str().unwrap()).unwrap();
    let (status, run) = post(
        &app,
        &format!("/api/v1/simulations/{building_sim}/run"),
        json!({"radius_m": 100.0, "beta": 0.3, "gamma": 0.1, "dt": 0.1, "steps": 2}),
    )
    .await;
    assert_eq!(status, StatusCode::CREATED, "body: {run}");
    assert_eq!(run["building_count"], 1);
    assert_eq!(run["point_count"], 3);

    let (status, summary) = get(&app, &format!("/api/v1/simulations/{building_sim}")).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(summary["simulation_mode"], "building");
    assert_eq!(summary["status"], "completed");

    let (status, results) = get(
        &app,
        &format!("/api/v1/simulations/{building_sim}/results?time_step=0"),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(results["pagination"]["total"], 1);
    let (status, aggregate) = get(
        &app,
        &format!("/api/v1/simulations/{building_sim}/aggregate?time_step=0"),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(aggregate["building_count"], 1);
    assert_eq!(aggregate["population"], 30.0);
    let (status, risk) = get(
        &app,
        &format!("/api/v1/simulations/{building_sim}/risk-results?time_step=0"),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(risk["pagination"]["total"], 1);

    for uri in [
        format!("/api/v1/simulations/{building_sim}/floors?time_step=0"),
        format!(
            "/api/v1/simulations/{building_sim}/buildings/{building_plain}/floor-states?time_step=0"
        ),
    ] {
        let (status, body) = get(&app, &uri).await;
        assert_eq!(status, StatusCode::CONFLICT, "uri: {uri}");
        assert_eq!(body["error"], "simulation_not_floor_mode");
    }

    let (status, floor_list) =
        get(&app, &format!("/api/v1/buildings/{building_plain}/floors")).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(floor_list["data"].as_array().unwrap().len(), 0);
    assert_eq!(floor_list["coverage"]["status"], "missing");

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
    let plain_bad_rows: i64 = sqlx::query_scalar(
        r#"SELECT COUNT(*) FROM public.simulation_building_results r
           JOIN public.simulation_building_states s
             ON s.simulation_id = r.simulation_id AND s.building_id = r.building_id
           WHERE r.simulation_id = $1 AND (
             r.susceptible < 0 OR r.infected < 0 OR r.recovered < 0
             OR abs((r.susceptible + r.infected + r.recovered) - s.population)
                > 1e-9 + 1e-9 * s.population
           )"#,
    )
    .bind(building_sim)
    .fetch_one(&pool)
    .await
    .unwrap();
    assert_eq!(plain_building_results, 3);
    assert_eq!(plain_floor_results, 0);
    assert_eq!(plain_bad_rows, 0);

    pool.close().await;
}

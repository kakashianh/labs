//! P3-02C: deterministic floor-level SIR simulation with no inter-floor or
//! inter-building coupling (local-only baseline).
//!
//! Each floor evolves as a homogeneous closed SIR model from its start-of-step
//! snapshot. After every step, floor states are summed into building aggregate
//! points so the existing building-level results/risk/hotspot APIs can read
//! floor-mode runs unchanged. Floor population 0 is inert (S=I=R=0 every step).

use std::collections::HashSet;

use thiserror::Error;
use uuid::Uuid;

use super::sir::{
    MAX_SIMULATION_DURATION, MAX_STEPS, POPULATION_ABS_TOLERANCE, POPULATION_REL_TOLERANCE,
};
use super::spatial_sir::MAX_BUILDINGS;

pub const MAX_FLOORS: usize = 1_000;
pub const MAX_RESULT_ROWS: usize = 250_000;

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct FloorSirState {
    pub building_id: Uuid,
    pub floor_id: Uuid,
    pub population: f64,
    pub susceptible: f64,
    pub infected: f64,
    pub recovered: f64,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct FloorSirConfig {
    pub beta: f64,
    pub gamma: f64,
    pub dt: f64,
    pub steps: usize,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct FloorSirPoint {
    pub building_id: Uuid,
    pub floor_id: Uuid,
    pub time_step: usize,
    pub time: f64,
    pub susceptible: f64,
    pub infected: f64,
    pub recovered: f64,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct BuildingAggregatePoint {
    pub building_id: Uuid,
    pub time_step: usize,
    pub time: f64,
    pub susceptible: f64,
    pub infected: f64,
    pub recovered: f64,
}

#[derive(Debug, Clone, PartialEq)]
pub struct FloorSirResult {
    pub building_count: usize,
    pub floor_count: usize,
    pub floor_points: Vec<FloorSirPoint>,
    pub building_points: Vec<BuildingAggregatePoint>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Error)]
pub enum FloorSirError {
    #[error("floor selection must contain between 1 and {MAX_FLOORS} unique floors")]
    InvalidFloorCount,
    #[error("floor-mode run supports between 1 and {MAX_BUILDINGS} unique buildings")]
    InvalidBuildingCount,
    #[error("floor population must be finite and non-negative")]
    InvalidPopulation,
    #[error("floor S/I/R values must be finite and non-negative")]
    InvalidState,
    #[error("floor S + I + R must equal population within tolerance")]
    PopulationMismatch,
    #[error("beta must be finite and non-negative")]
    InvalidBeta,
    #[error("gamma must be finite and non-negative")]
    InvalidGamma,
    #[error("dt must be finite and greater than zero")]
    InvalidTimeStep,
    #[error("steps must be between 1 and {MAX_STEPS}")]
    InvalidStepCount,
    #[error("simulation duration must be finite and no greater than {MAX_SIMULATION_DURATION}")]
    InvalidDuration,
    #[error("requested result rows exceed the configured maximum of {MAX_RESULT_ROWS}")]
    ResultLimitExceeded,
    #[error("non-finite intermediate or output encountered during simulation")]
    NumericalInstability,
}

/// Runs all floors independently from a shared immutable timestep snapshot.
/// Output ordering is stable by (time_step, building_id, floor_id) for floors
/// and (time_step, building_id) for building aggregates.
pub fn simulate_floor_sir(
    floors: &[FloorSirState],
    config: FloorSirConfig,
) -> Result<FloorSirResult, FloorSirError> {
    validate(floors, config)?;

    let mut current = floors.to_vec();
    current.sort_by_key(|state| (state.building_id, state.floor_id));
    let building_count = current
        .iter()
        .map(|state| state.building_id)
        .collect::<HashSet<_>>()
        .len();
    let floor_count = current.len();
    let mut floor_points = Vec::with_capacity(floor_count * (config.steps + 1));
    let mut building_points = Vec::with_capacity(building_count * (config.steps + 1));
    append_snapshot(&mut floor_points, &mut building_points, &current, 0, 0.0)?;

    for time_step in 1..=config.steps {
        let mut next = Vec::with_capacity(current.len());
        for state in &current {
            let (susceptible, infected, recovered) = next_state(state, config)?;
            next.push(FloorSirState {
                building_id: state.building_id,
                floor_id: state.floor_id,
                population: state.population,
                susceptible,
                infected,
                recovered,
            });
        }

        let time = time_step as f64 * config.dt;
        if !time.is_finite() {
            return Err(FloorSirError::NumericalInstability);
        }
        // Swap only after every floor in this timestep has passed validation.
        current = next;
        append_snapshot(
            &mut floor_points,
            &mut building_points,
            &current,
            time_step,
            time,
        )?;
    }

    debug_assert_eq!(floor_points.len(), floor_count * (config.steps + 1));
    debug_assert_eq!(building_points.len(), building_count * (config.steps + 1));
    Ok(FloorSirResult {
        building_count,
        floor_count,
        floor_points,
        building_points,
    })
}

fn next_state(
    state: &FloorSirState,
    config: FloorSirConfig,
) -> Result<(f64, f64, f64), FloorSirError> {
    if state.population == 0.0 {
        return Ok((0.0, 0.0, 0.0));
    }
    let infection_pressure = config.beta * (state.infected / state.population);
    let raw_infection = infection_pressure * state.susceptible * config.dt;
    let raw_recovery = config.gamma * state.infected * config.dt;
    if !raw_infection.is_finite() || !raw_recovery.is_finite() {
        return Err(FloorSirError::NumericalInstability);
    }
    let infection = raw_infection.min(state.susceptible);
    let recovery = raw_recovery.min(state.infected);
    let tolerance = population_tolerance(state.population);
    let susceptible = clamp_roundoff(state.susceptible - infection, tolerance)?;
    let infected = clamp_roundoff(state.infected + infection - recovery, tolerance)?;
    let recovered = clamp_roundoff(state.recovered + recovery, tolerance)?;
    validate_state(
        state.population,
        susceptible,
        infected,
        recovered,
        tolerance,
    )?;
    Ok((susceptible, infected, recovered))
}

fn validate(floors: &[FloorSirState], config: FloorSirConfig) -> Result<(), FloorSirError> {
    if floors.is_empty() || floors.len() > MAX_FLOORS {
        return Err(FloorSirError::InvalidFloorCount);
    }
    let mut floor_ids = HashSet::with_capacity(floors.len());
    let mut building_ids = HashSet::new();
    for state in floors {
        if !floor_ids.insert(state.floor_id) {
            return Err(FloorSirError::InvalidFloorCount);
        }
        building_ids.insert(state.building_id);
        if !state.population.is_finite() || state.population < 0.0 {
            return Err(FloorSirError::InvalidPopulation);
        }
        if !state.susceptible.is_finite()
            || !state.infected.is_finite()
            || !state.recovered.is_finite()
            || state.susceptible < 0.0
            || state.infected < 0.0
            || state.recovered < 0.0
        {
            return Err(FloorSirError::InvalidState);
        }
        if state.population == 0.0
            && (state.susceptible != 0.0 || state.infected != 0.0 || state.recovered != 0.0)
        {
            return Err(FloorSirError::PopulationMismatch);
        }
        let total = state.susceptible + state.infected + state.recovered;
        if !total.is_finite() {
            return Err(FloorSirError::NumericalInstability);
        }
        if (total - state.population).abs() > population_tolerance(state.population) {
            return Err(FloorSirError::PopulationMismatch);
        }
    }
    if building_ids.is_empty() || building_ids.len() > MAX_BUILDINGS {
        return Err(FloorSirError::InvalidBuildingCount);
    }
    if !config.beta.is_finite() || config.beta < 0.0 {
        return Err(FloorSirError::InvalidBeta);
    }
    if !config.gamma.is_finite() || config.gamma < 0.0 {
        return Err(FloorSirError::InvalidGamma);
    }
    if !config.dt.is_finite() || config.dt <= 0.0 {
        return Err(FloorSirError::InvalidTimeStep);
    }
    if config.steps == 0 || config.steps > MAX_STEPS {
        return Err(FloorSirError::InvalidStepCount);
    }
    let duration = config.dt * config.steps as f64;
    if !duration.is_finite() || duration > MAX_SIMULATION_DURATION {
        return Err(FloorSirError::InvalidDuration);
    }
    let row_count = floors
        .len()
        .checked_add(building_ids.len())
        .ok_or(FloorSirError::ResultLimitExceeded)?;
    let rows = row_count
        .checked_mul(config.steps.saturating_add(1))
        .ok_or(FloorSirError::ResultLimitExceeded)?;
    if rows > MAX_RESULT_ROWS {
        return Err(FloorSirError::ResultLimitExceeded);
    }
    Ok(())
}

fn validate_state(
    population: f64,
    susceptible: f64,
    infected: f64,
    recovered: f64,
    tolerance: f64,
) -> Result<(), FloorSirError> {
    let total = susceptible + infected + recovered;
    if !susceptible.is_finite()
        || !infected.is_finite()
        || !recovered.is_finite()
        || !total.is_finite()
        || susceptible < 0.0
        || infected < 0.0
        || recovered < 0.0
        || (total - population).abs() > tolerance
    {
        return Err(FloorSirError::NumericalInstability);
    }
    Ok(())
}

fn population_tolerance(population: f64) -> f64 {
    POPULATION_ABS_TOLERANCE + POPULATION_REL_TOLERANCE * population
}

fn clamp_roundoff(value: f64, tolerance: f64) -> Result<f64, FloorSirError> {
    if !value.is_finite() || value < -tolerance {
        return Err(FloorSirError::NumericalInstability);
    }
    Ok(if value < 0.0 { 0.0 } else { value })
}

fn append_snapshot(
    floor_points: &mut Vec<FloorSirPoint>,
    building_points: &mut Vec<BuildingAggregatePoint>,
    states: &[FloorSirState],
    time_step: usize,
    time: f64,
) -> Result<(), FloorSirError> {
    floor_points.extend(states.iter().map(|state| FloorSirPoint {
        building_id: state.building_id,
        floor_id: state.floor_id,
        time_step,
        time,
        susceptible: state.susceptible,
        infected: state.infected,
        recovered: state.recovered,
    }));

    let mut index = 0;
    while index < states.len() {
        let building_id = states[index].building_id;
        let mut population = 0.0;
        let mut susceptible = 0.0;
        let mut infected = 0.0;
        let mut recovered = 0.0;
        while index < states.len() && states[index].building_id == building_id {
            population += states[index].population;
            susceptible += states[index].susceptible;
            infected += states[index].infected;
            recovered += states[index].recovered;
            index += 1;
        }
        let tolerance = population_tolerance(population);
        if !population.is_finite()
            || !susceptible.is_finite()
            || !infected.is_finite()
            || !recovered.is_finite()
            || (susceptible + infected + recovered - population).abs() > tolerance
        {
            return Err(FloorSirError::NumericalInstability);
        }
        building_points.push(BuildingAggregatePoint {
            building_id,
            time_step,
            time,
            susceptible,
            infected,
            recovered,
        });
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

    fn id(value: u128) -> Uuid {
        Uuid::from_u128(value)
    }

    fn floor_state(
        building_id: Uuid,
        floor_id: Uuid,
        population: f64,
        susceptible: f64,
        infected: f64,
        recovered: f64,
    ) -> FloorSirState {
        FloorSirState {
            building_id,
            floor_id,
            population,
            susceptible,
            infected,
            recovered,
        }
    }

    fn config(steps: usize) -> FloorSirConfig {
        FloorSirConfig {
            beta: 0.4,
            gamma: 0.1,
            dt: 0.1,
            steps,
        }
    }

    fn floor_point(result: &FloorSirResult, floor_id: Uuid, time_step: usize) -> &FloorSirPoint {
        result
            .floor_points
            .iter()
            .find(|point| point.floor_id == floor_id && point.time_step == time_step)
            .unwrap()
    }

    fn building_point(
        result: &FloorSirResult,
        building_id: Uuid,
        time_step: usize,
    ) -> &BuildingAggregatePoint {
        result
            .building_points
            .iter()
            .find(|point| point.building_id == building_id && point.time_step == time_step)
            .unwrap()
    }

    #[test]
    fn returns_step_zero_through_end_with_stable_order_and_time() {
        let floors = [
            floor_state(id(1), id(11), 12.0, 11.0, 1.0, 0.0),
            floor_state(id(1), id(10), 8.0, 8.0, 0.0, 0.0),
            floor_state(id(2), id(20), 10.0, 10.0, 0.0, 0.0),
        ];
        let result = simulate_floor_sir(&floors, config(3)).unwrap();
        assert_eq!(result.floor_count, 3);
        assert_eq!(result.building_count, 2);
        assert_eq!(result.floor_points.len(), 12);
        assert_eq!(result.building_points.len(), 8);
        assert_eq!(result.floor_points[0].time_step, 0);
        assert_eq!(result.floor_points[0].time, 0.0);
        assert_eq!(result.floor_points[0].floor_id, id(10));
        assert_eq!(result.floor_points[3].time_step, 1);
        assert!((result.floor_points[3].time - 0.1).abs() < 1e-12);
        assert!((result.floor_points[11].time - 0.3).abs() < 1e-12);

        let reversed: Vec<_> = floors.iter().rev().copied().collect();
        assert_eq!(result, simulate_floor_sir(&reversed, config(3)).unwrap());
    }

    #[test]
    fn one_step_matches_local_sir_equation_without_neighbor_pressure() {
        let floors = [floor_state(id(1), id(11), 100.0, 90.0, 10.0, 0.0)];
        let result = simulate_floor_sir(&floors, config(1)).unwrap();
        let point = floor_point(&result, id(11), 1);
        let infection = 0.4 * (10.0 / 100.0) * 90.0 * 0.1;
        let recovery = 0.1 * 10.0 * 0.1;
        assert!((point.susceptible - (90.0 - infection)).abs() < 1e-12);
        assert!((point.infected - (10.0 + infection - recovery)).abs() < 1e-12);
        assert!((point.recovered - recovery).abs() < 1e-12);
    }

    #[test]
    fn floors_and_buildings_do_not_interact() {
        let floors = [
            floor_state(id(1), id(11), 12.0, 11.0, 1.0, 0.0),
            floor_state(id(1), id(12), 8.0, 8.0, 0.0, 0.0),
            floor_state(id(2), id(21), 10.0, 10.0, 0.0, 0.0),
        ];
        let result = simulate_floor_sir(&floors, config(6)).unwrap();
        for step in 0..=6 {
            let unseeded = floor_point(&result, id(12), step);
            assert_eq!(unseeded.infected, 0.0);
            assert_eq!(unseeded.recovered, 0.0);
            assert_eq!(unseeded.susceptible, 8.0);
            let other_building = floor_point(&result, id(21), step);
            assert_eq!(other_building.infected, 0.0);
            assert_eq!(other_building.recovered, 0.0);
            assert_eq!(other_building.susceptible, 10.0);
        }
        assert!(floor_point(&result, id(11), 1).infected > 1.0);
        assert!(floor_point(&result, id(11), 1).recovered > 0.0);
    }

    #[test]
    fn zero_population_floor_is_inert_and_never_divides_by_zero() {
        let floors = [
            floor_state(id(1), id(11), 0.0, 0.0, 0.0, 0.0),
            floor_state(id(1), id(12), 12.0, 11.0, 1.0, 0.0),
        ];
        let result = simulate_floor_sir(&floors, config(4)).unwrap();
        for point in result
            .floor_points
            .iter()
            .filter(|point| point.floor_id == id(11))
        {
            assert_eq!(
                (point.susceptible, point.infected, point.recovered),
                (0.0, 0.0, 0.0)
            );
            assert!(point.susceptible.is_finite() && point.infected.is_finite());
        }
        for point in result.building_points.iter() {
            assert!(point.susceptible.is_finite());
            assert!(point.infected.is_finite());
            assert!((point.susceptible + point.infected + point.recovered - 12.0).abs() < 1e-6);
        }
    }

    #[test]
    fn conservation_and_aggregate_hold_for_every_step() {
        let floors = [
            floor_state(id(1), id(11), 12.0, 11.0, 1.0, 0.0),
            floor_state(id(1), id(12), 8.0, 7.0, 1.0, 0.0),
            floor_state(id(2), id(21), 10.0, 10.0, 0.0, 0.0),
        ];
        let result = simulate_floor_sir(&floors, config(10)).unwrap();
        let populations: HashMap<Uuid, f64> = floors
            .iter()
            .map(|state| (state.floor_id, state.population))
            .collect();
        for point in &result.floor_points {
            let population = populations[&point.floor_id];
            let total = point.susceptible + point.infected + point.recovered;
            assert!(point.susceptible >= 0.0 && point.infected >= 0.0 && point.recovered >= 0.0);
            assert!((total - population).abs() <= 1e-9 + 1e-9 * population);
        }
        for step in 0..=10 {
            let a = building_point(&result, id(1), step);
            assert!((a.susceptible + a.infected + a.recovered - 20.0).abs() < 1e-6);
            let b = building_point(&result, id(2), step);
            assert_eq!((b.susceptible, b.infected, b.recovered), (10.0, 0.0, 0.0));
            let sum_s = floor_point(&result, id(11), step).susceptible
                + floor_point(&result, id(12), step).susceptible;
            let sum_i = floor_point(&result, id(11), step).infected
                + floor_point(&result, id(12), step).infected;
            let sum_r = floor_point(&result, id(11), step).recovered
                + floor_point(&result, id(12), step).recovered;
            assert!((a.susceptible - sum_s).abs() < 1e-12);
            assert!((a.infected - sum_i).abs() < 1e-12);
            assert!((a.recovered - sum_r).abs() < 1e-12);
        }
    }

    #[test]
    fn boundaries_and_start_of_step_update_are_consistent() {
        let no_seed = [floor_state(id(1), id(11), 10.0, 10.0, 0.0, 0.0)];
        assert!(simulate_floor_sir(&no_seed, config(3))
            .unwrap()
            .floor_points
            .iter()
            .all(|point| point.infected == 0.0 && point.recovered == 0.0));

        let mut beta_zero = config(1);
        beta_zero.beta = 0.0;
        let recover_only = simulate_floor_sir(
            &[floor_state(id(1), id(11), 10.0, 8.0, 2.0, 0.0)],
            beta_zero,
        )
        .unwrap();
        assert_eq!(floor_point(&recover_only, id(11), 1).susceptible, 8.0);
        assert!(floor_point(&recover_only, id(11), 1).recovered > 0.0);

        let mut gamma_zero = config(1);
        gamma_zero.gamma = 0.0;
        let infect_only = simulate_floor_sir(
            &[floor_state(id(1), id(11), 10.0, 8.0, 2.0, 0.0)],
            gamma_zero,
        )
        .unwrap();
        assert_eq!(floor_point(&infect_only, id(11), 1).recovered, 0.0);
        assert!(floor_point(&infect_only, id(11), 1).infected > 2.0);

        let exhausted = simulate_floor_sir(
            &[floor_state(id(1), id(11), 10.0, 0.0, 10.0, 0.0)],
            config(2),
        )
        .unwrap();
        assert!(exhausted
            .floor_points
            .iter()
            .all(|point| point.susceptible == 0.0));

        // Step 2 uses the end state of step 1 (start-of-step snapshot), not an
        // updated value inside the same step.
        let two_steps = simulate_floor_sir(
            &[floor_state(id(1), id(11), 100.0, 90.0, 10.0, 0.0)],
            config(2),
        )
        .unwrap();
        let step1 = floor_point(&two_steps, id(11), 1);
        let step2 = floor_point(&two_steps, id(11), 2);
        let infection2 = 0.4 * (step1.infected / 100.0) * step1.susceptible * 0.1;
        let recovery2 = 0.1 * step1.infected * 0.1;
        assert!((step2.susceptible - (step1.susceptible - infection2)).abs() < 1e-12);
        assert!((step2.infected - (step1.infected + infection2 - recovery2)).abs() < 1e-12);
        assert!((step2.recovered - (step1.recovered + recovery2)).abs() < 1e-12);
    }

    #[test]
    fn validates_inputs_and_resource_limits() {
        let base = [floor_state(id(1), id(11), 10.0, 10.0, 0.0, 0.0)];
        assert_eq!(
            simulate_floor_sir(&[], config(1)),
            Err(FloorSirError::InvalidFloorCount)
        );
        let too_many_floors: Vec<_> = (0..=MAX_FLOORS)
            .map(|index| floor_state(id(1), id(index as u128 + 1), 1.0, 1.0, 0.0, 0.0))
            .collect();
        assert_eq!(
            simulate_floor_sir(&too_many_floors, config(1)),
            Err(FloorSirError::InvalidFloorCount)
        );
        let duplicate = [base[0], base[0]];
        assert_eq!(
            simulate_floor_sir(&duplicate, config(1)),
            Err(FloorSirError::InvalidFloorCount)
        );
        assert_eq!(
            simulate_floor_sir(
                &[floor_state(id(1), id(11), 10.0, 9.0, 2.0, 0.0)],
                config(1)
            ),
            Err(FloorSirError::PopulationMismatch)
        );
        assert_eq!(
            simulate_floor_sir(
                &[floor_state(id(1), id(11), -1.0, 0.0, 0.0, 0.0)],
                config(1)
            ),
            Err(FloorSirError::InvalidPopulation)
        );
        assert_eq!(
            simulate_floor_sir(
                &[floor_state(id(1), id(11), 0.0, 1e-10, 0.0, 0.0)],
                config(1)
            ),
            Err(FloorSirError::PopulationMismatch)
        );
        assert_eq!(
            simulate_floor_sir(
                &[floor_state(id(1), id(11), 10.0, 10.0, f64::NAN, 0.0)],
                config(1)
            ),
            Err(FloorSirError::InvalidState)
        );

        let mut value = config(1);
        value.beta = -0.1;
        assert_eq!(
            simulate_floor_sir(&base, value),
            Err(FloorSirError::InvalidBeta)
        );
        value = config(1);
        value.gamma = f64::INFINITY;
        assert_eq!(
            simulate_floor_sir(&base, value),
            Err(FloorSirError::InvalidGamma)
        );
        value = config(1);
        value.dt = 0.0;
        assert_eq!(
            simulate_floor_sir(&base, value),
            Err(FloorSirError::InvalidTimeStep)
        );
        value = config(1);
        value.steps = 0;
        assert_eq!(
            simulate_floor_sir(&base, value),
            Err(FloorSirError::InvalidStepCount)
        );
        value = config(1);
        value.steps = MAX_STEPS + 1;
        assert_eq!(
            simulate_floor_sir(&base, value),
            Err(FloorSirError::InvalidStepCount)
        );
        value = config(1);
        value.dt = MAX_SIMULATION_DURATION;
        value.steps = 2;
        assert_eq!(
            simulate_floor_sir(&base, value),
            Err(FloorSirError::InvalidDuration)
        );

        // (3 floors + 2 buildings) * (50_001 + 1) = 250_010 > 250_000.
        let floors = [
            floor_state(id(1), id(11), 1.0, 1.0, 0.0, 0.0),
            floor_state(id(1), id(12), 1.0, 1.0, 0.0, 0.0),
            floor_state(id(2), id(21), 1.0, 1.0, 0.0, 0.0),
        ];
        let mut large = config(50_001);
        large.dt = 0.1;
        assert_eq!(
            simulate_floor_sir(&floors, large),
            Err(FloorSirError::ResultLimitExceeded)
        );

        let mut overflow = config(1);
        overflow.beta = f64::MAX;
        let seeded = [floor_state(id(1), id(11), 10.0, 5.0, 5.0, 0.0)];
        assert_eq!(
            simulate_floor_sir(&seeded, overflow),
            Err(FloorSirError::NumericalInstability)
        );
    }

    #[test]
    fn matches_local_sir_engine_for_same_single_floor_input() {
        use crate::simulation::sir::{simulate, SirInput};

        let floor = floor_state(id(1), id(11), 100.0, 90.0, 10.0, 0.0);
        let floor_config = FloorSirConfig {
            beta: 0.3,
            gamma: 0.12,
            dt: 0.1,
            steps: 20,
        };
        let floor_result = simulate_floor_sir(&[floor], floor_config).unwrap();
        let sir_result = simulate(SirInput {
            population: floor.population,
            susceptible: floor.susceptible,
            infected: floor.infected,
            recovered: floor.recovered,
            beta: floor_config.beta,
            gamma: floor_config.gamma,
            dt: floor_config.dt,
            steps: floor_config.steps,
        })
        .unwrap();
        assert_eq!(floor_result.floor_points.len(), sir_result.points.len());
        for (floor_point, sir_point) in floor_result.floor_points.iter().zip(&sir_result.points) {
            assert_eq!(floor_point.time_step, sir_point.time_step);
            assert_eq!(floor_point.time, sir_point.time);
            assert!((floor_point.susceptible - sir_point.susceptible).abs() < 1e-12);
            assert!((floor_point.infected - sir_point.infected).abs() < 1e-12);
            assert!((floor_point.recovered - sir_point.recovered).abs() < 1e-12);
        }
    }
}

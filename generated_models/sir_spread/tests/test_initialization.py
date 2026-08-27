"""Initialization: population, seeding, and state validity."""

from src.model import SirModel


def _model(**kwargs):
    params = dict(rng=1729)
    params.update(kwargs)
    return SirModel(**params)


def test_population_size_respected():
    model = _model(population_size=100, initial_infected=5)
    assert len(model.agents) == 100


def test_initial_infected_count():
    model = _model(population_size=200, initial_infected=10)
    infected = [a for a in model.agents if a.is_infected]
    assert len(infected) == 10


def test_initial_states_are_valid_compartments():
    model = _model(population_size=150, initial_infected=7)
    assert all(a.disease_state in {"S", "I", "R"} for a in model.agents)
    assert model._susceptible + model._infected + model._recovered == 150


def test_cumulative_infected_starts_at_seed_size():
    model = _model(population_size=100, initial_infected=6)
    assert model.cumulative_infected == 6
    assert model.peak_infected == 6

"""Step dynamics and DataCollector emission tests."""

from src.model import SirModel


def _model(**kwargs):
    params = dict(
        population_size=200,
        initial_infected=5,
        infection_probability=0.5,
        infectious_duration=4,
        contact_probability=0.05,
        rng=1729,
    )
    params.update(kwargs)
    return SirModel(**params)


def test_step_increments_model_steps():
    model = _model()
    before = model.steps
    model.step()
    assert model.steps == before + 1


def test_step_records_required_metrics():
    model = _model()
    model.step()
    frame = model.datacollector.get_model_vars_dataframe()
    for column in (
        "susceptible_count",
        "infected_count",
        "recovered_count",
        "peak_infected",
        "cumulative_infected",
    ):
        assert column in frame.columns


def test_recovery_when_duration_is_one():
    model = _model(infection_probability=0.0, infectious_duration=1, initial_infected=3)
    model.step()
    assert model._infected == 0
    assert model._recovered == 3
    assert model.running is False

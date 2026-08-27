"""Scientific invariants across a multi-step run."""

from src.model import SirModel


def _run(params, steps):
    model = SirModel(**params)
    for _ in range(steps):
        model.step()
        if not model.running:
            break
    return model, model.datacollector.get_model_vars_dataframe()


def test_conservation_and_consistency_invariants():
    model, frame = _run(
        dict(
            population_size=300,
            initial_infected=10,
            infection_probability=0.4,
            infectious_duration=5,
            contact_probability=0.03,
            rng=7,
        ),
        steps=60,
    )
    for _, row in frame.iterrows():
        assert row["susceptible_count"] + row["infected_count"] + row["recovered_count"] == 300
        assert row["cumulative_infected"] == row["infected_count"] + row["recovered_count"]


def test_monotonicity_invariants():
    _, frame = _run(
        dict(
            population_size=300,
            initial_infected=10,
            infection_probability=0.4,
            infectious_duration=5,
            contact_probability=0.03,
            rng=7,
        ),
        steps=60,
    )
    recovered = frame["recovered_count"].tolist()
    cumulative = frame["cumulative_infected"].tolist()
    peak = frame["peak_infected"].tolist()
    infected = frame["infected_count"].tolist()
    assert all(b >= a for a, b in zip(recovered, recovered[1:]))
    assert all(b >= a for a, b in zip(cumulative, cumulative[1:]))
    assert all(b >= a for a, b in zip(peak, peak[1:]))
    assert all(p >= i for p, i in zip(peak, infected))

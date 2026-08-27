"""Same-seed reproducibility of model-level records."""

from src.model import SirModel


def _trajectory(seed):
    model = SirModel(rng=seed)
    for _ in range(20):
        model.step()
        if not model.running:
            break
    return model.datacollector.get_model_vars_dataframe()


def test_same_seed_reproduces_identical_records():
    first = _trajectory(1729)
    second = _trajectory(1729)
    assert first.equals(second)


def test_metric_schema_is_stable_across_seeds():
    first = _trajectory(1)
    second = _trajectory(2)
    assert list(first.columns) == list(second.columns)
    assert all(
        name in first.columns
        for name in (
            "susceptible_count",
            "infected_count",
            "recovered_count",
            "peak_infected",
            "cumulative_infected",
        )
    )

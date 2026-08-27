from src.model import SimulationModel


def _records() -> list[float]:
    model = SimulationModel(population_size=5, increment=0.5, rng=23)
    for _ in range(4):
        model.step()
    return model.datacollector.get_model_vars_dataframe()["mean_value"].tolist()


def test_reproducibility() -> None:
    assert _records() == _records()

from src.model import SimulationModel


def test_initialization() -> None:
    model = SimulationModel(population_size=4, rng=11)
    assert len(model.agents) == 4
    assert model.datacollector is not None

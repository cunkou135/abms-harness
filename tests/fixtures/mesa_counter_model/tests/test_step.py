from src.model import SimulationModel


def test_step() -> None:
    model = SimulationModel(population_size=3, increment=2.0, rng=11)
    before = [agent.value for agent in model.agents]
    model.step()
    after = [agent.value for agent in model.agents]
    assert all(right - left == 2.0 for left, right in zip(before, after, strict=True))

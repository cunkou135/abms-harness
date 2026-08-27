from src.model import SimulationModel


def test_import() -> None:
    assert SimulationModel.__name__ == "SimulationModel"

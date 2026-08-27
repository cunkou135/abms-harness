from src.model import SimulationModel


def test_metrics() -> None:
    model = SimulationModel(population_size=3, rng=17)
    model.step()
    frame = model.datacollector.get_model_vars_dataframe()
    assert "mean_value" in frame.columns
    assert frame["mean_value"].notna().all()

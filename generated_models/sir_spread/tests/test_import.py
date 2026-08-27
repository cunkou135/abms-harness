"""Entrypoint and import contract tests."""

import mesa

from src.agents import PersonAgent
from src.model import SirModel


def test_sir_model_is_mesa_model():
    assert issubclass(SirModel, mesa.Model)


def test_person_agent_is_mesa_agent():
    assert issubclass(PersonAgent, mesa.Agent)


def test_default_instantiation_contract():
    model = SirModel(rng=1729)
    assert isinstance(model, mesa.Model)
    assert isinstance(model.datacollector, mesa.DataCollector)
    assert callable(model.step)
    assert len(model.agents) > 0

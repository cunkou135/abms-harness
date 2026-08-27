from __future__ import annotations

import mesa
import numpy

from src.agents import CounterAgent


def mean_value(model: "SimulationModel") -> float:
    return float(numpy.mean([agent.value for agent in model.agents]))


class SimulationModel(mesa.Model):
    def __init__(
        self,
        population_size: int = 5,
        increment: float = 1.0,
        rng: int | None = None,
    ) -> None:
        super().__init__(rng=rng)
        for _ in range(population_size):
            CounterAgent(self, increment)
        self.datacollector = mesa.DataCollector(model_reporters={"mean_value": mean_value})
        self.datacollector.collect(self)

    def step(self) -> None:
        self.agents.do("step")
        self.datacollector.collect(self)

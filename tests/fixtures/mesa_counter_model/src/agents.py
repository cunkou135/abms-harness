from __future__ import annotations

import mesa


class CounterAgent(mesa.Agent):
    def __init__(self, model: mesa.Model, increment: float) -> None:
        super().__init__(model)
        self.increment = float(increment)
        self.value = float(model.rng.random())

    def step(self) -> None:
        self.value += self.increment

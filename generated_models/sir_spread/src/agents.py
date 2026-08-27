"""Person agents for the SIR epidemic spread model."""

from __future__ import annotations

from mesa import Agent


class PersonAgent(Agent):
    """An individual in a closed population following the SIR model.

    ``disease_state`` is one of ``S`` (susceptible), ``I`` (infected), or
    ``R`` (recovered). ``time_infected`` counts the steps since infection and
    is advanced only while the agent is infected.
    """

    SUSCEPTIBLE = "S"
    INFECTED = "I"
    RECOVERED = "R"

    def __init__(self, model):
        super().__init__(model)
        self.disease_state: str = PersonAgent.SUSCEPTIBLE
        self.time_infected: int = 0

    @property
    def is_susceptible(self) -> bool:
        return self.disease_state == PersonAgent.SUSCEPTIBLE

    @property
    def is_infected(self) -> bool:
        return self.disease_state == PersonAgent.INFECTED

    @property
    def is_recovered(self) -> bool:
        return self.disease_state == PersonAgent.RECOVERED

    def infect(self) -> None:
        """Transition from S to I at the current step."""
        self.disease_state = PersonAgent.INFECTED
        self.time_infected = 0

    def advance(self) -> None:
        """Advance the infection clock by one step while infected."""
        if self.is_infected:
            self.time_infected += 1

    def recover(self) -> None:
        """Transition from I to R."""
        self.disease_state = PersonAgent.RECOVERED

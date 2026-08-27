"""SIR epidemic spread model built on Mesa 3.5.1.

Time is discrete and synchronous. Each step first lets every currently
infected person attempt to infect susceptible neighbours on the static
contact network, then advances the infection clock and recovers anyone past
the infectious duration.
"""

from __future__ import annotations

import networkx as nx
from mesa import Model
from mesa.datacollection import DataCollector
from mesa.space import NetworkGrid

from src.agents import PersonAgent


class SirModel(Model):
    """SIR epidemic on a static Erdos-Renyi contact network.

    Every person is a node and an edge is a potential infectious contact.
    State transitions follow the ODD-E: S -> I by contact at probability
    ``infection_probability``, and I -> R after ``infectious_duration`` steps.
    """

    def __init__(
        self,
        population_size: int = 400,
        initial_infected: int = 5,
        infection_probability: float = 0.3,
        infectious_duration: int = 8,
        contact_probability: float = 0.02,
        rng=None,
    ):
        super().__init__(rng=rng)
        self.population_size = int(population_size)
        self.infection_probability = float(infection_probability)
        self.infectious_duration = int(infectious_duration)
        self.contact_probability = float(contact_probability)
        self.initial_infected = min(max(int(initial_infected), 0), self.population_size)

        graph = self._build_contact_network()
        self.grid = NetworkGrid(graph)

        self._people = []
        for node_id in range(self.population_size):
            agent = PersonAgent(self)
            self.grid.place_agent(agent, node_id)
            self._people.append(agent)

        for node_id in self.random.sample(range(self.population_size), self.initial_infected):
            self._people[node_id].infect()

        self.peak_infected = 0
        self.cumulative_infected = self.initial_infected
        self._susceptible = 0
        self._infected = 0
        self._recovered = 0
        self._recount()
        self.peak_infected = self._infected

        self.datacollector = DataCollector(
            model_reporters={
                "susceptible_count": lambda m: m._susceptible,
                "infected_count": lambda m: m._infected,
                "recovered_count": lambda m: m._recovered,
                "peak_infected": lambda m: m.peak_infected,
                "cumulative_infected": lambda m: m.cumulative_infected,
            }
        )
        self.datacollector.collect(self)

    def _build_contact_network(self):
        """Return the static Erdos-Renyi contact graph.

        The integer seed is drawn from the model's reproducible RNG so the
        network is identical whenever the model seed is identical.
        """
        seed = self.random.randrange(0, 2**31 - 1)
        return nx.erdos_renyi_graph(self.population_size, self.contact_probability, seed=seed)

    def _recount(self) -> None:
        """Refresh the S/I/R counters from current agent states."""
        susceptible = infected = recovered = 0
        for agent in self.agents:
            if agent.is_susceptible:
                susceptible += 1
            elif agent.is_infected:
                infected += 1
            else:
                recovered += 1
        self._susceptible = susceptible
        self._infected = infected
        self._recovered = recovered

    def count_state(self, state: str) -> int:
        """Count agents currently in ``state``."""
        return sum(1 for agent in self.agents if agent.disease_state == state)

    def _transmit(self) -> int:
        """Let each infected agent attempt to infect susceptible neighbours.

        Returns the number of new infections this step.
        """
        new_infections = 0
        carriers = [agent for agent in self.agents if agent.is_infected]
        for carrier in carriers:
            for neighbour in self.grid.get_neighbors(carrier.pos):
                if neighbour.is_susceptible and self.random.random() < self.infection_probability:
                    neighbour.infect()
                    new_infections += 1
        return new_infections

    def _advance_and_recover(self) -> None:
        """Advance every infected agent's clock and recover those past due."""
        for agent in self.agents:
            if agent.is_infected:
                agent.advance()
                if agent.time_infected >= self.infectious_duration:
                    agent.recover()

    def step(self) -> None:
        """One synchronous step: transmission, then disease advance/recovery."""
        self.cumulative_infected += self._transmit()
        self._advance_and_recover()
        self._recount()
        if self._infected > self.peak_infected:
            self.peak_infected = self._infected
        if self._infected == 0:
            self.running = False
        self.datacollector.collect(self)

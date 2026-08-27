# SIR Epidemic Spread Model

A Mesa 3.5.1 agent-based implementation of the SIR compartmental epidemic on a
static Erdős–Rényi contact network.

## Model

- **Agents**: one `person` per network node, each with a `disease_state` in
  `{S, I, R}` and a `time_infected` counter.
- **Environment**: a static Erdős–Rényi graph; an edge is a potential contact.
- **Dynamics** (synchronous, each step):
  1. every currently infected agent attempts to infect each susceptible
     neighbour independently with probability `infection_probability`;
  2. every infected agent advances `time_infected`, recovering once it reaches
     `infectious_duration`.
- **Termination**: the run stops when `infected_count == 0` or after
  `max_steps` (default 200).

## Parameters

| name | type | default | bounds | meaning |
|---|---|---|---|---|
| population_size | int | 400 | [2, 5000] | number of people |
| initial_infected | int | 5 | [1, 5000] | initial infected |
| infection_probability | float | 0.3 | [0, 1] | per-edge transmission β |
| infectious_duration | int | 8 | [1, 1000] | steps before recovery |
| contact_probability | float | 0.02 | [0, 1] | edge probability p |

## Metrics

`susceptible_count`, `infected_count`, `recovered_count`, `peak_infected`,
`cumulative_infected` — collected every step by a `mesa.DataCollector`.

## Run

```python
from src.model import SirModel

model = SirModel(rng=1729)
for _ in range(200):
    model.step()
    if not model.running:
        break

frame = model.datacollector.get_model_vars_dataframe()
```

All randomness flows from the `rng` constructor argument, so identical seeds
reproduce identical trajectories.

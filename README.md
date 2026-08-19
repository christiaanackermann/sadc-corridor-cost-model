# Priced Across the Border

A generalised-cost model for cross-border road freight on Southern African (SADC) trade corridors.

Written in Python, standard library only. No dependencies to install.

---

## The question

An operator quoting a Johannesburg–Harare load will quote you line-haul: fuel, tyres, tolls, a margin. That is the part of the cost that is easy to see, because it scales with something visible — kilometres.

The part nobody quotes is the frontier. A truck sitting at Beitbridge is still burning a driver's wage, still carrying a finance instalment on the tractor, and still holding roughly a million rand of someone else's inventory hostage inside the trailer. None of that appears on a rate sheet, and all of it is real money.

This model prices the whole movement:

```
total generalised cost = vehicle operating cost      (distance-driven)
                       + crew and standing cost      (time-driven)
                       + border transaction cost     (crossing-driven)
                       + in-transit inventory cost   (value × time)
```

The output that matters is not the total. It is **the share of the total a shipper pays for standing still**, and how sharply that share responds when border dwell moves.

## The finding

Ranked across nine SADC corridors on the shipped assumptions:

| Corridor | Route | Days | Cost/tonne-km | Delay share |
|---|---|---|---|---|
| Trans-Cunene | Cape Town → Windhoek | 1.9 | R0.74 | 9% |
| Trans-Kalahari | Cape Town → Gaborone | 2.0 | R0.75 | 9% |
| Trans-Kalahari | Johannesburg → Walvis Bay | 2.7 | R0.78 | 12% |
| Trans-Caprivi | Walvis Bay → Lusaka | 3.5 | R0.85 | 12% |
| Maputo | Johannesburg → Maputo | 1.1 | R0.97 | 22% |
| North–South | Johannesburg → Lusaka | 3.7 | R1.06 | 25% |
| North–South | Durban → Lubumbashi | 6.6 | R1.12 | 22% |
| Beira | Harare → Beira | 1.5 | R1.13 | 29% |
| North–South | Johannesburg → Harare | 1.8 | R1.27 | **41%** |

On Johannesburg–Harare, **41% of the trip cost buys no movement at all** — roughly R8,400 per load spent standing at one border post.

The sensitivity table sharpens it. Elasticity of total trip cost with respect to a +20% shock:

| Route | Fuel price | Border dwell |
|---|---|---|
| Johannesburg → Harare | 0.270 | **0.372** |
| Harare → Beira | 0.332 | 0.257 |
| Johannesburg → Lusaka | 0.339 | 0.223 |
| Cape Town → Windhoek | 0.443 | 0.027 |

On a corridor with a long queue, **trip cost responds more to border dwell than to the diesel price.** Operators hedge fuel. Nobody hedges Beitbridge. That asymmetry is the whole argument for corridor facilitation spending, and it is the kind of claim a one-stop border post business case has to be built on.

## Running it

```bash
py corridor_cost.py                          # rank every corridor
py corridor_cost.py --corridor Beira         # full cost build-up for one corridor
py corridor_cost.py --sensitivity            # elasticity table
py corridor_cost.py --export results.csv     # write results to CSV
py test_corridor_cost.py                     # run the tests (10, no framework needed)
```

## How it is put together

```
corridor_cost.py            the model, the CLI and the reporting
test_corridor_cost.py       10 tests, plain asserts, no pytest required
data/corridors.csv          nine corridors: distance, border posts, dwell, speed, tolls, road condition
data/cost_assumptions.csv   operating and cargo parameters, one per row, each with a unit and a note
```

Every number the model uses lives in `data/`, not in the code. Changing the diesel price or the payload is a spreadsheet edit, not a code edit — which is the point, because these numbers go stale monthly.

Three modelling choices worth defending:

**Rest is granted in whole periods.** Twenty hours of driving against a nine-hour limit is two completed shifts and therefore two full rest periods, not 2.2. A truck is either stopped or it is not. Pro-rating this understates transit time on every long corridor.

**Road roughness raises fuel and maintenance, but not tolls.** A bad surface costs diesel and tyres. The toll gate charges the same regardless.

**Dwell costs money even inside free time.** Demurrage only starts after the free hours, but the crew, the vehicle finance and the cargo's cost of capital run from the moment the truck stops. A model that charged only demurrage would value a one-stop border post at nearly zero, which is precisely the error this model exists to avoid. There is a test defending this.

## On the numbers

**The data files are documented placeholders, not sourced research.** Distances and border-post counts are approximately right; dwell times, fuel burn, crew rates and carrying costs are plausible industry-shaped figures I set in order to build and test the model. Every row in `data/cost_assumptions.csv` carries a `note` column saying what it represents.

The deliverable here is the model and the method. Substituting real figures — Transnet and cross-border operator rate data, FESARTA and TradeMark Africa corridor dwell observations, SARS border throughput statistics — is the next piece of work, and the reason all the inputs were pushed out to CSV in the first place.

Treat any specific rand figure above as illustrative until the sources are wired in.

## Where this goes

This is the starter model for a larger question I want to work on in postgraduate transport economics: how much of the delivered price of goods in Southern Africa is a transport cost, how much of that transport cost is a *delay* cost rather than a distance cost, and what the return actually is on spending public money to fix a border post rather than a road.

Planned next:

- Replace placeholder assumptions with sourced corridor data, one corridor at a time
- Dwell time as a distribution rather than a point estimate — the tail is where the cost lives
- Modal comparison: road versus rail on the corridors where rail exists
- Carbon cost per tonne-km alongside the rand cost

---

Christiaan Ackermann — BCom International Supply Chain Management (IMM Graduate School)

from gate_model import *
import gurobipy as gb
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, MultipleLocator
import numpy as np


# initiate the benchmark from jiang et al
jiang_bm = {
    "Z1": {
        "Z1": 1244430.0,
        "Z2": 0.299,
        "Q": 1.000,
        "S": 244.2,
        "S_al": {"A1": 206.9, "A2": 243.6, "A3": 317.3, "A4": 210.2},
        "S_max": 110.4,
    },
    "Z2": {
        "Z1": 2165555.0,
        "Z2": 0.003,
        "Q": 0.800,
        "S": 425.0,
        "S_al": {"A1": 423.8, "A2": 424.4, "A3": 426.1, "A4": 425.7},
        "S_max": 2.3,
    },
    "Z12_0.10": {
        "Z1": 1368320.0,
        "Z2": 0.041,
        "Q": 0.964,
        "S": 268.5,
        "S_al": {"A1": 278.1, "A2": 267.7, "A3": 275.6, "A4": 257.6},
        "S_max": 20.5,
    },
    "Z12_0.20": {
        "Z1": 1272690.0,
        "Z2": 0.199,
        "Q": 1.000,
        "S": 249.7,
        "S_al": {"A1": 204.0, "A2": 252.0, "A3": 222.5, "A4": 299.3},
        "S_max": 95.3,
    },
}

# return flight:gate from the solved variables
def extract_assignment(y):
    return {f: g for f in flights for  g in gates if y[f, g].X > 0.5}

# compute z1, z2, Q, S, S_al, difference S_max
def evaluate_solution(assignment, Z1_expr, worst_rel_dev_var=None):
    dist_by_gate = dict(zip(gates, zip(dist_arrival, dist_departure, dist_transit)))
    sorted_airlines = sorted(set(airline))

    pax_by_airline = dict.fromkeys(sorted_airlines, 0)
    walk_by_airline = dict.fromkeys(sorted_airlines, 0.0)
    tot_pax = 0
    contact_pax = 0

    for f, al, arr_p, dep_p, tr_p in zip(
        flights, airline, arrival_pax, departure_pax, transit_pax
    ):
        g = assignment[f]
        d_arr, d_dep, d_tr = dist_by_gate[g]
        flight_walk = arr_p * d_arr + dep_p * d_dep + tr_p * d_tr
        flight_pax = arr_p + dep_p + tr_p

        walk_by_airline[al] += flight_walk
        pax_by_airline[al] += flight_pax
        tot_pax += flight_pax
        if g in c_gates:
            contact_pax += flight_pax

    z1_val = float(Z1_expr.getValue())
    s_overall = z1_val / tot_pax
    q_ratio = contact_pax / tot_pax

    s_al = {al: walk_by_airline[al] / pax_by_airline[al] for al in sorted_airlines}
    rel_devs = {al: abs(s_al[al] - s_overall) / s_overall for al in sorted_airlines}
    z2_val = (
        float(worst_rel_dev_var.X)
        if worst_rel_dev_var is not None
        else max(rel_devs.values())
    )
    s_max = max(s_al.values()) - min(s_al.values())

    return {
        "Z1": z1_val,
        "Z2": z2_val,
        "Q": q_ratio,
        "S": s_overall,
        "S_al": s_al,
        "S_max": s_max,
        "assignment": assignment,
    }

# solve 4 cases named in jiang et al, return dict with model metrics
def run_validation():
    scenarios = [
        ("Z1", "Z1", None),
        ("Z2", "Z2", None),
        ("Z12_0.10", "Z12", 0.10),
        ("Z12_0.20", "Z12", 0.20),
    ]
    results = {}

    for label, mode, epsilon in scenarios:
        model, y, Z1_expr, worst_rel_dev = setup_model(mode, epsilon)
        model.Params.OutputFlag = 0
        model.optimize()
        if model.status != gb.GRB.OPTIMAL:
            raise RuntimeError(
                f"Optimization failed for {label} with status {model.status}"
            )
        assignment = extract_assignment(y)
        results[label] = evaluate_solution(assignment, Z1_expr, worst_rel_dev)

    return results

# make tables to visualize validation
def print_validation_tables(code_results, benchmark):
    cases = ["Z1", "Z2", "Z12_0.10", "Z12_0.20"]

    print("\n=== TABLE 1: OVERALL METRICS (OURS VS. JIANG ET AL.) ===")
    header = (
        f"{'Condition':<10} | {'Z1 Code':>10} {'Z1 Jiang':>10} {'ΔZ1 [m]':>10} {'ΔZ1 [%]':>8} | "
        f"{'Z2 Code':>8} {'Z2 Jiang':>8} | {'Q Code':>6} {'Q Jiang':>7} | "
        f"{'S Code':>7} {'S Jiang':>7} | {'ΔSmax C':>7} {'ΔSmax J':>7}"
    )
    print(header)
    print("-" * len(header))

    for case in cases:
        c = code_results[case]
        j = benchmark[case]
        dz1 = c["Z1"] - j["Z1"]
        dz1_pct = (dz1 / j["Z1"]) * 100.0
        print(
            f"{case:<10} | {c['Z1']:>10,.0f} {j['Z1']:>10,.0f} {dz1:>+10,.0f} {dz1_pct:>+7.2f}% | "
            f"{c['Z2']:>8.3f} {j['Z2']:>8.3f} | {c['Q']:>6.3f} {j['Q']:>7.3f} | "
            f"{c['S']:>7.1f} {j['S']:>7.1f} | {c['S_max']:>7.1f} {j['S_max']:>7.1f}"
        )

    print("\n=== TABLE 2: PER-AIRLINE AVERAGE WALKING DISTANCE S_la [m] ===")
    al_header = (
        f"{'Condition':<10} | "
        f"{'A1 (C/J)':>15} | {'A2 (C/J)':>15} | {'A3 (C/J)':>15} | {'A4 (C/J)':>15}"
    )
    print(al_header)
    print("-" * len(al_header))

    for case in cases:
        c_al = code_results[case]["S_al"]
        j_al = benchmark[case]["S_al"]
        cols = [
            f"{c_al[al]:6.1f} / {j_al[al]:5.1f}" for al in ("A1", "A2", "A3", "A4")
        ]
        print(f"{case:<10} | " + " | ".join(cols))

# assertations comparing to jian et al benchmark
def verify_validation_tolerances(code_results, benchmark):
    z1_rel_diff = (
        abs(code_results["Z1"]["Z1"] - benchmark["Z1"]["Z1"])
        / benchmark["Z1"]["Z1"]
    )
    assert z1_rel_diff < 0.001, f"Z1 relative diff {z1_rel_diff:.4%} exceeds 0.1%"

    # 2. Constrained multi-objective runs match Jiang et al. exactly
    for case in ("Z12_0.10", "Z12_0.20"):
        assert np.isclose(
            code_results[case]["Z1"], benchmark[case]["Z1"], atol=1e-3
        ), f"{case}: Z1 mismatch ({code_results[case]['Z1']} vs {benchmark[case]['Z1']})"
        assert np.isclose(
            code_results[case]["Z2"], benchmark[case]["Z2"], atol=1e-3
        ), f"{case}: Z2 mismatch ({code_results[case]['Z2']} vs {benchmark[case]['Z2']})"
        for al in ("A1", "A2", "A3", "A4"):
            assert np.isclose(
                code_results[case]["S_al"][al], benchmark[case]["S_al"][al], atol=0.1
            ), f"{case} {al}: S_al mismatch"

    print("\nAll Section IV validation checks PASSED.")

# visualize the airline assigment
def plot_gantt_chart(assignment, title, filename="validation_gantt_Z12_0.10.png"):
    airline_colors = {
        "A1": "#FFA500",
        "A2": "#DA70D6",
        "A3": "#00FA9A",
        "A4": "#6495ED",
    }
    gate_positions = {g: idx for idx, g in enumerate(gates)}
    fig, ax = plt.subplots(figsize=(10, 6), layout="constrained")
    plotted_airlines = set()

    for f, al, arr, dep in zip(flights, airline, t_arrival, t_departure):
        g = assignment[f]
        y_pos = gate_positions[g]
        label = f"Airline {al[1:]}" if al not in plotted_airlines else None
        plotted_airlines.add(al)

        ax.barh(
            y_pos,
            width=dep - arr,
            left=arr,
            height=0.55,
            color=airline_colors.get(al, "steelblue"),
            label=label,
        )
        ax.text(
            (arr + dep) / 2,
            y_pos,
            str(f),
            ha="center",
            va="center",
            color="black",
            fontsize=9,
        )

    ax.set_yticks(range(len(gates)), [f"Gate {i + 1}" for i in range(len(gates))])
    ax.set_ylim(len(gates) - 0.5, -0.5)
    ax.set_xlabel("Time")
    ax.set_ylabel("Gate")
    ax.set_title(title)
    ax.xaxis.set_major_locator(MultipleLocator(15))
    ax.xaxis.set_major_formatter(
        FuncFormatter(lambda m, _: f"{int(m) // 60:02d}:{int(m) % 60:02d}")
    )
    ax.set_xlim(min(t_arrival) - 15, max(t_departure) + 15)
    ax.grid(axis="x", alpha=0.4)

    handles, labels = ax.get_legend_handles_labels()
    order = sorted(range(len(labels)), key=lambda i: labels[i])
    ax.legend([handles[i] for i in order], [labels[i] for i in order], loc="lower left")

    fig.savefig(filename, dpi=200)
    plt.show()

# another comparison plot using staafgrafieken
def plot_benchmark_comparison(code_results, benchmark, filename="validation_comparison_jiang.png"):
    cases = ["Z1", "Z2", "Z12_0.10", "Z12_0.20"]
    labels = ["$Z_1$ opt", "$Z_2$ opt", "$Z_2 \\leq 0.10$", "$Z_2 \\leq 0.20$"]
    x = np.arange(len(cases))
    width = 0.36

    fig, axes = plt.subplots(1, 3, figsize=(15, 4.8), layout="constrained")

    # Panel 1: Z1
    axes[0].bar(
        x - width / 2,
        [code_results[k]["Z1"] / 1e6 for k in cases],
        width,
        label="Our Code (Gurobi)",
        color="#1f77b4",
    )
    axes[0].bar(
        x + width / 2,
        [benchmark[k]["Z1"] / 1e6 for k in cases],
        width,
        label="Jiang et al. (2013)",
        color="#ff7f0e",
    )
    axes[0].set_title("Total Walking Distance ($Z_1$)")
    axes[0].set_ylabel("Distance [$10^6$ m]")
    axes[0].set_xticks(x, labels)
    axes[0].grid(axis="y", alpha=0.3)
    axes[0].legend()

    # Panel 2: Z2
    axes[1].bar(
        x - width / 2,
        [code_results[k]["Z2"] for k in cases],
        width,
        color="#1f77b4",
    )
    axes[1].bar(
        x + width / 2,
        [benchmark[k]["Z2"] for k in cases],
        width,
        color="#ff7f0e",
    )
    axes[1].set_title("Fairness Deviation ($Z_2$)")
    axes[1].set_ylabel("Max Relative Deviation [-]")
    axes[1].set_xticks(x, labels)
    axes[1].grid(axis="y", alpha=0.3)

    # Panel 3: Average walking distance S
    axes[2].bar(
        x - width / 2,
        [code_results[k]["S"] for k in cases],
        width,
        color="#1f77b4",
    )
    axes[2].bar(
        x + width / 2,
        [benchmark[k]["S"] for k in cases],
        width,
        color="#ff7f0e",
    )
    axes[2].set_title("Overall Average Walking Distance ($\\overline{S}$)")
    axes[2].set_ylabel("Average Distance [m]")
    axes[2].set_xticks(x, labels)
    axes[2].grid(axis="y", alpha=0.3)

    fig.savefig(filename, dpi=200)
    plt.show()



# change here the scenario you are plotting the gantt chart for, also if the epsilon value has to something else then 0.10 or 0.20 change that here and also in line 96, under scenarios
if __name__ == "__main__":
    code_results = run_validation()
    print_validation_tables(code_results, jiang_bm)
    verify_validation_tolerances(code_results, jiang_bm)
    plot_gantt_chart(
        code_results["Z2"]["assignment"],
        title="Gantt chart of aircraft at the gates (Z_2)",
        filename="validation_gantt_Z2.png",
    )
    plot_benchmark_comparison(code_results, jiang_bm)

    #    scenarios = [
        # ("Z1", "Z1", None),
        # ("Z2", "Z2", None),
        # ("Z12_0.10", "Z12", 0.10),
        # ("Z12_0.20", "Z12", 0.20),
        #"Gantt chart of aircraft at the gates ($Z_2 \\leq 0.10$)"
        #"validation_gantt_Z12_0.10.png"
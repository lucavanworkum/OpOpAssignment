#Imports
import numpy as np
import os
import pandas as pd
import time
import pickle
import gurobipy as gb
from gate_model import time_to_min, M_big, t_interval
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

import os
import pandas as pd

def solve_gate_ass(flight_df, gate_df, mode = "Z12", epsilon = 0.20, t_interval = t_interval, M_big = M_big):
    #basically a copy of gate_model.py
    # handle all the data in flight_df
    flights = flight_df.iloc[:, 0].tolist()
    aircraft_size = flight_df.iloc[:, 1].tolist()
    airline = flight_df.iloc[:, 2].tolist()

    t_arrival = [time_to_min(t) for t in flight_df.iloc[:, 3].tolist()]
    t_departure = [time_to_min(t) for t in flight_df.iloc[:, 4].tolist()]

    arrival_pax = flight_df.iloc[:, 5].tolist()
    departure_pax = flight_df.iloc[:, 6].tolist()
    transit_pax = flight_df.iloc[:, 7]

    flights_airline = {a: [f for f, fa in zip(flights, airline) if fa == a] for a in set(airline)}
    airlines = list(flights_airline.keys())

    # handle all data in gate_df
    gates = gate_df.iloc[:, 0].tolist()
    gate_size = gate_df.iloc[:, 1].tolist()

    dist_arrival = gate_df.iloc[:, 2].tolist()
    dist_departure = gate_df.iloc[:, 3].tolist()
    dist_transit = gate_df.iloc[:, 4].tolist()

    gate_type = gate_df.iloc[:, 6].tolist()
    c_gates = [g for g, t in zip(gates, gate_type) if t == 'C']

    model = gb.Model('Gate_ass')
    model.Params.OutputFlag = 0 # nothing gets preinted

    y = model.addVars(flights, gates, vtype=gb.GRB.BINARY, name = 'y')
    pairs = [(flights[i], flights[j]) for i in range(len(flights)) for j in range(i + 1, len(flights))]
    z = model.addVars(pairs, vtype=gb.GRB.BINARY, name = 'z')
    model.update()

    sizes = {"S": 1, "M": 2, 'L': 3}

    #constraints, copied from gate_model.py
    #Constraint 1, 80% of passengers must be assigned to contact gates
    tot_pax = sum(a + d + t for a, d, t in zip(arrival_pax, departure_pax, transit_pax))
    contact_pax = gb.quicksum(y[f, g] * (a + d + t) for f, a, d, t in zip(flights, arrival_pax, departure_pax, transit_pax) for g in c_gates)
    model.addConstr(contact_pax >= (0.8 * tot_pax), name = 'contact gate pax rate')

    # Constraint 2, safety time interval 
    for i, fi in enumerate(flights):
        for j, fj in enumerate(flights):
            if i < j:
                dep_i = t_departure[i]
                arr_j = t_arrival[j]
                key = (fi, fj)

                for g in gates:
                    #If fi and fj are assigned to same gate, force z to 1 such that can implement the time buffer constraint. If fi and fj are not assigned to same gate, z can be 0 and the time buffer constraint is not enforced.
                    model.addConstr(z[key] >= y[fi, g] + y[fj, g] - 1, name = f"Zlink{fi},{fj},{g}")

                model.addConstr(arr_j - dep_i + (1-z[key]) * M_big >= t_interval, name = f"timebuffer {fi}, {fj}")


    # Constraint 3, gate can accomodate airplane size. Aircraft cannot be assigned to a gate if its size is > gate size.
    for f, size_f in zip(flights, aircraft_size):
        for g, size_g in zip(gates, gate_size):
            if sizes[size_f] > sizes[size_g]:
                model.addConstr(y[f, g] == 0, name = f"compatibility {f}, {g}")

    # Constraint 4, one and only one gate per flight
    for f in flights:
        model.addConstr(gb.quicksum(y[f, g] for g in gates) == 1, name = f"gate_ass{f}")

    dist_arrival_dict = dict(zip(gates, dist_arrival))
    dist_departure_dict = dict(zip(gates, dist_departure))
    dist_transit_dict = dict(zip(gates, dist_transit))
    
    arrival_pax_dict = dict(zip(flights, arrival_pax))
    departure_pax_dict = dict(zip(flights, departure_pax))
    transit_pax_dict = dict(zip(flights, transit_pax))

    Z1 = gb.quicksum(y[f, g] * (arrival_pax_dict[f] * dist_arrival_dict[g] + 
                                    departure_pax_dict[f] * dist_departure_dict[g] + 
                                    transit_pax_dict[f] * dist_transit_dict[g]) for f in flights for g in gates)

    if mode == 'Z1':
        model.setObjective(Z1, gb.GRB.MINIMIZE)
    elif mode == 'Z12':
        for l in airlines:
            airlines_tot_pax = sum(arrival_pax_dict[f] + departure_pax_dict[f] + transit_pax_dict[f] for f in flights_airline[l])
            airlines_tot_walk = gb.quicksum(y[f, g] * (arrival_pax_dict[f]*dist_arrival_dict[g] 
                                                       + departure_pax_dict[f]*dist_departure_dict[g] + 
                                                       transit_pax_dict[f] * dist_transit_dict[g]) 
                                                       for f in flights_airline[l] for g in gates)
            share = airlines_tot_pax/tot_pax
            model.addConstr(airlines_tot_walk <= (1.0+epsilon) * share * Z1, name = "upperbound_fainess")
            model.addConstr(airlines_tot_walk >= (1.0 - epsilon) * share * Z1, name = "lowerbound_fairness")
        model.setObjective(Z1, gb.GRB.MINIMIZE)

    model.optimize()
    if model.status == gb.GRB.OPTIMAL:
        return Z1.getValue()/tot_pax
    return np.nan



if __name__ == '__main__':
    base_dir = os.path.dirname(__file__)
    flight_xls = pd.ExcelFile(os.path.join(base_dir, "data", "Extended Flight Data.xlsx"))
    gate_xls = pd.ExcelFile(os.path.join(base_dir, "data", "Extended Gate Data.xlsx"))

    full_feasible_sheets = [
        "Baseline", "G001 to L", "G003 to L", "G004 to L",
        "G006 to M", "G006 to L", "G007 to L", "All gates L", "All gates +1 size"
    ]

    gate_datasets = {}
    gate_sheet_names = {}
    for idx, sheet in enumerate(full_feasible_sheets, start=1):
        df = pd.read_excel(gate_xls, sheet_name=sheet)
        df = df.dropna(subset=["Gate size"]).reset_index(drop=True)
        gate_datasets[idx] = df
        gate_sheet_names[idx] = sheet








    # Read and clean all 7 flight sheets -> flight_datasets[1] .. flight_datasets[7]
    flight_datasets = {}
    flight_sheet_names = {}
    for idx, sheet in enumerate(flight_xls.sheet_names, start=1):
        df = pd.read_excel(flight_xls, sheet_name=sheet)
        df = df.dropna(subset=["Type"]).reset_index(drop=True)  # remove trailing blank & note rows
        flight_datasets[idx] = df
        flight_sheet_names[idx] = sheet

    # Read and clean all 22 gate sheets -> gate_datasets[1] .. gate_datasets[22]
    # same order as excel file
    gate_datasets = {}
    gate_sheet_names = {}
    for idx, sheet in enumerate(gate_xls.sheet_names, start=1):
        df = pd.read_excel(gate_xls, sheet_name=sheet)
        df = df.dropna(subset=["Gate size"]).reset_index(drop=True)  # remove trailing blank & note rows
        gate_datasets[idx] = df
        gate_sheet_names[idx] = sheet

    # run sensitivity for epsilon <= 0.2
    EPSILON = 0.20
    dataset_cols = [flight_sheet_names[i] for i in range(1, len(flight_datasets) + 1)]
    gate_rows = [gate_sheet_names[j] for j in range(1, len(gate_datasets) + 1)]

    avg_walk_df = pd.DataFrame(index = gate_rows, columns= dataset_cols, dtype= float)

    for g_idx, g_df in gate_datasets.items():
        g_name = gate_sheet_names[g_idx]
        for f_idx, f_df in flight_datasets.items():
            f_name = flight_sheet_names[f_idx]
            avg_walk_df.loc[g_name, f_name] = solve_gate_ass(f_df, g_df, mode="Z12", epsilon= EPSILON)
        feasible_cnt = avg_walk_df.loc[g_name].notna().sum()
        print(f"[{g_idx:2d}/22] {g_name:20s} | feasible: {feasible_cnt}/{len(dataset_cols)} | mean S: {avg_walk_df.loc[g_name].mean():.1f} m")

    # feasible options: baseline, 1 to L, 3 to L, 4 to L, 6 to M, 6 to L,, all to L, all +1








    # Keep strictly rows where all 7/7 scenarios are feasible
    full_feasible_df = avg_walk_df.dropna(how="any")
    mod_options = [g for g in full_feasible_df.index if g != "Baseline"]

    plot_dir = os.path.join(base_dir, "assignment_plots")
    indiv_dir = os.path.join(plot_dir, "individual_options")
    os.makedirs(indiv_dir, exist_ok=True)

    COLOR_BASE = "#2B2D42"   # deep charcoal
    COLOR_OPT = "#00A896"    # emerald teal
    PALETTE_MULTI = ["#2B2D42", "#E63946", "#F4A261", "#E9C46A", "#2A9D8F", "#00B4D8"]

    scenario_nums = [str(i + 1) for i in range(len(dataset_cols))]
    x_labels = scenario_nums + ["Average"]
    x_pos = np.arange(len(x_labels))

    base_s = full_feasible_df.loc["Baseline"]
    base_plot = list(base_s.values) + [base_s.mean()]

    # 1. Baseline per scenario (Group 50 Fig. 4 style)
    fig, ax = plt.subplots(figsize=(6.5, 4.2))
    ax.bar(scenario_nums, base_s.values, color=COLOR_BASE, width=0.72)
    ax.set_title("Overall average walking distance (S) per scenario")
    ax.set_xlabel("Scenario")
    ax.set_ylabel("S [m]")
    ax.set_ylim(0, max(base_s.values) * 1.12)
    ax.grid(axis="y", linestyle="--", alpha=0.5)
    ax.set_axisbelow(True)
    plt.tight_layout()
    plt.savefig(os.path.join(plot_dir, "fig4_baseline_per_scenario.png"), dpi=200)
    plt.close()

    # 2. Individual before/after bar charts for the 8 full-feasible (7/7) upgrades
    for idx, opt_name in enumerate(mod_options, start=1):
        opt_s = full_feasible_df.loc[opt_name]
        opt_plot = list(opt_s.values) + [opt_s.mean()]
        safe_name = opt_name.replace(" ", "_").replace("+", "plus")

        fig, ax = plt.subplots(figsize=(6.5, 4.5))
        ax.bar(x_pos, base_plot, color=COLOR_BASE, width=0.75, label="Initial average walking distance")
        ax.bar(x_pos, opt_plot, color=COLOR_OPT, width=0.75, label=opt_name)
        ax.set_xticks(x_pos)
        ax.set_xticklabels(x_labels, rotation=30)
        ax.set_title(f"Average walking distances: {opt_name}")
        ax.set_xlabel("Scenario")
        ax.set_ylabel("Walking Distance [m]")
        ax.set_ylim(175, max(base_plot) * 1.07)
        ax.grid(axis="y", linestyle="--", alpha=0.5)
        ax.set_axisbelow(True)
        ax.legend(loc="lower right", fontsize=8.5, framealpha=0.95)
        plt.tight_layout()
        plt.savefig(os.path.join(indiv_dir, f"{idx:02d}_{safe_name}.png"), dpi=200)
        plt.close()

    # 3. Multi-option layered comparison chart (Group 50 Fig. 8 style)
    multi_options = [
        ("Baseline", "Initial average walking distance", PALETTE_MULTI[0]),
        ("G003 to L", "G003 to L", PALETTE_MULTI[1]),
        ("G004 to L", "G004 to L", PALETTE_MULTI[2]),
        ("G001 to L", "G001 to L", PALETTE_MULTI[3]),
        ("G006 to L", "G006 to L", PALETTE_MULTI[4]),
        ("All gates +1 size", "All gates +1 size", PALETTE_MULTI[5]),
    ]
    series_vals = {
        r: list(full_feasible_df.loc[r].values) + [full_feasible_df.loc[r].mean()]
        for r, _, _ in multi_options
    }

    fig, ax = plt.subplots(figsize=(7.0, 4.9))
    for idx in range(len(x_labels)):
        bars_at_x = sorted(
            [(series_vals[r][idx], c) for r, _, c in multi_options],
            key=lambda item: item[0],
            reverse=True,
        )
        for val, color in bars_at_x:
            ax.bar(x_pos[idx], val, color=color, width=0.75, edgecolor="white", linewidth=0.5)

    legend_handles = [Patch(facecolor=c, edgecolor="white", label=lbl) for _, lbl, c in multi_options]
    ax.set_xticks(x_pos)
    ax.set_xticklabels(x_labels, rotation=30)
    ax.set_title("Comparison of average walking distances (7/7 feasible upgrades)", pad=36)
    ax.set_xlabel("Scenario")
    ax.set_ylabel("Walking Distance [m]")
    ax.set_ylim(175, max(series_vals["Baseline"]) * 1.07)
    ax.grid(axis="y", linestyle="--", alpha=0.5)
    ax.set_axisbelow(True)
    ax.legend(
        handles=legend_handles, loc="lower center", bbox_to_anchor=(0.5, 1.01),
        ncol=3, fontsize=8, frameon=True
    )
    plt.tight_layout()
    plt.savefig(os.path.join(plot_dir, "fig8_comparison_7of7_upgrades.png"), dpi=200)
    plt.close()

    # 4. 2x4 overview grid combining all 8 full-feasible (7/7) upgrades
    fig, axes = plt.subplots(2, 4, figsize=(15, 7.2), sharey=True)
    for ax, opt_name in zip(axes.flat, mod_options):
        opt_s = full_feasible_df.loc[opt_name]
        opt_plot = list(opt_s.values) + [opt_s.mean()]
        ax.bar(x_pos, base_plot, color=COLOR_BASE, width=0.75)
        ax.bar(x_pos, opt_plot, color=COLOR_OPT, width=0.75)
        ax.set_xticks(x_pos)
        ax.set_xticklabels(["1", "2", "3", "4", "5", "6", "7", "Avg"], fontsize=8, rotation=30)
        ax.set_title(opt_name, fontsize=10, fontweight="bold")
        ax.set_ylim(175, max(base_plot) * 1.07)
        ax.grid(axis="y", linestyle="--", alpha=0.4)
        ax.set_axisbelow(True)

    for ax in axes[:, 0]:
        ax.set_ylabel("Walking Distance [m]", fontsize=9.5)

    fig.legend(
        handles=[
            Patch(facecolor=COLOR_BASE, label="Initial average walking distance"),
            Patch(facecolor=COLOR_OPT, label="Gate upgrade (7/7 feasible)"),
        ],
        loc="upper center",
        ncol=2,
        fontsize=10,
        frameon=True,
    )
    plt.tight_layout(rect=[0, 0, 1, 0.93])
    plt.savefig(os.path.join(plot_dir, "all_8_full_feasible_grid.png"), dpi=200)
    plt.close()

    print(f"\nSaved plots to: {plot_dir}")



    # --- Print sensitivity summary table & Overleaf LaTeX ---
    table_order = [
        ("Baseline",          "Baseline"),
        ("All gates +1 size", "Increase all gates by 1 size"),
        ("All gates L",       "Increase all gates to size L"),
        ("G001 to L",         "Increase gate 1 to size L"),
        ("G003 to L",         "Increase gate 3 to size L"),
        ("G004 to L",         "Increase gate 4 to size L"),
        ("G006 to M",         "Increase gate 6 to size M"),
        ("G006 to L",         "Increase gate 6 to size L"),
        ("G007 to L",         "Increase gate 7 to size L"),
    ]

    n_scen = len(dataset_cols)
    base_mean = full_feasible_df.loc["Baseline"].mean()

    avg_vals = []
    pct_vals = []
    row_records = []
    for key, label in table_order:
        if key not in full_feasible_df.index:
            print(f"Warning: '{key}' missing from full_feasible_df (not {n_scen}/{n_scen} feasible).")
            continue
        mean_val = full_feasible_df.loc[key].mean()
        avg_vals.append(f"{mean_val:.1f}")
        if key == "Baseline":
            pct_str = "-"
        else:
            # Difference of scenario means relative to baseline mean.
            # (Alternative: mean of per-scenario % diffs ->
            #  ((full_feasible_df.loc[key] - full_feasible_df.loc["Baseline"])
            #   / full_feasible_df.loc["Baseline"] * 100).mean())
            pct_diff = (mean_val - base_mean) / base_mean * 100
            pct_str = f"{pct_diff:+.1f}%"
        pct_vals.append(pct_str)
        row_records.append((label, mean_val, pct_str))

    summary_df = pd.DataFrame(
        row_records, columns=["Configuration", f"Average ({n_scen} scenarios) [m]", "Difference [%]"]
    )
    print("\n--- Sensitivity Table ---")
    print(summary_df.to_string(index=False, formatters={f"Average ({n_scen} scenarios) [m]": "{:.1f}".format}))

    # Print horizontal LaTeX table (matches Table 4 layout)
    latex_headers = [
        "\\shortstack{Baseline}",
        "\\shortstack{All gates\\\\+1 size}",
        "\\shortstack{All gates\\\\to L}",
        "\\shortstack{Gate 1\\\\to L}",
        "\\shortstack{Gate 3\\\\to L}",
        "\\shortstack{Gate 4\\\\to L}",
        "\\shortstack{Gate 6\\\\to M}",
        "\\shortstack{Gate 6\\\\to L}",
        "\\shortstack{Gate 7\\\\to L}",
    ]
    used_headers = [h for (k, _), h in zip(table_order, latex_headers) if k in full_feasible_df.index]
    pct_latex = [p.replace("%", "\\%") for p in pct_vals]

    print("\n--- LaTeX Table (Horizontal) ---")
    print("\\begin{table}[htbp]")
    print("    \\centering")
    print(f"    \\caption{{Average walking distances after increasing gate sizes with $Z_2 \\leq {EPSILON:.2f}$.}}")
    print("    \\label{tab:gate_sensitivity}")
    print("    \\renewcommand{\\arraystretch}{1.25}")
    print("    \\resizebox{\\textwidth}{!}{%")
    print(f"    \\begin{{tabular}}{{|l {'c' * len(used_headers)}|}}")
    print("        \\hline")
    print("        \\rowcolor{gray!45}")
    print("        \\textbf{Metric} & " + " & ".join(f"\\textbf{{{h}}}" for h in used_headers) + " \\\\")
    print("        \\hline")
    print("        \\rowcolor{white}")
    print(f"        Average over {n_scen} scenarios [m] & " + " & ".join(avg_vals) + " \\\\")
    print("        \\rowcolor{gray!15}")
    print("        Difference [\\%] & " + " & ".join(pct_latex) + " \\\\")
    print("        \\hline")
    print("    \\end{tabular}%")
    print("    }")
    print("\\end{table}")
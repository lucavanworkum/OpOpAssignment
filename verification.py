from gate_model import *
import gurobipy as gb
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, MultipleLocator


#use this function to get the assignment of flights to gates from the optimization variables, to use later on for verification
#use >0.5 threshold for 1 to check if gate is used, as been coded with the binary variable y(f,g) in the model
#returns dictionary with flight as key and gate as value
def gate_assignment(y):
    return {f: g for f in flights for g in gates if y[f, g].X > 0.5}

#constraint 1, check for contact gates 80% passengers
def contact_gate_constraint(assignment):
    pax = {f: a + d + t for f, a, d, t in zip(flights, arrival_pax, departure_pax, transit_pax)}
    tot_pax = sum(pax.values())
    contact_pax = sum(pax[f] for f in flights if assignment[f] in c_gates)
    percentage_contact = contact_pax / tot_pax if tot_pax > 0 else 0
    assert percentage_contact >= 0.8 - 1e-9, f"Contact gate constraint violated: {percentage_contact:.2%} < 80%"
    return percentage_contact

#constraint 2, check for safety time interval between flights at the same gate
def safety_time_constraint(assignment, safety_time_interval):
    arrival_times = dict(zip(flights, t_arrival))
    departure_times = dict(zip(flights, t_departure))
    for g in gates:
        flights_at_gate = sorted(([f for f in flights if assignment[f] == g]), key=lambda f: arrival_times[f]) #a list of all flights assigned to a specific gate g, in chronilogical order of arrival times
        for i in range(len(flights_at_gate)):
            for j in range(i + 1, len(flights_at_gate)):
                f1, f2 = flights_at_gate[i], flights_at_gate[j]
                interval = (arrival_times[f2] - departure_times[f1])
                assert interval >= safety_time_interval, f"{f2} arrives {interval} min after {f1} departs at gate {g} (< {safety_time_interval})"
    return True

#constraint 3, check for gate size
def gate_size_constraint(assignment):
    sizes = {'S': 1, 'M': 2, 'L': 3}
    size_by_flight = dict(zip(flights, aircraft_size))
    size_by_gate = dict(zip(gates, gate_size))

    for f, g in assignment.items():
        #From te flight, take the size, and convert size to a number, then compare with the gate size, also converted to a number. If the flight size is larger than the gate size, raise an assertion error.
        size_f = sizes[size_by_flight[f]]
        size_g = sizes[size_by_gate[g]]
        assert size_f <= size_g, (
            f"Gate size constraint violated: Flight {f} assigned to gate {g} "
            f"(gate size {size_g} < aircraft size {size_f})"
        )
    return True

#constraint 4, one gate per flight, check if all flights are assigned to a gate & if only 1 gate is assigned to a flight.
def define_assignment_constraint4(y):
    return {f: [g for g in gates if y[f, g].X > 0.5] for f in flights}

def one_gate_per_flight_constraint(assignment_constraint4):
    violations = []

    for f in flights:
        assigned_gates = assignment_constraint4.get(f, [])
        number_of_gates = len(assigned_gates)
        if number_of_gates != 1:
            gate_list = ", ".join(map(str, assigned_gates)) or "none"
            violations.append(f"Flight {f}: {gate_list}")

    if violations:
        raise AssertionError("\n".join(violations))

    return True

#Checking constraint 5 is not needed.

#check fairness constraint if it is within bounds???

#Check objective functions

#Z1
from math import isclose
def check_objective_Z1(Z1, assignment, tolerance=None):
    distance_by_gate = dict(zip(gates, zip(dist_arrival, dist_departure, dist_transit)))
    #Calculate the distances per aircraft from the assignment, compare with the objective function value Z1, if not equal, raise an assertion error.
    z1_check = 0.0
    for f,arrivals,departure,transit in zip(flights, arrival_pax, departure_pax, transit_pax):
        g = assignment[f]
        arrival_distance, departure_distance, transit_distance = distance_by_gate[g]
        #Get distances from spreadsheet.
        distance = arrivals*arrival_distance + departure*departure_distance + transit*transit_distance
        z1_check += distance
    assert isclose(z1_check, Z1.getValue(), rel_tol=tolerance, abs_tol=1e-6), (
        f"Z1 mismatch: calculated {z1_check:.6f}, model gives {Z1.getValue():.6f}")
    return z1_check

def calculate_airline_deviations(assignment):
    """Return each airline's signed relative deviation from the overall average."""
    distance_by_gate = dict(zip(gates, zip(dist_arrival, dist_departure, dist_transit)))
    walking_by_airline = dict.fromkeys(airlines, 0.0)
    passengers_by_airline = dict.fromkeys(airlines, 0)
    # Add each flight's walking distance and passenger count to its airline.
    for f, airline_name, arrivals, departures, transfers in zip(
        flights, airline, arrival_pax, departure_pax, transit_pax):
        g = assignment[f]
        arrival_distance, departure_distance, transit_distance = distance_by_gate[g]

        flight_distance = (
            arrivals * arrival_distance
            + departures * departure_distance
            + transfers * transit_distance
        )
        walking_by_airline[airline_name] += flight_distance
        passengers_by_airline[airline_name] += arrivals + departures + transfers

    # Calculate the overall walking distance per passenger.
    overall_average = (
        sum(walking_by_airline.values()) / sum(passengers_by_airline.values())
    )

    # Calculate each airline's signed deviation from the overall average.
    deviations = {}
    for airline_name in airlines:
        airline_average = (
            walking_by_airline[airline_name] / passengers_by_airline[airline_name]
        )
        deviations[airline_name] = (airline_average - overall_average) / overall_average
    return deviations


def check_objective_Z2(assignment, worst_relative_deviation, tolerance):
    deviations = calculate_airline_deviations(assignment)
    # The current Z2 model counts deviations in both directions.
    worst_airline = max(deviations, key=lambda name: abs(deviations[name]))
    z2_check = abs(deviations[worst_airline])

    # .X reads the numerical value Gurobi found for the decision variable.
    solver_z2 = worst_relative_deviation.X
    assert isclose(z2_check, solver_z2, rel_tol=0.0, abs_tol=tolerance), (
        f"Z2 mismatch for {worst_airline}: "
        f"calculated {z2_check:.6%}, model gives {solver_z2:.6%}"
    )
    return z2_check, solver_z2

def check_objective_Z12(Z1, assignment, epsilon, tolerance):
    z1_check = check_objective_Z1(Z1, assignment, tolerance)
    deviations = calculate_airline_deviations(assignment)
    worst_airline = max(deviations, key=lambda name: abs(deviations[name]))
    worst_deviation = abs(deviations[worst_airline])
    assert worst_deviation <= epsilon + tolerance, (
        f"{worst_airline} has a deviation of {deviations[worst_airline]:+.6%}, "
        f"outside the allowed range of ±{epsilon:.6%}"
    )
    return z1_check, worst_deviation


def plot_assignment(assignment):
    import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, MultipleLocator


def plot_gate_assignments(assignment, mode):
    # Give each gate its own column on the horizontal axis.
    gate_positions = {gate: position for position, gate in enumerate(gates)}
    fig, ax = plt.subplots(figsize=(12, 8), layout="constrained")

    # The model already stores arrival and departure times in minutes.
    for flight, arrival, departure in zip(flights, t_arrival, t_departure):
        gate = assignment[flight]
        x = gate_positions[gate]

        # Draw one box from arrival to departure.
        ax.bar(
            x,
            height=departure - arrival,
            bottom=arrival,
            width=0.8,
            color="steelblue",
            edgecolor="white",
        )

        # Put the flight ID halfway up the box.
        ax.text(
            x, (arrival + departure) / 2, str(flight),
            ha="center", va="center", color="white", fontsize=9,
        )

    ax.set_xticks(range(len(gates)), gates)
    ax.set_xlabel("Gate")
    ax.set_ylabel("Time")
    ax.set_title(f"Gate assignments · {mode}")

    # Show times like 09:30 instead of 570 minutes.
    ax.yaxis.set_major_locator(MultipleLocator(60))
    ax.yaxis.set_major_formatter(
        FuncFormatter(lambda minutes, _: f"{int(minutes) // 60:02d}:{int(minutes) % 60:02d}")
    )
    ax.set_ylim(min(t_arrival) - 15, max(t_departure) + 15)
    ax.invert_yaxis()  # Earlier flights appear at the top.
    ax.set_axisbelow(True)
    ax.grid(axis="y", alpha=0.3)
    #save plots to map 'assignment_plots'
    fig.savefig(f"assignment_plots/gate_assignments_{mode}.png", dpi=200)
    plt.show()

if __name__ == "__main__":
    # Solve and validate
    # choice menu for mode
    print("select mode:")
    print("1: Z1, 2: Z2, 3: Z1 with bound Z2")
    choice = input("Enter mode (default: 3): ")

    if choice == '1':
        mode = 'Z1'
        epsilon = None
    elif choice == '2':
        mode = 'Z2'
        epsilon = None
    else:
        mode = 'Z12'
        inp_epsilon = input("Enter espilon (default: 0.10): ")
        try:
            epsilon = float(inp_epsilon) if inp_epsilon else 0.10
        except ValueError:
            print("invalid epsilon (default epsilon 0.10): ")
            epsilon = 0.10
    model, y, Z1, worst_relative_deviation = setup_model(mode, epsilon)
    model.optimize()

    assignment = gate_assignment(y)
    #Differen assignment for constraint 4, bc needs a list [] to count amount of assigned gates per flight. 
    assignment_constraint4 = define_assignment_constraint4(y)

    #check constraint 1
    try:
        percentage_contact = contact_gate_constraint(assignment)
        print(f"Contact gate rate PASSED: {percentage_contact:.2%}")
    except AssertionError as e:
        print(f"Contact gate rate FAILED: {e}")

    #check constraint 2
    try:
        safety_time_constraint(assignment, t_interval)
        print("Safety time interval PASSED")
    except AssertionError as e:
        print(f"Safety time interval FAILED: {e}")
    #check constraint 3
    try:
        gate_size_constraint(assignment)
        print("Gate size constraint PASSED")
    except AssertionError as e:
        print(f"Gate size constraint FAILED: {e}")

    #check constraint 4
    try:
        one_gate_per_flight_constraint(assignment_constraint4)
        print("One gate per flight constraint PASSED")
    except AssertionError as e:
        print(f"One gate per flight constraint FAILED: {e}")

    # Mode 3 checks Z1 together with its fairness bound below.
    if mode != "Z12":
        try:
            z1_check = check_objective_Z1(Z1, assignment, tolerance=1e-6)
            print(f"Objective function Z1 PASSED: {z1_check:.6f} = {Z1.getValue():.6f}")
        except AssertionError as e:
            print(f"Objective function Z1 FAILED: {e}")
    # Only mode 2 has a solver variable for the Z2 objective.
    if mode == "Z2":
        try:
            z2_check, solver_z2 = check_objective_Z2(assignment, worst_relative_deviation, tolerance=1e-6)
            print(f"Objective function Z2 PASSED: {z2_check:.6%} = {solver_z2:.6%}")
        except AssertionError as e:
            print(f"Objective function Z2 FAILED: {e}")
    elif mode == "Z12":
        try:
            z1_check, worst_deviation = check_objective_Z12(Z1, assignment, epsilon, tolerance=1e-6)
            print(f"Z12 verification PASSED: Z1 = {z1_check:.6f}, "
                  f"worst deviation = {worst_deviation:.6%}, limit = {epsilon:.6%}")
        except AssertionError as e:
            print(f"Z12 verification FAILED: {e}")

    #Show assignment result to see no assignment overlaps in time
    plot_gate_assignments(assignment, mode)





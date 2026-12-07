from gate_model import *
import gurobipy as gb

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

#should we still check for other constraints?
#check fairness constraint if it is within bounds???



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




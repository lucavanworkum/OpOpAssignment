#Imports
import numpy as np
import os
import pandas as pd
import time
import pickle
import gurobipy as gb


        # LOAD DATA


#Variables
file_path_flight = os.path.join(os.path.dirname(__file__), "data", "flight data.xlsx")
file_path_gate = os.path.join(os.path.dirname(__file__), "data", "gate data.xlsx")

#Value from paper, big M for safety time interval constraint
M_big = 300

# Read the first three columns: flight, aircraft size, and airline.
flight_data = pd.read_excel(file_path_flight, sheet_name="Sheet1")
flights = flight_data.iloc[:, 0].tolist()
aircraft_size = flight_data.iloc[:, 1].tolist()
airline = flight_data.iloc[:, 2].tolist()

# Group flights by airline.
flights_airline = {}
for a in set(airline):
    flights_airline[a] = [
        flight for flight, flight_airline in zip(flights, airline)
        if flight_airline == a
    ]
#print(flights_airline)

gate_data = pd.read_excel(file_path_gate, sheet_name="Sheet1")
#gates = set of gates (10 in data of paper)
gates = gate_data.iloc[:, 0].tolist()
#gate_size = size of gate (S,M,L)
gate_size = gate_data.iloc[:, 1].tolist()

#t_arrival column 4
t_arrival = flight_data.iloc[:, 3].tolist()
#t_departure column 5
t_departure = flight_data.iloc[:, 4].tolist()
#t_interval: 15 mins between consecutive flights
t_interval = 15

#dist_arrival: distance between arrival gate and bagage hall (column 3 of gate data)
dist_arrival = gate_data.iloc[:, 2].tolist()
#dist_departure: distance from security to departure gate (column 4 of gate data)
dist_departure = gate_data.iloc[:, 3].tolist()
#dist_transit: distance gate to transit counter (column 5 of gate data)
dist_transit = gate_data.iloc[:, 4].tolist()

#gate_type: gate type, c for contact, r for remote stand. Note that, column 5 of gate data is the average and is not used in the model. 
gate_type = gate_data.iloc[:, 6].tolist()
# print(gate_type)

#arrival_pax: number of passengers arriving at the airport (column 6 of flight data)
arrival_pax = flight_data.iloc[:, 5].tolist()
#departure_pax: number of passengers departing from the airport (column 7 of flight data)
departure_pax = flight_data.iloc[:, 6].tolist()
#transit_pax: number of passengers transiting through the airport (column 8 of flight data)
transit_pax = flight_data.iloc[:, 7].tolist()
#print(transit_pax)


        # PREPARE DATA


# function to change the time stamps to minutes. In case of data showing in hours.
def time_to_min(t):
    if isinstance(t, str):
        time = list(map(int, t.split(':')))
        minutes = time[0] * 60 + time[1]
        return minutes
    elif hasattr(t, 'hour') and hasattr(t, 'minute'):
        minutes = t.hour * 60 + t.minute
        return minutes
    else:
        t_str = str(t).split()[-1]
        time = list(map(int, t_str.split(':')[:2]))
        minutes = time[0] * 60 + time[1]
        return minutes

# convert arrival time and departure time into minutes
t_arrival = [time_to_min(t) for t in t_arrival]
t_departure = [time_to_min(t) for t in t_departure]


# find the set of airlines
airlines = list(flights_airline.keys())

# make the distinction between contact and remote gates
c_gates = [g for g, t in zip(gates, gate_type) if t == 'C']
x_c_count = len(c_gates)


        #setup decisiion variables y(i,g_k) and z(fi, fj)
            # y(i,g_k) is the assignment of a flight to a gate, 1 if flight i is assigned to gate k, 0 otherwise
            # z(fi, fj) is the sequence var, 1 if flight i is assigned to the same gate as flight j, flight i arriving before j, needed for the safety time interval

def setup_model(mode, epsilon):
    model = gb.Model("Gate_Ass")


    #DECISION VARIABLES y & z 
    # first for var y
    # y[f, g] = 1 if flight f assigned to gate g, 0 otherwise
    y = model.addVars(flights, gates, vtype = gb.GRB.BINARY, name = 'y')  #use binary since either 0 or 1

    # now for var z
    # z[(fi, fj)] = 1 if fi and fj are assigned to the smae gate, 0 otherwise
    pairs = [(flights[i], flights[j]) for i in range(len(flights)) for j in range(i+1, len(flights))]

    z = model.addVars(pairs, vtype = gb.GRB.BINARY, name = 'z')

    #update the model
    model.update()


            # implement constraints


    sizes = {'S': 1, 'M': 2, 'L': 3}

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


    #Verifying amount of constraints added to the model, 1367
    # model.update()
    # print(f"Gate assignment constraints: {model.NumConstrs}")

    # Constraint 5 is not needed as a separate constraint: bc binary is defined in variables

    #---------------------------------------------------------------------------------
    #OBJECTIVE FUNCTION

    


            # prepare objective function, make dict from all lists

    dist_arrival_dict = dict(zip(gates, dist_arrival))
    dist_departure_dict = dict(zip(gates, dist_departure))
    dist_transit_dict = dict(zip(gates, dist_transit))

    arrival_pax_dict = dict(zip(flights, arrival_pax))
    departure_pax_dict = dict(zip(flights, departure_pax))
    transit_pax_dict = dict(zip(flights, transit_pax))


            # implement objective function Z1 from equation 2
    Z1 = gb.quicksum(y[f, g] * (arrival_pax_dict[f] * dist_arrival_dict[g] + 
                                departure_pax_dict[f] * dist_departure_dict[g] + 
                                transit_pax_dict[f] * dist_transit_dict[g]) for f in flights for g in gates)


            # implement objective function Z2 from equation 6
    #Total number of passengers per airline and total walking distance per airline
    airlines_tot_pax = {}
    airlines_tot_walk = {}

    for l in airlines:
        airlines_tot_pax[l] = sum(arrival_pax[flights.index(f)] + departure_pax[flights.index(f)] + transit_pax[flights.index(f)] 
                            for f in flights_airline[l])
        airlines_tot_walk[l] = gb.quicksum(y[f, g] * (arrival_pax_dict[f] * dist_arrival_dict[g] + 
                                            departure_pax_dict[f] * dist_departure_dict[g] + 
                                            transit_pax_dict[f] * dist_transit_dict[g]
                                            )
                                            for f in flights_airline[l] for g in gates)



    worst_relative_deviation = None  # Initialize worst_relative_deviation to None
            # objective function basaed on mode choice
    if mode == 'Z1':
        model.setObjective(Z1, gb.GRB.MINIMIZE)
        print("mode 1, minimize pax walking distance")
    elif mode == 'Z2':
        #Overall_average_walk is S_bar 
        overall_average_walk = model.addVar(lb=0.0, name="overall_average_walk")
        model.addConstr(overall_average_walk == Z1 / tot_pax, name="define_overall_average")

        relative_deviation = model.addVars(airlines, lb=-1.0, name="relative_deviation")
        worst_relative_deviation = model.addVar(lb=0.0, name="worst_relative_deviation")
        for airline in airlines:
            airline_average_walk = airlines_tot_walk[airline] / airlines_tot_pax[airline]
            # Relative deviation is (airline average - overall average) / overall average.
            # Multiply by the overall average to avoid dividing by a decision variable causing-> nonlinearity
            model.addQConstr(
                relative_deviation[airline] * overall_average_walk
                == airline_average_walk - overall_average_walk,
                name=f"define_relative_deviation_{airline}",
            )
            model.addConstr(
                worst_relative_deviation >= relative_deviation[airline],
                name=f"bound_worst_deviation_pos{airline}",
            )
            model.addConstr(
                worst_relative_deviation >= -relative_deviation[airline],
                name=f"bound_worst_deviation_neg{airline}",
            )

        model.Params.NonConvex = 2
        model.setObjective(worst_relative_deviation, gb.GRB.MINIMIZE)
        print("mode 2, minimize airline unfairness")
    elif mode == 'Z12':
        for l in airlines:
            share = airlines_tot_pax[l]/tot_pax
            model.addConstr(airlines_tot_walk[l] <= (1.0 + epsilon) * share * Z1, name = f"upperbound_fairness_{l}")
            model.addConstr(airlines_tot_walk[l] >= (1.0 - epsilon) * share * Z1, name = f"lowerbound_fairness_{l}")
        model.setObjective(Z1, gb.GRB.MINIMIZE)

    return model, y, Z1, worst_relative_deviation


       
       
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
    if model.status == gb.GRB.OPTIMAL:
        z1_out = Z1.getValue()
        print(z1_out)


        # visualize













# thisLHS = LinExpr()
# thisLHS += y[2]-y[0]+x[0]
# model.addConstr(lhs=thisLHS, sense=GRB.GREATER_EQUAL, rhs=ub_normal_length[0],
#                          name='A_C')

# thisLHS = LinExpr()
# thisLHS += y[9]-y[2]+x[2]
# model.addConstr(lhs=thisLHS, sense=GRB.GREATER_EQUAL, rhs=ub_normal_length[2],
#                          name='C_J')

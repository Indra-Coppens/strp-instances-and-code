#!/usr/bin/env python3
"""Check a complete STRSP solution using only Python's standard library."""

import argparse
import json
import math
import sys
from decimal import Decimal
from fractions import Fraction


def require(condition, message):
    if not condition:
        raise ValueError(message)


def require_fields(obj, names, label):
    require(isinstance(obj, dict), f"{label} must be an object")
    for name in names.split():
        require(name in obj, f"{label} is missing {name}")


def integer(value, label, minimum=0):
    require(type(value) is int and value >= minimum,
            f"{label} must be an integer >= {minimum}")


def integer_list(values, label):
    require(isinstance(values, list), f"{label} must be an array")
    for value in values:
        integer(value, label)


def check_input_format(instance):
    """Check only the fields, types, and bounds needed to run safely."""
    try:
        integer(instance["n_rigs"], "n_rigs")
        integer(instance["workday_duration_seconds"], "workday_duration_seconds", 1)
        coefficient = instance["rotation"]["seconds_per_degree"]
        require(type(coefficient) in (int, float, Decimal)
                and Decimal(str(coefficient)).is_finite(), "seconds_per_degree must be finite")
        piles = instance["piles"]
        require(isinstance(piles, list), "piles must be an array")
        for pid, pile in enumerate(piles):
            require(pile["id"] == pid, "pile IDs must match array positions")
            for field in ("earliest_day", "latest_day", "processing_duration_seconds"):
                integer(pile[field], f"pile {pid} {field}")
            integer_list(pile["compatible_rig_ids"], f"pile {pid} compatible_rig_ids")
        for matrix in (instance["base_transition_times"]["seconds"],
                       instance["movement_bearings_degrees"]):
            require(isinstance(matrix, list) and len(matrix) == len(piles),
                    "matrices must have one row per pile")
            for row in matrix:
                integer_list(row, "matrix row")
                require(len(row) == len(piles), "matrices must have one column per pile")
        for field in ("different_days", "no_processing_overlap"):
            pairs = instance["pile_conflicts"][field]
            require(isinstance(pairs, list), f"{field} must be an array")
            for pair in pairs:
                integer_list(pair, field)
                require(len(pair) == 2 and all(pid < len(piles) for pid in pair),
                        f"{field}: expected a pair of known pile IDs")
    except (KeyError, TypeError) as error:
        raise ValueError(f"missing or malformed instance field: {error}") from error


def check_solution_format(instance, solution):
    require_fields(solution, "value missing_pile_ids rigs", "solution")
    require_fields(solution["value"], "project_completion_time transition", "value")
    for field in ("project_completion_time", "transition"):
        integer(solution["value"][field], field)
    integer_list(solution["missing_pile_ids"], "missing_pile_ids")
    require(isinstance(solution["rigs"], list), "rigs must be an array")
    for rig in solution["rigs"]:
        require_fields(rig, "rig_id route pile_start_times assembly_start disassembly_start", "rig")
        integer(rig["rig_id"], "rig_id")
        integer_list(rig["route"], "route")
        integer_list(rig["pile_start_times"], "pile_start_times")
        require(len(rig["route"]) == len(rig["pile_start_times"]),
                f"rig {rig['rig_id']}: route and start-time lengths differ")
        require(all(p < len(instance["piles"]) for p in rig["route"]),
                f"rig {rig['rig_id']}: unknown pile ID")
        for field in ("assembly_start", "disassembly_start"):
            if rig[field] is not None:
                integer(rig[field], field)


def scheduled_piles(instance, solution):
    """Yield rig, route position, pile, processing start, and processing end."""
    for rig in solution["rigs"]:
        for position, (pid, start) in enumerate(zip(rig["route"], rig["pile_start_times"])):
            pile = instance["piles"][pid]
            yield rig, position, pile, start, start + pile["processing_duration_seconds"]


def transition_time(instance, route, position):
    """Direct transition plus the smaller turn, rounded up to whole seconds."""
    if position == 0:
        return 0
    previous, current = route[position - 1:position + 1]
    direct = instance["base_transition_times"]["seconds"][previous][current]
    if position == 1:
        return direct  # No incoming bearing before the first movement.
    bearings = instance["movement_bearings_degrees"]
    difference = abs(bearings[route[position - 2]][previous] - bearings[previous][current])
    coefficient = Fraction(str(instance["rotation"]["seconds_per_degree"]))
    return direct + math.ceil(min(difference, 360 - difference) * coefficient)


def check_pile_coverage(instance, solution):
    """Execute every pile exactly once."""
    require(not solution["missing_pile_ids"], "a complete solution cannot have missing piles")
    ids = [pid for rig in solution["rigs"] for pid in rig["route"]]
    require(sorted(ids) == list(range(len(instance["piles"]))),
            "each pile must occur exactly once across all routes")


def check_compatibility(instance, solution):
    """Use a compatible rig."""
    for rig, _, pile, _, _ in scheduled_piles(instance, solution):
        require(rig["rig_id"] in pile["compatible_rig_ids"],
                f"pile {pile['id']} is incompatible with rig {rig['rig_id']}")


def check_rig_coverage(instance, solution):
    """At most one route per rig; unused rigs have an empty schedule."""
    ids = [rig["rig_id"] for rig in solution["rigs"]]
    require(sorted(ids) == list(range(instance["n_rigs"])),
            "each rig must have exactly one schedule, including unused rigs")


def check_project_completion_time(instance, solution):
    """Project completion cannot precede any disassembly completion."""
    day = instance["workday_duration_seconds"]
    for rig in solution["rigs"]:
        if rig["disassembly_start"] is not None:
            require(solution["value"]["project_completion_time"] >= rig["disassembly_start"] + day,
                    f"project completion precedes rig {rig['rig_id']} disassembly completion")


def check_assembly_disassembly(instance, solution):
    """Rig usage, day-aligned assembly, and one-day lifecycle durations.

    Durations are implicit in the solution format. Disassembly may cross days.
    """
    day = instance["workday_duration_seconds"]
    for rig in solution["rigs"]:
        assembly, disassembly = rig["assembly_start"], rig["disassembly_start"]
        if not rig["route"]:
            require(assembly is None and disassembly is None,
                    f"unused rig {rig['rig_id']} must have null assembly/disassembly starts")
        else:
            require(assembly is not None and disassembly is not None,
                    f"rig {rig['rig_id']} needs assembly and disassembly starts")
            require(assembly % day == 0,
                    f"rig {rig['rig_id']}: assembly must start at a workday boundary")


def check_task_precedence(instance, solution):
    """Assembly, transitions, processing, and disassembly follow route order."""
    day = instance["workday_duration_seconds"]
    for rig in solution["rigs"]:
        if not rig["route"]:
            continue
        previous_end = rig["assembly_start"] + day
        for position, (pid, start) in enumerate(zip(rig["route"], rig["pile_start_times"])):
            movement = transition_time(instance, rig["route"], position)
            require(start - movement >= previous_end,
                    f"rig {rig['rig_id']}: insufficient transition/rotation time before pile {pid}")
            previous_end = start + instance["piles"][pid]["processing_duration_seconds"]
        require(rig["disassembly_start"] >= previous_end,
                f"rig {rig['rig_id']}: disassembly starts before processing ends")


def check_day_windows(instance, solution):
    """Inclusive pile day windows; day d starts at d * workday_duration."""
    day = instance["workday_duration_seconds"]
    for _, _, pile, start, _ in scheduled_piles(instance, solution):
        require(pile["earliest_day"] <= start // day <= pile["latest_day"],
                f"pile {pile['id']} executes outside its inclusive day window")


def check_workday_boundaries(instance, solution):
    """The incoming transition and pile processing fit within the same day."""
    day = instance["workday_duration_seconds"]
    for rig, position, pile, start, end in scheduled_piles(instance, solution):
        movement_start = start - transition_time(instance, rig["route"], position)
        require(movement_start >= start // day * day and end <= (start // day + 1) * day,
                f"pile {pile['id']}: transition and processing must fit within one workday")


def check_crew_overlap(instance, solution):
    """One shared crew performs assembly and disassembly."""
    day = instance["workday_duration_seconds"]
    operations = sorted((rig[field], rig[field] + day, rig["rig_id"], field)
                        for rig in solution["rigs"] if rig["route"]
                        for field in ("assembly_start", "disassembly_start"))
    for first, second in zip(operations, operations[1:]):
        require(first[1] <= second[0],
                f"shared crew overlap: rig {first[2]} {first[3]} and rig {second[2]} {second[3]}")


def check_different_days(instance, solution):
    """Conflicting piles execute on different days."""
    day = instance["workday_duration_seconds"]
    days = {p["id"]: start // day for _, _, p, start, _ in scheduled_piles(instance, solution)}
    for a, b in instance["pile_conflicts"]["different_days"]:
        require(days[a] != days[b], f"piles {a} and {b} must execute on different days")


def check_processing_overlap(instance, solution):
    """Conflicting processing intervals cannot overlap, across all rigs."""
    intervals = {p["id"]: (start, end) for _, _, p, start, end in scheduled_piles(instance, solution)}
    for a, b in instance["pile_conflicts"]["no_processing_overlap"]:
        require(intervals[a][1] <= intervals[b][0] or intervals[b][1] <= intervals[a][0],
                f"processing of piles {a} and {b} overlaps")


def check_solution_value(instance, solution):
    """Recompute reported totals exactly after checking schedule feasibility."""
    day = instance["workday_duration_seconds"]
    completion = max((r["disassembly_start"] + day for r in solution["rigs"] if r["route"]), default=0)
    transition = sum(transition_time(instance, rig["route"], position)
                     for rig, position, _, _, _ in scheduled_piles(instance, solution))
    require(solution["value"]["project_completion_time"] == completion,
            f"project_completion_time must equal {completion}")
    require(solution["value"]["transition"] == transition, f"transition total must equal {transition}")


def check_feasibility(instance, solution):
    """Raise ValueError naming the first failed check; accept complete solutions only."""
    check_input_format(instance)
    for check in (
        check_solution_format,
        check_pile_coverage,
        check_compatibility,
        check_rig_coverage,
        check_project_completion_time,
        check_assembly_disassembly,
        check_task_precedence,
        check_day_windows,
        check_workday_boundaries,
        check_crew_overlap,
        check_different_days,
        check_processing_overlap,
        check_solution_value,
    ):
        try:
            check(instance, solution)
        except ValueError as error:
            raise ValueError(f"{check.__name__}: {error}") from error


def load_json(path):
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, f"duplicate JSON key: {key}")
            result[key] = value
        return result

    def invalid_constant(value):
        raise ValueError(f"invalid JSON number: {value}")

    with open(path, encoding="utf-8") as source:
        return json.load(source, parse_float=Decimal, parse_constant=invalid_constant,
                         object_pairs_hook=unique_keys)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("instance", help="instance JSON file")
    parser.add_argument("solution", help="solution-only JSON file (cumulative working seconds)")
    args = parser.parse_args(argv)
    try:
        instance = load_json(args.instance)
        solution = load_json(args.solution)
        check_input_format(instance)
    except (OSError, UnicodeError, ValueError) as error:
        print(f"Invalid input: {error}", file=sys.stderr)
        return 2
    try:
        check_feasibility(instance, solution)
    except ValueError as error:
        print(f"Infeasible: {error}", file=sys.stderr)
        return 1
    print("Feasible.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
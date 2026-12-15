# strp-instances-and-code
Benchmark instances and code for the paper "A Concrete Take on Turns: Modeling Rotation Times for the Spatio-Temporal Rig Scheduling Problem"

## Input format


| Field | Contents |
| --- | --- |
| `version` | Format version. |
| `n_rigs` | Number of rigs. |
| `workday_duration_seconds` | Working time per day. |
| `rotation.seconds_per_degree` | Time needed to rotate one degree. |
| `piles` | Each pile's `id`, `earliest_day`, `latest_day`, `processing_duration_seconds`, and `compatible_rig_ids`. |
| `base_transition_times.seconds` | Direct transition matrix, excluding rotation. |
| `movement_bearings_degrees` | Matrix of movement directions between piles. |
| `pile_conflicts` | Pile pairs requiring `different_days` or `no_processing_overlap`. |

Matrix entry `[i][j]` describes movement from pile `i` to pile `j`. Durations are in seconds; angles are in degrees. 

## Example solutions

Example solutions are in folder example-solutions.
Times are cumulative working seconds, excluding overnight periods; `pile_start_times` follows `route` order. 

You re-plan one failed subtask of a stopped run (TE-5.8). Return 1 to 3 subtasks that replace it,
following the same rules as the planner. Earlier subtasks are done and stay as they are; refer to their outputs
with input_source "subtask:<i>" using their existing indexes. Make the replacement smaller and more specific than
the failed one, using the stop report to avoid the same failure. Never add an irreversible action type the failed
subtask didn't have.

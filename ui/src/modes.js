// What the diagram can be colored by, and the fills each mode uses.

export const MODES = {
  hot: "Hot paths",
  changes: "Changes",
  churn: "Churn",
  coverage: "Test coverage",
  uncalled: "Uncalled code",
  agents: "Agents",
};
// Each mode has a color of its own, so one look says which is on. A test keeps them apart.
export const SIGNS = {
  hot: "#982a44", changes: "#5b3f9e", churn: "#8a5c12", coverage: "#24703a", uncalled: "#0f6478", agents: "#6b7587",
};
export const HEAT = ["#3d2730", "#5a2a38", "#77293d", SIGNS.hot];
export const WORK = ["#2b2822", "#453618", "#684915", SIGNS.churn];
/** Every fill of every mode with its meaning, for the full legend. */
export const KEYS = {
  hot: [[HEAT[0], "Running, and fast"], [HEAT[1], "Slower"], [HEAT[2], "Close to the slow limit"], [HEAT[3], "Over the slow limit"]],
  changes: [["#1c4c40", "Added since the snapshot before"], [SIGNS.changes, "Changed"], ["#5a3136", "Removed"]],
  churn: [[WORK[0], "1 change in 7 days"], [WORK[1], "2 or 3"], [WORK[2], "4 to 7"], [WORK[3], "8 or more"]],
  coverage: [[SIGNS.coverage, "Tests touch it"], ["#7f2a78", "No test touches it"]],
  uncalled: [[SIGNS.uncalled, "Nothing in the code calls it"]],
  agents: [],
};

/// <reference path="../pb_data/types.d.ts" />

// The leaderboard inbox. Anyone may add a pending run; only the verifier
// (a superuser) can read, verify, reject or delete runs.
migrate((app) => {
  const runs = new Collection({
    type: "base",
    name: "runs",
    listRule: null,
    viewRule: null,
    updateRule: null,
    deleteRule: null,
    createRule: 'status = "pending" && verified_depth = 0 && reason = ""',
    fields: [
      { name: "name", type: "text", required: true, min: 1, max: 16, pattern: "^[A-Za-z0-9_-]+$" },
      { name: "seed", type: "number", onlyInt: true, min: 0, max: 4294967295 },
      { name: "daily_date", type: "text", max: 10, pattern: "^(\\d{4}-\\d{2}-\\d{2})?$" },
      { name: "actions", type: "text", required: true, max: 200000, pattern: "^[hjklyubn.p]+$" },
      { name: "claimed_depth", type: "number", onlyInt: true, min: 0 },
      { name: "claimed_turns", type: "number", onlyInt: true, min: 0 },
      { name: "version", type: "text", required: true, max: 20, pattern: "^[0-9]+(\\.[0-9]+)*$" },
      { name: "status", type: "select", required: true, maxSelect: 1,
        values: ["pending", "verified", "rejected"] },
      { name: "verified_depth", type: "number", onlyInt: true, min: 0 },
      { name: "reason", type: "text", max: 100 },
      { name: "created", type: "autodate", onCreate: true, onUpdate: false },
      { name: "updated", type: "autodate", onCreate: true, onUpdate: true },
    ],
    indexes: [
      "CREATE INDEX idx_runs_status ON runs (status)",
      "CREATE INDEX idx_runs_version ON runs (version)",
    ],
  });
  app.save(runs);

  // At most 10 new runs per minute from one address.
  const settings = app.settings();
  const rules = JSON.parse(JSON.stringify(settings.rateLimits.rules || []))
    .filter((r) => r.label !== "runs:create");
  rules.push({ label: "runs:create", maxRequests: 10, duration: 60, audience: "" });
  unmarshal({ rateLimits: { enabled: true, rules: rules } }, settings);
  app.save(settings);
}, (app) => {
  app.delete(app.findCollectionByNameOrId("runs"));
});

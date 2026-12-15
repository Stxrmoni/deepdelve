/// <reference path="../pb_data/types.d.ts" />

// Accounts: a name belongs to whoever claims it first. The game keeps a secret
// key; the server only ever stores hashes. Recoveries are an inbox the verifier
// (a superuser) checks against the hashed recovery code.
migrate((app) => {
  const NAME = { name: "name", type: "text", required: true, min: 1, max: 16,
                 pattern: "^[A-Za-z0-9_-]+$" };
  const HASH = (name) => ({ name, type: "text", required: true, min: 64, max: 64,
                            pattern: "^[0-9a-f]{64}$" });

  app.save(new Collection({
    type: "base",
    name: "players",
    listRule: null, viewRule: null, updateRule: null, deleteRule: null,
    createRule: "",
    fields: [
      NAME, HASH("key_hash"), HASH("recovery_hash"),
      { name: "created", type: "autodate", onCreate: true, onUpdate: false },
      { name: "updated", type: "autodate", onCreate: true, onUpdate: true },
    ],
    indexes: ["CREATE UNIQUE INDEX idx_players_name ON players (name COLLATE NOCASE)"],
  }));

  app.save(new Collection({
    type: "base",
    name: "recoveries",
    listRule: null, viewRule: null, updateRule: null, deleteRule: null,
    createRule: 'status = "pending"',
    fields: [
      NAME,
      { name: "code", type: "text", max: 12, pattern: "^([A-Z0-9]{12})?$" },
      HASH("new_key_hash"),
      { name: "status", type: "select", required: true, maxSelect: 1,
        values: ["pending", "applied", "rejected"] },
      { name: "created", type: "autodate", onCreate: true, onUpdate: false },
    ],
    indexes: ["CREATE INDEX idx_recoveries_status ON recoveries (status)"],
  }));

  const runs = app.findCollectionByNameOrId("runs");
  runs.fields.add(new TextField({ name: "key", max: 64, pattern: "^([0-9a-f]{64})?$" }));
  app.save(runs);

  const settings = app.settings();
  const labels = ["players:create", "recoveries:create"];
  const rules = JSON.parse(JSON.stringify(settings.rateLimits.rules || []))
    .filter((r) => !labels.includes(r.label));
  for (const label of labels) {
    rules.push({ label, maxRequests: 5, duration: 60, audience: "" });
  }
  unmarshal({ rateLimits: { enabled: true, rules: rules } }, settings);
  app.save(settings);
}, (app) => {
  for (const name of ["recoveries", "players"]) {
    app.delete(app.findCollectionByNameOrId(name));
  }
  const runs = app.findCollectionByNameOrId("runs");
  runs.fields.removeByName("key");
  app.save(runs);
});

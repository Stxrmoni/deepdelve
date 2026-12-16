/// <reference path="../pb_data/types.d.ts" />

// Achievements: the verifier stores each verified run's stats, players can wear one
// achievement as flair, and equips is an inbox the verifier applies (like recoveries).
migrate((app) => {
  const runs = app.findCollectionByNameOrId("runs");
  runs.fields.add(new JSONField({ name: "stats", maxSize: 2000 }));
  app.save(runs);

  const players = app.findCollectionByNameOrId("players");
  players.fields.add(new TextField({ name: "flair", max: 40, pattern: "^[a-z_]*$" }));
  app.save(players);

  app.save(new Collection({
    type: "base",
    name: "equips",
    listRule: null, viewRule: null, updateRule: null, deleteRule: null,
    createRule: 'status = "pending"',
    fields: [
      { name: "name", type: "text", required: true, min: 1, max: 16, pattern: "^[A-Za-z0-9_-]+$" },
      { name: "key", type: "text", max: 64, pattern: "^([0-9a-f]{64})?$" },
      { name: "flair", type: "text", max: 40, pattern: "^[a-z_]*$" },
      { name: "status", type: "select", required: true, maxSelect: 1,
        values: ["pending", "applied", "rejected"] },
      { name: "created", type: "autodate", onCreate: true, onUpdate: false },
    ],
    indexes: ["CREATE INDEX idx_equips_status ON equips (status)"],
  }));

  const settings = app.settings();
  const rules = JSON.parse(JSON.stringify(settings.rateLimits.rules || []))
    .filter((r) => r.label !== "equips:create");
  rules.push({ label: "equips:create", maxRequests: 5, duration: 60, audience: "" });
  unmarshal({ rateLimits: { enabled: true, rules: rules } }, settings);
  app.save(settings);
}, (app) => {
  app.delete(app.findCollectionByNameOrId("equips"));
  const players = app.findCollectionByNameOrId("players");
  players.fields.removeByName("flair");
  app.save(players);
  const runs = app.findCollectionByNameOrId("runs");
  runs.fields.removeByName("stats");
  app.save(runs);
});

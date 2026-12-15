/// <reference path="../pb_data/types.d.ts" />

// Co-op runs: which mode a run was played in, and who the partner was.
// Runs without a mode (older games, and solo) count as solo.
migrate((app) => {
  const runs = app.findCollectionByNameOrId("runs");
  runs.fields.add(new SelectField({ name: "mode", maxSelect: 1, values: ["solo", "coop"] }));
  runs.fields.add(new TextField({ name: "partner", max: 16, pattern: "^([A-Za-z0-9_-]+)?$" }));
  app.save(runs);
}, (app) => {
  const runs = app.findCollectionByNameOrId("runs");
  runs.fields.removeByName("mode");
  runs.fields.removeByName("partner");
  app.save(runs);
});

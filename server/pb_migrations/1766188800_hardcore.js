/// <reference path="../pb_data/types.d.ts" />

// Hardcore runs: "hardcore" becomes a mode a run can have.
migrate((app) => {
  const runs = app.findCollectionByNameOrId("runs");
  runs.fields.getByName("mode").values = ["solo", "coop", "chained", "hardcore"];
  app.save(runs);
}, (app) => {
  const runs = app.findCollectionByNameOrId("runs");
  runs.fields.getByName("mode").values = ["solo", "coop", "chained"];
  app.save(runs);
});

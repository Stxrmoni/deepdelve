/// <reference path="../pb_data/types.d.ts" />

// Online co-op: two players on two computers use PocketBase as a relay. `rooms` holds a
// room's seed and mode; `room_events` is an append-only log of joins, picks, pings and leaves.
// Codes cannot be enumerated: both collections can only be listed with the exact code in the
// query string (?code=ABCD2 / ?room=ABCD2). The verifier deletes events older than 6 hours, then rooms older than 6 hours with no events left.
migrate((app) => {
  const CODE = "^[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{5}$";

  app.save(new Collection({
    type: "base",
    name: "rooms",
    // explicit rule strings: null = superuser only, "" = anyone
    listRule: "code = @request.query.code",
    viewRule: null, updateRule: null, deleteRule: null,
    createRule: "",
    fields: [
      { name: "code", type: "text", required: true, min: 5, max: 5, pattern: CODE },
      { name: "seed", type: "number", required: true, min: 0, max: 9007199254740991, onlyInt: true },
      { name: "mode", type: "select", required: true, maxSelect: 1, values: ["coop", "chained"] },
      { name: "daily_date", type: "text", max: 10, pattern: "^([0-9]{4}-[0-9]{2}-[0-9]{2})?$" },
      { name: "host", type: "text", required: true, min: 1, max: 16, pattern: "^[A-Za-z0-9_-]+$" },
      { name: "created", type: "autodate", onCreate: true, onUpdate: false },
    ],
    indexes: [
      "CREATE UNIQUE INDEX idx_rooms_code ON rooms (code)",
      "CREATE INDEX idx_rooms_created ON rooms (created)",
    ],
  }));

  app.save(new Collection({
    type: "base",
    name: "room_events",
    listRule: "room = @request.query.room",
    viewRule: null, updateRule: null, deleteRule: null,
    // the room must exist; a pick needs an action; a join needs a name; others carry neither
    createRule: "@collection.rooms.code ?= @request.body.room && " +
      '(@request.body.kind != "pick" || @request.body.action != "") && ' +
      '(@request.body.kind = "pick" || @request.body.action = "") && ' +
      '(@request.body.kind != "join" || @request.body.name != "")',
    fields: [
      { name: "room", type: "text", required: true, min: 5, max: 5, pattern: CODE },
      { name: "slot", type: "number", min: 0, max: 1, onlyInt: true },
      { name: "kind", type: "select", required: true, maxSelect: 1,
        values: ["join", "pick", "ping", "leave"] },
      { name: "round", type: "number", min: 0, max: 100000, onlyInt: true },
      { name: "action", type: "text", max: 1, pattern: "^[hjklyubn.p]?$" },
      { name: "name", type: "text", max: 16, pattern: "^[A-Za-z0-9_-]*$" },
      { name: "created", type: "autodate", onCreate: true, onUpdate: false },
    ],
    indexes: [
      "CREATE INDEX idx_room_events_room ON room_events (room, created)",
      "CREATE INDEX idx_room_events_created ON room_events (created)",
      // one guest per room (and one host join): a second join for a slot is refused
      "CREATE UNIQUE INDEX idx_room_events_join ON room_events (room, slot) WHERE kind = 'join'",
    ],
  }));

  const settings = app.settings();
  const labels = ["rooms:create", "rooms:list", "room_events:create", "room_events:list"];
  const rules = JSON.parse(JSON.stringify(settings.rateLimits.rules || []))
    .filter((r) => !labels.includes(r.label));
  rules.push({ label: "rooms:create", maxRequests: 10, duration: 60, audience: "" });
  // listing rooms is how a code is tested (32^5 codes): keep guessing slow
  rules.push({ label: "rooms:list", maxRequests: 30, duration: 60, audience: "" });
  rules.push({ label: "room_events:create", maxRequests: 300, duration: 60, audience: "" });
  // two players polling about once a second, a few rooms behind one address
  rules.push({ label: "room_events:list", maxRequests: 600, duration: 60, audience: "" });
  unmarshal({ rateLimits: { enabled: true, rules: rules } }, settings);
  app.save(settings);
}, (app) => {
  app.delete(app.findCollectionByNameOrId("room_events"));
  app.delete(app.findCollectionByNameOrId("rooms"));
  const settings = app.settings();
  const labels = ["rooms:create", "rooms:list", "room_events:create", "room_events:list"];
  const rules = JSON.parse(JSON.stringify(settings.rateLimits.rules || []))
    .filter((r) => !labels.includes(r.label));
  unmarshal({ rateLimits: { rules: rules } }, settings);
  app.save(settings);
});

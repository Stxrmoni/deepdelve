# Deep Delve accounts: design

## Intent
Right now anyone can submit runs under any name. The owner asked for "just usernames, no
duplicates": each name belongs to whoever claims it first. There are no passwords or emails. To
move to a new computer, you use a recovery code that the game shows only once, when you claim
the name. The owner approved the recovery code in chat.

## Goals
- Claiming a name happens the first time you submit. A name that's already taken is refused
  straight away, and the check ignores case (`Star` and `star` count as the same name).
- Runs submitted under a name only count when they come from that name's owner.
- A recovery code moves a name to a new computer. The old computer's key stops working.

## Non-goals
- Passwords, emails, or renaming a claimed name.
- Changing the recovery code.
- Logging in on a website.

## Approaches considered
1. **Secret key plus a recovery inbox that the verifier checks.** Picked.
   - The game makes a random secret key. The server stores only hashes, and the verifier
     checks runs and recoveries every 15 minutes.
   - No server code is needed beyond PocketBase rules, which matches how runs work.
   - Recovery takes effect within about 15 minutes. That's fine, because the runs you submit in
     the meantime are checked after the recovery is applied.
2. **PocketBase JS hooks for instant claim and recovery.** Not picked: the server PC would need
   custom server code, which is more to deploy and keep safe.
3. **PocketBase auth users with a password.** Not picked: the owner asked for usernames only.

## How it works
- **Claiming a name**
  - The game makes:
    - `key`: 64 random hex characters.
    - `recovery code`: 12 characters from an alphabet that avoids lookalikes, shown as
      `XXXX-XXXX-XXXX`.
  - It POSTs a new `players` record with `name`, `key_hash = sha256(key)` and
    `recovery_hash = pbkdf2_sha256(code, salt="deepdelve:" + lower(name), 200_000)`.
  - The `players` collection has a unique index on `name COLLATE NOCASE`, so a taken name gets
    a 400.
  - The game saves `name` and `key` in `~/.deepdelve.json`, with owner-only permissions where
    the OS supports them.
  - It then shows the recovery code once: "Write this down…".
- **Submitting a run:** the run includes the raw `key`. The verifier rejects it as `wrong key`
  unless `sha256(key)` matches the owner's `key_hash`. After the check, the verifier clears the
  run's `key` so it isn't stored.
- **Recovering on a new computer**
  - On the name prompt, a taken name offers "[r] it's mine: enter recovery code".
  - The game makes a new key and POSTs a `recoveries` record with `name`, `code`, and
    `new_key_hash`.
  - It saves the name and new key, and says the name will be theirs again within about 15
    minutes.
  - The verifier applies recoveries **before** checking runs. If the code's hash matches, it
    sets the player's `key_hash` to the new one. Either way, it then clears the code.
- **Server rules**
  - `players` and `recoveries` can only be created by the public; only the superuser can read
    or update them.
  - Both have a rate limit of 5 per minute per address.
- **Names:** players keep their old `valid_name` rule. Boards show the claimed name's original
  spelling.

## Calls the builder made
- Every `name` on a board is now an owned name. Runs whose name was never claimed are rejected
  as `unknown player`.
- A recovery for an unknown name, or with a wrong code, is marked `rejected`, and nothing tells
  the player. To find out, they can play and see whether their runs show up.
- No runs have been published yet, so there's nothing to migrate.

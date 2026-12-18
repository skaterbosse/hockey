LocalSport StatsByDate - Player Identity v1, 2026-12-18
======================================================
Installation from hockey repository root:
  unzip -o ~/Downloads/LocalSport_PlayerIdentity_v1.zip
  python3 -m py_compile statsByDate/scripts/getGamePlayerStats.py statsByDate/scripts/swedish_registry.py
  python3 -m unittest discover -s statsByDate/scripts -p 'test_player_identity.py' -v

Expected: Ran 13 tests, OK. All data writes in these tests are to temporary
directories, all NHL API calls are simulated using supplied match JSONs and
the user-verified Edvinsson profile fields. No test-mode or production data
is overwritten. No git push or Pages deployment is performed.

Production changes:
- getGamePlayerStats.py: use unique, team-verified NHL play-by-play rosterSpots
  names, with original boxscore fallback and existing canonical-name priority.
  Existing jersey/position data stays primary; roster can fill missing values.
- Only a uniquely matching unlinked Swedish NHL registry candidate needs
  an NHL player landing lookup. The profile must establish ID, full name,
  position, valid DOB and compatible identity evidence. Swedish birthplace
  supports the EP identity; for foreign/unknown birthplace require existing
  exact DOB or direct Swedish league-ID nationality. Birth country alone is
  not nationality. A failed/mismatched profile leaves the new link unresolved
  (IDENTITY REVIEW); the match is still saved. The lookup is cached per run
  (the existing HTTP retry policy may retry a failed request).
- AHL: prefer complete firstName + lastName; use already downloaded birthDate.
  No extra AHL API requests. New links with conflicting known DOB/year are
  refused; existing IDs and date of birth are retained on conflicting data.
- swedish_registry.py: validate dates, fill missing DOB/year, preserve existing
  IDs, verified dates, dated league-specific jerseys and newest game history.
  Offline CSV replay will not create unverified NHL links from name-only
  rows without direct nationality evidence; explicit EP/league imports and
  existing IDs remain supported.
- No new CSV column, no change to EP input formats, game/scoring/shootout
  logic, scheduling, HTML or publication. Name changes may also affect
  non-Swedish players and existing nationality name fallbacks.

Regression results:
13 new tests pass, with genuine NHL match snapshots 2026020510, 2026020538,
2026020555 and AHL 1029329, 1029341. All 200 player rows and match facts match
the baseline apart from intended changes to identity metadata.
AHL shootout (8 attempts) unchanged, NHL goal clips unchanged.
No changes to other matches in the same CSV.
Expected Edvinsson: EP 394730, NHL 8482762, DOB 2003-02-05, D, SWE,
Detroit Red Wings DET, jersey 77, latest game 2026-12-17 / 2026020555,
IdentitySource PROFILE_ID_VERIFIED.
Identical result when an older match is replayed, no lost registered IDs.
25 of 29 selected pre-existing tests pass; 4 errors also present in original
input (missing data_test snapshots and missing registry in an old test setup).
Those pre-existing tests have not been edited.

After local regression approval:
  git diff --stat
  git diff -- statsByDate/scripts/getGamePlayerStats.py statsByDate/scripts/swedish_registry.py

Do not overwrite production SWE_players.csv from the fixture.
Next step is to reprocess relevant Detroit games, using targeted --game-id
and --test-mode first with up-to-date copies. Test data from this release is
isolated in scripts/test_fixtures/player_identity.zip, not in data_test.
Production repair and git commit/push are separate steps after approval.

LocalSport StatsByDate - NHL Shootout v1 (2026-12-18)
===================================================
Root cause verified in the uploaded raw JSON, game 2026020550
(NHL schedule day 2026-12-16):
  NHL PBP event 155, typeCode 537, typeDescKey failed-shot-attempt
  shootingPlayerId 8476448 (William Karlsson), eventOwnerTeamId 54 (VGK)
  sortOrder 814. The parser recognized four attempt types, not this one.
  landing.summary.shootout.events confirms Karlsson was FIRST in sequence.
  The original CSV contained 3 attempts and the old quality check returned
  COMPLETE (when supplied recap/condensed IDs), because its reference was
  the same incomplete PBP parser.

Changes:
1. getGamePlayerStats.py: recognize failed-shot-attempt as Missed, only
   during SO/SHOOTOUT, in original play-by-play sequence. One-line change.
2. game_quality.py: an independent shootoutLanding check compares the
   shooter, team, result and attempt index against the matching final
   landing summary, when available. Discrepancies trigger FETCH_MATCH_DATA
   with SHOOTOUT_LANDING_MISMATCH (or SHOOTOUT_LANDING_INVALID for incomplete/
   malformed event sequences). Optional unavailable or stale landing is NA.
   This validates only; it does not fabricate attempts or automatically
   reconcile discrepancies between the two raw endpoints.
3. No HTML, AHL parser, registry, workflow, schedule or CSV schema changes.

Install from hockey repository root:
  unzip -o ~/Downloads/LocalSport_Shootout_v1.zip
  python3 -m py_compile statsByDate/scripts/getGamePlayerStats.py statsByDate/scripts/game_quality.py
  python3 -m unittest discover -s statsByDate/scripts -p 'test_nhl_shootout.py' -v
  python3 -m unittest discover -s statsByDate/scripts -p 'test_player_identity.py' -v

Expected: 11 + 13 tests, OK. The prior 13 tests use the already installed
PlayerIdentity v1 fixture. All new tests work in temporary directories
using the uploaded raw game data, original CSVs, and previous identity
lookup snapshot. No production writes or network calls in tests.
Verified 24/24 offline tests and comparison of quality results for 3
non-shootout NHL games and 2 historical AHL games, unchanged.
AHL shootout (8 attempts in other real fixture) and unrelated AHL rows
in the day CSV preserved. Target NHL player and goal match facts unchanged.

Game 2026020550 correct attempts:
  1 VGK William Karlsson     8476448 Missed
  2 SJS Macklin Celebrini   8484801 Scored
  3 VGK Trevor Connelly     8484803 Missed
  4 SJS Ivar Stenberg       8486103 Scored
Shootout VGK 0-2 SJS. Final score VGK 3-4 SJS.
GWS Macklin Celebrini (unchanged).

After local regression approval, test against the live NHL endpoints in an
isolated temporary data directory, then perform a targeted production repair.
Never copy the test fixture back over production data.

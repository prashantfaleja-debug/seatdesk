# SeatDesk — Secured Seat-Booking Desk for Intercity Bus Travel

SeatDesk is a pilot intercity bus booking backend and thin browser client built with SQLAlchemy, FastAPI, deterministic offline assistant stand-ins, and plain HTML/CSS/JavaScript.

## Run

From a clean clone of this repository (Python 3.11+):

```bash
python -m venv .venv
# On Linux/macOS:
source .venv/bin/activate
# On Windows (PowerShell):
.\.venv\Scripts\Activate.ps1

pip install -r requirements.txt
cp .env.example .env
python load_seed.py
```

Expected output of `python load_seed.py`:

```text
loaded: users=20 routes=10 trips=50 bookings=110 ledger=102
```

Start the API server:

```bash
uvicorn main:app --port 8000
```

In a second terminal, serve the browser client from `web/`:

```bash
cd web
python -m http.server 5500
```

Open `http://localhost:5500` in a browser (the API runs at `http://127.0.0.1:8000` and Swagger docs are at `http://127.0.0.1:8000/docs`).

## Configuration

| Variable | Default (`.env.example`) | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./seatdesk.db` | SQLAlchemy database URL; defaults to local SQLite file when omitted |
| `JWT_SECRET` | `seatdesk-dev-secret-key-at-least-32-chars` | HS256 signing secret (at least 32 characters for development) |
| `JWT_EXPIRE_MINUTES` | `60` | JWT token lifetime in minutes (uses UTC wall clock) |
| `LLM_MODE` | `mock` | Assistant mode (`mock` uses offline `mock_llm.py`; `gemini` uses Google Gemini) |
| `GEMINI_API_KEY` | *(blank)* | API key when switching `LLM_MODE=gemini`; keep secrets in `.env` only |

- **SQLite default**: When `DATABASE_URL` is absent or set to `sqlite:///./seatdesk.db`, no external database server or credentials are required.
- **Mock LLM default**: When `LLM_MODE=mock`, `/ai/search` uses `mock_parse_trip_request` and `/advisories/search` uses `mock_embed` offline with zero API keys.
- **Switching to hosted PostgreSQL or Gemini**: Set `DATABASE_URL` to your PostgreSQL connection string (with `psycopg` or `psycopg2-binary` installed) or set `LLM_MODE=gemini` with `GEMINI_API_KEY` (with `google-genai` installed) in `.env`. Never commit `.env`.
- **PostgreSQL sequence note**: Because `load_seed.py` inserts explicit `id` values, PostgreSQL sequences are automatically advanced after seeding via `setval(pg_get_serial_sequence(<table>, 'id'), ...)`.

## Endpoint table

| Method & Path | Allowed Roles | Success | Failure Statuses |
| --- | --- | --- | --- |
| `GET /health` | Anyone | `200` `{"status": "ok"}` | — |
| `POST /auth/register` | Anyone | `201` `{access_token, token_type}` | `400` duplicate email, `422` invalid body / password < 8 chars or > 72 bytes |
| `POST /auth/login` | Anyone | `200` `{access_token, token_type}` | `401` `Wrong email or password`, `422` invalid body |
| `GET /auth/me` | Any signed-in user | `200` `{id, email, full_name, role}` | `401` missing, invalid, or expired token |
| `GET /trips` | Anyone | `200` paged trips | `422` invalid query parameters |
| `GET /trips/{trip_id}` | Anyone | `200` trip details | `404` unknown trip |
| `POST /bookings` | `passenger` | `201` created held booking | `401`, `403`, `404` unknown trip, `400` departed / insufficient seats, `422` |
| `GET /bookings` | `passenger` (own), `operator` (all) | `200` paged bookings | `401`, `403` (`conductor`), `422` |
| `POST /bookings/{booking_id}/pay` | `passenger` (owner) | `200` confirmed booking | `401`, `403` not owner/role, `404`, `400` not `held` |
| `PATCH /bookings/{booking_id}/status` | `operator`, `conductor` | `200` updated booking | `401`, `403`, `404`, `400` invalid transition, `422` status not `boarded`/`completed` |
| `POST /bookings/{booking_id}/cancel` | `passenger` (owner) | `200` `{id, status, refund_inr}` | `401`, `403` not owner/role, `404`, `400` not cancellable |
| `GET /operator/summary` | `operator` | `200` revenue, status counts, busiest route | `401`, `403` |
| `POST /operator/release-stale-holds` | `operator` | `200` `{released, booking_ids}` | `401`, `403` |
| `GET /routes/{route_id}/timetable` | Anyone | `200` merged timetable list | `404` unknown route, `422` missing `operator_a` or `operator_b` |
| `POST /ai/search` | Anyone | `200` `{parsed, total, trips}` | `422` invalid body, `502` empty or invalid model reply |
| `GET /advisories/search` | Anyone | `200` ranked `{id, title, score}` list | `422` `q` < 3 chars or `top_k` outside `1..8` |

## Algorithms

| Function | Time Complexity | Measured Metric (50 Seed Fares) |
| --- | --- | --- |
| `merge_sorted(a, b, key)` | `O(n + m)` | Single two-pointer merge pass |
| `second_highest_fare(fares)` | `O(n)` | Single pass (`1500` on seed fares) |
| `duplicate_bookings(bookings)` | `O(n + k log k)` | Single pass dictionary count (`k` duplicate pairs) |
| `pairs_for_budget_nested(fares, budget)` | `O(n^2)` | `1225` pair comparisons (`50 * 49 / 2`) |
| `pairs_for_budget_hashed(fares, budget)` | `O(n)` pass (+ sort of output pairs) | `50` dictionary lookups |

A Python dictionary is backed by a hash table, so computing the hash of `budget - fare` and probing its bucket takes constant `O(1)` expected time per element regardless of how many fares are in the list.

## Verification log

### Part A — Seed Loader and SQL Reports (`R1`–`R5`)

`python load_seed.py` (run twice consecutively):

```text
loaded: users=20 routes=10 trips=50 bookings=110 ledger=102
loaded: users=20 routes=10 trips=50 bookings=110 ledger=102
```

SQL report outputs (`sql/reports.sql`):

```text
=== R1 ===
('Bengaluru', 'Chennai', 6, 24, 16440)
('Chennai', 'Bengaluru', 9, 21, 12230)
('Bengaluru', 'Hyderabad', 11, 27, 33070)
('Hyderabad', 'Bengaluru', 7, 21, 27900)
('Pune', 'Mumbai', 8, 21, 6620)
('Mumbai', 'Pune', 10, 29, 9730)
('Mumbai', 'Goa', 7, 17, 15450)
('Goa', 'Mumbai', 16, 38, 37440)
('Pune', 'Goa', 8, 24, 22100)
('Hyderabad', 'Pune', 10, 18, 14220)

=== R2 ===
('AC Seater', 67750)
('AC Sleeper', 70000)

=== R3 ===
(13, 'Bengaluru', 'Hyderabad', 0)
(17, 'Hyderabad', 'Bengaluru', 0)
(20, 'Hyderabad', 'Bengaluru', 0)
(50, 'Hyderabad', 'Pune', 0)

=== R4 ===
(8, '2026-12-01 08:40:00')
(11, '2026-12-01 08:02:00')
(14, '2026-12-01 08:34:00')
(25, '2026-12-01 08:02:00')
(28, '2026-12-01 08:07:00')
(58, '2026-12-01 08:41:00')
(63, '2026-12-01 08:44:00')
(78, '2026-12-01 08:29:00')
(104, '2026-12-01 08:36:00')
(105, '2026-12-01 08:09:00')
(106, '2026-12-01 08:20:00')
(107, '2026-12-01 08:21:00')

=== R5 ===
('charge', 90, 195670)
('refund', 12, 12965)
```

**R3 Interpretation:**
An `INNER JOIN` between `trips` and `bookings` would return only **46** of the 50 trips because the 4 trips with no bookings have no matching row in `bookings`. Using `COUNT(*)` instead of `COUNT(b.id)` in R3 would report **1** for each of those 4 empty trips because the `LEFT JOIN` emits one row with `NULL` booking columns for each unmatched trip and `COUNT(*)` counts rows including `NULL`s, whereas `COUNT(b.id)` counts only non-null booking IDs.

### Part B — Walkthrough (`W01`–`W28`) and CORS Evidence

Executed sequentially against a freshly seeded database:

```text
W01: GET /health -> 200 {'status': 'ok'}
W02: POST /auth/login (aarav wrong password) -> 401 {'detail': 'Wrong email or password'}
W03: GET /auth/me (aarav) -> 200 {'id': 5, 'email': 'aarav@mail.test', 'full_name': 'Aarav Rao', 'role': 'passenger'} (no password_hash)
W04: GET /auth/me (no token) -> 401; GET /auth/me (tampered JWT signature) -> 401
W05: POST /auth/register (new.user@mail.test) -> 201 token_type: bearer
W06: POST /auth/register (duplicate) -> 400 {'detail': 'Email already registered'}
W07: POST /auth/register (password "short") -> 422; (>72 bytes) -> 422
W08: GET /trips -> 200 total=40 page=1 limit=10 X-Process-Time=0.016346 ids=[2, 3, 4, 5, 7, 8, 9, 10, 12, 13] first={'id': 2, 'origin': 'Bengaluru', 'destination': 'Chennai', 'operator': 'Highway Kings', 'departure_at': '2026-12-01 18:00:00', 'bus_type': 'AC Sleeper', 'fare_inr': 920, 'seats_left': 26}
W09: GET /trips?origin=Pune&destination=Goa -> 200 total=4 ids=[42, 43, 44, 45]
W10: GET /trips?max_fare=600 -> 200 total=12 ids=[5, 8, 9, 10, 22, 23, 24, 25, 27, 28]
W11: GET /trips?origin=pune&destination=goa&max_fare=800 -> 200 total=2 ids=[42, 43]
W12: GET /trips?page=2&limit=15 -> 200 total=40 page=2 limit=15 ids=[20, 22, 23, 24, 25, 27, 28, 29, 30, 32, 33, 34, 35, 37, 38]
W13: GET /trips?max_fare=0 -> 422; GET /trips?limit=51 -> 422
W14: GET /trips/22 -> 200 {'id': 22, 'origin': 'Pune', 'destination': 'Mumbai', 'operator': 'Highway Kings', 'departure_at': '2026-12-01 18:00:00', 'bus_type': 'AC Seater', 'fare_inr': 280, 'seats_left': 35}; GET /trips/999 -> 404
W15: GET /operator/summary (aarav) -> 403
W16: GET /operator/summary (ops.manager) -> 200 {'revenue_inr': 182705, 'bookings_by_status': {'cancelled': 18, 'completed': 16, 'confirmed': 62, 'held': 14}, 'busiest_route': 'Goa to Mumbai', 'busiest_route_seats': 38}
W17: POST /operator/release-stale-holds (ops.manager) -> 200 {'released': 12, 'booking_ids': [8, 11, 14, 25, 28, 58, 63, 78, 104, 105, 106, 107]}; second call -> 200 {'released': 0, 'booking_ids': []}
W18: GET /operator/summary (ops.manager) -> 200 {'revenue_inr': 182705, 'bookings_by_status': {'cancelled': 30, 'completed': 16, 'confirmed': 62, 'held': 2}, 'busiest_route': 'Goa to Mumbai', 'busiest_route_seats': 34}
W19: POST /bookings {"trip_id": 22, "seats": 3} (aarav) -> 201 {'id': 111, 'trip_id': 22, 'passenger_id': 5, 'seats': 3, 'amount_inr': 840, 'status': 'held', 'created_at': '2026-12-01 09:00:00'}; notifications.log: booking 111: trip=22 passenger=5 seats=3; GET /trips/22 seats_left=32
W20: Invalid bookings -> seats 0: 422; seats 7: 422; trip_id 999: 404; trip_id 1: 400; ops.manager: 403; no token: 401
W21: POST /bookings {"trip_id": 15, "seats": 6} x4 (aarav) -> 201 (ids 112, 113, 114, 115, amount_inr 8940); GET /trips/15 seats_left=0; POST /bookings {"trip_id": 15, "seats": 1} -> 400 {'detail': 'Only 0 seats are left'}
W22: POST /bookings/111/pay (diya) -> 403; (aarav) -> 200 status=confirmed; (aarav again) -> 400
W23: GET /operator/summary (ops.manager) -> 200 {'revenue_inr': 183545, 'bookings_by_status': {'cancelled': 30, 'completed': 16, 'confirmed': 63, 'held': 6}, 'busiest_route': 'Bengaluru to Hyderabad', 'busiest_route_seats': 47}
W24: PATCH /bookings/111/status -> aarav boarded: 403; conductor completed: 400; conductor held: 422; conductor boarded: 200; conductor boarded again: 400; conductor completed: 200; aarav cancel: 400
W25: POST /bookings/3/cancel (dev) -> 200 {'id': 3, 'status': 'cancelled', 'refund_inr': 740}; /18/cancel (ishaan) -> 200 {'id': 18, 'status': 'cancelled', 'refund_inr': 2034}; /1/cancel (rohan) -> 200 {'id': 1, 'status': 'cancelled', 'refund_inr': 0}; /1/cancel again -> 400; /6/cancel (kabir) -> 200 {'id': 6, 'status': 'cancelled', 'refund_inr': 0}; /2/cancel (rohan) -> 403
W26: GET /bookings?status=held (ops.manager) -> 200 total=5 ids=[38, 112, 113, 114, 115]
W27: GET /bookings -> aarav: 200 total=15 ids=[22, 27, 28, 35, 41, 62, 72, 82, 91, 106]; conductor: 403; ops.manager: 200 total=115
W28: GET /operator/summary (ops.manager) -> 200 {'revenue_inr': 180771, 'bookings_by_status': {'cancelled': 34, 'completed': 17, 'confirmed': 59, 'held': 5}, 'busiest_route': 'Bengaluru to Hyderabad', 'busiest_route_seats': 45}
Ledger after W28: 105 rows (14 refunds)
```

CORS preflight evidence:

```text
OPTIONS /bookings (Origin: http://localhost:5500, Access-Control-Request-Method: POST)
-> 200 OK
access-control-allow-origin: http://localhost:5500

OPTIONS /bookings (Origin: http://evil.test, Access-Control-Request-Method: POST)
-> 400 Bad Request
(no access-control-allow-origin header present)
```

### Part C — Algorithms, Timetable, AI Search, and Advisory Search

```text
=== C1 ALGORITHMS ===
merge_sorted([360, 540, 1320], [375, 540, 900]) = [360, 375, 540, 540, 900, 1320]
merge_sorted([], [5]) = [5]
merge_sorted([(1, 'a'), (2, 'a')], [(1, 'b'), (2, 'b')], key=lambda t: t[0]) = [(1, 'a'), (1, 'b'), (2, 'a'), (2, 'b')]
second_highest_fare([920, 700, 920, 690, 700]) = 700
second_highest_fare([500, 500]) = None; second_highest_fare([]) = None
duplicate_bookings(...) = [(1, 2)]
second_highest_fare(seed): 1500 (max: 1530)
duplicate_bookings(seed): [(6, 15), (15, 48), (18, 47), (20, 43)]
budget 1000: [(0, 25), (2, 24), (23, 42), (27, 42)] | comparisons: 1225 | lookups: 50
budget 1500: [(0, 34), (2, 33), (17, 29), (20, 30), (20, 43), (25, 40), (35, 45), (35, 47), (42, 44), (45, 46), (46, 47)] | comparisons: 1225 | lookups: 50

=== C2 TIMETABLE ===
GET /routes/1/timetable?operator_a=Coastline Express&operator_b=Highway Kings -> 200
[{'trip_id': 2, 'operator': 'Highway Kings', 'departure_at': '2026-12-01 18:00:00'},
 {'trip_id': 3, 'operator': 'Coastline Express', 'departure_at': '2026-12-02 06:15:00'},
 {'trip_id': 4, 'operator': 'Highway Kings', 'departure_at': '2026-12-02 21:45:00'},
 {'trip_id': 5, 'operator': 'Coastline Express', 'departure_at': '2026-12-03 10:00:00'}]
Swapped parameters -> identical list [2, 3, 4, 5]
operator_a=Highway Kings&operator_b=Nobody -> [2, 4]
GET /routes/999/timetable -> 404

=== C3 AI SEARCH ===
'Pune to Goa under 800' -> 200 parsed={'origin': 'Pune', 'destination': 'Goa', 'max_fare_inr': 800, 'bus_type': None}, total=2, ids=[42, 43]
'I need an AC sleeper from Mumbai to Goa below INR 1,200' -> 200 parsed={'origin': 'Mumbai', 'destination': 'Goa', 'max_fare_inr': 1200, 'bus_type': 'AC Sleeper'}, total=0, ids=[]
'non ac bus Hyderabad to Pune' -> 200 parsed={'origin': 'Hyderabad', 'destination': 'Pune', 'max_fare_inr': None, 'bus_type': 'Non-AC Seater'}, total=2, ids=[47, 48]
'anything leaving Chennai' -> 200 parsed={'origin': 'Chennai', 'destination': None, 'max_fare_inr': None, 'bus_type': None}, total=4, ids=[7, 8, 9, 10]
'cheap bus to Bengaluru within 600 rupees' -> 200 parsed={'origin': None, 'destination': 'Bengaluru', 'max_fare_inr': 600, 'bus_type': None}, total=3, ids=[8, 9, 10]
'hello there' -> 502
'Delhi to Jaipur under 500' -> 502

=== C4 COSINE SIMILARITY & ADVISORIES SEARCH ===
cos([1, 0], [1, 0]) = 1.0
cos([1, 0], [0, 1]) = 0.0
cos([0, 0], [1, 1]) = 0.0
cos([1, 2, 3], [2, 4, 6]) = 1.0
cos([1, 1, 0], [1, 0, 1]) = 0.4999999999999999

q='refund for cancelling a ticket' -> [{'id': 1, 'title': 'Cancellation and refund policy', 'score': 0.4042}, {'id': 3, 'title': 'Boarding time', 'score': 0.3397}, {'id': 8, 'title': 'Delayed departure', 'score': 0.2981}]
q='luggage kg allowance' -> [{'id': 2, 'title': 'Luggage allowance', 'score': 0.6236}, {'id': 6, 'title': 'Rest stops', 'score': 0.2722}, {'id': 3, 'title': 'Boarding time', 'score': 0.2265}]
q='pay seat hold within minutes' -> [{'id': 5, 'title': 'Seat hold timer', 'score': 0.6025}, {'id': 7, 'title': 'Child fares', 'score': 0.2683}, {'id': 3, 'title': 'Boarding time', 'score': 0.2631}]
q='child ticket' -> [{'id': 7, 'title': 'Child fares', 'score': 0.4243}, {'id': 3, 'title': 'Boarding time', 'score': 0.2774}, {'id': 8, 'title': 'Delayed departure', 'score': 0.1826}]
q='ab' -> 422
```

### Part D — Browser Client Checkpoints (`F1`–`F10`)

Observed on `http://localhost:5500` against freshly seeded API at `http://127.0.0.1:8000`:

```text
F1: Page load -> 10 .trip-card elements; #message: "40 trips found"; API log: GET /trips 200
F2: Origin "Pune", Destination "Goa" -> 4 .trip-card elements; #message: "4 trips found"; first card <h3>: "Pune to Goa"; API log: GET /trips?origin=Pune&destination=Goa 200
F3: Max fare "abc", then "0" -> #message: "Max fare must be a positive whole number" both times; 0 requests sent to API
F4: Clear origin/destination, Max fare "600" -> #message: "12 trips found"; 10 .trip-card elements; API log: GET /trips?max_fare=600 200
F5: Origin "Delhi", others empty -> 0 .trip-card elements; one <p class="empty"> reading "No trips found"; API log: GET /trips?origin=Delhi 200
F6: Search "Pune" to "Goa", click book while signed out -> #message: "Please log in first"; 0 /bookings requests sent
F7: Sign in diya@mail.test with wrong password -> #message: "Wrong email or password"; API log: POST /auth/login 401
F8: Sign in diya@mail.test with SeatDesk@2026 -> #message: "Logged in as diya@mail.test"; API log: POST /auth/login 200
F9: Click book button on first Pune to Goa card (trip 42) -> after reload settles, #message: "Seat held: booking #111, INR 620"; API log: POST /bookings 201 followed by GET /trips?origin=Pune&destination=Goa 200
F10: First Pune to Goa card seats left updated from "41 seats left" to "40 seats left"; #message remained "Seat held: booking #111, INR 620"
```

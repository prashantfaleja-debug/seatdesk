import logging
import time
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from advisories import ADVISORIES
from algo import cosine_similarity, merge_sorted
from db import get_db
from llm_client import extract_trip_query
from mock_llm import mock_embed
from models import Booking, Ledger, Route, Trip, User
from schemas import (
    AISearchRequest,
    AISearchResponse,
    AdvisorySearchItem,
    BookingCancelOut,
    BookingCreate,
    BookingOut,
    BookingPage,
    BookingStatusUpdate,
    LoginRequest,
    OperatorSummaryOut,
    RegisterRequest,
    ReleaseStaleHoldsOut,
    TimetableItem,
    TokenResponse,
    TripOut,
    TripPage,
    UserOut,
)
from security import (
    create_access_token,
    get_current_user,
    hash_password,
    require_roles,
    verify_password,
)
from seed_data import DESK_NOW, FMT

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("seatdesk")

ACTIVE_SEAT_STATUSES = ("held", "confirmed", "boarded", "completed")
NOTIFICATIONS_FILE = Path("notifications.log")

app = FastAPI(title="SeatDesk API", version="1.0.0")


def hours_until(departure_at: str, now: str) -> float:
    """Return hours remaining from now until departure_at."""
    return (datetime.strptime(departure_at, FMT) - datetime.strptime(now, FMT)).total_seconds() / 3600


def _log_booking_notification(booking_id: int, trip_id: int, passenger_id: int, seats: int) -> None:
    line = f"booking {booking_id}: trip={trip_id} passenger={passenger_id} seats={seats}\n"
    with NOTIFICATIONS_FILE.open("a", encoding="utf-8") as handle:
        handle.write(line)


def _occupied_seats_map(db: Session, trip_ids: list[int]) -> dict[int, int]:
    if not trip_ids:
        return {}
    rows = (
        db.query(Booking.trip_id, func.coalesce(func.sum(Booking.seats), 0))
        .filter(Booking.trip_id.in_(trip_ids), Booking.status.in_(ACTIVE_SEAT_STATUSES))
        .group_by(Booking.trip_id)
        .all()
    )
    return {trip_id: int(seats) for trip_id, seats in rows}


def _trip_to_out(trip: Trip, occupied: int) -> TripOut:
    return TripOut(
        id=trip.id,
        origin=trip.route.origin,
        destination=trip.route.destination,
        operator=trip.operator,
        departure_at=trip.departure_at,
        bus_type=trip.bus_type,
        fare_inr=trip.fare_inr,
        seats_left=trip.total_seats - occupied,
    )


def _query_trips(
    db: Session,
    origin: str | None,
    destination: str | None,
    bus_type: str | None,
    max_fare: int | None,
    offset: int,
    limit: int,
) -> tuple[int, list[TripOut]]:
    query = db.query(Trip).join(Route).options(joinedload(Trip.route)).filter(Trip.departure_at >= DESK_NOW)
    if origin is not None:
        query = query.filter(func.lower(Route.origin) == origin.lower())
    if destination is not None:
        query = query.filter(func.lower(Route.destination) == destination.lower())
    if bus_type is not None:
        query = query.filter(func.lower(Trip.bus_type) == bus_type.lower())
    if max_fare is not None:
        query = query.filter(Trip.fare_inr <= max_fare)

    total = query.count()
    trips = query.order_by(Trip.id.asc()).offset(offset).limit(limit).all()
    occupied_map = _occupied_seats_map(db, [t.id for t in trips])
    items = [_trip_to_out(t, occupied_map.get(t.id, 0)) for t in trips]
    return total, items


@app.middleware("http")
async def process_time_middleware(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - start
    response.headers["X-Process-Time"] = f"{elapsed:.6f}"
    logger.info("%s %s -> %s (%.6fs)", request.method, request.url.path, response.status_code, elapsed)
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5500"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/auth/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(body: RegisterRequest, db: Session = Depends(get_db)):
    existing = db.query(User).filter(User.email == body.email).first()
    if existing is not None:
        raise HTTPException(status_code=400, detail="Email already registered")

    user = User(
        email=body.email,
        password_hash=hash_password(body.password),
        full_name=body.full_name,
        role="passenger",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return TokenResponse(access_token=create_access_token(user.id, user.role))


@app.post("/auth/login", response_model=TokenResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == body.email).first()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Wrong email or password")
    return TokenResponse(access_token=create_access_token(user.id, user.role))


@app.get("/auth/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@app.get("/trips", response_model=TripPage)
def list_trips(
    origin: str | None = None,
    destination: str | None = None,
    bus_type: str | None = None,
    max_fare: int | None = Query(default=None, gt=0),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    offset = (page - 1) * limit
    total, items = _query_trips(db, origin, destination, bus_type, max_fare, offset, limit)
    return TripPage(items=items, total=total, page=page, limit=limit)


@app.get("/trips/{trip_id}", response_model=TripOut)
def get_trip(trip_id: int, db: Session = Depends(get_db)):
    trip = db.query(Trip).options(joinedload(Trip.route)).filter(Trip.id == trip_id).first()
    if trip is None:
        raise HTTPException(status_code=404, detail="Trip not found")
    occupied_map = _occupied_seats_map(db, [trip.id])
    return _trip_to_out(trip, occupied_map.get(trip.id, 0))


@app.post("/bookings", response_model=BookingOut, status_code=status.HTTP_201_CREATED)
def create_booking(
    body: BookingCreate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(require_roles("passenger")),
    db: Session = Depends(get_db),
):
    trip = db.get(Trip, body.trip_id)
    if trip is None:
        raise HTTPException(status_code=404, detail="Trip not found")
    if trip.departure_at < DESK_NOW:
        raise HTTPException(status_code=400, detail="Trip has already departed")

    occupied = _occupied_seats_map(db, [trip.id]).get(trip.id, 0)
    seats_left = trip.total_seats - occupied
    if body.seats > seats_left:
        raise HTTPException(status_code=400, detail=f"Only {seats_left} seats are left")

    booking = Booking(
        trip_id=trip.id,
        passenger_id=current_user.id,
        seats=body.seats,
        amount_inr=body.seats * trip.fare_inr,
        status="held",
        created_at=DESK_NOW,
    )
    db.add(booking)
    db.commit()
    db.refresh(booking)

    background_tasks.add_task(
        _log_booking_notification,
        booking.id,
        booking.trip_id,
        booking.passenger_id,
        booking.seats,
    )
    return booking


@app.get("/bookings", response_model=BookingPage)
def list_bookings(
    status_filter: str | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=50),
    current_user: User = Depends(require_roles("passenger", "operator")),
    db: Session = Depends(get_db),
):
    query = db.query(Booking)
    if current_user.role == "passenger":
        query = query.filter(Booking.passenger_id == current_user.id)
    if status_filter is not None:
        query = query.filter(Booking.status == status_filter)

    total = query.count()
    items = query.order_by(Booking.id.asc()).offset((page - 1) * limit).limit(limit).all()
    return BookingPage(items=items, total=total, page=page, limit=limit)


@app.post("/bookings/{booking_id}/pay", response_model=BookingOut)
def pay_booking(
    booking_id: int,
    current_user: User = Depends(require_roles("passenger")),
    db: Session = Depends(get_db),
):
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.passenger_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not your booking")
    if booking.status != "held":
        raise HTTPException(status_code=400, detail="Only held bookings can be paid")

    booking.status = "confirmed"
    db.add(Ledger(booking_id=booking.id, entry_type="charge", amount_inr=booking.amount_inr))
    db.commit()
    db.refresh(booking)
    return booking


@app.patch("/bookings/{booking_id}/status", response_model=BookingOut)
def update_booking_status(
    booking_id: int,
    body: BookingStatusUpdate,
    current_user: User = Depends(require_roles("operator", "conductor")),
    db: Session = Depends(get_db),
):
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")

    valid_transition = (
        (booking.status == "confirmed" and body.status == "boarded")
        or (booking.status == "boarded" and body.status == "completed")
    )
    if not valid_transition:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot move booking from {booking.status} to {body.status}",
        )

    booking.status = body.status
    db.commit()
    db.refresh(booking)
    return booking


@app.post("/bookings/{booking_id}/cancel", response_model=BookingCancelOut)
def cancel_booking(
    booking_id: int,
    current_user: User = Depends(require_roles("passenger")),
    db: Session = Depends(get_db),
):
    booking = db.query(Booking).options(joinedload(Booking.trip)).filter(Booking.id == booking_id).first()
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.passenger_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not your booking")
    if booking.status not in ("held", "confirmed"):
        raise HTTPException(status_code=400, detail="Booking cannot be cancelled")

    refund_inr = 0
    if booking.status == "confirmed":
        hours = hours_until(booking.trip.departure_at, DESK_NOW)
        pct = 90 if hours >= 24 else (50 if hours >= 12 else 0)
        refund_inr = booking.amount_inr * pct // 100
        if refund_inr > 0:
            db.add(Ledger(booking_id=booking.id, entry_type="refund", amount_inr=refund_inr))

    booking.status = "cancelled"
    db.commit()
    return BookingCancelOut(id=booking.id, status="cancelled", refund_inr=refund_inr)


@app.get("/operator/summary", response_model=OperatorSummaryOut)
def operator_summary(
    current_user: User = Depends(require_roles("operator")),
    db: Session = Depends(get_db),
):
    charges = (
        db.query(func.coalesce(func.sum(Ledger.amount_inr), 0))
        .filter(Ledger.entry_type == "charge")
        .scalar()
    )
    refunds = (
        db.query(func.coalesce(func.sum(Ledger.amount_inr), 0))
        .filter(Ledger.entry_type == "refund")
        .scalar()
    )
    revenue_inr = int(charges) - int(refunds)

    status_rows = db.query(Booking.status, func.count(Booking.id)).group_by(Booking.status).all()
    bookings_by_status = {status_name: int(count) for status_name, count in status_rows if count > 0}

    busiest = (
        db.query(
            Route.id,
            Route.origin,
            Route.destination,
            func.coalesce(func.sum(Booking.seats), 0).label("seats"),
        )
        .join(Trip, Trip.route_id == Route.id)
        .join(Booking, Booking.trip_id == Trip.id)
        .filter(Booking.status != "cancelled")
        .group_by(Route.id, Route.origin, Route.destination)
        .order_by(func.sum(Booking.seats).desc(), Route.id.asc())
        .first()
    )
    if busiest is None:
        busiest_route = ""
        busiest_route_seats = 0
    else:
        busiest_route = f"{busiest.origin} to {busiest.destination}"
        busiest_route_seats = int(busiest.seats)

    return OperatorSummaryOut(
        revenue_inr=revenue_inr,
        bookings_by_status=bookings_by_status,
        busiest_route=busiest_route,
        busiest_route_seats=busiest_route_seats,
    )


@app.post("/operator/release-stale-holds", response_model=ReleaseStaleHoldsOut)
def release_stale_holds(
    current_user: User = Depends(require_roles("operator")),
    db: Session = Depends(get_db),
):
    cutoff = (datetime.strptime(DESK_NOW, FMT) - timedelta(minutes=15)).strftime(FMT)
    stale = (
        db.query(Booking)
        .filter(Booking.status == "held", Booking.created_at < cutoff)
        .order_by(Booking.id.asc())
        .all()
    )
    booking_ids = [b.id for b in stale]
    for booking in stale:
        booking.status = "cancelled"
    db.commit()
    return ReleaseStaleHoldsOut(released=len(booking_ids), booking_ids=booking_ids)


@app.get("/routes/{route_id}/timetable", response_model=list[TimetableItem])
def route_timetable(
    route_id: int,
    operator_a: str = Query(...),
    operator_b: str = Query(...),
    db: Session = Depends(get_db),
):
    route = db.get(Route, route_id)
    if route is None:
        raise HTTPException(status_code=404, detail="Route not found")

    trips = (
        db.query(Trip)
        .filter(Trip.route_id == route_id, Trip.departure_at >= DESK_NOW)
        .order_by(Trip.departure_at.asc(), Trip.id.asc())
        .all()
    )
    list_a = [
        TimetableItem(trip_id=t.id, operator=t.operator, departure_at=t.departure_at)
        for t in trips
        if t.operator == operator_a
    ]
    list_b = [
        TimetableItem(trip_id=t.id, operator=t.operator, departure_at=t.departure_at)
        for t in trips
        if t.operator == operator_b
    ]
    return merge_sorted(list_a, list_b, key=lambda item: item.departure_at)


@app.post("/ai/search", response_model=AISearchResponse)
def ai_search(body: AISearchRequest, db: Session = Depends(get_db)):
    try:
        parsed = extract_trip_query(body.query)
    except (ValueError, ValidationError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail=f"Model search failed: {exc}")

    total, trips = _query_trips(
        db,
        origin=parsed.origin,
        destination=parsed.destination,
        bus_type=parsed.bus_type,
        max_fare=parsed.max_fare_inr,
        offset=0,
        limit=5,
    )
    return AISearchResponse(parsed=parsed, total=total, trips=trips)


@app.get("/advisories/search", response_model=list[AdvisorySearchItem])
def search_advisories(
    q: str = Query(..., min_length=3),
    top_k: int = Query(default=3, ge=1, le=8),
):
    query_vec = mock_embed(q)
    scored = []
    for adv in ADVISORIES:
        doc_vec = mock_embed(f"{adv['title']} {adv['text']}")
        score = round(cosine_similarity(query_vec, doc_vec), 4)
        scored.append(AdvisorySearchItem(id=adv["id"], title=adv["title"], score=score))

    scored.sort(key=lambda item: (-item.score, item.id))
    return scored[:top_k]

import bcrypt
from sqlalchemy import text

import seed_data
from db import Base, SessionLocal, engine
from models import Booking, Ledger, Route, Trip, User


def load():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    data = seed_data.build()
    password_bytes = data["demo_password"].encode("utf-8")

    db = SessionLocal()
    try:
        users = [
            User(
                id=u["id"],
                email=u["email"],
                password_hash=bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("utf-8"),
                full_name=u["full_name"],
                role=u["role"],
            )
            for u in data["users"]
        ]
        routes = [Route(**r) for r in data["routes"]]
        trips = [Trip(**t) for t in data["trips"]]
        bookings = [Booking(**b) for b in data["bookings"]]
        ledger = [Ledger(**entry) for entry in data["ledger"]]

        db.add_all(users)
        db.flush()
        db.add_all(routes)
        db.flush()
        db.add_all(trips)
        db.flush()
        db.add_all(bookings)
        db.flush()
        db.add_all(ledger)
        db.commit()

        if engine.dialect.name == "postgresql":
            for table in ("users", "routes", "trips", "bookings", "ledger"):
                db.execute(
                    text(
                        f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                        f"COALESCE((SELECT MAX(id) FROM {table}), 1));"
                    )
                )
            db.commit()
    finally:
        db.close()

    return {
        "users": len(data["users"]),
        "routes": len(data["routes"]),
        "trips": len(data["trips"]),
        "bookings": len(data["bookings"]),
        "ledger": len(data["ledger"]),
    }


if __name__ == "__main__":
    counts = load()
    print(
        f"loaded: users={counts['users']} routes={counts['routes']} "
        f"trips={counts['trips']} bookings={counts['bookings']} ledger={counts['ledger']}"
    )

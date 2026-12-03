const TOKEN_KEY = "seatdesk_token";

const loginForm = document.getElementById("login-form");
const emailInput = document.getElementById("email");
const passwordInput = document.getElementById("password");
const searchForm = document.getElementById("search-form");
const originInput = document.getElementById("origin");
const destinationInput = document.getElementById("destination");
const maxFareInput = document.getElementById("max-fare");
const messageEl = document.getElementById("message");
const tripListEl = document.getElementById("trip-list");

function setMessage(text) {
  messageEl.textContent = text;
}

function clearElement(el) {
  while (el.firstChild) {
    el.removeChild(el.firstChild);
  }
}

function renderTrips(items) {
  clearElement(tripListEl);
  if (!items || items.length === 0) {
    const emptyEl = document.createElement("p");
    emptyEl.className = "empty";
    emptyEl.textContent = "No trips found";
    tripListEl.appendChild(emptyEl);
    return;
  }

  items.forEach((trip) => {
    const card = document.createElement("article");
    card.className = "trip-card";

    const heading = document.createElement("h3");
    heading.textContent = `${trip.origin} to ${trip.destination}`;
    card.appendChild(heading);

    const operatorLine = document.createElement("p");
    operatorLine.textContent = `${trip.operator} - ${trip.bus_type}`;
    card.appendChild(operatorLine);

    const departureLine = document.createElement("p");
    departureLine.textContent = trip.departure_at;
    card.appendChild(departureLine);

    const fareLine = document.createElement("p");
    fareLine.textContent = `INR ${trip.fare_inr}`;
    card.appendChild(fareLine);

    const seatsLine = document.createElement("p");
    seatsLine.textContent = `${trip.seats_left} seats left`;
    card.appendChild(seatsLine);

    const bookBtn = document.createElement("button");
    bookBtn.type = "button";
    bookBtn.className = "book-btn";
    bookBtn.setAttribute("data-trip-id", String(trip.id));
    bookBtn.textContent = "Book 1 Seat";
    card.appendChild(bookBtn);

    tripListEl.appendChild(card);
  });
}

function runSearch(updateMessage) {
  const origin = originInput.value.trim();
  const destination = destinationInput.value.trim();
  const maxFare = maxFareInput.value.trim();

  if (maxFare !== "" && !/^[1-9]\d*$/.test(maxFare)) {
    setMessage("Max fare must be a positive whole number");
    return Promise.resolve();
  }

  return fetchTrips(origin, destination, maxFare)
    .then(({ status, data }) => {
      if (status !== 200) {
        if (typeof data.detail === "string") {
          setMessage(data.detail);
        }
        return;
      }
      renderTrips(data.items);
      if (updateMessage) {
        setMessage(`${data.total} trips found`);
      }
    })
    .catch(() => {
      setMessage("Could not reach SeatDesk");
    });
}

searchForm.addEventListener("submit", (event) => {
  event.preventDefault();
  runSearch(true);
});

loginForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const email = emailInput.value.trim();
  const password = passwordInput.value;

  loginUser(email, password)
    .then(({ status, data }) => {
      if (status === 200 && data.access_token) {
        localStorage.setItem(TOKEN_KEY, data.access_token);
        setMessage(`Logged in as ${email}`);
      } else if (typeof data.detail === "string") {
        setMessage(data.detail);
      }
    })
    .catch(() => {
      setMessage("Could not reach SeatDesk");
    });
});

tripListEl.addEventListener("click", (event) => {
  if (!event.target.classList.contains("book-btn")) {
    return;
  }

  const token = localStorage.getItem(TOKEN_KEY);
  if (!token) {
    setMessage("Please log in first");
    return;
  }

  const tripId = Number(event.target.getAttribute("data-trip-id"));
  createBooking(tripId, token)
    .then(({ status, data }) => {
      if (status === 201) {
        setMessage(`Seat held: booking #${data.id}, INR ${data.amount_inr}`);
        runSearch(false);
      } else if (typeof data.detail === "string") {
        setMessage(data.detail);
      }
    })
    .catch(() => {
      setMessage("Could not reach SeatDesk");
    });
});

runSearch(true);

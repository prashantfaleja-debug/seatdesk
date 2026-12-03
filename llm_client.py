import os

from dotenv import load_dotenv

from mock_llm import mock_parse_trip_request
from schemas import TripQuery

load_dotenv()

GEMINI_SYSTEM_INSTRUCTION = (
    "Extract bus trip search parameters into JSON with keys: "
    "origin, destination, max_fare_inr, bus_type. Use null when absent."
)


def extract_trip_query(text: str) -> TripQuery:
    """Parse a free-text trip search into a validated TripQuery."""
    mode = (os.getenv("LLM_MODE") or "mock").strip().lower()
    if mode == "mock":
        raw = mock_parse_trip_request(text)
        if not raw or not raw.strip():
            raise ValueError("Empty reply from mock LLM")
        return TripQuery.model_validate_json(raw)

    if mode == "gemini":
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise ValueError("GEMINI_API_KEY is not set")
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=text,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=TripQuery,
                system_instruction=GEMINI_SYSTEM_INSTRUCTION,
            ),
        )
        raw = response.text or ""
        if not raw.strip():
            raise ValueError("Empty reply from Gemini")
        return TripQuery.model_validate_json(raw)

    raise ValueError(f"Unsupported LLM_MODE: {mode}")
